"""
Tests de bout en bout de la V2 (PWA) avec Playwright.
Usage : python tests/test_v2.py <url_v2> <dossier_captures> [chromium|webkit|tous] [dossier_v2_servi]
Vérifie : téléchargement avec progression, recherche nom/code, listes de tournée multiples,
itinéraire (serveur OSRM simulé), écran « tournée en cours » (valider, reprise après
fermeture), hors ligne, marge iOS sous la barre d'état, absence d'emoji, mise à jour de la liste.
V2.3 : cartes (liste, tournée en cours, plein écran avec « Ma position », hors ligne), option
« le plus loin d'abord », et tournées d'un téléphone resté en V2.2.1 identiques après la mise à jour.
Les tuiles du Plan IGN et le serveur OSRM sont simulés sous Chromium. Sous WebKit, Playwright n'intercepte pas les
requêtes d'une page tenue par le service worker : quelques requêtes partent vers le vrai OSRM et le Plan IGN (déjà le
cas pour OSRM avant la V2.3) ; les vérifications ne dépendent pas des chiffres renvoyés.
Code de sortie 1 en cas d'échec.
"""
import json
import math
import re
import struct
import sys
import time
import zlib
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8768/recherche-arrets/v2/"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/v2_shots")
ENGINES = sys.argv[3] if len(sys.argv) > 3 else "tous"
ROOT = Path(sys.argv[4]) if len(sys.argv) > 4 else None
OUT.mkdir(parents=True, exist_ok=True)

DEVICES = {"chromium": ("Pixel 7", "android"), "webkit": ("iPhone 13 Pro", "ios")}
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿＋]")
results = []


def check(name, cond, detail=""):
    results.append({"test": name, "ok": bool(cond), "detail": detail})
    (OUT / "resultats.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(("  ✓ " if cond else "  ✗ ") + name + (f" — {detail}" if detail else ""), flush=True)


DEPOT = {"latitude": 43.1165564, "longitude": 5.8559871}         # dépôt Urbanéo de La Seyne-sur-Mer (position simulée)


def encode_polyline(points):
    """Polyligne encodée (précision 5), comme « geometries=polyline » d'OSRM ; points = [(lat, lon)]."""
    out, plat, plon = [], 0, 0
    for lat, lon in points:
        ilat, ilon = round(lat * 1e5), round(lon * 1e5)
        for d in (ilat - plat, ilon - plon):
            v = ~(d << 1) if d < 0 else d << 1
            while v >= 0x20:
                out.append(chr((0x20 | (v & 0x1f)) + 63))
                v >>= 5
            out.append(chr(v + 63))
        plat, plon = ilat, ilon
    return "".join(out)


def fake_osrm(route):
    """Simule les services « table » et « route » d'OSRM (distances routières ≈ vol d'oiseau × 1,4)."""
    path = urlsplit(route.request.url).path
    coords = [tuple(map(float, c.split(","))) for c in path.split("/driving/")[1].split(";")]

    def hav(a, b):
        (lo1, la1), (lo2, la2) = a, b
        dla, dlo = math.radians(la2 - la1), math.radians(lo2 - lo1)
        h = math.sin(dla / 2) ** 2 + math.cos(math.radians(la1)) * math.cos(math.radians(la2)) * math.sin(dlo / 2) ** 2
        return 2 * 6371000 * math.asin(math.sqrt(h))

    if "/route/" in path:
        dist = sum(hav(coords[i], coords[i + 1]) * 1.4 for i in range(len(coords) - 1))
        body = {"code": "Ok", "routes": [{"geometry": encode_polyline([(la, lo) for lo, la in coords]), "distance": dist, "duration": dist / 11}]}
    else:
        dist = [[hav(a, b) * 1.4 for b in coords] for a in coords]
        body = {"code": "Ok", "distances": dist, "durations": [[d / 11 for d in row] for row in dist]}
    route.fulfill(status=200, body=json.dumps(body),
                  headers={"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"})


def _png(rgb=(236, 240, 244)):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" + bytes(rgb))) + chunk(b"IEND", b""))


TILE = _png()


def fake_tile(route):
    """Tuile neutre à la place du Plan IGN."""
    route.fulfill(status=200, body=TILE, headers={"Content-Type": "image/png", "Access-Control-Allow-Origin": "*"})


def search(page, q):
    page.fill("#search-input", q)
    page.wait_for_timeout(350)


def run(p, engine):
    device, tag = DEVICES[engine]
    print(f"== {engine} ({device})", flush=True)
    browser = getattr(p, engine).launch()
    ctx = browser.new_context(**p.devices[device])
    ctx.route("https://script.google.com/**", lambda r: r.abort())      # les tests n'écrivent pas dans le journal réel
    ctx.set_default_timeout(15000)
    ctx.route("**/router.project-osrm.org/**", fake_osrm)
    ctx.route("**/data.geopf.fr/**", fake_tile)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # 1. Premier lancement : progression
    seen = []
    page.goto(URL)
    t0 = time.time()
    while time.time() - t0 < 30:
        if page.is_visible("#dl"):
            seen.append(page.inner_text("#dl-label"))
        if page.is_enabled("#search-input") and not page.is_visible("#dl"):
            break
        page.wait_for_timeout(150)
    pct = [s for s in seen if "%" in s]
    check(f"{tag} : barre de progression pendant le téléchargement", len(pct) > 0, pct[len(pct) // 2] if pct else "")
    page.wait_for_function("document.getElementById('liste').textContent.includes('hors ligne')", timeout=20000)
    check(f"{tag} : liste disponible hors ligne", True, page.inner_text("#liste"))

    # 2. Recherche
    search(page, "moulin des forges")
    check(f"{tag} : recherche par nom", "Moulin des Forges" in page.inner_text("#results"))
    search(page, "23939")
    check(f"{tag} : recherche par code", "Cougnaou" in page.inner_text("#results"))
    attrs = page.evaluate("(() => { const i = document.getElementById('search-input');"
                          " return [i.name, i.placeholder, i.getAttribute('aria-label')].join(' | '); })()")
    check(f"{tag} : champ sans mot déclenchant l'autoremplissage (nom, commune…)",
          not re.search(r"\b(nom|commune|ville|adresse|name)\b", attrs, re.I), attrs)
    check(f"{tag} : aucun emoji dans la page", not EMOJI.search(page.inner_text("body")))

    # 3. Liste par défaut : 1 arrêt ; nouvelle liste « Lundi test » : 3 arrêts
    page.click(".tour-btn >> nth=0")
    page.click("#tab-tour")
    page.click("#list-new")
    page.fill("#dlg-name-input", "Lundi test")
    page.press("#dlg-name-input", "Enter")
    page.wait_for_timeout(200)
    check(f"{tag} : nouvelle liste créée via la boîte de dialogue", "Lundi test" in page.inner_text("#list-select"))
    page.click("#tab-search")
    for q in ["23939", "saint marc lambesc", "foux fuveau"]:
        search(page, q)
        page.click(".tour-btn >> nth=0")
    check(f"{tag} : 3 arrêts dans « Lundi test »", page.inner_text("#tour-count") == "3", page.inner_text("#tour-count"))
    page.click("#tab-tour")
    page.select_option("#list-select", index=0); page.wait_for_timeout(150)
    n0 = page.locator("#tour-list li").count()
    page.select_option("#list-select", index=1); page.wait_for_timeout(150)
    n1 = page.locator("#tour-list li").count()
    check(f"{tag} : listes indépendantes (1 et 3 arrêts)", (n0, n1) == (1, 3), f"{n0} / {n1}")

    # 4. Itinéraire (OSRM simulé)
    page.uncheck("#from-here")
    page.click("#optimize")
    page.wait_for_function("document.getElementById('route-info').textContent.includes('par la route')", timeout=15000)
    check(f"{tag} : ordre calculé par la route (OSRM)", True, page.inner_text("#route-info"))
    check(f"{tag} : temps de trajet affiché entre les arrêts", page.locator("#tour-list .leg:not(:empty)").count() >= 2)

    # 4 bis. Carte de la liste (V2.3) : sous « Démarrer la tournée », arrêts numérotés, trajet par la route, plein écran
    page.wait_for_function("() => document.querySelectorAll('#tour-map .map-pin').length === 3"
                           " && document.querySelector('#tour-map .map-route:not(.est)')", timeout=15000)
    placed = page.evaluate("""() => { const r = id => document.getElementById(id).getBoundingClientRect();
        return r('start-run').bottom <= r('tour-map-box').top && r('tour-map-box').bottom <= r('tour-list').top; }""")
    check(f"{tag} : carte de la liste (3 arrêts, trajet par la route) sous « Démarrer la tournée »",
          placed and page.evaluate("L.version") == "1.9.4")
    page.click("#tour-map-box .map-open")
    page.wait_for_function("() => document.getElementById('dlg-map').open && document.querySelectorAll('#map-full .map-pin').length === 3")
    check(f"{tag} : carte de la liste agrandie (sans « Ma position » hors tournée)", page.is_hidden("#full-locate"))
    page.click("#map-close")
    page.screenshot(path=str(OUT / f"{tag}_1_tournee.png"))

    # 4 ter. Option « le plus loin d'abord » : grisée sans « Partir de ma position actuelle », 1er arrêt = le plus loin,
    # total retour compris, point de départ sur la carte ; puis retour à l'ordre sans position pour la suite du scénario
    check(f"{tag} : « le plus loin d'abord » grisée sans « Partir de ma position actuelle »", page.is_disabled("#far-first"))
    ctx.grant_permissions(["geolocation"])
    ctx.set_geolocation(DEPOT)
    page.check("#from-here")
    page.check("#far-first")
    page.click("#optimize")
    page.wait_for_function("document.getElementById('route-info').textContent.includes('retour compris')", timeout=15000)
    page.wait_for_function("() => document.querySelector('#tour-map .map-depart')", timeout=15000)
    far = page.evaluate("""() => { const l = curList(), o = l.route.origin, d = s => haversine(o, s);
        return { premier_le_plus_loin: l.stops.slice(1).every(s => d(s) <= d(l.stops[0])), option: !!l.route.far,
                 retour: !!(l.route.back && l.route.back.d > 0), choix_garde: localStorage.getItem('ra_far_first') === '1' }; }""")
    check(f"{tag} : le plus loin d'abord (1er arrêt le plus loin, retour compris, départ sur la carte)", all(far.values()),
          page.inner_text("#route-info").strip() + " " + json.dumps(far, ensure_ascii=False))
    page.screenshot(path=str(OUT / f"{tag}_1b_plus_loin.png"))
    page.uncheck("#far-first")
    page.uncheck("#from-here")
    page.click("#optimize")
    page.wait_for_function("() => /Ordre calculé par la route/.test(document.getElementById('route-info').textContent)"
                           " && !document.querySelector('#tour-map .map-depart')", timeout=15000)

    # 5. Tournée en cours : valider, reprise après fermeture, passer, fin
    page.click("#start-run")
    check(f"{tag} : écran « tournée en cours » ouvert",
          page.is_visible("#run") and "0 / 3" in page.inner_text("#run-count"), page.inner_text("#run-count"))
    page.wait_for_function("() => document.querySelector('#run-map .map-pin.cur') && document.querySelectorAll('#run-map .map-pin').length === 3",
                           timeout=15000)
    check(f"{tag} : carte de la tournée au-dessus de l'arrêt en cours", page.evaluate(
        "document.getElementById('run-map-box').getBoundingClientRect().bottom <= document.getElementById('run-current').getBoundingClientRect().top"))
    page.click("#now-done"); page.wait_for_timeout(150)
    check(f"{tag} : arrêt validé (1 / 3)", "1 / 3" in page.inner_text("#run-count"))
    page.wait_for_function("() => document.querySelectorAll('#run-map .map-dot.done').length === 1"
                           " && document.querySelectorAll('#run-map .map-pin').length === 2", timeout=15000)
    page.click("#run-map-box .map-open")
    page.wait_for_function("() => document.getElementById('dlg-map').open && document.querySelectorAll('#map-full .map-pin').length === 2")
    page.click("#full-locate")
    page.wait_for_function("() => document.querySelector('#map-full .map-me')"
                           " && document.getElementById('map-legend').textContent.includes('Position actuelle')", timeout=15000)
    check(f"{tag} : carte agrandie de la tournée, « Ma position » affiche le point bleu", page.is_visible("#full-locate"))
    page.click("#map-close")
    page.screenshot(path=str(OUT / f"{tag}_2_en_cours.png"))
    page.reload(); page.wait_for_selector("#run:not([hidden])", timeout=20000)
    check(f"{tag} : tournée reprise après fermeture de l'app", "1 / 3" in page.inner_text("#run-count"))
    page.click("#now-skip"); page.click("#now-done"); page.wait_for_timeout(150)
    check(f"{tag} : arrêt passé gardé dans « Ensuite »", "Faire maintenant" in page.inner_text("#run-next"))
    page.click("#run-next [data-redo]"); page.click("#now-done"); page.wait_for_timeout(150)
    check(f"{tag} : tournée terminée", page.is_visible("#run-finish"), page.inner_text("#finish-summary"))
    page.click("#run-close")
    check(f"{tag} : retour à l'onglet Tournées", page.is_visible("#panel-tour"))
    page.wait_for_function("() => document.querySelector('#tour-map .map-route:not(.est)')", timeout=15000)   # trajet gardé avant de couper le réseau

    # 6. Hors ligne
    ctx.set_offline(True)
    page.reload(); page.wait_for_selector("#search-input:not([disabled])", timeout=20000)
    page.click("#tab-search")
    search(page, "foux fuveau")
    check(f"{tag} : hors ligne — recherche OK", "Foux" in page.inner_text("#results"))
    check(f"{tag} : hors ligne — listes conservées", page.inner_text("#tour-count") == "3")
    page.click("#tab-tour")
    try:
        page.wait_for_function("() => document.querySelectorAll('#tour-map .map-pin').length === 3"
                               " && document.querySelector('#tour-map .map-route:not(.est)')", timeout=15000)
        ok = True
    except Exception:
        ok = False
    check(f"{tag} : hors ligne — carte et trajet gardés dans le téléphone", ok)
    ctx.set_offline(False)
    check(f"{tag} : aucune erreur JavaScript", not errors, "; ".join(errors)[:300])
    browser.close()


def run_ios_margin(p):
    """App installée sur iPhone (navigator.standalone) : le contenu descend sous la zone floue."""
    browser = p.webkit.launch()
    ctx = browser.new_context(**p.devices["iPhone 13 Pro"])
    ctx.route("https://script.google.com/**", lambda r: r.abort())      # les tests n'écrivent pas dans le journal réel
    ctx.add_init_script("Object.defineProperty(Navigator.prototype, 'standalone', { get: () => true })")
    page = ctx.new_page()
    page.goto(URL)
    page.wait_for_timeout(800)
    pad = page.evaluate("parseFloat(getComputedStyle(document.getElementById('top')).paddingTop)")
    check("ios : app installée — contenu sous la zone floue (marge ≥ 60 px)", pad >= 60, f"{pad:.0f} px")
    page.screenshot(path=str(OUT / "ios_3_app_installee.png"))
    browser.close()


SEED_UPGRADE = """() => {
  const gs = GROUPS.filter(g => g.commune === "Gardanne" && g.quais.some(q => q.lines)).slice(0, 8);
  const it = g => { const p = g.quais.find(q => q.lines) || g.quais[0]; return { key: quaiKey(g.name, p.lat, p.lon), name: g.name, commune: g.commune,
    insee: g.insee, lat: p.lat, lon: p.lon, codes: p.codes.join(" / "), lines: p.lines || "", ajoute: "2026-12-10T07:00:00.000Z" }; };
  const a = { id: "lundi", name: "Lundi Gardanne", created: "2026-12-10T07:00:00.000Z", stops: gs.slice(0, 5).map(it),
              route: { at: "2026-12-10T07:05:00.000Z", mode: "osrm", origin: null, legs: [null, { d: 900, t: 120, approx: false, from: "l'arrêt précédent" }], total: { d: 900, t: 120 } },
              run: { started: "2026-12-10T07:10:00.000Z", status: {}, at: {}, finished: null } };
  a.run.status[a.stops[0].key] = "done"; a.run.at[a.stops[0].key] = "2026-12-10T07:20:00.000Z";
  a.run.status[a.stops[1].key] = "done"; a.run.at[a.stops[1].key] = "2026-12-10T07:31:00.000Z";
  a.run.status[a.stops[2].key] = "skipped"; a.run.at[a.stops[2].key] = "2026-12-10T07:40:00.000Z";
  const b = { id: "mardi", name: "Mardi", created: "2026-12-10T08:00:00.000Z", stops: gs.slice(5, 8).map(it), route: null, run: null };
  STORE.lists = [a, b]; STORE.current = "lundi"; saveStore();
}"""


def run_upgrade(p, engine):
    """Téléphone resté en V2.2.1 (sans carte), avec une tournée en cours et une autre liste, puis mise à jour vers la
    version servie : les tournées restent identiques au caractère près, même après avoir utilisé les cartes."""
    device, tag = DEVICES[engine]
    old = Path(__file__).resolve().parent / "v2_2.2.1"
    current = {f: (ROOT / f).read_bytes() for f in ("index.html", "sw.js")}
    browser = getattr(p, engine).launch()
    ctx = browser.new_context(**p.devices[device])
    ctx.route("https://script.google.com/**", lambda r: r.abort())      # les tests n'écrivent pas dans le journal réel
    ctx.route("**/router.project-osrm.org/**", fake_osrm)
    ctx.route("**/data.geopf.fr/**", fake_tile)
    ctx.set_default_timeout(20000)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    ready = "() => !document.getElementById('search-input').disabled && document.getElementById('dl').hidden"
    has_map = "() => !!document.getElementById('tour-map-box')"
    try:
        for f in current:
            (ROOT / f).write_bytes((old / f).read_bytes())
        page.goto(URL); page.wait_for_function(ready, timeout=60000)
        page.evaluate(SEED_UPGRADE)
        page.reload(); page.wait_for_function(ready, timeout=30000)
        page.wait_for_function("() => navigator.serviceWorker.controller !== null")
        before = page.evaluate("() => localStorage.getItem('ra_tournees_v2')")
        old_ok = not page.evaluate(has_map)
    finally:
        for f, b in current.items():
            (ROOT / f).write_bytes(b)
    for i in range(8):
        page.reload(); page.wait_for_function(ready, timeout=30000); page.wait_for_timeout(1000)
        if page.evaluate(has_map):
            break
    check(f"{tag} : téléphone en V2.2.1 mis à jour", old_ok and page.evaluate(has_map), f"{i + 1} rechargement(s)")
    page.wait_for_function("() => document.querySelectorAll('#run-map .map-pin').length === 3"
                           " && document.querySelectorAll('#run-map .map-dot.done').length === 2")
    page.click("#run-map-box .map-open")
    page.wait_for_function("() => document.getElementById('dlg-map').open")
    page.click("#map-close")
    page.click("#run-exit")
    page.wait_for_selector("#panel-tour:not([hidden])")
    page.select_option("#list-select", "mardi")
    page.wait_for_function("() => document.querySelectorAll('#tour-map .map-pin').length === 3")
    page.select_option("#list-select", "lundi")
    page.wait_for_timeout(300)
    after = page.evaluate("() => localStorage.getItem('ra_tournees_v2')")
    check(f"{tag} : tournées de la V2.2.1 identiques après la mise à jour (au caractère près)",
          bool(before) and after == before, f"{len(before or '')} caractères")
    check(f"{tag} : mise à jour sans erreur JavaScript", not errors, "; ".join(errors)[:300])
    browser.close()


def run_update(p, engine):
    device, tag = DEVICES[engine]
    browser = getattr(p, engine).launch()
    ctx = browser.new_context(**p.devices[device])
    ctx.route("https://script.google.com/**", lambda r: r.abort())      # les tests n'écrivent pas dans le journal réel
    ctx.set_default_timeout(15000)
    page = ctx.new_page()
    page.goto(URL)
    page.wait_for_function("document.getElementById('liste').textContent.includes('arrêts')", timeout=30000)
    data = json.loads((ROOT / "stops.json").read_text(encoding="utf-8"))
    data["generated"] = "2026-12-07"
    data["version"] = "test-maj-" + engine
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (ROOT / "stops.json").write_text(s, encoding="utf-8")
    (ROOT / "stops-meta.json").write_text(json.dumps({"version": data["version"], "generated": "2026-12-07",
                                                      "bytes": len(s.encode()), "count": len(data["stops"])}))
    page.reload()
    try:
        page.wait_for_function("document.getElementById('liste').textContent.includes('07/12/2026')", timeout=30000)
        ok = True
    except Exception:
        ok = False
    check(f"{tag} : nouvelle liste détectée et appliquée", ok, page.inner_text("#liste"))
    browser.close()


if __name__ == "__main__":
    engines = ["chromium", "webkit"] if ENGINES == "tous" else [ENGINES]
    with sync_playwright() as p:
        for engine in engines:
            try:
                run(p, engine)
            except Exception as e:
                check(f"{DEVICES[engine][1]} : exécution du scénario", False, str(e)[:300])
        if "webkit" in engines:
            try:
                run_ios_margin(p)
            except Exception as e:
                check("ios : scénario marge", False, str(e)[:300])
        if ROOT:
            for engine in engines:
                try:
                    run_upgrade(p, engine)
                except Exception as e:
                    check(f"{DEVICES[engine][1]} : scénario mise à jour depuis la V2.2.1", False, str(e)[:300])
            for engine in engines:
                try:
                    run_update(p, engine)
                except Exception as e:
                    check(f"{DEVICES[engine][1]} : scénario mise à jour", False, str(e)[:300])
    ko = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(ko)}/{len(results)} vérifications OK")
    sys.exit(1 if ko else 0)
