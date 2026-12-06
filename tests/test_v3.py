"""
Tests de bout en bout de la V3 (tournées sur plusieurs jours) avec Playwright.
Usage : python tests/test_v3.py <url_v3> <dossier_captures> [chromium|webkit|tous]
Le site doit être servi par tests/server_v3.py (il simule aussi OSRM sous /osrm/, même origine que la page).
Variable facultative CHROME_PATH : Chrome déjà installé (tests locaux sans navigateur Playwright).

Le bon de commande utilisé ici est SYNTHÉTIQUE (noms et codes d'arrêts publics du réseau, prestations
inventées) : aucun vrai bon de commande n'est mis dans le dépôt.
Vérifie : import CSV (formats de coordonnées, positions déduites, alertes), dépôt, horaires, itinéraire
multi-jours (serveur OSRM simulé, matrice par blocs), préparation de la journée, tâches cochées, statuts et
motifs, autres quais + tâche ajoutée, heure de retour estimée, reprise après rechargement, fin de journée et
report, compte rendu CSV, barre d'état iOS (en-tête fixe échantillonné par WebKit), hors ligne, isolement des
données (rien d'écrit pour la V1 / V2), absence d'emoji.
Code de sortie 1 en cas d'échec.
"""
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8769/v3/"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/v3_shots")
ENGINES = sys.argv[3] if len(sys.argv) > 3 else "tous"
CHROME = os.environ.get("CHROME_PATH")
OUT.mkdir(parents=True, exist_ok=True)

DEVICES = {"chromium": ("Pixel 7", "android"), "webkit": ("iPhone 13 Pro", "ios")}
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
results = []

# Prestations inventées ; arrêts publics (codes du réseau) ; cas tordus des vrais bons :
# virgule décimale, X/Y inversés, degrés-minutes-secondes, code absent, code d'une autre commune,
# coordonnées d'un arrêt voisin, ni code ni coordonnées, doublon, ligne sans prestation, ligne TOTAL.
CSV = """Page;Ligne;Code Pégase;Commune;Nom de l'arrêt;Localisation X WGS84;Localisation Y WGS84;Type de Mobilier;1.1 Nettoyage vitre;2.3 Remplacement plexi;4.5 Pose affiche;Observations URBANEO;Observations METROPOLE;Vérification
1;1;31901;ISTRES;Foin de Craux;4,9624676;43,5255385;cirrus;;;1;;affiche manquante;
1;2;21260;MIRAMAS;Palouquin;5,018906;43,582685;poteau;1;;;;;
1;3;40179;ISTRES;Stade Essai;43.4831159;4.986488965;poteau;;2;;;;
1;4;26254;PORT-SAINT-LOUIS;La Tour;;;abri;1;;1;;;
1;5;;MIRAMAS;Stade Méano;;;abri;;;2;;;
1;6;;NULLEPART;Arrêt Imaginaire;;;abri;1;;;;;
1;7;22914;MIRAMAS;Briand Avenir;"5°00'09.1\"\"\";"43°35'11.8\"\"N";abri;;1;;;;
1;8;22426;MARTIGUES;Campéou;43.410475;5.0085117;poteau;1;1;;;;
1;9;;PORT DE BOUC;Campéou;43.4104666;5.0085323;poteau;1;1;;;;
1;10;23611;ISTRES;Jean Moulin;4,9884257;43,5023451;abri;;;;;;
1;11;ZZ999;FOS-SUR-MER;Essai Code Inconnu;4,9434231;43,4555286;abri;2;;;;;
;;;;TOTAL;;;;5;5;5;;;
"""


def check(name, cond, detail=""):
    results.append({"test": name, "ok": bool(cond), "detail": detail})
    (OUT / "resultats.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(("  ✓ " if cond else "  ✗ ") + name + (f" — {detail}" if detail else ""), flush=True)


def osrm_stats(page, reset=False):
    return page.evaluate(f"fetch('/osrm/{'_reset' if reset else '_stats'}', {{cache: 'no-store'}}).then(r => r.json())")


def store(page):
    return page.evaluate("JSON.parse(localStorage.getItem('ra3_tours'))")


def run(p, engine):
    device, tag = DEVICES[engine]
    print(f"== {engine} ({device})", flush=True)
    kw = {"executable_path": CHROME} if (CHROME and engine == "chromium") else {}
    browser = getattr(p, engine).launch(**kw)
    ctx = browser.new_context(**p.devices[device])
    ctx.set_default_timeout(15000)
    ctx.route("**/router.project-osrm.org/**", lambda r: r.abort())          # jamais le serveur public pendant les tests
    ctx.add_init_script("try { localStorage.setItem('ra3_osrm', location.origin + '/osrm'); } catch (e) {}")
    # Horaires identiques tous les jours (0 h – 9 h) : le test ne dépend pas du jour de la semaine
    ctx.add_init_script("""try { if (!localStorage.getItem('ra3_horaires')) localStorage.setItem('ra3_horaires',
        JSON.stringify(Object.fromEntries([0,1,2,3,4,5,6].map(d => [d, {s: '00:00', e: '09:00', p: 0}])))); } catch (e) {}""")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    csv_path = OUT / "bon_synthetique.csv"
    csv_path.write_text(CSV, encoding="utf-8-sig")

    # 1. Premier lancement : liste téléchargée avec progression
    page.goto(URL)
    seen, t0 = [], time.time()
    while time.time() - t0 < 40:
        if page.is_visible("#dl"):
            seen.append(page.inner_text("#dl-label"))
        if page.is_enabled("#search-input") and not page.is_visible("#dl"):
            break
        page.wait_for_timeout(150)
    check(f"{tag} : liste des arrêts téléchargée (progression affichée)", any("%" in s for s in seen) and page.is_enabled("#search-input"))
    page.wait_for_function("document.getElementById('liste').textContent.includes('hors ligne')", timeout=20000)

    # 2. Import du bon de commande
    page.click("#tab-tour")
    page.set_input_files("#import-file", str(csv_path))
    page.wait_for_selector("#dlg-import[open]")
    summary = page.inner_text("#import-summary")
    check(f"{tag} : résumé d'import", "11 lignes" in summary and "arrêt" in summary, summary.replace("\n", " | "))
    page.screenshot(path=str(OUT / f"{engine}_1_import.png"))
    page.click("#dlg-import button.ok")
    page.wait_for_selector("#tour-body:not([hidden])")
    check(f"{tag} : tournée créée, progression 0/11", page.inner_text("#st-lines") == "0/11", page.inner_text("#st-lines"))
    s = store(page)
    t = s["tours"][0]
    L = {l["ref"]: l for l in t["lines"]}
    check(f"{tag} : ligne TOTAL ignorée", len(t["lines"]) == 11)
    flags = lambda ref: " ".join(f["k"] for f in L[ref]["flags"])
    check(f"{tag} : X/Y inversés et virgules décimales", abs(L["p1 l.1"]["lat"] - 43.5255385) < 1e-6 and abs(L["p1 l.3"]["lon"] - 4.986488965) < 1e-6)
    check(f"{tag} : degrés-minutes-secondes convertis", abs(L["p1 l.7"]["lat"] - 43.586611) < 1e-4 and abs(L["p1 l.7"]["lon"] - 5.002528) < 1e-4,
          f'{L["p1 l.7"]["lat"]}, {L["p1 l.7"]["lon"]}')
    check(f"{tag} : coordonnées d'un arrêt voisin → position du réseau (code + nom concordants)", "pos_reseau" in flags("p1 l.2"), flags("p1 l.2"))
    check(f"{tag} : code d'un arrêt d'une autre commune → feuille gardée + alerte", "code_loin" in flags("p1 l.3"), flags("p1 l.3"))
    check(f"{tag} : sans coordonnées → position du quai par le code", "pos_code" in flags("p1 l.4") and L["p1 l.4"]["lat"], flags("p1 l.4"))
    check(f"{tag} : ni code ni coordonnées → position par le nom", "pos_nom" in flags("p1 l.5") and L["p1 l.5"]["lat"], flags("p1 l.5"))
    check(f"{tag} : position introuvable signalée", "sans_pos" in flags("p1 l.6") and L["p1 l.6"]["lat"] is None)
    check(f"{tag} : doublon possible signalé", "doublon" in flags("p1 l.8") and "doublon" in flags("p1 l.9"))
    check(f"{tag} : ligne sans prestation signalée", "vide" in flags("p1 l.10"))
    check(f"{tag} : code absent du réseau signalé", "code_absent" in flags("p1 l.11"))
    sites = {x["id"]: x for x in t["sites"]}
    check(f"{tag} : lignes d'un même endroit regroupées en un arrêt", L["p1 l.8"]["site"] == L["p1 l.9"]["site"], f'{len(sites)} arrêts')
    page.click("#warn-sum")
    check(f"{tag} : liste « À vérifier » affichée", page.locator("#warn-list .warn-item").count() >= 8)
    page.screenshot(path=str(OUT / f"{engine}_2_tournee.png"), full_page=True)

    # 3. Barre d'état iOS : pas de « black-translucent », en-tête fixe pleine largeur et opaque au point testé par WebKit
    hdr = page.evaluate("""() => {
        const el = document.elementFromPoint(innerWidth / 2, 4);
        let n = el; while (n && !['fixed', 'sticky'].includes(getComputedStyle(n).position)) n = n.parentElement;
        const bg = n ? getComputedStyle(n).backgroundColor : '';
        const a = bg.startsWith('rgba') ? parseFloat(bg.split(',')[3]) : 1;
        return { meta: !!document.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]'), id: n ? n.id : null,
                 wide: n ? n.getBoundingClientRect().width / innerWidth : 0, alpha: a, bg };
    }""")
    check(f"{tag} : haut d'écran iOS (barre d'état remplie par l'en-tête)", not hdr["meta"] and hdr["id"] == "top" and hdr["wide"] >= 0.9 and hdr["alpha"] >= 0.75, json.dumps(hdr))

    # 4. Dépôt (celui d'Urbanéo par défaut), horaires, temps par arrêt
    check(f"{tag} : dépôt Urbanéo par défaut", "La Seyne" in page.inner_text("#depot-label"), page.inner_text("#depot-label"))
    page.click("#depot-edit")
    page.fill("#depot-name", "Dépôt test")
    page.fill("#depot-coords", "43.1000, 5.8830")
    page.click("#dlg-depot button.ok")
    page.wait_for_function("document.getElementById('depot-label').textContent === 'Dépôt test'", timeout=5000)
    check(f"{tag} : dépôt enregistré", page.inner_text("#depot-label") == "Dépôt test")
    page.click("#hours-edit")
    page.wait_for_selector("#dlg-hours[open]")
    check(f"{tag} : horaires modifiables (lundi à samedi)", page.locator("#hours-body tr").count() == 6)
    page.click("#dlg-hours button.ok")
    page.wait_for_function("document.getElementById('hours-label').textContent.includes('0 h–9 h')", timeout=5000)
    page.fill("#stop-min", "20")
    page.press("#stop-min", "Tab")

    # 5. Itinéraire de toute la tournée
    osrm_stats(page, reset=True)
    page.click("#plan-btn")
    page.wait_for_function("""() => Object.keys(localStorage).some(k => k.startsWith('ra3_mx_'))
        && document.getElementById('plan-progress').hidden
        && !document.getElementById('plan-result').textContent.includes("vol d'oiseau")""", timeout=30000)
    res = page.inner_text("#plan-result")
    m = re.search(r"≈ (\d+) journée", res)
    check(f"{tag} : tournée découpée en plusieurs journées", m and int(m.group(1)) >= 2, res.split("\n")[0])
    st = osrm_stats(page)
    check(f"{tag} : temps de trajet par la route (OSRM)", st["count"] >= 1 and "vol d'oiseau" not in res, f"{st['count']} requête(s)")

    # 6. Matrice par blocs au-delà de 100 points (limite du serveur OSRM)
    osrm_stats(page, reset=True)
    dims = page.evaluate("""async () => {
        OSRM_GAP = 0;
        const pts = Array.from({length: 130}, (_, i) => ({lat: 43.2 + (i % 13) * 0.01, lon: 5.3 + Math.floor(i / 13) * 0.01}));
        const m = await fetchMatrix(pts);
        OSRM_GAP = 1100;
        return [m.dur.length, m.dur[0].length, m.approx, m.dur[5][120] > 0];
    }""")
    st = osrm_stats(page)
    check(f"{tag} : matrice 130 × 130 calculée par blocs", dims[:2] == [130, 130] and not dims[2] and dims[3] and st["count"] == 9 and st["max"] <= 100,
          f"{st['count']} requêtes, {st['max']} points max par requête")

    # 7. Préparer la journée : proposition puis choix
    page.click("#prep-btn")
    page.wait_for_selector("#prep-card:not([hidden])")
    check(f"{tag} : journée proposée datée, avec ses horaires", "Journée proposée :" in page.inner_text("#prep-title") and page.input_value("#prep-end") == "09:00",
          page.inner_text("#prep-title"))
    before_end = page.inner_text("#prep-estimate")
    page.fill("#prep-end", "08:00")
    page.press("#prep-end", "Tab")
    page.wait_for_function(f"document.getElementById('prep-estimate').textContent !== {json.dumps(before_end)}", timeout=5000)
    check(f"{tag} : heure de retour du jour modifiable (proposition recalculée)", "8 h" in page.inner_text("#prep-estimate"), page.inner_text("#prep-estimate")[:120])
    page.fill("#prep-end", "09:00")
    page.press("#prep-end", "Tab")
    page.wait_for_timeout(200)
    n_on = page.locator("#prep-list input:checked").count()
    n_all = page.locator("#prep-list input").count()
    check(f"{tag} : journée proposée (part de la tournée)", 1 <= n_on < n_all, f"{n_on} cochés sur {n_all}")
    before = page.inner_text("#prep-estimate")
    pid = page.locator("#prep-list input:not(:checked)").first.get_attribute("data-prep")
    page.locator(f'#prep-list input[data-prep="{pid}"]').check()      # la liste se réordonne : viser l'arrêt par son identifiant
    after = page.inner_text("#prep-estimate")
    check(f"{tag} : estimation mise à jour quand on coche", before != after and page.locator("#prep-list input:checked").count() == n_on + 1)
    # s'assurer que Foin de Crau (autres quais) fait partie de la journée
    foin = next(x for x in t["sites"] if "Foin" in x["name"])
    box = page.locator(f'#prep-list input[data-prep="{foin["id"]}"]')
    if not box.is_checked():
        box.check()
    page.screenshot(path=str(OUT / f"{engine}_3_preparation.png"), full_page=True)
    n_day = page.locator("#prep-list input:checked").count()
    page.click("#start-day")
    page.wait_for_selector("#run:not([hidden])")
    check(f"{tag} : journée démarrée", page.inner_text("#now-name") != "" and f"0 / {n_day} arrêts" in page.inner_text("#run-count"),
          page.inner_text("#run-count"))
    check(f"{tag} : heure de retour au dépôt estimée", "Retour au dépôt estimé vers" in page.inner_text("#run-eta") and "fin prévue 9 h" in page.inner_text("#run-eta"),
          page.inner_text("#run-eta"))

    # 8. Autres quais (Foin de Crau 31901 → 31902) + tâche ajoutée sur place
    if "Foin" not in page.inner_text("#now-name"):
        page.locator(f'#run-next li[data-site="{foin["id"]}"] button[data-now]').click()
    page.wait_for_function("document.getElementById('now-name').textContent.includes('Foin')")
    page.wait_for_function("document.getElementById('now-sisters').textContent.includes('quai')", timeout=20000)
    sis = page.inner_text("#now-sisters")
    check(f"{tag} : autre quai proposé (31902)", "31902" in sis, sis.replace("\n", " | ")[:120])
    n_cards = page.locator("#now-lines .line-card").count()
    page.locator("#now-sisters button[data-sister]").first.click()
    page.wait_for_selector("#dlg-task[open]")
    page.select_option("#task-presta", index=1)
    page.fill("#task-qty", "2")
    page.click("#dlg-task button.ok")
    page.wait_for_function(f"document.querySelectorAll('#now-lines .line-card').length === {n_cards + 1}")
    added = page.locator("#now-lines .line-card").last
    check(f"{tag} : tâche ajoutée sur l'autre quai (2 cases à cocher)", "ajoutée sur place" in added.inner_text() and added.locator("input[data-u]").count() == 2)
    page.screenshot(path=str(OUT / f"{engine}_4_autres_quais.png"), full_page=True)

    # 9. Tâches cochées et statuts : arrêt validé quand chaque ligne a un statut
    cards = page.locator("#now-lines .line-card")
    first = cards.first
    boxes = first.locator("input[data-u]")
    for i in range(boxes.count()):
        boxes.nth(i).check()
    check(f"{tag} : toutes les cases cochées → statut « Fait » automatique", first.locator('input[data-st][value="fait"]').is_checked())
    check(f"{tag} : arrêt pas encore validable (ligne sans statut)", not page.is_enabled("#now-done"))
    for i in range(1, cards.count()):
        c = cards.nth(i)
        c.locator('label:has(input[data-st][value="non_fait"])').click()
        c.locator('label:has(input[data-motif][value="piece"])').click()
        c.locator("textarea").fill("pièce à commander")
    check(f"{tag} : bouton « Arrêt terminé » actif quand chaque ligne a un statut", page.is_enabled("#now-done"))
    page.screenshot(path=str(OUT / f"{engine}_5_arret.png"), full_page=True)
    page.click("#now-done")
    page.wait_for_function("!document.getElementById('now-name').textContent.includes('Foin') || document.getElementById('run-current').hidden")
    check(f"{tag} : arrêt validé, passage au suivant", f"1 / {n_day} arrêts" in page.inner_text("#run-count"), page.inner_text("#run-count"))

    # 10. Reprise après fermeture : la journée en cours rouvre directement, statuts gardés
    page.reload()
    page.wait_for_selector("#run:not([hidden])")
    s = store(page)
    lines = s["tours"][0]["lines"]
    nf = [l for l in lines if l["status"] == "non_fait"]
    check(f"{tag} : journée reprise après rechargement", f"1 / {n_day} arrêts" in page.inner_text("#run-count"))
    check(f"{tag} : statut, motif et commentaire enregistrés", nf and nf[0]["motif"] == "piece" and nf[0]["comment"] == "pièce à commander")

    # 11. Passer un arrêt, puis fin de journée : le reste est reporté
    name2 = page.inner_text("#now-name")
    page.click("#now-skip")
    page.wait_for_timeout(200)
    check(f"{tag} : arrêt passé remis en fin de journée", page.inner_text("#now-name") != name2 or n_day == 2)
    page.click("#end-day")
    page.wait_for_selector("#dlg-endday[open]")
    page.click('#dlg-endday button[value="end"]')
    page.wait_for_function("document.getElementById('finish-title').textContent.includes('terminée')")
    check(f"{tag} : écran de fin avec retour au dépôt", page.locator("#depot-actions a.gm").count() == 1)
    page.screenshot(path=str(OUT / f"{engine}_6_fin.png"), full_page=True)
    # 12. Compte rendu CSV (sur iPhone : feuille de partage ; ici : téléchargement)
    page.evaluate("Object.defineProperty(Navigator.prototype, 'canShare', { value: undefined, configurable: true })")
    with page.expect_download() as dl:
        page.click("#depot-actions [data-export]")
    rep_path = OUT / f"{engine}_compte_rendu.csv"
    dl.value.save_as(str(rep_path))
    rows = [r.split(";") for r in rep_path.read_text(encoding="utf-8-sig").splitlines()]
    head_r = rows[0]
    ist, imo = head_r.index("Statut"), head_r.index("Motif")
    data_r = rows[1:-1]
    faits = [r for r in data_r if r[ist] == "Fait"]
    nf = [r for r in data_r if r[ist] == "Non fait"]
    check(f"{tag} : compte rendu CSV (12 lignes, statuts, motif, total)", len(data_r) == 12 and rows[-1][4] == "TOTAL fait" and len(faits) == 1
          and nf and nf[0][imo] == "Pièce manquante" and any(r[head_r.index("Ligne ajoutée")] == "oui (sur place)" for r in data_r),
          f"{len(data_r)} lignes, {len(faits)} fait(s), {len(nf)} non fait(s)")
    page.click("#depot-actions [data-back]")
    page.wait_for_selector("#panel-tour:not([hidden])")
    check(f"{tag} : progression de la tournée mise à jour", page.inner_text("#st-lines") == "2/12", page.inner_text("#st-lines"))
    check(f"{tag} : ligne « non faite » dans « À reprendre »", page.inner_text("#st-redo") == "1", page.inner_text("#st-redo"))
    check(f"{tag} : journée 1 enregistrée", "J1" in page.text_content("#days-list"))
    page.click("#prep-btn")
    page.wait_for_selector("#prep-card:not([hidden])")
    s = store(page)
    t = s["tours"][0]
    done_ids = {x["id"] for x in t["sites"] if x["done"]}
    prop = page.eval_on_selector_all("#prep-list input", "els => els.map(e => e.dataset.prep)")
    check(f"{tag} : journée suivante sans les arrêts déjà faits", done_ids and not (done_ids & set(prop)), f"{len(done_ids)} faits")

    # 13. Isolement : rien d'écrit pour la V1 / V2
    keys = page.evaluate("Object.keys(localStorage)")
    caches = page.evaluate("caches.keys()")
    check(f"{tag} : clés de stockage propres à la V3", all(k.startswith("ra3_") for k in keys) and "ra_tournees_v2" not in keys, ", ".join(keys))
    check(f"{tag} : caches propres à la V3", all(c.startswith("arrets-v3-") for c in caches), ", ".join(caches))

    # 14. Hors ligne : l'application et la tournée s'ouvrent
    ctx.set_offline(True)
    page.reload()
    page.wait_for_selector("#panel-tour:not([hidden])", timeout=20000)
    page.wait_for_function("document.getElementById('search-input').disabled === false", timeout=20000)
    check(f"{tag} : hors ligne, tournée et liste disponibles", page.inner_text("#tour-title") != "" and page.inner_text("#st-lines").endswith("/12"),
          page.inner_text("#st-lines"))
    ctx.set_offline(False)

    body = page.inner_text("body")
    check(f"{tag} : aucun emoji dans l'interface", not EMOJI.search(body))
    check(f"{tag} : aucune erreur JavaScript", not errors, " | ".join(errors[:3]))
    browser.close()


with sync_playwright() as p:
    engines = ["chromium", "webkit"] if ENGINES == "tous" else [ENGINES]
    for e in engines:
        try:
            run(p, e)
        except Exception as ex:
            check(f"{e} : test interrompu", False, str(ex)[:300])

ok = sum(r["ok"] for r in results)
print(f"\n{ok}/{len(results)} vérifications réussies", flush=True)
sys.exit(0 if ok == len(results) else 1)
