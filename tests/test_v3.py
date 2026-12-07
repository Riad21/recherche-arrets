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
V3.3 : journées remplies dans l'ordre, « Commencer par » une ville (gardé après rechargement), cartes (Leaflet
chargé à la demande, tuiles et trajets servis par tests/server_v3.py, plein écran, carte du bon par journée),
champs d'heure sans chevauchement, « Premier arrêt » dans « Modifier la journée », carte hors ligne.
V3.4 : « Travaux du bon » (totaux par prestation, vitres additionnées, reste à faire, carte d'une prestation),
contrôle de la ligne TOTAL, remarques regroupées, coût du choix de ville, « Auto » qui essaie chaque ville de départ.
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
    ctx.add_init_script("try { localStorage.setItem('ra3_osrm', location.origin + '/osrm'); "
                        "localStorage.setItem('ra3_tuiles', location.origin + '/tiles/{z}/{x}/{y}.png'); } catch (e) {}")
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

    # 2. Import du bon de commande : l'app ouvre directement la journée proposée
    page.set_input_files("#import-file", str(csv_path))
    page.wait_for_selector("#dlg-import[open]")
    summary = page.inner_text("#import-summary")
    check(f"{tag} : résumé d'import", "11 lignes" in summary and "arrêt" in summary, summary.replace("\n", " | "))
    check(f"{tag} : import : gros postes et écart avec la ligne TOTAL", "Travaux : Nettoyage vitre 7 · Remplacement plexi 5 · Pose affiche 4" in summary
          and "1.1 Nettoyage vitre : 5 annoncés, 7 sur les lignes" in summary and "4.5 Pose affiche : 5 annoncés, 4 sur les lignes" in summary)
    page.screenshot(path=str(OUT / f"{engine}_1_import.png"))
    page.click("#dlg-import button.ok")
    page.wait_for_selector("#today-card:not([hidden])")
    check(f"{tag} : après l'import, écran « Aujourd'hui » prêt", page.locator("#today-list li").count() >= 1 and page.is_visible("#today-start"))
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
    check(f"{tag} : lignes d'un même endroit regroupées en un arrêt", L["p1 l.8"]["site"] == L["p1 l.9"]["site"], f'{len(t["sites"])} arrêts')
    page.click("#tab-tour")
    page.wait_for_selector("#tour-body:not([hidden])")
    check(f"{tag} : onglet Bon, progression 0/11", page.inner_text("#st-lines") == "0/11", page.inner_text("#st-lines"))
    page.click("#warn-sum")
    check(f"{tag} : liste « À vérifier » affichée", page.locator("#warn-list .warn-item").count() >= 8)
    page.screenshot(path=str(OUT / f"{engine}_2_bon.png"), full_page=True)

    # 2c. Travaux du bon : quantités par prestation, remarques, carte d'une prestation
    page.click("#works-box summary")
    wk = page.evaluate("""() => ({ titre: document.getElementById('works-title').textContent, tete: document.getElementById('works-head').textContent,
        lignes: [...document.querySelectorAll('#works-list .work-row')].map(b => b.innerText.replace(/\\s+/g, ' ').trim()),
        texte: document.getElementById('works-list').textContent })""")
    check(f"{tag} : « Travaux du bon » : total de chaque prestation", wk["titre"] == "Travaux du bon (16 unités)"
          and wk["tete"] == "Nettoyage vitre 7 · Remplacement plexi 5 · Pose affiche 4"
          and [x.split(" · ")[0] for x in wk["lignes"][:3]] == ["Nettoyage vitre 1.1", "Remplacement plexi 2.3", "Pose affiche 4.5"], " | ".join(wk["lignes"]))
    check(f"{tag} : remarques de la feuille et écart TOTAL dans la carte", "affiche manquante" in wk["texte"] and "1.1 Nettoyage vitre : 5 annoncés, 7 sur les lignes" in wk["texte"])
    grp = page.evaluate("""() => {
        const L = (label, qty, site) => ({ site, tasks: [{ c: "7.1", label, qty, done: Array(qty).fill(false) }] });
        const g = workRows([L("AB vitre de fond pleine", 3, "a"), L("AB vitre retour", 1, "b"), L("Plexi poteau", 2, "c"),
                            L("Pose de sérigraphies", 4, "d"), L("Changement connecteurs spécifique Nem Flex led 3", 1, "e")]);
        return { abris: g.get("Abris").map(r => `${r.label} ${r.qty} ${r.detail || ""}`.trim()), poteaux: g.get("Poteaux").map(r => r.label),
                 seri: g.get("Sérigraphies").map(r => r.label), autres: g.get("Autres").map(r => r.label),
                 court: shortLabel("Changement de la tête entière sur poteau (500*500)", "Poteaux"), ch: workGroup("AB fond de CH PVC"),
                 hut: workGroup("Changement vitre face arrière ou latérale HUT") };
    }""")
    check(f"{tag} : rangement poteaux / abris / sérigraphies, vitres additionnées", grp == {"abris": ["Vitres 4 Fond pleine 3 · Retour 1"], "poteaux": ["Plexi poteau"],
          "seri": ["Pose de sérigraphies"], "autres": ["Changement connecteurs spécifique Nem Flex led 3"], "court": "Tête entière", "ch": "Abris", "hut": "Abris"}, json.dumps(grp, ensure_ascii=False))
    want = page.evaluate("""() => { const w = WORKS.find(x => x.label === 'Remplacement plexi'), byId = new Map(curTour().sites.map(s => [s.id, s]));
        return [...w.sites].filter(([id, n]) => n > 0 && byId.get(id) && byId.get(id).lat != null && !byId.get(id).done).map(([, n]) => String(n)).sort(); }""")
    page.locator("#works-list .work-row", has_text="Remplacement plexi").click()
    page.wait_for_selector("#dlg-map[open]")
    page.wait_for_function(f"document.querySelectorAll('#map-full .map-pin').length === {len(want)}", timeout=10000)
    got = sorted(page.eval_on_selector_all("#map-full .map-pin", "els => els.map(e => e.textContent)"))
    check(f"{tag} : toucher une prestation : ses arrêts sur la carte (chiffre = quantité)", got == want and page.inner_text("#dlg-map-title") == "Remplacement plexi",
          f"{len(got)} arrêts · {' '.join(got)}")
    page.screenshot(path=str(OUT / f"{engine}_2c_travaux_carte.png"))
    page.click("#map-close")
    page.wait_for_function("!document.getElementById('dlg-map').open")
    page.locator("#works-box").screenshot(path=str(OUT / f"{engine}_2c_travaux.png"))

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

    # 4. Réglages rangés : dépôt Urbanéo par défaut, horaires, temps par arrêt
    check(f"{tag} : réglages repliés par défaut", not page.is_visible("#depot-edit"))
    page.click("#settings-sum")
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

    # 5. Temps de trajet calculés tout seuls (pas de bouton à toucher)
    page.wait_for_function("() => !MX_BUSY && !matrixMissing(curTour()) && !getMX(curTour()).approx", timeout=30000)
    page.wait_for_timeout(300)
    res = page.inner_text("#plan-result")
    m = re.search(r"≈ (\d+) journée", res)
    st = osrm_stats(page)
    check(f"{tag} : calendrier sur plusieurs journées", m and int(m.group(1)) >= 2, res.split("\n")[0])
    check(f"{tag} : temps de trajet par la route calculés automatiquement", st["count"] >= 1 and "estimés" not in res, f"{st['count']} requête(s)")
    plan_ok = "(() => { const p = currentPlan(curTour()); return document.querySelectorAll('#plan-map .map-pin').length === p.days[0].length; })()"
    page.wait_for_function(plan_ok, timeout=20000)
    pm = page.evaluate("""() => { const t = curTour(), p = currentPlan(t);
        return { j1: p.days[0].length, j2: (p.days[1] || []).length, reste: plannable(t).length,
                 numeros: document.querySelectorAll('#plan-map .map-pin').length, gris: document.querySelectorAll('#plan-map .map-dot').length }; }""")
    check(f"{tag} : carte du bon : J1 numérotée, autres arrêts en gris", pm["numeros"] == pm["j1"] and pm["gris"] == pm["reste"] - pm["j1"], json.dumps(pm))
    page.click('.day-btn[data-day="1"]')
    page.wait_for_function(f"document.querySelectorAll('#plan-map .map-pin').length === {pm['j2']}", timeout=5000)
    check(f"{tag} : toucher une journée la met en avant sur la carte", page.get_attribute('.day-btn[data-day="1"]', "aria-pressed") == "true")
    page.screenshot(path=str(OUT / f"{engine}_2b_carte_bon.png"), full_page=True)
    page.click('.day-btn[data-day="0"]')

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

    # 7. Aujourd'hui : proposition, modification, premier arrêt choisi
    page.click("#tab-today")
    page.wait_for_selector("#today-card:not([hidden])")
    n_rest = page.evaluate("plannable(curTour()).length")
    n_today = page.locator("#today-list li").count()
    check(f"{tag} : journée proposée (part du bon)", 1 <= n_today < n_rest and "retour au dépôt vers" in page.inner_text("#today-times"),
          f"{n_today} arrêts sur {n_rest} · {page.inner_text('#today-times')}")
    split = page.evaluate("""() => {
        // dépôt, a, b, c, d, dépôt (budget 100) : couper après b coûte le moins de route, mais la journée 1 peut prendre a, b et c
        const D = { Da: 10, Db: 10, Dc: 40, Dd: 40, ab: 10, ac: 45, ad: 50, bc: 40, bd: 45, cd: 10 }, n = ["D", "a", "b", "c", "d", "D"];
        const m = n.map(x => n.map(y => x === y ? 0 : (D[x + y] ?? D[y + x])));
        return splitDays([1, 2, 3, 4], m, [100, 100], 0).map(d => d.length);
    }""")
    check(f"{tag} : journées remplies dans l'ordre (cas qui donnait une 1re journée presque vide)", split == [3, 1], str(split))
    full = page.evaluate("""() => {
        const t = curTour(), p = computePlan(t), byId = new Map(t.sites.map(s => [s.id, s])), svc = t.cfg.stopMin * 60, dep = getDepot();
        const cost = ids => { const pts = [dep, ...ids.map(id => byId.get(id)), dep], { dur } = costMatrix(t, pts);
            let c = ids.length * svc; for (let k = 0; k + 1 < pts.length; k++) c += dur[k][k + 1]; return c; };
        return { jours: p.days.map(d => d.length), plein: p.days.slice(0, -1).every((d, i) => cost([...d, p.days[i + 1][0]]) > p.budgets[i]) };
    }""")
    check(f"{tag} : chaque journée prend le plus d'arrêts possible", full["plein"] and len(full["jours"]) >= 2, str(full["jours"]))
    ms = page.evaluate("""() => { const t = curTour(), a = computePlan(t, 0, null);
        return [...cityCounts(t).keys()].every(c => { const p = computePlan(t, 0, c); return a.days.length < p.days.length || (a.days.length === p.days.length && a.drive <= p.drive + 1); }); }""")
    check(f"{tag} : « Auto » essaie chaque ville de départ et garde la plus courte", ms)

    # 7b. « Commencer par » une ville : ses arrêts passent en premier dans tout le bon, choix gardé
    chips = page.eval_on_selector_all("#city-row .chip", "els => els.map(e => e.dataset.city)")
    check(f"{tag} : « Commencer par » : Auto + les villes du bon", chips[:1] == [""] and {"Miramas", "Istres"} <= set(chips), ", ".join(chips))
    page.click("#city-row [data-city='Miramas']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"Miramas\"]').getAttribute('aria-pressed') === 'true'")
    page.wait_for_timeout(200)
    oc = page.evaluate("""() => { const t = curTour(), p = computePlan(t), byId = new Map(t.sites.map(s => [s.id, s]));
        return { bon: p.order.map(id => cityOf(byId.get(id))), jour: [...document.querySelectorAll('#today-list li')].map(li => cityOf(byId.get(li.dataset.site))) }; }""")
    k = oc["bon"].count("Miramas")
    check(f"{tag} : Miramas choisi : ses arrêts passent en premier (bon et journée)", k >= 2 and oc["bon"][:k] == ["Miramas"] * k and oc["jour"][:k] == ["Miramas"] * k,
          " > ".join(oc["jour"]))
    cost = page.inner_text("#city-cost")
    check(f"{tag} : coût du choix affiché (jours et route, par rapport à Auto)", cost.startswith("Miramas d'abord :") and "sur tout le bon (par rapport à Auto)." in cost, cost)
    page.screenshot(path=str(OUT / f"{engine}_3a_ville.png"), full_page=True)
    page.reload()
    page.wait_for_selector("#today-card:not([hidden])")
    check(f"{tag} : choix de la ville gardé après rechargement", page.get_attribute("#city-row [data-city='Miramas']", "aria-pressed") == "true"
          and store(page)["tours"][0]["cfg"].get("startCity") == "Miramas")
    page.click("#city-row [data-city='']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"\"]').getAttribute('aria-pressed') === 'true'")
    check(f"{tag} : « Auto » rétablit l'ordre automatique", "startCity" not in store(page)["tours"][0]["cfg"])

    # 7c. Carte du jour : aperçu (arrêts numérotés, dépôt, trajet par la route), plein écran avec les tâches
    n_list = page.locator("#today-list li").count()
    page.wait_for_function("document.querySelectorAll('#today-map .map-pin').length === document.querySelectorAll('#today-list li').length", timeout=20000)
    page.wait_for_function("!!document.querySelector('#today-map path.map-route:not(.est)')", timeout=20000)
    st = osrm_stats(page)
    check(f"{tag} : carte du jour : arrêts numérotés, dépôt, trajet par la route, fond de carte",
          page.locator("#today-map .map-depot").count() == 1 and st["route"] >= 1 and st["tiles"] >= 1 and page.evaluate("L.version") == "1.9.4",
          f"{n_list} arrêts, {st['route']} trajet(s), {st['tiles']} tuile(s)")
    page.click("#today-map-box .map-open")
    page.wait_for_selector("#dlg-map[open]")
    page.wait_for_function(f"document.querySelectorAll('#map-full .map-pin').length === {n_list}", timeout=10000)
    name1 = page.evaluate("siteById(curTour(), document.querySelector('#today-list li').dataset.site).name")
    page.locator("#map-full .map-pin").first.click()
    page.wait_for_selector("#map-full .leaflet-popup-content")
    pop = page.inner_text("#map-full .leaflet-popup-content")
    page.screenshot(path=str(OUT / f"{engine}_3b_carte_plein_ecran.png"))
    check(f"{tag} : carte en plein écran (arrêt touché → nom et tâches)", pop.startswith("1. " + name1), pop.replace("\n", " | "))
    page.click("#map-close")
    page.wait_for_function("!document.getElementById('dlg-map').open")

    foin = next(x for x in t["sites"] if "Foin" in x["name"])
    page.click("#today-edit")
    page.wait_for_selector("#today-editor:not([hidden])")
    boxes = page.evaluate("['prep-start', 'prep-end', 'prep-pause'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return [r.left, r.right, r.height]; })")
    check(f"{tag} : champs d'heure côte à côte, sans chevauchement", boxes[0][1] <= boxes[1][0] + 0.5 and boxes[1][1] <= boxes[2][0] + 0.5
          and abs(boxes[0][2] - boxes[2][2]) < 1, json.dumps([[round(v) for v in b] for b in boxes]))
    before_est = page.inner_text("#edit-estimate")
    page.fill("#prep-end", "08:00")
    page.press("#prep-end", "Tab")
    page.wait_for_function(f"document.getElementById('edit-estimate').textContent !== {json.dumps(before_est)}", timeout=5000)
    check(f"{tag} : heure de retour du jour modifiable", "8 h" in page.inner_text("#edit-estimate"), page.inner_text("#edit-estimate"))
    page.fill("#prep-end", "09:00")
    page.press("#prep-end", "Tab")
    page.wait_for_timeout(200)
    if not page.locator(f'#edit-list li[data-site="{foin["id"]}"]').count():
        if page.is_visible("#edit-more"):
            page.click("#edit-more")
        page.locator(f'#edit-add li[data-site="{foin["id"]}"] [data-add]').click()
    k = page.locator("#edit-list li").count()
    other = page.eval_on_selector_all("#edit-list li", "els => els.map(e => e.dataset.site)")
    other = [x for x in other if x != foin["id"]]
    if k >= 3:
        page.locator(f'#edit-list li[data-site="{other[-1]}"] [data-rm]').click()
        page.wait_for_function(f"document.querySelectorAll('#edit-list li').length === {k - 1}", timeout=5000)
    check(f"{tag} : arrêts du jour ajoutés / retirés à la main", page.locator(f'#edit-list li[data-site="{foin["id"]}"]').count() == 1 and page.is_visible("#edit-reset"))
    page.select_option("#today-first", foin["id"])                         # « Premier arrêt » : rangé dans « Modifier la journée »
    page.wait_for_function(f"document.querySelector('#edit-list li')?.dataset.site === {json.dumps(foin['id'])}", timeout=5000)
    page.screenshot(path=str(OUT / f"{engine}_3_modifier.png"), full_page=True)
    page.click("#edit-done")
    page.wait_for_selector("#today-card:not([hidden])")
    page.wait_for_function(f"document.querySelector('#today-list li')?.dataset.site === {json.dumps(foin['id'])}", timeout=5000)
    check(f"{tag} : premier arrêt choisi par le technicien", page.locator("#today-list li.first").count() == 1 and page.locator("#today-card #today-first").count() == 0)
    n_day = page.locator("#today-list li").count()
    page.screenshot(path=str(OUT / f"{engine}_4_aujourdhui.png"), full_page=True)
    page.click("#today-start")
    page.wait_for_selector("#run:not([hidden])")
    check(f"{tag} : journée commencée par l'arrêt choisi", "Foin" in page.inner_text("#now-name") and f"0 / {n_day} arrêts" in page.inner_text("#run-count"),
          page.inner_text("#now-name") + " · " + page.inner_text("#run-count"))
    check(f"{tag} : heure de retour au dépôt estimée", "Retour au dépôt estimé vers" in page.inner_text("#run-eta") and "fin prévue 9 h" in page.inner_text("#run-eta"),
          page.inner_text("#run-eta"))

    # 8. Autre quai (Foin de Crau 31901 → 31902) + tâche ajoutée sur place
    page.wait_for_function("document.getElementById('now-sisters').textContent.includes('Autre quai')", timeout=20000)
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
    check(f"{tag} : tâche ajoutée sur l'autre quai (2 cases à cocher)", "ajouté sur place" in added.inner_text() and added.locator("input[data-u]").count() == 2)

    # 9. Validation par exception : on coche, « Terminé », et on ne demande que ce qui bloque
    first = page.locator("#now-lines .line-card").first
    boxes = first.locator("input[data-u], input[data-chk]")
    for i in range(boxes.count()):
        boxes.nth(i).check()
    check(f"{tag} : pas de choix de statut à faire sur l'écran d'arrêt", page.locator("#now-lines input[type=radio]").count() == 0)
    page.screenshot(path=str(OUT / f"{engine}_5_arret.png"), full_page=True)
    page.click("#now-done")
    page.wait_for_selector("#dlg-block[open]")
    check(f"{tag} : « Qu'est-ce qui bloque ? » pour le seul mobilier incomplet", page.locator("#block-list .block-item").count() == 1)
    page.click("#dlg-block button.ok")
    page.wait_for_timeout(200)
    check(f"{tag} : motif obligatoire", page.is_visible("#block-err") and page.locator("#dlg-block[open]").count() == 1)
    page.screenshot(path=str(OUT / f"{engine}_6_bloque.png"))
    item = page.locator("#block-list .block-item").first
    item.locator('label:has(input[value="piece"])').click()
    item.locator("textarea").fill("pièce à commander")
    page.click("#dlg-block button.ok")
    page.wait_for_function(f"document.getElementById('run-count').textContent.includes('1 / {n_day}')", timeout=5000)
    s = store(page)
    lines = s["tours"][0]["lines"]
    nf = [l for l in lines if l["status"] == "non_fait"]
    faits = [l for l in lines if l["status"] == "fait"]
    check(f"{tag} : statuts déduits (fait / non fait + motif + commentaire)", len(faits) == 1 and nf and nf[0]["motif"] == "piece" and nf[0]["comment"] == "pièce à commander",
          f"{len(faits)} fait, {len(nf)} non fait")
    extra_done = 0
    if n_day >= 3:
        cur_name = page.inner_text("#now-name")
        bx = page.locator("#now-lines input[data-u], #now-lines input[data-chk]")
        for i in range(bx.count()):
            bx.nth(i).check()
        page.click("#now-done")
        page.wait_for_function(f"document.getElementById('run-count').textContent.includes('2 / {n_day}')", timeout=5000)
        check(f"{tag} : tout coché → arrêt validé sans question", page.locator("#dlg-block[open]").count() == 0, cur_name)
        extra_done = 1

    # 10. Reprise après fermeture
    page.reload()
    page.wait_for_selector("#run:not([hidden])")
    check(f"{tag} : journée reprise après rechargement", f"{1 + extra_done} / {n_day} arrêts" in page.inner_text("#run-count"))

    # 11. « Maintenant » sur un arrêt plus loin dans la liste, passer, fin de journée
    nxt = page.eval_on_selector_all("#run-next li[data-site]", "els => els.map(e => e.dataset.site)")
    if len(nxt) >= 2:
        page.locator(f'#run-next li[data-site="{nxt[-1]}"] button[data-now]').click()
        page.wait_for_timeout(200)
        target = next(x for x in s["tours"][0]["sites"] if x["id"] == nxt[-1])
        check(f"{tag} : « Maintenant » fait passer l'arrêt choisi en premier", page.inner_text("#now-name") == target["name"], target["name"])
        name2 = page.inner_text("#now-name")
        page.click("#now-skip")
        page.wait_for_timeout(200)
        check(f"{tag} : arrêt passé remis en fin de journée", page.inner_text("#now-name") != name2)
    page.click("#end-day")
    page.wait_for_selector("#dlg-endday[open]")
    page.click('#dlg-endday button[value="end"]')
    page.wait_for_function("document.getElementById('finish-title').textContent.includes('terminée')")
    check(f"{tag} : écran de fin : rentrer au dépôt", page.locator("#depot-actions a.wz").count() == 1)
    page.screenshot(path=str(OUT / f"{engine}_7_fin.png"), full_page=True)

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
    nf_r = [r for r in data_r if r[ist] == "Non fait"]
    check(f"{tag} : compte rendu CSV (12 lignes, statuts, motif, total)", len(data_r) == 12 and rows[-1][4] == "TOTAL fait"
          and any(r[ist] == "Fait" for r in data_r) and nf_r and nf_r[0][imo] == "Pièce manquante"
          and any(r[head_r.index("Ligne ajoutée")] == "oui (sur place)" for r in data_r), f"{len(data_r)} lignes")
    page.click("#depot-actions [data-back]")
    page.wait_for_selector("#panel-today:not([hidden])")
    s = store(page)
    tt = s["tours"][0]
    done_ids = {x["id"] for x in tt["sites"] if x["done"]}
    treated = sum(1 for l in tt["lines"] if l["status"] and l.get("doneAt"))
    prop = page.eval_on_selector_all("#today-list li", "els => els.map(e => e.dataset.site)")
    check(f"{tag} : journée suivante proposée sans les arrêts faits", prop and done_ids and not (done_ids & set(prop)), f"{len(prop)} arrêts proposés")
    page.click("#tab-tour")
    check(f"{tag} : progression du bon mise à jour", page.inner_text("#st-lines") == f"{treated}/12", page.inner_text("#st-lines"))
    check(f"{tag} : ligne « non faite » dans « À refaire »", page.inner_text("#st-redo") == "1", page.inner_text("#st-redo"))
    check(f"{tag} : journée 1 enregistrée", "J1" in page.text_content("#days-list"))
    wt = page.text_content("#works-title")
    check(f"{tag} : « Travaux du bon » : reste à faire après la journée", wt.startswith("Travaux du bon : reste ") and wt.endswith(" sur 16"), wt)

    # 13. Isolement : rien d'écrit pour la V1 / V2
    keys = page.evaluate("Object.keys(localStorage)")
    caches = page.evaluate("caches.keys()")
    check(f"{tag} : clés de stockage propres à la V3", all(k.startswith("ra3_") for k in keys) and "ra_tournees_v2" not in keys, ", ".join(keys))
    check(f"{tag} : caches propres à la V3", all(c.startswith("arrets-v3-") for c in caches), ", ".join(caches))

    # 14. Hors ligne : l'application et la tournée s'ouvrent
    ctx.set_offline(True)
    page.reload()
    page.wait_for_selector("#panel-today:not([hidden])", timeout=20000)
    page.wait_for_function("document.getElementById('search-input').disabled === false", timeout=20000)
    check(f"{tag} : hors ligne, journée et liste disponibles", page.is_visible("#today-card") and "/ 12 lignes" in page.inner_text("#today-progress"),
          page.inner_text("#today-progress"))
    try:
        page.wait_for_function("document.querySelectorAll('#today-map .map-pin').length > 0", timeout=15000)
        offline_map = True
    except Exception:
        offline_map = False
    check(f"{tag} : hors ligne, la carte du jour s'affiche (Leaflet gardé dans le téléphone)", offline_map)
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
