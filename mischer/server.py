#!/usr/bin/env python3
"""Weboberflaeche des Inferno-Mischers. Startet und ueberwacht das Audio-Programm."""
import argparse
import copy
import ipaddress
import json
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from dante import Dante

N = 8
SLOTS = N // 2     # je Client ein Stereopaar
DB_MIN, DB_MAX = -60.0, 10.0
BAND_FREQS = [25, 40, 63, 100, 160, 250, 400, 630, 1000, 1600, 2500, 4000, 6300, 10000, 12500, 16000]
BAND_TYPES = ["glocke", "tiefen", "hoehen", "hochpass", "tiefpass", "kerbe"]   # Reihenfolge wie in eq.h, ab 1
HERE = Path(__file__).resolve().parent


MASTER = "\u2605 Master"     # belegt einen Client-Platz; so kann kein Dante-Geraet heissen


def fresh_eq():
    return {"on": False, "bands": [{"on": True, "typ": "glocke", "f": f, "db": 0.0, "q": 1.4} for f in BAND_FREQS]}


def fresh_state():
    strip = lambda kind: [{"name": f"{kind} {i + 1}", "db": 0.0, "mute": False} for i in range(N)]
    return {
        "in": strip("Ein"),
        "out": strip("Aus"),
        "cross": [[{"on": False, "db": 0.0} for _ in range(N)] for _ in range(N)],
        "clients": [None] * SLOTS,
        # None: Geraet mit festen Kanaelen 1/2. Sonst Rueckweg und Sendeweg, je {"geraet", "kanaele"} oder None
        "wege": [None] * SLOTS,
        "fx": [{"aec": False, "nr": False} for _ in range(SLOTS)],
        "eq": {"in": [fresh_eq() for _ in range(SLOTS)], "out": [fresh_eq() for _ in range(SLOTS)]},
    }


def number(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("Zahl erwartet")
    if not low <= v <= high:
        raise ValueError("Wert ausserhalb des Bereichs")
    return v


def index(v):
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < N:
        raise ValueError("Kanal gibt es nicht")
    return v


def slot_index(v):
    if index(v) >= SLOTS:
        raise ValueError("Platz gibt es nicht")
    return v


def way_choice(side, v):
    """Kanaele: beim Eingang Namen, beim Lautsprecher Nummern; einer (Mono) oder zwei."""
    if side not in ("ein", "aus"):
        raise ValueError("Richtung gibt es nicht")
    if v is None:
        return None
    kind = str if side == "ein" else int
    if (not isinstance(v, dict) or not isinstance(v.get("geraet"), str) or not 0 < len(v["geraet"]) < 64
            or not isinstance(v.get("kanaele"), list) or not 1 <= len(v["kanaele"]) <= 2
            or any(type(k) is not kind for k in v["kanaele"]) or len(set(v["kanaele"])) != len(v["kanaele"])):
        raise ValueError("Kanal-Auswahl ungueltig")
    return {"geraet": v["geraet"], "kanaele": v["kanaele"]}


def boolean(v):
    if not isinstance(v, bool):
        raise ValueError("true oder false erwartet")
    return v


class Mixer:
    def __init__(self, engine, device, state_file):
        self.cmd = [str(engine), device]
        self.file = state_file
        self.cond = threading.Condition()
        self.rev = 0
        self.tick = 0
        self.meters = None
        self.running = False
        self.last_error = ""
        self.proc = None
        self.sent = set()
        self.rta_want = [0] * (2 * SLOTS)       # Zuschauer je Spektrum
        self.rta = [(0, None)] * (2 * SLOTS)     # (Zaehler, Baender)
        self.stopping = False
        self.dirty = threading.Event()
        self.dante = None
        self.client_lock = threading.RLock()
        self.dante_rev = 0
        self.blocked = set()    # Eingaenge ohne laufende Quelle
        self.stats = {}
        self.stats_rev = 0
        self.started = None
        self.dropouts = deque(maxlen=10)
        self.dropout_count = 0
        self.crashes = 0
        self.peaks = {"in": [0.0] * N, "out": [0.0] * N}
        self.state = self.load()
        threading.Thread(target=self.supervise, daemon=True).start()
        threading.Thread(target=self.save_loop, daemon=True).start()
        threading.Thread(target=self.stats_loop, daemon=True).start()

    # --- Zustand -----------------------------------------------------------
    def load(self):
        state = fresh_state()
        try:
            saved = json.loads(self.file.read_text("utf-8"))
            for kind in ("in", "out"):
                for n in range(N):
                    self.change(state, {"t": kind, "n": n, **saved[kind][n]})
            for i in range(N):
                for o in range(N):
                    self.change(state, {"t": "cross", "i": i, "o": o, **saved["cross"][i][o]})
            for k, name in enumerate(saved.get("clients", [])[:SLOTS]):
                if name is not None and not (isinstance(name, str) and 0 < len(name) < 64):
                    raise ValueError("Client-Name")
                state["clients"][k] = name
            ways = saved.get("wege")
            if ways is None:        # Stand vor den Calls: nur der Master war frei waehlbar
                ways = [saved.get("master") if n == MASTER else None for n in state["clients"]]
            for k, way in enumerate(ways[:SLOTS]):
                if way is not None and state["clients"][k] is not None:
                    state["wege"][k] = {side: way_choice(side, way[side]) for side in ("ein", "aus")}
            for k, fx in enumerate(saved.get("fx", [])):
                self.change(state, {"t": "fx", "n": k, **fx})
            for side, eqs in saved.get("eq", {}).items():
                for k, eq in enumerate(eqs):
                    self.change(state, {"t": "eq", "ziel": side, "n": k, "on": eq["on"]})
                    for b, band in enumerate(eq["bands"]):
                        self.change(state, {"t": "eq-band", "ziel": side, "n": k, "band": b, **band})
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            print(f"Gespeicherte Einstellungen unlesbar ({e}), starte mit allem aus", file=sys.stderr)
            self.file.replace(self.file.with_suffix(".defekt"))
            state = fresh_state()
        return state

    @staticmethod
    def change(state, c):
        """Prueft erst alles und aendert dann."""
        kind = c.get("t")
        if kind == "alles-aus":
            for row in state["cross"]:
                for cell in row:
                    cell["on"] = False
            return
        if kind == "alles-aus-paar":
            slot = index(c.get("n"))
            for i in range(N):
                for o in range(N):
                    if slot in (i // 2, o // 2):
                        state["cross"][i][o]["on"] = False
            return
        if kind in ("in", "out"):
            target = state[kind][index(c.get("n"))]
            allowed = {"db", "mute", "name"}
        elif kind == "fx":
            target = state["fx"][slot_index(c.get("n"))]
            allowed = {"aec", "nr"}
        elif kind in ("eq", "eq-band", "eq-null"):
            if c.get("ziel") not in ("in", "out"):
                raise ValueError("EQ gibt es nicht")
            slot = slot_index(c.get("n"))
            if kind == "eq-null":
                state["eq"][c["ziel"]][slot] = fresh_eq()
                return
            target = state["eq"][c["ziel"]][slot]
            allowed = {"on"}
            if kind == "eq-band":
                band = c.get("band")
                if isinstance(band, bool) or not isinstance(band, int) or not 0 <= band < len(BAND_FREQS):
                    raise ValueError("Band gibt es nicht")
                target = target["bands"][band]
                allowed = {"on", "typ", "f", "db", "q"}
        elif kind == "cross":
            target = state["cross"][index(c.get("i"))][index(c.get("o"))]
            allowed = {"db", "on"}
        else:
            raise ValueError("Unbekannter Befehl")
        new = {}
        for key in allowed & c.keys():
            if key == "db" and kind == "eq-band":
                new[key] = round(float(number(c[key], -18, 18)), 1)
            elif key == "f":
                new[key] = round(float(number(c[key], 20, 20000)), 1)
            elif key == "q":
                new[key] = round(float(number(c[key], 0.1, 18)), 2)
            elif key == "typ":
                if c[key] not in BAND_TYPES:
                    raise ValueError("Filterart gibt es nicht")
                new[key] = c[key]
            elif key == "db":
                new[key] = round(float(number(c[key], DB_MIN, DB_MAX)), 1)
            elif key == "name":
                if not isinstance(c[key], str):
                    raise ValueError("Text erwartet")
                name = "".join(ch for ch in c[key] if ch.isprintable()).strip()[:24]
                new[key] = name or target["name"]
            else:
                new[key] = boolean(c[key])
        if not new:
            raise ValueError("Nichts zu aendern")
        target.update(new)

    # --- Clients: ein Geraet belegt ein Stereopaar in beide Richtungen ------
    def add_client(self, name, replace):
        with self.client_lock:
            info = self.dante.info
            device = next((g for g in info["geraete"] if g["name"] == name), None)
            if not device:
                raise ValueError("Das Geraet ist gerade nicht im Netz")
            me = info["name"].lower()
            sources = [(c["quelle"] or {}).get("geraet") for c in info["eingaenge"]] + [None] * N
            with self.cond:
                clients = list(self.state["clients"])
            if name in clients:
                raise ValueError("Das Geraet ist schon Client")
            free = [k for k in range(SLOTS) if clients[k] is None]
            if not free:
                raise ValueError("Alle 4 Plaetze sind belegt")
            for side, own in (("ein", device["tx"][:2]), ("aus", [1, 2])):
                used = self.owners(side)
                owner = next((used[name, ch] for ch in own if (name, ch) in used), None)
                if owner:
                    raise ValueError(f"Kanal 1 oder 2 dieses Geraets gehoert schon zu {owner}")
            # Am liebsten ein Paar, das schon zu diesem Geraet gehoert, sonst ein unbenutztes.
            slot = min(free, key=lambda k: (sources[2 * k] != name, sources[2 * k] is not None, k))
            taken = [c["name"] for c in device["rx"][:2] if c["quelle"] and c["quelle"]["geraet"].lower() != me]
            if taken and not replace:
                raise ValueError("BELEGT")

            tx = device["tx"][:2]
            if tx and sources[2 * slot] != name:
                for side in (0, 1):
                    self.dante.subscribe(2 * slot + side, {"geraet": name, "kanal": tx[side % len(tx)]})
            others = [k for k in range(SLOTS) if clients[k] is not None]
            self.apply(*self.setup_commands(slot, name, others), client=(slot, name))
            for side in range(min(2, len(device["rx"]))):
                self.dante.subscribe_remote(name, side + 1, f"{2 * slot + side + 1:02d}")

    @staticmethod
    def setup_commands(slot, name, others):
        """Platz frisch einrichten: hoert alle anderen und wird von allen gehoert, nie sich selbst."""
        commands = [{"t": "alles-aus-paar", "n": slot}, {"t": "fx", "n": slot, "aec": False, "nr": False},
                    {"t": "eq-null", "ziel": "in", "n": slot}, {"t": "eq-null", "ziel": "out", "n": slot}]
        for side in (0, 1):
            label = f"{name[:21]} {'LR'[side]}"
            commands += [{"t": kind, "n": 2 * slot + side, "name": label, "db": 0, "mute": False} for kind in ("in", "out")]
            for k in others:
                commands += [{"t": "cross", "i": 2 * a + side, "o": 2 * b + side, "on": True, "db": 0}
                             for a, b in ((slot, k), (k, slot))]
        return commands

    def owners(self, side, skip=None):
        """(Geraet, Kanal) -> Name des Platzes, der ihn schon benutzt."""
        tx = {g["name"]: g["tx"][:2] for g in self.dante.info["geraete"]}
        used = {}
        for k, name in enumerate(self.state["clients"]):
            if name is None or k == skip:
                continue
            way = self.state["wege"][k]
            if way:
                device, channels = (way[side]["geraet"], way[side]["kanaele"]) if way[side] else (None, [])
            else:
                device, channels = name, tx.get(name, []) if side == "ein" else [1, 2]
            used.update({(device, ch): name for ch in channels})
        return used

    def add_bus(self, name=None):
        """Platz mit frei waehlbarem Rueckweg ("ein") und Sendeweg ("aus") anlegen."""
        with self.client_lock:
            clients, info = list(self.state["clients"]), self.dante.info
            free = [k for k in range(SLOTS) if clients[k] is None]
            if not free:
                raise ValueError("Alle 4 Plaetze sind belegt. Entferne zuerst einen")
            master = name == MASTER
            name = name or next(n for n in (f"Call {i}" for i in range(1, SLOTS + 2)) if n not in clients)
            sources = [c["quelle"] for c in info["eingaenge"]] + [None] * N
            # Moeglichst ein unbenutztes Paar; der Master von hinten, damit die Calls vorne bleiben.
            slot = min(free, key=lambda k: (any(sources[2 * k:2 * k + 2]) or any(info["ausgaenge"].get(2 * k + o) for o in (1, 2)),
                                            -k if master else k))
            others = [k for k in range(SLOTS) if clients[k] is not None]
            self.apply(*self.setup_commands(slot, name, others), client=(slot, name), way={"ein": None, "aus": None})
            for s in (0, 1):
                if sources[2 * slot + s]:
                    self.dante.subscribe(2 * slot + s, None)
            return slot

    def set_way(self, slot, side, choice, replace):
        """Rueckweg oder Sendeweg eines Busses festlegen; None loest ihn."""
        choice = way_choice(side, choice)
        with self.client_lock:
            info, way = self.dante.info, self.state["wege"][slot]
            if self.state["clients"][slot] is None or not way:
                raise ValueError("Bei diesem Platz sind die Kanaele fest")
            receivers = {(z["geraet"], z["nr"]) for o in (1, 2) for z in info["ausgaenge"].get(2 * slot + o, [])}
            if choice:
                self.check_way(slot, side, choice, receivers, replace)
            old = way[side]
            self.apply(client=(slot, self.state["clients"][slot]), way={**way, side: choice})
            if side == "ein":
                if choice or any(c["quelle"] for c in info["eingaenge"][2 * slot:2 * slot + 2]):
                    for s in (0, 1):
                        self.dante.subscribe(2 * slot + s, choice and {"geraet": choice["geraet"], "kanal": choice["kanaele"][s % len(choice["kanaele"])]})
                return
            new = {(choice["geraet"], k) for k in choice["kanaele"]} if choice else set()
            for device, number in receivers - new:
                if old and device == old["geraet"] and number in old["kanaele"]:
                    self.dante.subscribe_remote(device, number, None)
            for s, number in enumerate(choice["kanaele"] if choice else []):
                self.dante.subscribe_remote(choice["geraet"], number, f"{2 * slot + s + 1:02d}")

    def check_way(self, slot, side, choice, receivers, replace):
        device = next((g for g in self.dante.info["geraete"] if g["name"] == choice["geraet"]), None)
        if not device:
            raise ValueError("Das Geraet ist gerade nicht im Netz")
        channels = choice["kanaele"]
        if not set(channels) <= set(device["tx"] if side == "ein" else range(1, len(device["rx"]) + 1)):
            raise ValueError("Diesen Kanal hat das Geraet nicht")
        used = self.owners(side, skip=slot)
        owner = next((used[device["name"], k] for k in channels if (device["name"], k) in used), None)
        if owner:
            raise ValueError(f"Dieser Kanal gehoert schon zu {owner}. Nimm einen anderen")
        if side == "aus" and not replace and any(
                device["rx"][k - 1]["quelle"] and (device["name"], k) not in receivers for k in channels):
            raise ValueError("BELEGT")

    def set_master(self, side, choice, replace):
        choice = way_choice(side, choice)
        with self.client_lock:
            clients = self.state["clients"]
            if MASTER in clients:
                slot, new = clients.index(MASTER), False
            elif choice:
                self.check_way(None, side, choice, set(), replace)     # erst pruefen, dann Platz belegen
                slot, new = self.add_bus(MASTER), True
            else:
                return
            self.set_way(slot, side, choice, replace or new)
            if not any(self.state["wege"][slot].values()):
                self.remove_client(slot)

    def rename_bus(self, slot, name):
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not 0 < len(name) <= 21 or not name.isprintable():
            raise ValueError("Der Name darf 1 bis 21 Zeichen haben")
        with self.client_lock:
            old = self.state["clients"][slot]
            if old is None or not self.state["wege"][slot] or old == MASTER:
                raise ValueError("Dieser Platz laesst sich nicht umbenennen")
            taken = {n.lower() for k, n in enumerate(self.state["clients"]) if n and k != slot}
            if name.lower() in taken | {MASTER.lower()} | {g["name"].lower() for g in self.dante.info["geraete"]}:
                raise ValueError("Diesen Namen gibt es schon")
            self.apply(*({"t": kind, "n": 2 * slot + s, "name": f"{name} {'LR'[s]}"} for kind in ("in", "out") for s in (0, 1)),
                       client=(slot, name), way=self.state["wege"][slot])

    def restore_n1(self):
        """Jeder belegte Platz hoert alle anderen, aber nie sich selbst."""
        with self.client_lock:
            used = [k for k in range(SLOTS) if self.state["clients"][k] is not None]
            self.apply(*({"t": "cross", "i": 2 * a + i, "o": 2 * b + o, "on": a != b and i == o}
                         for a in used for b in used for i in (0, 1) for o in (0, 1)))

    def renamed(self, old):
        """Geraete, die noch unseren alten Namen empfangen, auf den neuen umstellen."""
        if not isinstance(old, str) or not 0 < len(old) < 64:
            raise ValueError("Alter Name fehlt")
        with self.client_lock:
            info = self.dante.info
            if not info["name"]:
                raise ValueError("Inferno antwortet gerade nicht")
            if old.lower() in {info["name"].lower()} | {g["name"].lower() for g in info["geraete"]}:
                raise ValueError(f"{old} ist noch im Netz")
            failed = []
            for g in info["geraete"]:
                for nr, ch in enumerate(g["rx"], 1):
                    if ch["quelle"] and ch["quelle"]["geraet"].lower() == old.lower():
                        try:
                            self.dante.subscribe_remote(g["name"], nr, ch["quelle"]["kanal"])
                        except ValueError as e:
                            failed.append(str(e))
            if failed:
                raise ValueError("; ".join(sorted(set(failed))))

    # --- API je Bus (siehe docs/API.md) --------------------------------------
    def buses(self):
        def level(kind, k):
            top = max(self.meters[kind][2 * k:2 * k + 2]) if self.meters else 0
            return round(20 * math.log10(top), 1) if top > 1e-5 else None
        with self.cond:
            s = self.state
            hears = lambda a, b: any(s["cross"][2 * a + i][2 * b + o]["on"] for i in (0, 1) for o in (0, 1))
            return {"laeuft": self.running, "busse": [{
                "bus": k + 1, "name": name, "lautstaerke": s["in"][2 * k]["db"],
                "mute": s["in"][2 * k]["mute"] and s["in"][2 * k + 1]["mute"],
                "echofilter": s["fx"][k]["aec"], "rauschfilter": s["fx"][k]["nr"],
                "eq": s["eq"]["in"][k]["on"], "eq_ausgang": s["eq"]["out"][k]["on"],
                "hoert": [a + 1 for a in range(SLOTS) if s["clients"][a] is not None and hears(a, k)],
                "pegel_kommt": level("in", k), "pegel_geht": level("out", k),
            } for k, name in enumerate(s["clients"])]}

    def bus_commands(self, slot, body):
        if not isinstance(body, dict) or not body:
            raise ValueError("Objekt mit mindestens einer Einstellung erwartet")
        now = self.buses()["busse"][slot]
        if now["name"] is None:
            raise ValueError(f"Bus {slot + 1} ist frei")

        def switch(key, value):
            return not now[key] if value == "wechseln" else boolean(value)

        commands = []
        for key, value in body.items():
            if key == "lautstaerke":
                commands += [{"t": "in", "n": 2 * slot + i, "db": value} for i in (0, 1)]
            elif key == "mute":
                commands += [{"t": "in", "n": 2 * slot + i, "mute": switch(key, value)} for i in (0, 1)]
            elif key in ("echofilter", "rauschfilter"):
                commands.append({"t": "fx", "n": slot, "aec" if key == "echofilter" else "nr": switch(key, value)})
            elif key in ("eq", "eq_ausgang"):
                commands.append({"t": "eq", "ziel": "in" if key == "eq" else "out", "n": slot, "on": switch(key, value)})
            elif key == "hoert":
                used = {k + 1 for k, n in enumerate(self.state["clients"]) if n is not None and k != slot}
                if not isinstance(value, list) or any(type(v) is not int or v not in used for v in value):
                    raise ValueError("hoert: Liste anderer belegter Busse erwartet, z. B. [2, 3]")
                commands += [{"t": "cross", "i": 2 * (b - 1) + i, "o": 2 * slot + i, "on": b in value} for b in used for i in (0, 1)]
            else:
                raise ValueError(f"Unbekannte Einstellung: {key[:40]}")
        return commands

    def set_buses(self, slot, body):
        """Einen Bus einstellen, oder alle belegten (slot None). Bei einem Fehler aendert sich nichts."""
        with self.client_lock, self.cond:
            slots = [slot] if slot is not None else [k for k in range(SLOTS) if self.state["clients"][k] is not None]
            commands = [c for k in slots for c in self.bus_commands(k, body)]
            trial = copy.deepcopy(self.state)
            for c in commands:
                self.change(trial, c)
            self.apply(*commands)

    def remove_client(self, slot):
        with self.client_lock:
            name, way = self.state["clients"][slot], self.state["wege"][slot]
            if name is None:
                raise ValueError("Platz ist schon frei")
            own = way["aus"] if way else {"geraet": name}
            targets = [(z["geraet"], z["nr"]) for o in (1, 2) for z in self.dante.info["ausgaenge"].get(2 * slot + o, [])
                       if own and z["geraet"] == own["geraet"] and z["nr"] in own.get("kanaele", [z["nr"]])]
            commands = [{"t": "alles-aus-paar", "n": slot}, {"t": "fx", "n": slot, "aec": False, "nr": False},
                        {"t": "eq-null", "ziel": "in", "n": slot}, {"t": "eq-null", "ziel": "out", "n": slot}]
            for side in (0, 1):
                commands += [{"t": kind, "n": 2 * slot + side, "name": f"{label} {2 * slot + side + 1}"}
                             for kind, label in (("in", "Ein"), ("out", "Aus"))]
            self.apply(*commands, client=(slot, None))
            for side in (0, 1):
                self.dante.subscribe(2 * slot + side, None)
            for device, number in targets:
                self.dante.subscribe_remote(device, number, None)

    def apply(self, *commands, client=None, way=None):
        with self.cond:
            for command in commands:
                self.change(self.state, command)
            if client:
                self.state["clients"][client[0]] = client[1]
                self.state["wege"][client[0]] = way
            self.rev += 1
            self.send_gains()
            self.cond.notify_all()
        self.dirty.set()

    def dante_changed(self):
        with self.cond:
            # Inferno kann nach dem Trennen alten Ton in Schleife liefern, deshalb hier sperren.
            self.blocked = {c["nr"] - 1 for c in self.dante.info["eingaenge"] if not c["laeuft"]}
            self.dante_rev += 1
            self.send_gains()
            self.cond.notify_all()

    # --- Statistik ---------------------------------------------------------
    def count_dropouts(self, before, now):
        for _ in range(now - before):
            self.dropout_count += 1
            self.dropouts.append(time.strftime("%d.%m. %H:%M:%S"))

    def counters(self):
        udp = [l.split() for l in Path("/proc/net/snmp").read_text().splitlines() if l.startswith("Udp:")]
        udp = dict(zip(udp[0][1:], map(int, udp[1][1:])))
        cpu = 0
        try:
            stat = Path(f"/proc/{self.proc.pid}/stat").read_text().rsplit(")", 1)[1].split()
            cpu = (int(stat[11]) + int(stat[12])) / os.sysconf("SC_CLK_TCK")
        except (OSError, AttributeError):
            pass
        return time.monotonic(), udp["InDatagrams"], udp["OutDatagrams"], udp["RcvbufErrors"], cpu

    def stats_loop(self):
        old = self.counters()
        while True:
            time.sleep(2)
            new = self.counters()
            span = new[0] - old[0]
            with self.cond:
                self.stats = {
                    "laufzeit": int(time.monotonic() - self.started) if self.started else 0,
                    "aussetzer": self.dropout_count, "zeiten": list(self.dropouts), "abstuerze": self.crashes,
                    "pakete_ein": round((new[1] - old[1]) / span), "pakete_aus": round((new[2] - old[2]) / span),
                    "verworfen": new[3], "cpu": round(max(0, new[4] - old[4]) / span * 100, 1),
                    "spitzen": self.peaks,
                }
                self.stats_rev += 1
                self.cond.notify_all()
            old = new

    def save_loop(self):
        while True:
            self.dirty.wait()
            time.sleep(0.5)
            self.dirty.clear()
            self.save()

    def save(self):
        with self.cond:
            text = json.dumps(self.state, ensure_ascii=False, indent=1)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(text, "utf-8")
        tmp.replace(self.file)

    # --- Audio-Programm ----------------------------------------------------
    def gains(self):
        lin = lambda db: 0.0 if db <= DB_MIN else 10 ** (db / 20)
        level = lambda s: 0.0 if s["mute"] else lin(s["db"])
        s = self.state
        return [
            level(s["in"][i]) * level(s["out"][o]) * lin(s["cross"][i][o]["db"]) if s["cross"][i][o]["on"] and i not in self.blocked else 0.0
            for i in range(N) for o in range(N)
        ]

    def send_gains(self):
        if self.proc and self.proc.poll() is None:
            try:
                # Obergrenze des Audio-Programms: 16 (+24 dB)
                self.proc.stdin.write("G " + " ".join(f"{min(g, 16):.6f}" for g in self.gains()) + "\n")
                for line in self.filter_lines():
                    if line not in self.sent:
                        self.proc.stdin.write(line)
                        self.sent = {s for s in self.sent if s[:3] != line[:3]} | {line}
                self.proc.stdin.flush()
            except OSError:
                pass

    def watch_rta(self, which, change):
        with self.cond:
            self.rta_want[which] += change
            self.send_gains()

    def filter_lines(self):
        """Einstellungen von Echofilter, Rauschfilter und EQ in der Sprache des Audio-Programms."""
        yield f"R  {sum(1 << k for k, n in enumerate(self.rta_want) if n)}\n"
        for k, fx in enumerate(self.state["fx"]):
            yield f"F {k} {fx['aec']:d} {fx['nr']:d}\n"
        for s, side in enumerate(("in", "out")):
            for k, eq in enumerate(self.state["eq"][side]):
                bands = " ".join(
                    f"{BAND_TYPES.index(b['typ']) + 1 if self.band_active(eq, b) else 0} {b['f']} {b['db']} {b['q']}"
                    for b in eq["bands"])
                yield f"E {s * SLOTS + k} {bands}\n"

    @staticmethod
    def band_active(eq, band):
        neutral = band["typ"] in ("glocke", "tiefen", "hoehen") and band["db"] == 0
        return eq["on"] and band["on"] and not neutral

    def supervise(self):
        env = {**os.environ, "RUST_LOG": os.environ.get("RUST_LOG", "error,inferno_aoip::device_server::arc_server=off")}
        while not self.stopping:
            proc = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=env)
            threading.Thread(target=self.read_errors, args=(proc,), daemon=True).start()
            with self.cond:
                self.proc = proc
                self.sent = set()       # zuletzt geschickte Filterzeilen
                self.send_gains()
            xruns = 0
            for line in proc.stdout:
                part = line.split()
                if len(part) == 62 and part[0] == "R":
                    k = int(part[1])
                    quiet = k < SLOTS and {2 * k, 2 * k + 1} <= self.blocked
                    with self.cond:
                        self.rta[k] = (self.rta[k][0] + 1, [-140.0] * 60 if quiet else [float(v) for v in part[2:]])
                        self.cond.notify_all()
                    continue
                if len(part) != 2 * N + 3 or part[0] != "M":
                    continue
                with self.cond:
                    self.meters = {"in": [0.0 if i in self.blocked else float(x) for i, x in enumerate(part[1:N + 1])],
                                   "out": [float(x) for x in part[N + 1:2 * N + 1]],
                                   "clip": int(part[-2]), "xruns": int(part[-1])}
                    self.count_dropouts(xruns, self.meters["xruns"])
                    xruns = self.meters["xruns"]
                    for kind in ("in", "out"):
                        self.peaks[kind] = [max(a, b) for a, b in zip(self.peaks[kind], self.meters[kind])]
                    if not self.running:
                        self.started = time.monotonic()
                    self.running = True
                    self.tick += 1
                    self.cond.notify_all()
            proc.wait()
            with self.cond:
                self.running = False
                self.meters = None
                self.started = None
                self.tick += 1
                self.cond.notify_all()
            if not self.stopping:
                self.crashes += 1
                print(f"Audio-Programm beendet ({proc.returncode}), neuer Versuch in 3 s", file=sys.stderr)
                time.sleep(3)

    def read_errors(self, proc):
        for line in proc.stderr:
            print("audio:", line.rstrip(), file=sys.stderr, flush=True)
            if line.startswith("FEHLER"):
                self.last_error = line.strip()

    def stop(self):
        self.stopping = True
        self.save()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def make_handler(mixer, network, hosts):
    streams = threading.BoundedSemaphore(20)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 20

        def log_message(self, *args):
            pass

        def reply(self, code, body, kind="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            if code >= 400:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(data)

        def allowed(self):
            """Nur Geraete aus dem eigenen Netz, und nur ueber die echte Adresse."""
            peer = ipaddress.ip_address(self.client_address[0])
            if not (peer.is_loopback or peer in network) or self.headers.get("Host") not in hosts:
                self.reply(403, {"fehler": "Kein Zugriff"})
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            if self.path == "/":
                self.reply(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                with mixer.cond:
                    body = {"rev": mixer.rev, "running": mixer.running, **mixer.state}
                    data = json.dumps(body, ensure_ascii=False).encode()
                self.reply(200, data)
            elif self.path == "/api/v1/busse":
                self.reply(200, mixer.buses())
            elif self.path == "/api/events":
                self.events()
            elif self.path[:-1] in ("/api/rta/in/", "/api/rta/out/") and self.path[-1] in "0123":
                self.spectrum(int(self.path[-1]) + (SLOTS if "/out/" in self.path else 0))
            else:
                self.reply(404, {"fehler": "Gibt es nicht"})

        def start_stream(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

        def spectrum(self, which):
            """Live-Spektrum; gerechnet wird nur, solange jemand zuschaut."""
            if not streams.acquire(blocking=False):
                return self.reply(503, {"fehler": "Zu viele Verbindungen"})
            mixer.watch_rta(which, 1)
            try:
                self.start_stream()
                seen = mixer.rta[which][0]
                while not mixer.stopping:
                    with mixer.cond:
                        mixer.cond.wait_for(lambda: mixer.rta[which][0] != seen, 2)
                        fresh = mixer.rta[which][0] != seen
                        seen, bands = mixer.rta[which]
                    self.wfile.write(f"data: {json.dumps(bands if fresh else None)}\n\n".encode())
            except OSError:
                pass
            finally:
                mixer.watch_rta(which, -1)
                streams.release()

        def events(self):
            if not streams.acquire(blocking=False):
                return self.reply(503, {"fehler": "Zu viele Verbindungen"})
            try:
                self.start_stream()
                rev, tick, dante, stats = -1, -1, -1, -1
                while not mixer.stopping:
                    with mixer.cond:
                        mixer.cond.wait_for(lambda: mixer.rev != rev or mixer.tick != tick
                                            or mixer.dante_rev != dante or mixer.stats_rev != stats, 2)
                        msg = {"running": mixer.running, "meters": mixer.meters, "fehler": mixer.last_error}
                        if mixer.rev != rev:
                            msg["state"] = mixer.state
                        if mixer.dante_rev != dante:
                            msg["dante"] = mixer.dante.info
                        if mixer.stats_rev != stats:
                            msg["stat"] = mixer.stats
                        rev, tick, dante, stats = mixer.rev, mixer.tick, mixer.dante_rev, mixer.stats_rev
                        data = json.dumps(msg, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode())
            except OSError:
                pass
            finally:
                streams.release()

        def do_POST(self):
            if not self.allowed():
                return
            # Eigener Header: fremde Webseiten koennen ihn nicht mitschicken.
            v1 = {"/api/v1/alle": None, **{f"/api/v1/bus/{k + 1}": k for k in range(SLOTS)}}
            if self.path not in v1 and self.path != "/api/set":
                return self.reply(404, {"fehler": "Gibt es nicht"})
            if self.headers.get("X-Mischer") != "1":
                return self.reply(403, {"fehler": "Kein Zugriff"})
            try:
                size = int(self.headers.get("Content-Length", ""))
                if not 0 < size <= 4096:
                    raise ValueError("Anfrage zu gross oder leer")
                command = json.loads(self.rfile.read(size))
                if not isinstance(command, dict):
                    raise ValueError("Objekt erwartet")
                if self.path in v1:
                    mixer.set_buses(v1[self.path], command)
                    return self.reply(200, mixer.buses())
                if command.get("t") == "quelle":
                    source = command.get("quelle")
                    if source is not None and not isinstance(source, dict):
                        raise ValueError("Quelle ungueltig")
                    mixer.dante.subscribe(index(command.get("n")), source)
                elif command.get("t") == "client-dazu":
                    mixer.add_client(command.get("geraet"), command.get("ersetzen") is True)
                elif command.get("t") == "call-dazu":
                    mixer.add_bus()
                elif command.get("t") == "call-name":
                    mixer.rename_bus(slot_index(command.get("n")), command.get("name"))
                elif command.get("t") == "weg":
                    mixer.set_way(slot_index(command.get("n")), command.get("seite"), command.get("wahl"), command.get("ersetzen") is True)
                elif command.get("t") == "umbenannt":
                    mixer.renamed(command.get("alt"))
                elif command.get("t") == "n-1":
                    mixer.restore_n1()
                elif command.get("t") == "master":
                    mixer.set_master(command.get("seite"), command.get("wahl"), command.get("ersetzen") is True)
                elif command.get("t") == "client-weg":
                    mixer.remove_client(slot_index(command.get("n")))
                else:
                    mixer.apply(command)
            except ValueError as e:
                return self.reply(400, {"fehler": str(e)})
            self.reply(200, {"ok": True})

    return Handler


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--adresse", required=True, help="eigene IPv4-Adresse mit Netz, z. B. 192.168.1.50/24")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--geraet", default="inferno")
    p.add_argument("--steuerport", type=int, default=4440, help="Dante-Steuerport des eigenen Geraets")
    p.add_argument("--speicher", type=Path, default=Path.home() / ".config/inferno-mischer/zustand.json")
    a = p.parse_args()
    iface = ipaddress.ip_interface(a.adresse)
    mixer = Mixer(HERE / "mischer", a.geraet, a.speicher)
    mixer.dante = Dante(str(iface.ip), iface.network, a.steuerport, mixer.dante_changed)
    handler = make_handler(mixer, iface.network, {f"{iface.ip}:{a.port}"})
    server = ThreadingHTTPServer((str(iface.ip), a.port), handler)
    server.daemon_threads = True
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    print(f"Weboberflaeche: http://{iface.ip}:{a.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    mixer.stop()


if __name__ == "__main__":
    main()
