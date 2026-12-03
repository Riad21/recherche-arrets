"""
Tests de bout en bout de la V2 (PWA) avec Playwright.
Usage : python tests/test_v2.py <url_v2> <dossier_captures> [chromium|webkit|tous]
Le serveur doit servir la V2 (index.html, sw.js, stops.json, stops-meta.json).
Vérifie : premier téléchargement avec progression, recherche nom/code, tournée (ajout,
persistance), hors ligne, mise à jour de la liste. Code de sortie 1 en cas d'échec.
"""
import json
import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8768/recherche-arrets/v2/"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/v2_shots")
ENGINES = sys.argv[3] if len(sys.argv) > 3 else "tous"
OUT.mkdir(parents=True, exist_ok=True)

DEVICES = {
    "chromium": ("Pixel 7", "android"),
    "webkit": ("iPhone 15 Pro", "ios"),
}

results = []


def check(name, cond, detail=""):
    results.append({"test": name, "ok": bool(cond), "detail": detail})
    (OUT / "resultats.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(("  ✓ " if cond else "  ✗ ") + name + (f" — {detail}" if detail else ""), flush=True)


def run(p, engine):
    device, tag = DEVICES[engine]
    print(f"== {engine} ({device})", flush=True)
    browser = getattr(p, engine).launch()
    ctx = browser.new_context(**p.devices[device])
    ctx.set_default_timeout(15000)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    # 1. Premier lancement : téléchargement avec progression
    seen = []
    page.goto(URL)
    t0 = time.time()
    while time.time() - t0 < 30:
        if page.is_visible("#dl"):
            seen.append(page.inner_text("#dl-label"))
        if page.is_enabled("#q") and not page.is_visible("#dl"):
            break
        page.wait_for_timeout(150)
    pct = [s for s in seen if "%" in s]
    check(f"{tag} : barre de progression visible pendant le téléchargement", len(pct) > 0, pct[len(pct)//2] if pct else "")
    page.wait_for_function("document.getElementById('liste').textContent.includes('hors ligne')", timeout=20000)
    check(f"{tag} : liste téléchargée et disponible hors ligne", True, page.inner_text("#liste"))
    page.screenshot(path=str(OUT / f"{tag}_1_accueil.png"))

    # 2. Recherche par nom et par code
    page.fill("#q", "moulin des forges"); page.wait_for_timeout(400)
    check(f"{tag} : recherche par nom", "Moulin des Forges" in page.inner_text("#results"))
    page.fill("#q", "23939"); page.wait_for_timeout(400)
    check(f"{tag} : recherche par code", "Cougnaou" in page.inner_text("#results"))

    # 3. Tournée : ajout de 2 quais, onglet, persistance
    page.click(".tour-btn >> nth=0")
    page.fill("#q", "saint marc lambesc"); page.wait_for_timeout(400)
    page.click(".tour-btn >> nth=0")
    check(f"{tag} : compteur tournée = 2", page.inner_text("#tour-count") == "2", page.inner_text("#tour-count"))
    page.click("#tab-tour"); page.wait_for_timeout(200)
    items = page.locator("#tour-list li").count()
    check(f"{tag} : 2 arrêts dans l'onglet Ma tournée", items == 2, str(items))
    page.screenshot(path=str(OUT / f"{tag}_2_tournee.png"))

    # 4. Hors ligne : rechargement, recherche, tournée conservée
    ctx.set_offline(True)
    page.reload(); page.wait_for_selector("#q:not([disabled])", timeout=20000)
    page.fill("#q", "foux fuveau"); page.wait_for_timeout(400)
    check(f"{tag} : hors ligne — recherche OK", "Foux" in page.inner_text("#results"))
    check(f"{tag} : hors ligne — badge affiché", "Hors ligne" in page.inner_text("#status"))
    check(f"{tag} : hors ligne — tournée conservée", page.inner_text("#tour-count") == "2")
    page.screenshot(path=str(OUT / f"{tag}_3_hors_ligne.png"))
    ctx.set_offline(False)

    # 5. En-tête fixe : rien ne passe au-dessus pendant le défilement
    pos = page.evaluate("getComputedStyle(document.getElementById('top')).position")
    check(f"{tag} : en-tête en position fixe", pos == "fixed", pos)

    check(f"{tag} : aucune erreur JavaScript", not errors, "; ".join(errors)[:300])
    browser.close()


def run_update(p, engine, root):
    """Nouvelle liste publiée : l'app la détecte et l'affiche."""
    device, tag = DEVICES[engine]
    browser = getattr(p, engine).launch()
    ctx = browser.new_context(**p.devices[device])
    ctx.set_default_timeout(15000)
    page = ctx.new_page()
    page.goto(URL); page.wait_for_function("document.getElementById('liste').textContent.includes('arrêts')", timeout=30000)
    page.wait_for_timeout(500)
    # publier une « nouvelle » liste
    data = json.loads((root / "stops.json").read_text(encoding="utf-8"))
    data["generated"] = "2026-12-07"; data["version"] = "test-maj"
    s = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    (root / "stops.json").write_text(s, encoding="utf-8")
    (root / "stops-meta.json").write_text(json.dumps({"version": "test-maj", "generated": "2026-12-07", "bytes": len(s.encode()), "count": len(data["stops"])}))
    page.reload()
    try:
        page.wait_for_function("document.getElementById('liste').textContent.includes('07/12/2026')", timeout=30000)
        ok = True
    except Exception:
        ok = False
    check(f"{tag} : nouvelle liste détectée et appliquée", ok, page.inner_text("#liste"))
    browser.close()


if __name__ == "__main__":
    root = Path(sys.argv[4]) if len(sys.argv) > 4 else None
    with sync_playwright() as p:
        for engine in (["chromium", "webkit"] if ENGINES == "tous" else [ENGINES]):
            try:
                run(p, engine)
            except Exception as e:
                check(f"{DEVICES[engine][1]} : exécution du scénario", False, str(e)[:300])
        if root:
            for engine in (["chromium", "webkit"] if ENGINES == "tous" else [ENGINES]):
                try:
                    run_update(p, engine, root)
                except Exception as e:
                    check(f"{DEVICES[engine][1]} : scénario mise à jour", False, str(e)[:300])
    (OUT / "resultats.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    ko = [r for r in results if not r["ok"]]
    print(f"\n{len(results) - len(ko)}/{len(results)} vérifications OK")
    sys.exit(1 if ko else 0)
