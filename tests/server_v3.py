"""Serveur de test de la V3 : sert le site (stops.json envoyé lentement pour voir la progression),
simule les services « table » et « route » d'OSRM sous /osrm/ (distances ≈ vol d'oiseau × 1,4, 11 m/s ;
trajets en escalier, pour les distinguer des lignes droites de secours) et sert des tuiles de carte
neutres sous /tiles/{z}/{x}/{y}.png (aucune requête vers le Plan IGN pendant les tests).
Le simulateur est sur la même origine que la page : il marche aussi avec WebKit, où Playwright
n'intercepte pas les requêtes d'une page contrôlée par un service worker.
Usage : python tests/server_v3.py <dossier> <port>   — /osrm/_stats et /osrm/_reset pour les tests."""
import http.server
import json
import math
import sys
import struct
import time
import zlib
from urllib.parse import urlsplit, parse_qs

ROOT = sys.argv[1]
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8769
STATS = {"count": 0, "max": 0, "route": 0, "tiles": 0}


def make_tile(n=256, bg=(236, 240, 244), edge=(205, 213, 221)):
    """Tuile PNG neutre (bord plus foncé en haut et à gauche : la grille des tuiles se voit sur les captures)."""
    rows = []
    for y in range(n):
        row = bytes(edge) * n if y == 0 else bytes(edge) + bytes(bg) * (n - 1)
        rows.append(b"\x00" + row)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


TILE = make_tile()


def encode_polyline(points):
    """Polyligne encodée (précision 5), comme « geometries=polyline » d'OSRM ; points = [(lat, lon)]."""
    out, plat, plon = [], 0, 0
    for lat, lon in points:
        ilat, ilon = round(lat * 1e5), round(lon * 1e5)
        for d in (ilat - plat, ilon - plon):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1F)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        plat, plon = ilat, ilon
    return "".join(out)


def hav(a, b):
    (lo1, la1), (lo2, la2) = a, b
    dla, dlo = math.radians(la2 - la1), math.radians(lo2 - lo1)
    h = math.sin(dla / 2) ** 2 + math.cos(math.radians(la1)) * math.cos(math.radians(la2)) * math.sin(dlo / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass

    def send_json(self, obj, status=200):
        b = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urlsplit(self.path)
        if u.path == "/osrm/_stats":
            return self.send_json(STATS)
        if u.path == "/osrm/_reset":
            STATS.update(count=0, max=0, route=0, tiles=0)
            return self.send_json(STATS)
        if u.path.startswith("/tiles/") and u.path.endswith(".png"):
            STATS["tiles"] += 1
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "max-age=3600")
            self.send_header("Content-Length", str(len(TILE)))
            self.end_headers()
            self.wfile.write(TILE)
            return None
        if u.path.startswith("/osrm/route/v1/driving/"):
            coords = [tuple(map(float, c.split(","))) for c in u.path.split("/driving/")[1].split(";")]
            STATS["route"] += 1
            pts = [(coords[0][1], coords[0][0])]
            for (lo1, la1), (lo2, la2) in zip(coords, coords[1:]):
                pts += [(la2, lo1), (la2, lo2)]                       # en escalier : nord-sud puis est-ouest
            dist = sum(hav(a, b) * 1.4 for a, b in zip(coords, coords[1:]))
            return self.send_json({"code": "Ok", "routes": [{"geometry": encode_polyline(pts), "distance": dist, "duration": dist / 11}]})
        if u.path.startswith("/osrm/table/v1/driving/"):
            coords = [tuple(map(float, c.split(","))) for c in u.path.split("/driving/")[1].split(";")]
            qs = parse_qs(u.query)
            src = [int(x) for x in qs["sources"][0].split(";")] if "sources" in qs else list(range(len(coords)))
            dst = [int(x) for x in qs["destinations"][0].split(";")] if "destinations" in qs else list(range(len(coords)))
            STATS["count"] += 1
            STATS["max"] = max(STATS["max"], len(coords))
            if len(src) * len(dst) > 10000:
                return self.send_json({"code": "TooBig", "message": "Too many table coordinates"}, 400)
            dist = [[hav(coords[i], coords[j]) * 1.4 for j in dst] for i in src]
            return self.send_json({"code": "Ok", "distances": dist, "durations": [[d / 11 for d in row] for row in dist]})
        return super().do_GET()

    def copyfile(self, src, dst):
        if self.path.split("?")[0].endswith("stops.json"):
            while True:
                b = src.read(96 * 1024)
                if not b:
                    break
                dst.write(b)
                dst.flush()
                time.sleep(0.06)
        else:
            super().copyfile(src, dst)


http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
