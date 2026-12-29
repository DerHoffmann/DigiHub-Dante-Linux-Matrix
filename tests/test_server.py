"""Tests ohne Ton und ohne Netz:  python3 tests/test_server.py"""
import ipaddress
import json
import random
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent.parent / "mischer"))
import server  # noqa: E402

M = server.Mixer


class Server(unittest.TestCase):
    def load(self, state):
        with tempfile.TemporaryDirectory() as d:
            m = M.__new__(M)
            m.file = Path(d) / "z.json"
            m.file.write_text(json.dumps(state), "utf-8")
            return m.load()

    def test_speichern_und_laden(self):
        for seed in range(100):
            r = random.Random(seed)
            s = server.fresh_state()
            s["clients"][0] = "PC-1"
            s["clients"][3] = server.MASTER
            s["wege"][3] = {"ein": {"geraet": "PC-2", "kanaele": ["01"]}, "aus": {"geraet": "PC-3", "kanaele": [1, 2]}}
            for k in range(server.SLOTS):
                M.change(s, {"t": "fx", "n": k, "aec": r.random() < .5, "nr": r.random() < .5})
                for z in ("in", "out"):
                    M.change(s, {"t": "eq", "ziel": z, "n": k, "on": r.random() < .5})
                    for b in range(16):
                        M.change(s, {"t": "eq-band", "ziel": z, "n": k, "band": b, "typ": r.choice(server.BAND_TYPES),
                                     "f": r.uniform(20, 20000), "db": r.uniform(-18, 18), "q": r.uniform(.1, 18)})
            self.assertEqual(self.load(s), s)

    def test_alter_master_wird_uebernommen(self):
        s = server.fresh_state()
        s["clients"][2] = server.MASTER
        way = {"ein": {"geraet": "PC-2", "kanaele": ["01"]}, "aus": None}
        old = {k: v for k, v in s.items() if k != "wege"} | {"master": way}
        self.assertEqual(self.load(old)["wege"], [None, None, way, None])

    def test_ungueltige_werte(self):
        for c in ({"t": "eq-band", "ziel": "in", "n": 0, "band": 16, "db": 1}, {"t": "eq-band", "ziel": "in", "n": 0, "band": 0, "db": 99},
                  {"t": "eq", "ziel": "x", "n": 0, "on": True}, {"t": "in", "n": 8, "db": 0}, {"t": "in", "n": 0, "db": float("nan")}):
            s = server.fresh_state()
            with self.assertRaises(ValueError, msg=c):
                M.change(s, c)
            self.assertEqual(s, server.fresh_state())
        for side, v in (("x", None), ("ein", {"geraet": "A", "kanaele": [1]}), ("aus", {"geraet": "A", "kanaele": [1, 1]}), ("aus", {"geraet": "A", "kanaele": []})):
            with self.assertRaises(ValueError, msg=(side, v)):
                server.way_choice(side, v)

    def test_api(self):
        m = M.__new__(M)
        m.state, m.meters, m.running, m.proc, m.rev = server.fresh_state(), None, True, None, 0
        m.cond, m.client_lock, m.dirty = threading.Condition(), threading.RLock(), threading.Event()
        for slot, others in ((0, []), (1, [0])):
            m.apply(*M.setup_commands(slot, f"PC-{slot}", others), client=(slot, f"PC-{slot}"))
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(m, ipaddress.ip_network("127.0.0.0/8"), hosts := set()))
        url = f"127.0.0.1:{srv.server_port}"
        hosts.add(url)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def call(path, body=None, headers={"X-Mischer": "1"}):
            req = urllib.request.Request(f"http://{url}{path}", body if body is None else json.dumps(body).encode(), headers)
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as e:
                with e:
                    return e.code, json.load(e)

        try:
            code, d = call("/api/v1/busse")
            self.assertEqual((code, d["busse"][0]["hoert"], d["busse"][2]["name"]), (200, [2], None))
            code, d = call("/api/v1/bus/1", {"mute": "wechseln", "lautstaerke": -6, "rauschfilter": True, "hoert": []})
            b = d["busse"][0]
            self.assertEqual((code, b["mute"], b["lautstaerke"], b["rauschfilter"], b["hoert"]), (200, True, -6, True, []))
            self.assertFalse(call("/api/v1/bus/1", {"mute": "wechseln"})[1]["busse"][0]["mute"])
            self.assertEqual([x["mute"] for x in call("/api/v1/alle", {"mute": True})[1]["busse"][:2]], [True, True])
            before = json.dumps(m.state)
            for path, body in (("/api/v1/bus/3", {"mute": True}), ("/api/v1/bus/1", {"mute": False, "lautstaerke": 99}), ("/api/v1/bus/1", {"x": 1}),
                               ("/api/v1/bus/1", {"hoert": [1]}), ("/api/v1/bus/1", {"mute": 1}), ("/api/v1/bus/1", {}), ("/api/v1/bus/1", [])):
                self.assertEqual(call(path, body)[0], 400, (path, body))
            self.assertEqual(call("/api/v1/bus/5", {"mute": True})[0], 404)
            self.assertEqual(call("/api/v1/bus/1", {"mute": False}, {})[0], 403)
            self.assertEqual(json.dumps(m.state), before)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_n_minus_1(self):
        s = server.fresh_state()
        for slot, others in ((0, []), (1, [0]), (3, [0, 1])):
            for c in M.setup_commands(slot, f"PC-{slot}", others):
                M.change(s, c)
        for a in (0, 1, 3):
            for b in (0, 1, 3):
                for i in (0, 1):
                    for o in (0, 1):
                        self.assertEqual(s["cross"][2 * a + i][2 * b + o]["on"], a != b and i == o)


if __name__ == "__main__":
    unittest.main()
