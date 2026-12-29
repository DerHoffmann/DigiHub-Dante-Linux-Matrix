"""Liest Namen und Verbindungen der Dante-Geraete im eigenen Netz.

Geaendert werden nur Verbindungen: welche Quelle an welchem Empfangskanal haengt.
Das Protokoll ist nicht offiziell dokumentiert; Aufbau nach dem Inferno-Quellcode.
"""
import ipaddress
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

START, OK, MORE = 0x2729, 1, 0x8112
DEVICE_NAME, RX_CHANNELS, TX_CHANNELS, TX_NAMES, SUBSCRIBE = 0x1002, 0x3000, 0x2000, 0x2010, 0x3010
RECEIVING = (0x01010009, 0x0101000A)
SERVICE = "_netaudio-arc._udp.local"


def ask(addr, opcode, body=b"", timeout=0.6):
    """Eine Anfrage an den Steuerport. Liefert (Code, ganzes Paket)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        s.connect(addr)
        seq = time.monotonic_ns() & 0xFFFF
        s.send(struct.pack(">5H", START, 10 + len(body), seq, opcode, 0) + body)
        while True:
            r = s.recv(4096)
            if len(r) >= 10 and struct.unpack_from(">2H", r, 4) == (seq, opcode):
                return struct.unpack_from(">H", r, 8)[0], r


def text(packet, offset):
    if not 10 <= offset < len(packet):
        return ""
    raw = packet[offset:].split(b"\0", 1)[0][:63].decode("utf-8", "replace")
    return "".join(c for c in raw if c.isprintable())


def pages(addr, opcode, size):
    """Alle Eintraege einer Liste, auch ueber mehrere Seiten: (Felder, Paket)."""
    start, entries = 1, []
    for _ in range(40):
        code, r = ask(addr, opcode, struct.pack(">3H", 1, start, 0))
        if code not in (OK, MORE) or len(r) < 12:
            break
        got = [r[12 + i * size:12 + (i + 1) * size] for i in range(r[11])]
        got = [g for g in got if len(g) == size]
        entries += [(g, r) for g in got]
        if code != MORE or not got:
            break
        start += len(got)
    return entries


def read_rx(addr):
    out = []
    for g, r in pages(addr, RX_CHANNELS, 20):
        number, _, _, ch, host, name = struct.unpack_from(">6H", g)
        status = struct.unpack_from(">I", g, 12)[0]
        source = {"kanal": text(r, ch), "geraet": text(r, host)}
        out.append({"nr": number, "name": text(r, name),
                    "quelle": source if source["kanal"] and source["geraet"] else None, "status": status})
    return out


def read_tx(addr):
    names = {}
    for g, r in pages(addr, TX_CHANNELS, 8):
        number, _, _, name = struct.unpack(">4H", g)
        names[number] = {"nr": number, "name": text(r, name), "werk": text(r, name)}
    for g, r in pages(addr, TX_NAMES, 6):
        _, number, name = struct.unpack(">3H", g)
        if number in names and text(r, name):
            names[number]["name"] = text(r, name)
    return [names[n] for n in sorted(names)]


def dns_name(p, pos):
    labels, end, jumps = [], None, 0
    while True:
        n = p[pos]
        if n == 0:
            return labels, (pos + 1 if end is None else end)
        if n & 0xC0 == 0xC0:
            jumps += 1
            if jumps > 20:
                raise ValueError("DNS-Schleife")
            end = pos + 2 if end is None else end
            pos = (n & 0x3F) << 8 | p[pos + 1]
        else:
            labels.append(p[pos + 1:pos + 1 + n].decode("utf-8", "replace"))
            pos += 1 + n


def dns_ports(p):
    """Geraetenamen und Steuerports aus einer mDNS-Antwort."""
    questions, *counts = struct.unpack_from(">4H", p, 4)
    pos, found = 12, {}
    for _ in range(questions):
        _, pos = dns_name(p, pos)
        pos += 4
    for _ in range(sum(counts)):
        name, pos = dns_name(p, pos)
        kind, _, _, size = struct.unpack_from(">HHIH", p, pos)
        pos += 10
        if kind == 33 and ".".join(name[1:]).lower() == SERVICE:
            found[name[0]] = struct.unpack_from(">H", p, pos + 4)[0]
        pos += size
    return found


def discover(ip, network, seconds=1.5):
    query = struct.pack(">6H", 0, 0, 1, 0, 0, 0)
    query += b"".join(bytes([len(x)]) + x.encode() for x in SERVICE.split(".")) + b"\0" + struct.pack(">2H", 12, 0x8001)
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
        s.bind((ip, 0))
        end = time.monotonic() + seconds
        for k in range(3):
            s.sendto(query, ("224.0.0.251", 5353))
            until = end if k == 2 else time.monotonic() + seconds / 3
            while (left := until - time.monotonic()) > 0:
                s.settimeout(left)
                try:
                    p, (src, _) = s.recvfrom(9000)
                    if ipaddress.ip_address(src) in network:
                        for name, port in dns_ports(p).items():
                            found[name] = (src, port)
                except (TimeoutError, IndexError, struct.error, ValueError):
                    pass
    return found


class Dante:
    def __init__(self, ip, network, port, on_change):
        self.me, self.network, self.on_change = (ip, port), network, on_change
        self.seen = {}      # Name -> (Adresse, zuletzt gesehen)
        self.devices = {}   # Name -> {"ip", "tx", "rx"}
        self.info = {"name": "", "eingaenge": [], "ausgaenge": {}, "geraete": []}
        self.wake = threading.Event()
        self.pool = ThreadPoolExecutor(8)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        rounds = 0
        while True:
            try:
                self.refresh(full=rounds % 4 == 0)
            except OSError:
                pass
            rounds += 1
            self.wake.wait(2.5)
            self.wake.clear()

    def refresh(self, full):
        try:
            name = text(ask(self.me, DEVICE_NAME)[1], 10)
            rx = read_rx(self.me)
        except OSError:
            name, rx = "", []       # Audio-Programm laeuft gerade nicht
        if full:
            now = time.monotonic()
            for n, addr in discover(self.me[0], self.network).items():
                self.seen[n] = (addr, now)
            self.seen = {n: v for n, v in self.seen.items() if now - v[1] < 45}
        others = {n: a for n, (a, _) in self.seen.items() if a != self.me and n != name}
        jobs = {n: self.pool.submit(self.read_device, n, a, full) for n, a in others.items()}
        self.devices = {n: d for n, j in jobs.items() if (d := j.result())}

        mine = {}
        if name:
            try:
                for ch in read_tx(self.me):
                    mine[ch["name"].lower()] = mine[ch["werk"].lower()] = ch["nr"]
            except OSError:
                pass
        receivers = {}
        for n, d in self.devices.items():
            for ch in d["rx"]:
                q = ch["quelle"]
                if q and name and q["geraet"].lower() == name.lower() and q["kanal"].lower() in mine:
                    receivers.setdefault(mine[q["kanal"].lower()], []).append(
                        {"geraet": n, "nr": ch["nr"], "kanal": ch["name"], "laeuft": ch["status"] in RECEIVING})
        info = {
            "name": name,
            "eingaenge": [{"nr": c["nr"], "quelle": c["quelle"], "laeuft": c["status"] in RECEIVING} for c in rx],
            "ausgaenge": receivers,
            "geraete": [{"name": n, "ip": d["ip"], "tx": [c["name"] for c in d["tx"]], "rx": [{"name": c["name"], "quelle": c["quelle"]} for c in d["rx"]]}
                        for n, d in sorted(self.devices.items())],
        }
        if info != self.info:
            self.info = info
            self.on_change()

    def read_device(self, name, addr, full):
        old = self.devices.get(name)
        try:
            tx = read_tx(addr) if full or not old else old["tx"]
            return {"ip": addr[0], "tx": tx, "rx": read_rx(addr)}
        except (OSError, struct.error):
            return old if name in self.seen else None

    def subscribe_remote(self, name, number, channel):
        """Empfangskanal eines anderen Geraets mit unserem Ausgang verbinden (channel None: trennen).

        Prueft durch Zuruecklesen, ob das Geraet es wirklich uebernommen hat.
        """
        if name not in self.seen or not self.info["name"]:
            raise ValueError(f"{name} ist gerade nicht im Netz")
        addr, me = self.seen[name][0], self.info["name"]
        if channel is None:
            body = struct.pack(">BB3H", 1, 1, number, 0, 0)
        else:
            ch, host = channel.encode() + b"\0", me.encode() + b"\0"
            body = struct.pack(">BB3H", 1, 1, number, 18, 18 + len(ch)) + ch + host
        try:
            code, _ = ask(addr, SUBSCRIBE, body, 2)
            for _ in range(6):
                q = next((c["quelle"] for c in read_rx(addr) if c["nr"] == number), None)
                ours = bool(q) and q["geraet"].lower() == me.lower()
                if code == OK and (not ours if channel is None else ours and q["kanal"].lower() == channel.lower()):
                    self.wake.set()
                    return
                time.sleep(0.3)
        except (OSError, struct.error):
            pass
        self.wake.set()
        raise ValueError(f"{name} hat die Verbindung nicht uebernommen")

    def subscribe(self, index, source):
        """Quelle an den eigenen Eingang legen; None trennt."""
        if source is None:
            body = struct.pack(">BB3H", 1, 1, index + 1, 0, 0)
        else:
            device = next((g for g in self.info["geraete"] if g["name"] == source.get("geraet")), None)
            if not device or source.get("kanal") not in device["tx"]:
                raise ValueError("Diese Quelle ist gerade nicht im Netz")
            ch, host = source["kanal"].encode() + b"\0", device["name"].encode() + b"\0"
            body = struct.pack(">BB3H", 1, 1, index + 1, 18, 18 + len(ch)) + ch + host
        try:
            code, _ = ask(self.me, SUBSCRIBE, body, 2)
        except OSError:
            raise ValueError("Inferno antwortet gerade nicht") from None
        if code != OK:
            raise ValueError("Inferno hat die Verbindung abgelehnt")
        self.wake.set()
