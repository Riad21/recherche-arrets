"""
Tests de bout en bout de la V2 (PWA) avec Playwright.
Usage : python tests/test_v2.py <url_v2> <dossier_captures> [chromium|webkit|tous] [dossier_v2_servi]
Vérifie : téléchargement avec progression, recherche nom/code, listes de tournée multiples,
itinéraire (serveur OSRM simulé), écran « tournée en cours » (valider, reprise après
fermeture), hors ligne, marge iOS sous la barre d'état, absence d'emoji, mise à jour de la liste.
Code de sortie 1 en cas d'échec.
"""
import json
import math
import re
import sys
import time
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


def fake_osrm(route):
    """Simule le service « table » d'OSRM (distances routières ≈ vol d'oiseau × 1,4)."""
    path = urlsplit(route.request.url).path
    coords = [tuple(map(float, c.split(","))) for c in path.split("/driving/")[1].split(";")]

    def hav(a, b):
        (lo1, la1), (lo2, la2) = a, b
        dla, dlo = math.radians(la2 - la1), math.radians(lo2 - lo1)
        h = math.sin(dla / 2) ** 2 + math.cos(math.radians(la1)) * math.cos(math.radians(la2)) * math.sin(dlo / 2) ** 2
        return 2 * 6371000 * math.asin(math.sqrt(h))

    dist = [[hav(a, b) * 1.4 for b in coords] for a in coords]
    body = {"code": "Ok", "distances": dist, "durations": [[d / 11 for d in row] for row in dist]}
    route.fulfill(status=200, body=json.dumps(body),
                  headers={"Content-Type": "application/json", "Access-Control-Allow-Origin": "*"})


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
    page.screenshot(path=str(OUT / f"{tag}_1_tournee.png"))

    # 5. Tournée en cours : valider, reprise après fermeture, passer, fin
    page.click("#start-run")
    check(f"{tag} : écran « tournée en cours » ouvert",
          page.is_visible("#run") and "0 / 3" in page.inner_text("#run-count"), page.inner_text("#run-count"))
    page.click("#now-done"); page.wait_for_timeout(150)
    check(f"{tag} : arrêt validé (1 / 3)", "1 / 3" in page.inner_text("#run-count"))
    page.screenshot(path=str(OUT / f"{tag}_2_en_cours.png"))
    page.reload(); page.wait_for_selector("#run:not([hidden])", timeout=20000)
    check(f"{tag} : tournée reprise après fermeture de l'app", "1 / 3" in page.inner_text("#run-count"))
    page.click("#now-skip"); page.click("#now-done"); page.wait_for_timeout(150)
    check(f"{tag} : arrêt passé gardé dans « Ensuite »", "Faire maintenant" in page.inner_text("#run-next"))
    page.click("#run-next [data-redo]"); page.click("#now-done"); page.wait_for_timeout(150)
    check(f"{tag} : tournée terminée", page.is_visible("#run-finish"), page.inner_text("#finish-summary"))
    page.click("#run-close")
    check(f"{tag} : retour à l'onglet Tournées", page.is_visible("#panel-tour"))

    # 6. Hors ligne
    ctx.set_offline(True)
    page.reload(); page.wait_for_selector("#search-input:not([disabled])", timeout=20000)
    page.click("#tab-search")
    search(page, "foux fuveau")
    check(f"{tag} : hors ligne — recherche OK", "Foux" in page.inner_text("#results"))
    check(f"{tag} : hors ligne — listes conservées", page.inner_text("#tour-count") == "3")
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
                    run_update(p, engine)
                except Exception as e:
                    check(f"{DEVICES[engine][1]} : scénario mise à jour", False, str(e)[:300])
    ko = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(ko)}/{len(results)} vérifications OK")
    sys.exit(1 if ko else 0)
