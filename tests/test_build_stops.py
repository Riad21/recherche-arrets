"""Tests de build_stops.py, sans réseau : arrêts de terrain, arrêts disparus, V1 inchangée.
Lancer : python tests/test_build_stops.py"""
import csv
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OK = KO = 0


def check(label, cond, detail=""):
    global OK, KO
    OK, KO = OK + bool(cond), KO + (not cond)
    print(f"{'✓' if cond else '✗'} {label}" + (f" : {detail}" if detail and not cond else ""))


def gtfs(path, stops):
    """GTFS minimal : [(id, code, nom, lat, lon)], une seule ligne qui passe partout."""
    def table(head, rows):
        f = io.StringIO()
        w = csv.writer(f)
        w.writerow(head)
        w.writerows(rows)
        return f.getvalue()
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("stops.txt", table(["stop_id", "stop_code", "stop_name", "stop_lat", "stop_lon"], stops))
        z.writestr("agency.txt", table(["agency_id", "agency_name"], [["A", "Réseau"]]))
        z.writestr("routes.txt", table(["route_id", "agency_id", "route_short_name"], [["R", "A", "7"]]))
        z.writestr("trips.txt", table(["trip_id", "route_id"], [["T", "R"]]))
        z.writestr("stop_times.txt", table(["trip_id", "stop_id"], [["T", s[0]] for s in stops]))


def build(d, *args):
    r = subprocess.run([sys.executable, str(ROOT / "build_stops.py"), "--gtfs", "r.zip", "--osm-file", "osm.json", *args],
                       cwd=d, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stderr)
    return r.stderr


V2 = ["--terrain", "terrain.csv", "--garder-absents", "suivi/absents.json", "--liste-precedente", "v2.json", "--out", "v2.json"]
A = ["ID-10001", "10001", "Mairie", 43.50000, 5.00000]
B1 = ["ID-10002", "10002", "Gare", 43.51000, 5.00000]
B2 = ["ID-10003", "10003", "Gare", 43.51050, 5.00000]
C = ["ID-10004", "10004", "École", 43.52000, 5.00000]
D = ["ID-10005", "10005", "Dépôt", 43.53000, 5.00000]

with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    (d / "cache").mkdir()
    square = [[[4.0, 43.0], [6.0, 43.0], [6.0, 44.0], [4.0, 44.0], [4.0, 43.0]]]
    for dep in ("13", "84", "83", "30", "04", "05", "06"):
        feats = [{"properties": {"nom": "Ville", "code": "13000"}, "geometry": {"type": "Polygon", "coordinates": square}}]
        (d / "cache" / f"communes_{dep}.geojson").write_text(json.dumps({"features": feats if dep == "13" else []}))
    osm = [("Dépôt", 43.53000, 5.00005), ("Kiosque", 43.60000, 5.10000), ("École", 43.52000, 5.00005)]
    (d / "osm.json").write_text(json.dumps({"elements": [
        {"type": "node", "id": i, "lat": la, "lon": lo, "tags": {"name": n}} for i, (n, la, lo) in enumerate(osm)]}))
    HEAD = "type,code,nom,commune,lat,lon,ancienne_lat,ancienne_lon,source\n"
    (d / "terrain.csv").write_text(HEAD + "ajout,,Guigonnet,Ville,43.55,5.05,,,relevé\n"
                                   "ajout,20001,Mairie,Ville,43.5002,5.0,,,relevé\n"
                                   "deplacement,10005,Dépôt,Ville,43.533,5.0,43.53,5.0,relevé\n", encoding="utf-8")

    def rows(name="v2.json"):
        return json.loads((d / name).read_text(encoding="utf-8"))["stops"]

    def named(n, name="v2.json"):
        return [r for r in rows(name) if r[0] == n]

    gtfs(d / "r.zip", [A, B1, B2, C, D])
    build(d, *V2)
    check("premier passage : rien à garder", json.loads((d / "suivi/absents.json").read_text()) == [])
    check("arrêt ajouté", [r[1:3] for r in named("Guigonnet")] == [[43.55, 5.05]] and named("Guigonnet")[0][6] == "Ajout manuel")
    check("deuxième quai ajouté à côté d'un quai du même nom", len(named("Mairie")) == 2)
    check("arrêt déplacé, sans doublon officiel ni OSM à l'ancienne place", [r[1:3] for r in named("Dépôt")] == [[43.533, 5.0]], named("Dépôt"))
    check("OSM toujours ajouté ailleurs", len(named("Kiosque")) == 1)

    gtfs(d / "r.zip", [A, B1])                       # École, Dépôt et un quai de Gare disparaissent
    log = build(d, *V2)
    check("arrêt disparu gardé avec sa mention", [r[6] for r in named("École")] == ["Réseau, Absent de la dernière liste officielle"], named("École"))
    check("ligne, code et position gardés", named("École")[0][1:6] == [43.52, 5.0, "Ville", "13000", "7"] and named("École")[0][8] == "10004")
    check("quai disparu : mention partielle", sorted(r[6] for r in named("Gare")) == ["Réseau", "Réseau, 1 quai absent de la dernière liste officielle"], named("Gare"))
    check("arrêt déplacé puis disparu : reste à sa nouvelle place", [r[1:3] for r in named("Dépôt")] == [[43.533, 5.0]], named("Dépôt"))
    check("journal : nombre de quais gardés", "3 quais (3 de plus, 0 réapparus)" in log, log)

    first = rows()
    build(d, *V2)
    check("deuxième passage identique (mentions non répétées)", rows() == first)

    gtfs(d / "r.zip", [A, B1, ["ID-X", "10003", "Gare", 43.51052, 5.0], C, D])   # retour, un quai avec un nouvel identifiant
    build(d, *V2)
    check("arrêts revenus : plus aucune mention", not any("officielle" in r[6] for r in rows()), rows())
    check("arrêts revenus : aucun doublon", len(rows()) == 8, len(rows()))
    check("fichier de suivi vidé", json.loads((d / "suivi/absents.json").read_text()) == [])

    gtfs(d / "r.zip", [A, B1, B2, C, [*D[:3], 43.5331, 5.0], ["ID-9", "", "Guigonnet", 43.5502, 5.05]])   # données officielles corrigées
    log = build(d, *V2)
    check("position officielle corrigée : elle l'emporte", [r[1] for r in named("Dépôt")] == [43.5331] and "déplacement ignoré" in log, named("Dépôt"))
    check("arrêt ajouté devenu officiel : pas de doublon", len(named("Guigonnet")) == 1 and "ajout inutile" in log, named("Guigonnet"))

    gtfs(d / "r.zip", [A, B1])                       # sans les options (V1)
    build(d, "--out", "v1.json")
    check("sans les options (V1) : ni mention, ni arrêt de terrain, ni arrêt gardé",
          sorted(r[0] for r in rows("v1.json")) == ["Dépôt", "Gare", "Kiosque", "Mairie", "École"]
          and not any("officielle" in r[6] or "Ajout" in r[6] for r in rows("v1.json")), rows("v1.json"))

    with (ROOT / "arrets_terrain.csv").open(encoding="utf-8") as f:
        real = list(csv.DictReader(f))
    check("arrets_terrain.csv : lignes complètes et dans la zone", real and all(
        r["type"] in ("ajout", "deplacement") and r["nom"] and r["commune"] and 43 < float(r["lat"]) < 44.1 and 4.2 < float(r["lon"]) < 7
        and (r["type"] == "ajout" or (r["code"] and r["ancienne_lat"] and r["ancienne_lon"])) for r in real))

print(f"\n{OK}/{OK + KO} tests réussis")
sys.exit(1 if KO else 0)
