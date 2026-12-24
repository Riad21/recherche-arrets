#!/usr/bin/env python3
"""
Construit stops.json pour la page de recherche d'arrêts.

Source : jeu de données RTCM (Métropole Aix-Marseille-Provence + Bouches-du-Rhône)
sur data.gouv.fr. Le script :
  1. liste toutes les ressources du jeu de données et télécharge celles qui sont des GTFS
     (ZIP contenant un stops.txt) — les fichiers NEPTUNE / SIRI sont ignorés ;
  2. extrait les arrêts physiques (quais), les lignes qui les desservent et repère
     les arrêts « sur appel » (pickup_type / drop_off_type = 2 dans stop_times.txt) ;
  3. dédoublonne les arrêts présents dans plusieurs GTFS ;
  4. ajoute en source supplémentaire les arrêts OpenStreetMap absents des données
     officielles (+ extra_stops.csv pour les ajouts manuels) ;
  5. calcule la commune de chaque arrêt avec les contours de geo.api.gouv.fr
     (13 + départements limitrophes) ;
  6. écrit stops.json.

V2 et V3 seulement (options désactivées par défaut, donc sans effet sur la V1) :
  --terrain         ajouts et déplacements relevés sur place (arrets_terrain.csv) ;
  --garder-absents  garde les arrêts retirés des données officielles, avec une mention.

Uniquement la bibliothèque standard Python (3.9+) : aucune dépendance à installer.

Usage :
  python3 build_stops.py                      # tout le jeu de données
  python3 build_stops.py --gtfs a.zip b.zip   # GTFS locaux uniquement (test)
"""
import argparse
import csv
import hashlib
import io
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile
from datetime import date
from pathlib import Path

DATASET_API = (
    "https://www.data.gouv.fr/api/1/datasets/"
    "reseaux-de-transports-en-commun-de-la-metropole-daix-marseille-provence-et-des-bouches-du-rhone/"
)
# 13 + limitrophes (84 Vaucluse, 83 Var, 30 Gard) + 04 par sécurité (lignes Cartreize longues)
DEPARTEMENTS = ["13", "84", "83", "30", "04", "05", "06"]
GEO_URL = (
    "https://geo.api.gouv.fr/departements/{}/communes"
    "?format=geojson&geometry=contour&fields=nom,code"
)
FLEX_FILES = ("locations.geojson", "booking_rules.txt", "location_groups.txt")
TAD_WORDS = re.compile(r"\b(tad|appel|a la demande|transport a la demande)\b")

CACHE = Path("cache")

# OpenStreetMap (source supplémentaire) : 13 + marges sur les départements voisins
OSM_BBOX = (43.10, 4.10, 44.00, 6.00)  # sud, ouest, nord, est
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]
# Sauvegarde OSM : écrite à la racine après un succès, relue depuis data/ en cas de panne.
# Le nom change selon la version (--osm-snapshot) : osm_snapshot.json (V1), osm_13_83.json (V2).
OSM_SNAPSHOT_OUT = Path("osm_snapshot.json")
OSM_SNAPSHOT_PREV = Path("data") / "osm_snapshot.json"
OSM_QUERY = """
[out:json][timeout:180];
(
  nwr["highway"="bus_stop"]["name"]({s},{w},{n},{e});
  nwr["public_transport"="platform"]["bus"="yes"]["name"]({s},{w},{n},{e});
);
out center tags;
"""
# V2 : départements entiers (limites administratives OSM, code INSEE)
OSM_QUERY_DEPTS = """
[out:json][timeout:300];
({areas})->.a;
(
  nwr["highway"="bus_stop"]["name"](area.a);
  nwr["public_transport"="platform"]["bus"="yes"]["name"](area.a);
);
out center tags;
"""
OSM_AREA = 'area["boundary"="administrative"]["admin_level"="6"]["ref:INSEE"="{}"];'
OSM_AREA_COMMUNE = 'area["boundary"="administrative"]["admin_level"="8"]["ref:INSEE"="{}"];'
SECONDARY_ATTACH_M = 20  # GTFS secondaire (Mistral, Zou!) : rattaché au quai existant le plus proche
OSM_SAME_SPOT_M = 40     # un arrêt officiel à moins de 40 m = même arrêt
OSM_SAME_NAME_M = 150    # même nom à moins de 150 m = même arrêt
ABSENT_SAME_SPOT_M = 15  # un quai officiel à moins de 15 m = même quai (identifiant changé)
MOVE_TOLERANCE_M = 30    # déplacement appliqué si la position officielle est restée à moins de 30 m de l'ancienne
MENTION = "de la dernière liste officielle"   # affichée par la page comme un réseau (pas de virgule : c'est le séparateur)


# ---------------------------------------------------------------- utilitaires
def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "recherche-arrets/1.0"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read()


def cached_get(url: str, name: str) -> bytes:
    CACHE.mkdir(exist_ok=True)
    path = CACHE / name
    if path.exists():
        return path.read_bytes()
    print(f"  ↓ {name}", file=sys.stderr)
    data = http_get(url)
    path.write_bytes(data)
    return data


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return s.strip()


def read_csv(zf: zipfile.ZipFile, filename: str):
    """Itère sur les lignes d'un fichier GTFS (même s'il est dans un sous-dossier)."""
    member = next((n for n in zf.namelist() if n.split("/")[-1] == filename), None)
    if member is None:
        return
    with zf.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
        yield from csv.DictReader(text)


def has_file(zf: zipfile.ZipFile, filename: str) -> bool:
    return any(n.split("/")[-1] == filename for n in zf.namelist())


# ---------------------------------------------------------------- sources GTFS
def dataset_gtfs_sources():
    """Retourne [(titre, bytes_zip)] pour chaque ressource GTFS du jeu de données."""
    meta = json.loads(http_get(DATASET_API))
    out = []
    for res in meta.get("resources", []):
        fmt = (res.get("format") or "").lower()
        if fmt not in ("gtfs", "zip"):
            continue
        title = res.get("title") or res["id"]
        try:
            data = cached_get(res["url"], f"{res['id']}.zip")
            zf = zipfile.ZipFile(io.BytesIO(data))
        except Exception as e:  # ressource indisponible ou pas un ZIP
            print(f"  ✗ {title} : {e}", file=sys.stderr)
            continue
        if has_file(zf, "stops.txt"):
            out.append((title, zf))
        else:
            print(f"  – {title} : pas un GTFS (ignoré)", file=sys.stderr)
    return out


def local_gtfs_sources(paths):
    return [(Path(p).stem, zipfile.ZipFile(p)) for p in paths]


# ---------------------------------------------------------------- extraction
def extract(title: str, zf: zipfile.ZipFile):
    """Retourne une liste de dicts d'arrêts physiques pour un GTFS."""
    flex = [f for f in FLEX_FILES if has_file(zf, f)]
    if flex:
        print(f"  ⚠ {title} : fichiers GTFS-Flex présents {flex} (zones TAD non gérées)",
              file=sys.stderr)

    stations = {}
    quais = {}
    for r in read_csv(zf, "stops.txt"):
        lt = (r.get("location_type") or "0").strip() or "0"
        if lt == "1":
            stations[r["stop_id"]] = r.get("stop_name", "")
        elif lt == "0":
            try:
                lat, lon = float(r["stop_lat"]), float(r["stop_lon"])
            except (KeyError, ValueError):
                continue
            quais[r["stop_id"]] = {
                "ids": {r["stop_id"]},
                "name": (r.get("stop_name") or "").strip(),
                "lat": lat,
                "lon": lon,
                "parent": r.get("parent_station") or "",
                "codes": {c for c in [(r.get("stop_code") or "").strip()] if c},
            }

    # lignes par arrêt + repérage « sur appel »
    agencies = {a.get("agency_id", ""): a.get("agency_name", "") for a in read_csv(zf, "agency.txt")}
    routes = {}
    route_tad = set()
    route_agency = {}
    for r in read_csv(zf, "routes.txt"):
        label = (r.get("route_short_name") or r.get("route_long_name") or "").strip()
        routes[r["route_id"]] = label
        route_agency[r["route_id"]] = agencies.get(r.get("agency_id", ""), "")
        if TAD_WORDS.search(norm(f"{r.get('route_short_name','')} {r.get('route_long_name','')} {r.get('route_desc','')}")):
            route_tad.add(r["route_id"])
    trip_route = {t["trip_id"]: t["route_id"] for t in read_csv(zf, "trips.txt")}

    stop_routes = {}
    stop_tad = {}  # stop_id -> lignes sur appel à cet arrêt
    for st in read_csv(zf, "stop_times.txt"):
        sid = st["stop_id"]
        rid = trip_route.get(st["trip_id"])
        if not rid:
            continue
        stop_routes.setdefault(sid, set()).add(rid)
        if rid in route_tad or st.get("pickup_type") == "2" or st.get("drop_off_type") == "2":
            stop_tad.setdefault(sid, set()).add(rid)

    out = []
    for sid, q in quais.items():
        rids = stop_routes.get(sid, set())
        nets = {route_agency.get(r) for r in rids if route_agency.get(r)} or {title}
        out.append({
            **q,
            "station": stations.get(q["parent"], ""),
            "lines": {routes[r] for r in rids if routes.get(r)},
            "networks": nets,
            "tad": {routes[r] for r in stop_tad.get(sid, ()) if routes.get(r)},
            "served": bool(rids),
        })
    return out


# ---------------------------------------------------------------- communes
def load_communes():
    communes = []
    for dep in DEPARTEMENTS:
        gj = json.loads(cached_get(GEO_URL.format(dep), f"communes_{dep}.geojson"))
        for f in gj["features"]:
            g = f["geometry"]
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            xs = [p[0] for poly in polys for p in poly[0]]
            ys = [p[1] for poly in polys for p in poly[0]]
            communes.append({
                "nom": f["properties"]["nom"],
                "code": f["properties"]["code"],
                "polys": polys,
                "bbox": (min(xs), min(ys), max(xs), max(ys)),
            })
    return communes


def in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def find_commune(lon, lat, communes):
    for c in communes:
        x0, y0, x1, y1 = c["bbox"]
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            continue
        for poly in c["polys"]:
            if in_ring(lon, lat, poly[0]) and not any(in_ring(lon, lat, h) for h in poly[1:]):
                return c
    return None


def nearest_commune(lon, lat, communes, max_deg=0.02):
    """Repli pour les arrêts en bord de mer / de frontière (~2 km max)."""
    best, best_d = None, max_deg ** 2
    for c in communes:
        x0, y0, x1, y1 = c["bbox"]
        if not (x0 - max_deg <= lon <= x1 + max_deg and y0 - max_deg <= lat <= y1 + max_deg):
            continue
        for poly in c["polys"]:
            for x, y in poly[0]:
                d = (x - lon) ** 2 + (y - lat) ** 2
                if d < best_d:
                    best, best_d = c, d
    return best


def load_extra(path: Path):
    """Arrêts absents du GTFS, saisis à la main : code,nom,commune,lat,lon,sur_appel,note."""
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8-sig")
    delim = ";" if text.splitlines()[0].count(";") > text.splitlines()[0].count(",") else ","
    out = []
    for r in csv.DictReader(io.StringIO(text), delimiter=delim):
        try:
            lat = float((r.get("lat") or "").replace(",", ".").strip())
            lon = float((r.get("lon") or "").replace(",", ".").strip())
        except ValueError:
            continue  # coordonnées pas encore relevées
        code = (r.get("code") or "").strip()
        out.append({
            "name": (r.get("nom") or "").strip(), "lat": lat, "lon": lon,
            "codes": {code} if code else set(), "ids": {f"MANUEL-{code}"} if code else set(),
            "lines": set(), "networks": {"Ajout manuel"},
            "tad": {"à la demande"} if (r.get("sur_appel") or "").strip().lower() in ("oui", "1", "x") else set(),
            "served": True,
            "commune_hint": (r.get("commune") or "").strip(),
        })
    return out


def osm_query(mode: str, depts: str, communes: str = "") -> str:
    if mode == "depts":
        areas = "".join(OSM_AREA.format(d.strip()) for d in depts.split(",") if d.strip())
        areas += "".join(OSM_AREA_COMMUNE.format(c.strip()) for c in communes.split(",") if c.strip())
        return OSM_QUERY_DEPTS.format(areas=areas)
    s_, w, n, e = OSM_BBOX
    return OSM_QUERY.format(s=s_, w=w, n=n, e=e)


def fetch_osm(query: str):
    """Retourne les éléments OSM (dict JSON Overpass) ou None si indisponible."""
    body = urllib.parse.urlencode({"data": query}).encode()
    for attempt in range(1, 4):
        for url in OVERPASS_URLS:
            try:
                req = urllib.request.Request(url, data=body, headers={"User-Agent": "recherche-arrets/1.0"})
                with urllib.request.urlopen(req, timeout=300) as r:
                    data = json.loads(r.read())
                if len(data.get("elements", [])) < 1000:  # réponse tronquée / vide
                    raise ValueError(f"réponse suspecte ({len(data.get('elements', []))} éléments)")
                print(f"  ✓ Overpass {url}", file=sys.stderr)
                return data
            except Exception as ex:
                print(f"  ✗ Overpass {url} (essai {attempt}) : {ex}", file=sys.stderr)
        time.sleep(30 * attempt)
    return None


def save_osm_snapshot(stops):
    rows = [{**s, **{k: sorted(s[k]) for k in ("codes", "ids", "lines", "networks", "tad")}} for s in stops]
    OSM_SNAPSHOT_OUT.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def load_osm_snapshot():
    if not OSM_SNAPSHOT_PREV.exists():
        return None
    rows = json.loads(OSM_SNAPSHOT_PREV.read_text(encoding="utf-8"))
    return [{**r, **{k: set(r[k]) for k in ("codes", "ids", "lines", "networks", "tad")}} for r in rows]


def osm_stops(data):
    out = []
    for el in (data or {}).get("elements", []):
        t = el.get("tags", {})
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        name = (t.get("name") or "").strip()
        if lat is None or lon is None or not name:
            continue
        codes = {v.strip() for k, v in t.items()
                 if (k == "ref" or k.startswith("ref:") or k == "local_ref") and v.strip()}
        lines = {x.strip() for x in re.split(r"[;,]", t.get("route_ref", "")) if x.strip()}
        out.append({
            "name": name, "lat": float(lat), "lon": float(lon),
            "codes": codes, "ids": {f"OSM-{el['type']}-{el['id']}"},
            "lines": lines, "networks": {"OpenStreetMap"}, "tad": set(), "served": True,
        })
    return out


def add_supplementary(merged, extra_stops, label):
    """Ajoute seulement les arrêts absents (ni même endroit, ni même nom tout près)."""
    m_lat, m_lon = 111_000, 81_000  # mètres par degré à ~43,5° N
    grid = {}
    for s in merged.values():
        grid.setdefault((round(s["lat"], 2), round(s["lon"], 2)), []).append(s)

    def known(s):
        for dl in (-0.01, 0, 0.01):
            for dn in (-0.01, 0, 0.01):
                for o in grid.get((round(s["lat"] + dl, 2), round(s["lon"] + dn, 2)), ()):
                    d = ((o["lat"] - s["lat"]) * m_lat) ** 2 + ((o["lon"] - s["lon"]) * m_lon) ** 2
                    if d < OSM_SAME_SPOT_M ** 2:
                        return True
                    if d < OSM_SAME_NAME_M ** 2 and norm(o["name"]) == norm(s["name"]):
                        return True
        return False

    added = 0
    for s in extra_stops:
        if known(s):
            continue
        merged[(norm(s["name"]), round(s["lat"], 4), round(s["lon"], 4))] = s
        grid.setdefault((round(s["lat"], 2), round(s["lon"], 2)), []).append(s)
        added += 1
    print(f"  ✓ {label} : {len(extra_stops)} arrêts lus, {added} absents des données officielles ajoutés",
          file=sys.stderr)


# ---------------------------------------------------------------- arrêts de terrain et arrêts disparus (V2 et V3)
def metres(a, b):
    """Distance approchée en mètres entre deux dicts d'arrêts (autour de 43,5° N)."""
    return (((a["lat"] - b["lat"]) * 111_000) ** 2 + ((a["lon"] - b["lon"]) * 81_000) ** 2) ** 0.5


def code_tokens(s):
    """Codes à 4 chiffres ou plus d'un arrêt, pris dans son code et ses identifiants (sauf OSM)."""
    text = " ".join([*s["codes"], *(i for i in s["ids"] if not i.startswith("OSM-"))])
    return set(re.findall(r"\d{4,}", text))


def make_grid(stops):
    grid = {}
    for s in stops:
        grid.setdefault((round(s["lat"] * 100), round(s["lon"] * 100)), []).append(s)
    return grid


def around(grid, s):
    la, lo = round(s["lat"] * 100), round(s["lon"] * 100)
    for a in (la - 1, la, la + 1):
        for b in (lo - 1, lo, lo + 1):
            yield from grid.get((a, b), ())


def stop_from_row(row):
    """Arrêt d'une liste déjà publiée ; sa ligne est gardée pour être réécrite à l'identique."""
    return {"name": row[0], "lat": row[1], "lon": row[2], "row": row,
            "lines": set(row[5].split()), "networks": {n for n in row[6].split(", ") if n},
            "tad": {t for t in row[7].split(", ") if t}, "codes": set(row[8].split()), "ids": set(row[9].split()),
            "served": True}


def find_absents(official, previous_rows, absents):
    """Arrêts officiels de la liste précédente (ou déjà notés absents) qui ne sont plus dans les données officielles.
    Un quai est toujours là s'il garde un identifiant, sa place, ou son code et son nom tout près."""
    ids = set().union(*(s["ids"] for s in official)) if official else set()
    grid = make_grid(official)
    known = {tuple(a["arret"][9].split()): a for a in absents}
    for row in previous_rows:
        nets = row[6].split(", ")
        if not row[9] or MENTION in row[6] or "OpenStreetMap" in nets or "Ajout manuel" in nets:
            continue
        known.setdefault(tuple(row[9].split()), {"depuis": date.today().isoformat(), "arret": row})

    def still_there(s):
        if s["ids"] & ids:
            return True
        name, codes = norm(s["name"]), code_tokens(s)
        for o in around(grid, s):
            d = metres(o, s)
            if d < ABSENT_SAME_SPOT_M:
                return True
            if d < OSM_SAME_NAME_M and norm(o["name"]) == name and codes & code_tokens(o):
                return True
        return False

    return [a for a in known.values() if not still_there(stop_from_row(a["arret"]))]


def add_absents(merged, args):
    """Remet dans la liste les arrêts disparus des données officielles et met à jour le fichier de suivi."""
    path, prev = Path(args.garder_absents), Path(args.liste_precedente)
    absents = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    previous = json.loads(prev.read_text(encoding="utf-8"))["stops"] if prev.exists() else []
    kept = find_absents(list(merged.values()), previous, absents)
    for a in kept:
        s = stop_from_row(a["arret"])
        merged[("absent", *sorted(s["ids"]))] = s
    kept.sort(key=lambda a: (a["arret"][3], a["arret"][0], a["arret"][9]))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[\n" + ",\n".join(json.dumps(a, ensure_ascii=False) for a in kept) + "\n]\n", encoding="utf-8")
    before = {a["arret"][9] for a in absents}
    new = [a["arret"] for a in kept if a["arret"][9] not in before]
    print(f"  ✓ arrêts absents des données officielles gardés : {len(kept)} quais "
          f"({len(new)} de plus, {len(absents) - (len(kept) - len(new))} réapparus)", file=sys.stderr)
    for r in new[:30]:
        print(f"    disparu : {r[0]} ({r[3]}) {r[8]}", file=sys.stderr)


def apply_terrain(merged, path):
    """Ajouts et déplacements relevés sur place. Retourne les anciennes positions des arrêts déplacés."""
    old_places = []
    stops = list(merged.values())
    added = moved = 0
    for r in csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))):
        r = {k: (v or "").strip() for k, v in r.items()}
        code, p = r["code"], {"lat": float(r["lat"]), "lon": float(r["lon"])}
        label = f"{r['nom']} ({r['commune']})"
        if r["type"] == "deplacement":
            old = {"lat": float(r["ancienne_lat"]), "lon": float(r["ancienne_lon"])}
            near = [s for s in stops if metres(s, old) < 1000 and code in code_tokens(s)]
            hits = [s for s in near if metres(s, old) < MOVE_TOLERANCE_M or metres(s, p) < 1]     # < 1 m : déjà déplacé
            if near:
                old_places.append(old)
            if not hits:
                why = "la position officielle a changé" if near else "arrêt introuvable"
                print(f"  ⚠ déplacement ignoré, {why} : {label} {code}", file=sys.stderr)
            for s in hits:
                s.update(p)
                if "row" in s:
                    s["row"] = [s["row"][0], p["lat"], p["lon"], *s["row"][3:]]
            moved += bool(hits)
        elif r["type"] == "ajout":
            # déjà dans les données : même code dans le secteur, ou, sans code, même nom tout près
            if any((metres(s, p) < 1000 and code in code_tokens(s)) if code
                   else (metres(s, p) < OSM_SAME_NAME_M and norm(s["name"]) == norm(r["nom"])) for s in stops):
                print(f"  – ajout inutile, l'arrêt est maintenant dans les données : {label} {code}", file=sys.stderr)
                continue
            merged[("terrain", norm(r["nom"]), p["lat"], p["lon"])] = {
                "name": r["nom"], **p, "codes": {code} if code else set(), "ids": set(), "lines": set(),
                "networks": {"Ajout manuel"}, "tad": set(), "served": True, "commune_hint": r["commune"]}
            added += 1
        else:
            sys.exit(f"{path} : type inconnu « {r['type']} » ({label})")
    print(f"  ✓ arrêts de terrain ({path}) : {added} ajoutés, {moved} déplacés", file=sys.stderr)
    return old_places


def mark_absents(rows, absent_rows):
    """Mention sur les arrêts absents : tout l'arrêt, ou seulement une partie de ses quais."""
    key = lambda r: (norm(r[0]), r[4])
    present, count = {key(r) for r in rows}, {}
    for r in absent_rows:
        count[key(r)] = count.get(key(r), 0) + 1
    out = []
    for r in absent_rows:
        n = count[key(r)]
        text = (f"Absent {MENTION}" if key(r) not in present
                else f"1 quai absent {MENTION}" if n == 1 else f"{n} quais absents {MENTION}")
        out.append([*r[:6], ", ".join(x for x in (r[6], text) if x), *r[7:]])
    return out


def url_gtfs_sources(specs):
    """GTFS supplémentaires donnés par « Nom=URL » (ex. Mistral, Zou!)."""
    out = []
    for spec in specs or []:
        title, _, url = spec.partition("=")
        if not url:
            title, url = url or spec, spec
        name = re.sub(r"[^a-z0-9]+", "_", norm(title)) or "gtfs"
        try:
            zf = zipfile.ZipFile(io.BytesIO(cached_get(url, f"extra_{name}.zip")))
            if not has_file(zf, "stops.txt"):
                raise ValueError("pas de stops.txt")
            out.append((title, zf))
        except Exception as e:
            print(f"  ✗ {title} : {e} (source ignorée cette fois)", file=sys.stderr)
    return out


def add_secondary_gtfs(merged, stops, label):
    """Rattache chaque quai au quai existant le plus proche (< 20 m), sinon l'ajoute."""
    m_lat, m_lon = 111_000, 81_000
    grid = {}
    for o in merged.values():
        grid.setdefault((round(o["lat"], 2), round(o["lon"], 2)), []).append(o)
    attached = added = 0
    for s in stops:
        best, best_d = None, SECONDARY_ATTACH_M ** 2
        for dl in (-0.01, 0, 0.01):
            for dn in (-0.01, 0, 0.01):
                for o in grid.get((round(s["lat"] + dl, 2), round(s["lon"] + dn, 2)), ()):
                    d = ((o["lat"] - s["lat"]) * m_lat) ** 2 + ((o["lon"] - s["lon"]) * m_lon) ** 2
                    if d < best_d:
                        best, best_d = o, d
        if best is not None:
            for k in ("lines", "networks", "tad", "codes", "ids"):
                best[k] |= s[k]
            best["served"] = best["served"] or s["served"]
            attached += 1
        else:
            s["zone_only"] = True  # filtré ensuite sur la zone (--zone-depts / --zone-communes)
            merged[(norm(s["name"]), round(s["lat"], 4), round(s["lon"], 4))] = s
            grid.setdefault((round(s["lat"], 2), round(s["lon"], 2)), []).append(s)
            added += 1
    print(f"  ✓ {label} : {len(stops)} quais, {attached} rattachés à un quai existant, {added} nouveaux",
          file=sys.stderr)


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gtfs", nargs="*", help="GTFS locaux (sinon : tout le jeu data.gouv.fr)")
    ap.add_argument("--out", default="stops.json")
    ap.add_argument("--extra", default="extra_stops.csv", help="arrêts ajoutés à la main")
    ap.add_argument("--no-osm", action="store_true", help="ne pas interroger OpenStreetMap")
    ap.add_argument("--osm-file", help="réponse Overpass locale (tests)")
    ap.add_argument("--osm-mode", choices=["bbox", "depts"], default="bbox",
                    help="bbox = rectangle autour du 13 (V1) ; depts = départements entiers (V2)")
    ap.add_argument("--osm-depts", default="13,83", help="codes INSEE des départements (mode depts)")
    ap.add_argument("--osm-communes", default="",
                    help="communes hors départements à ajouter (code INSEE), ex. 84089 = Pertuis")
    ap.add_argument("--gtfs-url", action="append", default=[],
                    help="GTFS supplémentaire « Nom=URL » (répétable), ex. Mistral, Zou!")
    ap.add_argument("--zone-depts", default="", help="garder les quais des GTFS supplémentaires dans ces départements")
    ap.add_argument("--zone-communes", default="", help="… et dans ces communes (code INSEE)")
    ap.add_argument("--meta", help="écrire aussi un petit fichier de version (taille, date, empreinte)")
    ap.add_argument("--osm-snapshot", default="osm_snapshot.json", help="nom du fichier de sauvegarde OSM")
    ap.add_argument("--terrain", help="ajouts et déplacements relevés sur place (arrets_terrain.csv)")
    ap.add_argument("--garder-absents", help="fichier de suivi : garder les arrêts retirés des données officielles")
    ap.add_argument("--liste-precedente", default="data/v2/stops.json",
                    help="dernière liste publiée, comparée aux données du jour (avec --garder-absents)")
    args = ap.parse_args()

    print("Sources GTFS…", file=sys.stderr)
    sources = local_gtfs_sources(args.gtfs) if args.gtfs else dataset_gtfs_sources()
    if not sources:
        sys.exit("Aucun GTFS trouvé.")

    merged = {}
    for title, zf in sources:
        stops = extract(title, zf)
        print(f"  ✓ {title} : {len(stops)} quais", file=sys.stderr)
        for s in stops:
            key = (norm(s["name"]), round(s["lat"], 4), round(s["lon"], 4))
            if key in merged:
                m = merged[key]
                m["lines"] |= s["lines"]
                m["networks"] |= s["networks"]
                m["tad"] |= s["tad"]
                m["served"] = m["served"] or s["served"]
                m["codes"] |= s["codes"]
                m["ids"] |= s["ids"]
            else:
                merged[key] = s

    if args.gtfs_url:
        print("GTFS supplémentaires…", file=sys.stderr)
        for title, zf in url_gtfs_sources(args.gtfs_url):
            add_secondary_gtfs(merged, extract(title, zf), title)

    if args.garder_absents:       # avant les ajouts manuels et OSM : comparaison entre données officielles seulement
        add_absents(merged, args)

    extra = load_extra(Path(args.extra))
    for s in extra:
        merged[(norm(s["name"]), round(s["lat"], 4), round(s["lon"], 4))] = s
    print(f"  ✓ ajouts manuels ({args.extra}) : {len(extra)} arrêts", file=sys.stderr)

    old_places = apply_terrain(merged, Path(args.terrain)) if args.terrain else []

    if not args.no_osm:
        print("OpenStreetMap…", file=sys.stderr)
        global OSM_SNAPSHOT_OUT, OSM_SNAPSHOT_PREV
        OSM_SNAPSHOT_OUT = Path(args.osm_snapshot)
        OSM_SNAPSHOT_PREV = Path("data") / args.osm_snapshot
        zone = (f"départements {args.osm_depts}" + (f" + communes {args.osm_communes}" if args.osm_communes else "")
                if args.osm_mode == "depts" else "rectangle autour du 13")
        print(f"  zone : {zone}", file=sys.stderr)
        data = (json.loads(Path(args.osm_file).read_text()) if args.osm_file
                else fetch_osm(osm_query(args.osm_mode, args.osm_depts, args.osm_communes)))
        if data is not None:
            stops = osm_stops(data)
            save_osm_snapshot(stops)
        else:
            stops = load_osm_snapshot()
            if stops is None:
                print("  ⚠ OSM indisponible et aucune sauvegarde : génération sans cette source",
                      file=sys.stderr)
            else:
                print(f"  ⚠ OSM indisponible : réutilisation de la dernière sauvegarde ({OSM_SNAPSHOT_PREV})",
                      file=sys.stderr)
        if stops and old_places:   # pas de doublon OSM à l'ancienne place d'un arrêt déplacé
            stops = [s for s in stops if all(metres(s, o) >= OSM_SAME_SPOT_M for o in old_places)]
        if stops:
            add_supplementary(merged, stops, "OpenStreetMap")

    print("Communes…", file=sys.stderr)
    communes = load_communes()
    zone_depts = {d.strip() for d in args.zone_depts.split(",") if d.strip()}
    zone_communes = {c.strip() for c in args.zone_communes.split(",") if c.strip()}
    rows, absent_rows, sans_commune, hors_zone = [], [], 0, 0
    for s in merged.values():
        if "row" in s:             # arrêt absent des données du jour : sa dernière ligne connue
            absent_rows.append(s["row"])
            continue
        c = find_commune(s["lon"], s["lat"], communes) or nearest_commune(s["lon"], s["lat"], communes)
        if c is None and s.get("commune_hint"):
            c = {"nom": s["commune_hint"], "code": ""}
        if s.get("zone_only") and (zone_depts or zone_communes):
            code = c["code"] if c else ""
            if code[:2] not in zone_depts and code not in zone_communes:
                hors_zone += 1
                continue
        if c is None:
            sans_commune += 1
        rows.append([
            s["name"],
            round(s["lat"], 6),
            round(s["lon"], 6),
            c["nom"] if c else "",
            c["code"] if c else "",
            " ".join(sorted(s["lines"], key=lambda x: (len(x), x))),
            ", ".join(sorted(s["networks"])),
            ", ".join(sorted(s["tad"], key=lambda x: (len(x), x))),
            " ".join(sorted(s["codes"])),
            " ".join(sorted(s["ids"])),
        ])
    rows += mark_absents(rows, absent_rows)
    rows.sort(key=lambda r: (r[3], r[0]))

    version = hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()[:12]
    payload = {
        "generated": date.today().isoformat(),
        "version": version,
        "fields": ["name", "lat", "lon", "commune", "insee", "lines", "networks", "tad", "code", "id"],
        "stops": rows,
    }
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                              encoding="utf-8")

    if args.meta:
        meta = {"version": version, "generated": payload["generated"],
                "bytes": Path(args.out).stat().st_size, "count": len(rows)}
        Path(args.meta).write_text(json.dumps(meta), encoding="utf-8")

    print(f"\n{len(rows)} arrêts écrits dans {args.out} (version {version})", file=sys.stderr)
    if hors_zone:
        print(f"  quais des GTFS supplémentaires hors zone ignorés : {hors_zone}", file=sys.stderr)
    print(f"  sans commune trouvée : {sans_commune}", file=sys.stderr)
    print(f"  repérés « sur appel » : {sum(1 for r in rows if r[7])}", file=sys.stderr)
    print(f"  non desservis (aucun horaire) : {sum(1 for s in merged.values() if not s['served'])}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
