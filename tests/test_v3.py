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
V3.6 : fiche d'un arrêt (liste d'Aujourd'hui, arrêts restants, bulle d'une épingle) : état, travaux en mots, une épingle
par mobilier avec Google Maps / Waze / Copier ; type de mobilier (abri / poteau) ; « point exact » par mobilier pendant la
journée quand un arrêt regroupe des mobiliers éloignés (quais d'une gare routière).
V3.5 : une ville n'est plus coupée en deux (pénalité de changement de ville), carte de la journée en cours (arrêt en cours,
faits en gris, point bleu), heures alignées et heures impossibles refusées, contrôle GPS à la validation, « Rouvrir »,
double appui ignoré, « Annuler la journée » puis « Rétablir », bon déjà importé, guide en 3 écrans et bouton « ? »,
prestations en mots, grand texte, noms accessibles et contrastes.
V3.7 : ton professionnel (infinitif, aucun « · » ni « × » dans l'application), écran d'import, guide en 4 écrans ; « Commencer
par » ma position ou un arrêt ; filtre « Travaux » (arrêts retenus faits en entier) et « À charger » ; ordre à la main (« En
premier », « Descendre », retour à l'ordre automatique) ; arrêts urgents (fiche, recherche, sans position, pendant la journée) ;
écran d'arrêt « Arrêt terminé » / « Pas tout fait » / « Faire plus tard », question « Tout a été fait ? », raisons ; voix
(lecture automatique, couper le son, transcription) ; Street View ; « Réordonner depuis ma position » ; journée terminée
(carte sur « Aujourd'hui », détail avec carte, historique, compte rendu en texte et CSV).
V3.8 : temps prévu selon les travaux (5 min par arrêt, plus vitre 15, plexi 10, fond de cadre 5…), plus appris des journées
passées ; « Ajouter des arrêts » (tous les arrêts restants, filtre par ville, recherche, insertion la moins chère) avant et
pendant la journée, depuis la fiche et depuis une bulle de la carte ; « Commencer par » garde les arrêts ajoutés à la main ;
« Modifier la journée » une fois lancée (Monter, Descendre, En premier, Retirer, ordre automatique, depuis ma position) ;
bouton texte « Accueil ». V3.8.1 : « Ajouter des arrêts » rangé dans « Modifier la journée », bouton « Travaux non faits »,
« ? » bien rond, barre d'actions de l'arrêt dans la bordure de la carte.
V3.9 (journée 2) : « Ajouter un travail » sous les travaux ; « Refaire aujourd'hui » un arrêt fait la veille (recherche et
fiche, cases gardées, journée d'origine intacte, rien compté deux fois, « J1, J2 » dans le CSV, « Annuler ») ; position d'un
mobilier corrigée sur place (précision exigée, choix du mobilier, compte rendu) ; arrêt hors du bon et arrêt créé à ma position
depuis « Ajouter des arrêts » ; « Refaire la suite depuis ma position » (Appliquer, Réordonner seulement, Annuler) ; proposition
des arrêts du bon tout près quand le prochain arrêt est loin (« Ajouter », « Ignorer »).
V3.10 (`run_v310`, heure du téléphone fixée) : type du mobilier, « Position exacte » et itinéraire vers le mobilier, « Modifier les
travaux », nouveau bon qui reprend des mobiliers (regroupé ou à part, un CSV par bon), messages dans les fenêtres plein écran,
jours fériés, heure de retour avec la pause, « À refaire », route et CO2 de la journée, heure de fin modifiable, journée oubliée,
« Maintenant » et urgences, recherche dans le bon, gares retirées, « Toute la ville », « Tout ajouter », suite depuis ma position,
données créées avec la V3.9 (`donnees_v3.9.json`, bon synthétique) identiques après la mise à jour.
Code de sortie 1 en cas d'échec.
"""
import csv
import io
import json
import math
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8769/v3/"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/v3_shots")
ENGINES = sys.argv[3] if len(sys.argv) > 3 else "tous"
CHROME = os.environ.get("CHROME_PATH")
OUT.mkdir(parents=True, exist_ok=True)

DEVICES = {"chromium": ("Pixel 7", "android"), "webkit": ("iPhone 13 Pro", "ios")}
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]")
TU = re.compile(r"\b(tu|ton|ta|tes|te|toi)\b|\bt'(as|es|en|y)\b", re.I)      # tutoiement : interdit dans les textes de l'application
results = []

# Prestations inventées ; arrêts publics (codes du réseau) ; cas tordus des vrais bons :
# virgule décimale, X/Y inversés, degrés-minutes-secondes, code absent, code d'une autre commune,
# coordonnées d'un arrêt voisin, ni code ni coordonnées, doublon, ligne sans prestation, quais d'une gare routière
# (3 mobiliers regroupés en un arrêt, jusqu'à 81 m), ligne TOTAL.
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
1;12;;MIRAMAS;Gare Routière quai 1;5,0010;43,5850;poteau;;;1;;;
1;13;;MIRAMAS;Gare Routière quai 4;5,0013;43,5852;poteau;;;1;;;
1;14;;MIRAMAS;Gare Routière Quai 7;5,0020;43,5849;abri;1;;;;;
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


# Accessibilité : chaque bouton / champ visible a un nom lu par VoiceOver / TalkBack ; texte contrasté (WCAG AA : 4,5:1, 3:1 en grand)
AUDIT_JS = r"""() => {
  // Une fenêtre modale ouverte : seul son contenu est lisible et utilisable
  let scope; try { scope = document.querySelector("dialog[open]:modal"); } catch { scope = document.querySelector("dialog[open]"); }
  scope = scope || document.body;
  const vis = el => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (!(r.width > 0 && r.height > 0) || cs.visibility === "hidden" || cs.display === "none") return false;
    if (el.checkVisibility && !el.checkVisibility({ contentVisibilityAuto: true, opacityProperty: true, visibilityProperty: true })) return false;
    const d = el.closest("details:not([open])");
    return !d || !!el.closest("summary");
  };
  const txt = el => (el ? el.textContent : "").replace(/\s+/g, " ").trim();
  const nameOf = el => {
    const lb = el.getAttribute("aria-labelledby");
    if (lb) return lb.split(/\s+/).map(id => txt(document.getElementById(id))).join(" ").trim();
    if (el.getAttribute("aria-label")) return el.getAttribute("aria-label").trim();
    if (el.labels && el.labels.length) return [...el.labels].map(txt).join(" ").trim();
    if (el.title) return el.title.trim();
    if (el.placeholder) return el.placeholder.trim();
    return (txt(el) || el.value || "").trim();
  };
  const desc = el => `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}${typeof el.className === "string" && el.className ? "." + el.className.trim().split(/\s+/).join(".") : ""}`;
  const missing = [...scope.querySelectorAll("button, a[href], input:not([type=hidden]), select, textarea, [role=tab], [role=button]")]
    .filter(el => vis(el) && !nameOf(el)).map(el => el.outerHTML.slice(0, 140));
  const lum = c => { const [r, g, b] = c.map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const parse = s => { const m = String(s).match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return { rgb: p.slice(0, 3), a: p.length > 3 ? p[3] : 1 }; };
  // Fond réellement visible sous le texte : pile des éléments à cet endroit (éléments superposés compris), sinon les parents
  const bgOf = el => {
    const r = el.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + Math.min(r.height / 2, 12);
    if (x >= 0 && y >= 0 && x < innerWidth && y < innerHeight) {
      const stack = document.elementsFromPoint(x, y), i = stack.indexOf(el);
      if (i >= 0) for (const e of stack.slice(i)) { const c = parse(getComputedStyle(e).backgroundColor); if (c && c.a > 0.5) return c.rgb; }
    }
    for (let e = el; e; e = e.parentElement) { const c = parse(getComputedStyle(e).backgroundColor); if (c && c.a > 0.5) return c.rgb; }
    return [255, 255, 255];
  };
  const low = [], seen = new Set(), w = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  for (let n; (n = w.nextNode());) {
    const el = n.parentElement;
    if (!el || seen.has(el) || !n.textContent.trim() || !vis(el)) continue;
    seen.add(el);
    const cs = getComputedStyle(el), fg = parse(cs.color);
    if (!fg) continue;
    const bg = bgOf(el), a = lum(fg.rgb), b = lum(bg), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const size = parseFloat(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700, large = size >= 24 || (bold && size >= 18.66);
    if (ratio < (large ? 3 : 4.5)) low.push(`${ratio.toFixed(2)} ${cs.color} sur rgb(${bg.join(",")}) « ${n.textContent.trim().slice(0, 40)} » (${desc(el)})`);
  }
  return { missing, low: [...new Set(low)] };
}"""


def audit(page, where, acc):
    acc.append((where, page.evaluate(AUDIT_JS)))


def guard(page):
    """Après l'ouverture de la journée ou une validation, l'app ignore un 2e appui pendant 0,6 s : on attend comme un vrai doigt."""
    page.wait_for_function("Date.now() >= RUN_TAP_GUARD && !CHECKING", timeout=5000)


def big_text(page, probe, px="25.5px"):
    """Texte agrandi (réglage du téléphone, ici 150 %) : la taille suit, rien ne sort de l'écran, aucun bouton coupé."""
    return page.evaluate("""([px, probe]) => {
        const root = document.documentElement, el = document.querySelector(probe), f0 = parseFloat(getComputedStyle(el).fontSize);
        root.style.fontSize = px;
        const f1 = parseFloat(getComputedStyle(el).fontSize), W = root.clientWidth, bad = [];
        const scroller = e => { for (let a = e.parentElement; a && a !== document.body; a = a.parentElement) if (/auto|scroll/.test(getComputedStyle(a).overflowX)) return true; return false; };
        for (const e of document.querySelectorAll('body *')) {
            if (e.closest('.leaflet-container, [hidden], .visually-hidden, dialog:not([open])')) continue;
            const r = e.getBoundingClientRect();
            if (!r.width || !r.height) continue;
            const name = '#' + (e.id || e.className || e.tagName) + ' « ' + (e.textContent || '').trim().slice(0, 30) + ' »';
            if ((r.right > W + 1 || r.left < -1) && !scroller(e)) bad.push(name + ' ' + Math.round(r.left) + '–' + Math.round(r.right));
            else if (e.matches('button, .btn, .chip') && e.scrollWidth > e.clientWidth + 1) bad.push('texte coupé ' + name);
        }
        const over = document.scrollingElement.scrollWidth - W;
        root.style.fontSize = '';
        return { ratio: Math.round(f1 / f0 * 100) / 100, over, bad: bad.slice(0, 6) };
    }""", [px, probe])


def run(p, engine):
    device, tag = DEVICES[engine]
    print(f"== {engine} ({device})", flush=True)
    kw = {"executable_path": CHROME} if (CHROME and engine == "chromium") else {}
    browser = getattr(p, engine).launch(**kw)
    ctx = browser.new_context(**p.devices[device])
    ctx.route("https://script.google.com/**", lambda r: r.abort())        # les tests n'écrivent pas dans le journal réel
    sent_log = []
    ctx.on("request", lambda r: sent_log.append(r.url) if r.url.startswith("https://script.google.com/") else None)
    ctx.set_default_timeout(15000)
    ctx.route("**/router.project-osrm.org/**", lambda r: r.abort())          # jamais le serveur public pendant les tests
    ctx.add_init_script("try { localStorage.setItem('ra3_osrm', location.origin + '/osrm'); "
                        "localStorage.setItem('ra3_tuiles', location.origin + '/tiles/{z}/{x}/{y}.png'); } catch (e) {}")
    # Horaires identiques tous les jours (0 h – 9 h) : le test ne dépend pas du jour de la semaine
    ctx.add_init_script("""try { if (!localStorage.getItem('ra3_horaires')) localStorage.setItem('ra3_horaires',
        JSON.stringify(Object.fromEntries([0,1,2,3,4,5,6].map(d => [d, {s: '00:00', e: '09:00', p: 0}]))));
        if (!localStorage.getItem('ra3_feries')) localStorage.setItem('ra3_feries', '1'); } catch (e) {}""")      # et pas des jours fériés non plus
    page = ctx.new_page()
    errors, a11y = [], []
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

    # 1b. Premier lancement : guide en 4 écrans (pas revu ensuite), bouton « ? » de l'en-tête pour le revoir
    page.wait_for_selector("#dlg-guide[open]", timeout=5000)
    audit(page, "guide", a11y)
    steps, last_btn = [], ""
    for i in range(4):
        steps.append(page.inner_text("#guide-n") + " : " + page.inner_text("#guide-title") + " : " + page.inner_text("#guide-text"))
        if i == 3:
            last_btn = page.inner_text("#guide-next")
        page.click("#guide-next")
    page.wait_for_function("!document.getElementById('dlg-guide').open && localStorage.getItem('ra3_guide') === '1'", timeout=3000)
    check(f"{tag} : guide du premier lancement en 4 écrans, ton professionnel (infinitif, sans « tu »)", len(steps) == 4
          and steps[0].startswith("Étape 1 sur 4 : Importer le bon de commande") and steps[3].startswith("Étape 4 sur 4 : Fin de journée")
          and last_btn == "Fermer le guide" and not any(TU.search(x) for x in steps) and page.evaluate("localStorage.getItem('ra3_guide')") == "1",
          " | ".join(x[:45] for x in steps))
    ie = page.inner_text("#today-empty")
    check(f"{tag} : écran d'import : fichier attendu, étapes, données gardées sur le téléphone", ie.startswith("Importer un bon de commande")
          and "Fichier attendu : export CSV du bon de commande" in ie and "Toucher « Importer un bon »." in ie and "restent sur ce téléphone" in ie
          and not TU.search(ie), ie.replace("\n", " | ")[:170])
    page.click("#help-btn")
    page.wait_for_selector("#dlg-guide[open]")
    again = page.inner_text("#guide-n")
    page.click("#guide-skip")
    page.wait_for_function("!document.getElementById('dlg-guide').open")
    check(f"{tag} : bouton « ? » : le guide se rouvre (et se passe)", again == "Étape 1 sur 4" and page.get_attribute("#help-btn", "aria-label").startswith("Aide"))

    # 2. Import du bon de commande : l'app ouvre directement la journée proposée
    page.set_input_files("#import-file", str(csv_path))
    page.wait_for_selector("#dlg-import[open]")
    summary = page.inner_text("#import-summary")
    check(f"{tag} : résumé d'import", "14 lignes" in summary and "arrêt" in summary, summary.replace("\n", " | "))
    check(f"{tag} : import : gros postes et écart avec la ligne TOTAL", "Travaux : Nettoyage vitre 8, Pose affiche 6, Remplacement plexi 5" in summary
          and "1.1 Nettoyage vitre : 5 annoncés, 8 sur les lignes" in summary and "4.5 Pose affiche : 5 annoncés, 6 sur les lignes" in summary)
    n_chk = re.search(r"(\d+) lignes? à vérifier", summary)
    audit(page, "import", a11y)
    page.screenshot(path=str(OUT / f"{engine}_1_import.png"))
    page.click("#dlg-import button.ok")
    page.wait_for_selector("#today-card:not([hidden])")
    check(f"{tag} : après l'import, écran « Aujourd'hui » prêt", page.locator("#today-list li").count() >= 1 and page.is_visible("#today-start"))
    s = store(page)
    t = s["tours"][0]
    L = {l["ref"]: l for l in t["lines"]}
    check(f"{tag} : ligne TOTAL ignorée", len(t["lines"]) == 14)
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

    # 2a. Le même bon importé une 2e fois : l'app prévient et ouvre le bon existant (pas de doublon)
    page.set_input_files("#import-file", str(csv_path))
    page.wait_for_selector("#dlg-confirm[open]")
    dup = page.inner_text("#dlg-confirm-title") + " · " + page.inner_text("#dlg-confirm-text")
    page.click("#cf-ok")                                                    # « Ouvrir le bon existant »
    page.wait_for_function("!document.getElementById('dlg-confirm').open")
    page.wait_for_timeout(200)
    check(f"{tag} : bon déjà importé : prévenu, le bon existant est ouvert (pas de doublon)", dup.startswith("Bon déjà importé")
          and "déjà dans l'application" in dup and len(store(page)["tours"]) == 1 and page.locator("#dlg-import[open]").count() == 0, dup[:110])
    page.click("#tab-tour")
    page.wait_for_selector("#tour-body:not([hidden])")
    check(f"{tag} : onglet Bon, progression 0/14", page.inner_text("#st-lines") == "0/14", page.inner_text("#st-lines"))
    page.click("#warn-sum")
    check(f"{tag} : liste « À vérifier » affichée", page.locator("#warn-list .warn-item").count() >= 8)
    ws = page.inner_text("#warn-sum")
    m_w = re.search(r"À vérifier \((\d+)\)", ws)
    check(f"{tag} : même nombre « à vérifier » à l'import et dans l'onglet Bon", bool(n_chk and m_w and n_chk.group(1) == m_w.group(1)),
          f"import : {n_chk.group(0) if n_chk else '?'} · Bon : {ws}")
    page.screenshot(path=str(OUT / f"{engine}_2_bon.png"), full_page=True)

    # 2c. Travaux du bon : quantités par prestation, remarques, carte d'une prestation
    page.click("#works-box summary")
    wk = page.evaluate("""() => ({ titre: document.getElementById('works-title').textContent, tete: document.getElementById('works-head').textContent,
        lignes: [...document.querySelectorAll('#works-list .work-row')].map(b => b.innerText.replace(/\\s+/g, ' ').trim()),
        texte: document.getElementById('works-list').textContent })""")
    check(f"{tag} : « Travaux du bon » : total de chaque prestation", wk["titre"] == "Travaux du bon (19 unités)"
          and wk["tete"] == "Nettoyage vitre 8, Pose affiche 6, Remplacement plexi 5"
          and [x.split(", ")[0] for x in wk["lignes"][:3]] == ["Nettoyage vitre 1.1", "Pose affiche 4.5", "Remplacement plexi 2.3"], " | ".join(wk["lignes"]))
    check(f"{tag} : remarques de la feuille et écart TOTAL dans la carte", "affiche manquante" in wk["texte"] and "1.1 Nettoyage vitre : 5 annoncés, 8 sur les lignes" in wk["texte"])
    grp = page.evaluate("""() => {
        const L = (label, qty, site) => ({ site, tasks: [{ c: "7.1", label, qty, done: Array(qty).fill(false) }] });
        const g = workRows([L("AB vitre de fond pleine", 3, "a"), L("AB vitre retour", 1, "b"), L("Plexi poteau", 2, "c"),
                            L("Pose de sérigraphies", 4, "d"), L("Changement connecteurs spécifique Nem Flex led 3", 1, "e")]);
        return { abris: g.get("Abris").map(r => `${r.label} ${r.qty} ${r.detail || ""}`.trim()), poteaux: g.get("Poteaux").map(r => r.label),
                 seri: g.get("Sérigraphies").map(r => r.label), autres: g.get("Autres").map(r => r.label),
                 court: shortLabel("Changement de la tête entière sur poteau (500*500)", "Poteaux"), ch: workGroup("AB fond de CH PVC"),
                 hut: workGroup("Changement vitre face arrière ou latérale HUT") };
    }""")
    check(f"{tag} : rangement poteaux / abris / sérigraphies, vitres additionnées", grp == {"abris": ["Vitres 4 Fond pleine 3, Retour 1"], "poteaux": ["Plexi poteau"],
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
    audit(page, "onglet Bon", a11y)

    # 2d. Fiche d'un arrêt depuis « Arrêts restants » : la gare routière (3 quais regroupés), une épingle par mobilier
    gare = next(x for x in store(page)["tours"][0]["sites"] if x["name"].startswith("Gare Rout"))
    page.click("#rest-sum")
    page.click(f"#rest-list .site-row[data-site='{gare['id']}']")
    page.wait_for_selector("#dlg-site[open]")
    page.wait_for_function("document.querySelectorAll('#site-map .map-pin').length === 3", timeout=10000)
    fg = page.evaluate("""() => ({ titre: document.getElementById('site-title').textContent, sous: document.getElementById('site-sub').textContent,
        indice: document.getElementById('site-hint').hidden ? '' : document.getElementById('site-hint').textContent,
        lignes: [...document.querySelectorAll('#site-lines .site-line')].map(x => ({ type: x.querySelector('h2 .kind').textContent,
            meta: x.querySelector('.line-meta').textContent, travaux: [...x.querySelectorAll('.site-works li')].map(l => l.textContent).join(' ; '),
            maps: (x.querySelector('[data-action="position_exacte"]') || {}).href || '', waze: !!x.querySelector('[data-action="waze"]'), copier: !!x.querySelector('.coords') })),
        epingles: [...document.querySelectorAll('#site-map .map-pin')].map(e => e.getAttribute('title')) })""")
    want_ll = ["43.585,5.001", "43.5852,5.0013", "43.5849,5.002"]
    check(f"{tag} : fiche d'un arrêt regroupé : chaque mobilier (quai) avec son type, ses travaux, son épingle et ses liens", fg["titre"] == "Gare Routière"
          and fg["sous"].startswith("Miramas, 3 mobiliers") and [x["type"] for x in fg["lignes"]] == ["Poteau", "Poteau", "Abri"]
          and [x["meta"].split(", ")[0] for x in fg["lignes"]] == ["Gare Routière quai 1", "Gare Routière quai 4", "Gare Routière Quai 7"]
          and [x["travaux"] for x in fg["lignes"]] == ["Pose affiche, 4.5", "Pose affiche, 4.5", "Nettoyage vitre, 1.1"]
          and fg["epingles"] == ["1. Poteau", "2. Poteau", "3. Abri"]
          and [x["maps"].endswith("query=" + w) for x, w in zip(fg["lignes"], want_ll)] == [True] * 3 and all(x["waze"] and x["copier"] for x in fg["lignes"])
          and "81 m" in fg["indice"], json.dumps(fg, ensure_ascii=False)[:300])
    audit(page, "fiche d'un arrêt", a11y)
    bt = big_text(page, "#site-title")
    check(f"{tag} : grand texte : la fiche suit le réglage et ne déborde pas", bt["over"] <= 0 and not bt["bad"], json.dumps(bt, ensure_ascii=False))
    page.screenshot(path=str(OUT / f"{engine}_2d_fiche_gare.png"))
    page.click("#site-close")
    page.wait_for_function("!document.getElementById('dlg-site').open")
    pe = page.evaluate("""() => { const t = curTour(), sp = s => mobsOf(t, s).map((G, i, a) => { const h = mobCardHtml(t, s, G, i, a), m = h.match(/query=(-?[\\d.]+),(-?[\\d.]+)/);
            return !!m && Math.abs(+m[1] - G[0].lat) < 2e-6 && Math.abs(+m[2] - G[0].lon) < 2e-6; }), one = n => t.sites.find(x => x.name.startsWith(n));
        const g = one('Gare Rout'), to = navTarget(t, g); return { gare: sp(g), campeou: sp(one('Camp')), foin: sp(one('Foin')), itineraire: [to.i, dist(to.L, linesOf(t, g)[0]), Math.round(dist(g, to.L))] }; }""")
    check(f"{tag} : pendant la journée : « Position exacte » de chaque mobilier, itinéraire vers le premier mobilier (pas vers le milieu de l'arrêt)",
          pe["gare"] == [True] * 3 and pe["campeou"] == [True, True] and pe["foin"] == [True] and pe["itineraire"][:2] == [0, 0] and pe["itineraire"][2] > 15, json.dumps(pe))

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
    page.fill('#hours-body [data-day="1"][data-k="e"]', "00:00")           # retour avant le départ
    page.click("#dlg-hours button.ok")
    page.wait_for_timeout(200)
    herr = page.inner_text("#hours-err") if page.is_visible("#hours-err") else ""
    check(f"{tag} : horaires impossibles refusés avec un message", page.locator("#dlg-hours[open]").count() == 1
          and "lun. : le retour doit être après le départ" in herr, herr)
    page.fill('#hours-body [data-day="1"][data-k="e"]', "09:00")
    page.click("#dlg-hours button.ok")
    page.wait_for_function("document.getElementById('hours-label').textContent.includes('0 h–9 h')", timeout=5000)
    svc_hint = page.inner_text("#svc-hint")
    check(f"{tag} : temps prévu expliqué (5 min par arrêt plus les travaux), plus de rythme à saisir", page.locator("#stop-min").count() == 0
          and svc_hint.startswith("Temps prévu sur place : 5 min par arrêt, plus les travaux") and "retirant ou en ajoutant des arrêts" in svc_hint, svc_hint[:90])
    sv = page.evaluate("""() => { const t = curTour(), by = n => t.sites.find(s => s.name.startsWith(n)), m = s => siteSvc(t, s) / 60;
        const L = ["7.1 AB vitre de fond pleine", "7.2.3 Changement vitre face arrière ou latérale HUT", "5.14 Plexi poteau", "6.2 AB fond de CH PVC",
                   "6.5 AB Cadre Horaire 800x1000", "13.1 Pose de sérigraphies", "4.3 Changement de la tête entière sur poteau (500*500)", "5.15 Porte poteau",
                   "8.10 Changement connecteurs spécifique Nem Flex led 3", "1.1 Nettoyage vitre", "4.5 Pose affiche"];
        return { bdc: L.map(x => taskMin(x, false)), serigraphie: [taskMin("12.1 sérigraphies 500x500", true), taskMin("12.1 sérigraphies 500x500", false)],
                 gare: m(by("Gare Rout")), campeou: m(by("Camp")), stade: m(by("Stade Essai")), moulin: m(by("Jean Moulin")), foin: m(by("Foin")) }; }""")
    check(f"{tag} : temps par travail (vitre 15, plexi 10, fond 5, cadre horaire 15, sérigraphie 5 avec sa fourniture, tête 20…)",
          sv["bdc"] == [15, 15, 10, 5, 15, 5, 20, 10, 20, 5, 5] and sv["serigraphie"] == [0, 5], json.dumps(sv["bdc"]))
    check(f"{tag} : temps prévu d'un arrêt = 5 min + ses travaux (gare routière 20, Campéou 35, plexi x2 25, sans travaux 5)",
          [sv["gare"], sv["campeou"], sv["stade"], sv["moulin"], sv["foin"]] == [20, 35, 25, 5, 10], json.dumps(sv, ensure_ascii=False))
    check(f"{tag} : bouton technique (recalcul des trajets) rangé dans les réglages", page.evaluate("!!document.getElementById('plan-btn').closest('#settings-box')"))

    # 5. Temps de trajet calculés tout seuls (pas de bouton à toucher)
    page.wait_for_function("() => !MX_BUSY && !matrixMissing(curTour()) && !getMX(curTour()).approx", timeout=30000)
    page.wait_for_timeout(300)
    res = page.inner_text("#plan-result")
    m = re.search(r"Environ (\d+) journée", res)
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
    routes0 = osrm_stats(page)["route"]        # le trajet de la première journée peut déjà être demandé (et gardé) avant la remise à zéro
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
    words = page.evaluate("[...new Set(curTour().lines.flatMap(L => L.tasks.map(taskWord)))]")
    lt = page.inner_text("#today-list")
    check(f"{tag} : prestations écrites en mots dans la liste (pas de codes)", not re.search(r"\b\d+\.\d+\b", lt) and any(w in lt for w in words), " · ".join(words))
    audit(page, "aujourd'hui", a11y)
    s0 = page.evaluate("siteById(curTour(), document.querySelector('#today-list li').dataset.site)")
    page.click("#today-list li:first-child .site-row")
    page.wait_for_selector("#dlg-site[open]")
    n_pos = sum(1 for L in store(page)["tours"][0]["lines"] if L["site"] == s0["id"] and L["lat"] is not None)
    page.wait_for_function(f"document.querySelectorAll('#site-map .map-pin').length === {n_pos}", timeout=10000)
    fj = {"titre": page.inner_text("#site-title"), "etat": page.inner_text("#site-state"), "lignes": page.locator("#site-lines .site-line").count(),
          "maps": page.locator("#site-lines [data-action=position_exacte]").count()}
    page.click("#site-close")
    page.wait_for_function("!document.getElementById('dlg-site').open")
    check(f"{tag} : toucher un arrêt d'Aujourd'hui : sa fiche avant de lancer la journée", fj["titre"] == s0["name"] and fj["etat"].startswith("Prévu")
          and fj["lignes"] == len(s0["lineIds"]) and fj["maps"] == n_pos, json.dumps(fj, ensure_ascii=False))
    bt = big_text(page, "#today-start")
    check(f"{tag} : grand texte : l'écran « Aujourd'hui » suit le réglage et ne déborde pas", bt["ratio"] >= 1.45 and bt["over"] <= 0 and not bt["bad"],
          json.dumps(bt, ensure_ascii=False))
    split = page.evaluate("""() => {
        // dépôt, a, b, c, d, dépôt (budget 100) : couper après b coûte le moins de route, mais la journée 1 peut prendre a, b et c
        const D = { Da: 10, Db: 10, Dc: 40, Dd: 40, ab: 10, ac: 45, ad: 50, bc: 40, bd: 45, cd: 10 }, n = ["D", "a", "b", "c", "d", "D"];
        const m = n.map(x => n.map(y => x === y ? 0 : (D[x + y] ?? D[y + x])));
        return splitDays([1, 2, 3, 4], m, [100, 100], [0, 0, 0, 0, 0, 0]).map(d => d.length);
    }""")
    check(f"{tag} : journées remplies dans l'ordre (cas qui donnait une 1re journée presque vide)", split == [3, 1], str(split))
    full = page.evaluate("""() => {
        const t = curTour(), p = computePlan(t), byId = new Map(t.sites.map(s => [s.id, s])), dep = getDepot();
        const cost = ids => { const pts = [dep, ...ids.map(id => byId.get(id)), dep], { dur } = costMatrix(t, pts);
            let c = ids.reduce((a, id) => a + siteSvc(t, byId.get(id)), 0); for (let k = 0; k + 1 < pts.length; k++) c += dur[k][k + 1]; return c; };
        return { jours: p.days.map(d => d.length), plein: p.days.slice(0, -1).every((d, i) => cost([...d, p.days[i + 1][0]]) > p.budgets[i]) };
    }""")
    check(f"{tag} : chaque journée prend le plus d'arrêts possible", full["plein"] and len(full["jours"]) >= 2, str(full["jours"]))
    ms = page.evaluate("""() => { const t = curTour(), a = computePlan(t, 0, null);
        return [...cityCounts(t).keys()].every(c => { const p = computePlan(t, 0, c); return a.days.length < p.days.length || (a.days.length === p.days.length && a.drive <= p.drive + 1); }); }""")
    check(f"{tag} : « Auto » essaie chaque ville de départ et garde la plus courte", ms)
    tp = page.evaluate("""() => {
        // a1 et a2 dans la ville A, b1 (ville B) entre les deux : au plus court, la boucle alterne A, B, A
        const t = curTour(), D = { lat: 43.0, lon: 5.0, name: "Dépôt" };
        const S = [{ id: "a1", commune: "VILLE A", lat: 43.0, lon: 5.1 }, { id: "a2", commune: "VILLE A", lat: 43.018, lon: 5.1 },
                   { id: "b1", commune: "VILLE B", lat: 43.009, lon: 5.1125 }];
        const changes = o => o.slice(1).filter((x, i) => cityOf(x) !== cityOf(o[i])).length;
        const raw = solveLoop(costMatrix(t, [D, ...S, D]).dur).map(k => S[k - 1]), pen = loopOrder(t, D, S, D);
        // et sur le bon : chaque ville occupe des journées qui se suivent
        const p = computePlan(t), byId = new Map(t.sites.map(s => [s.id, s])), days = new Map();
        p.days.forEach((d, i) => d.forEach(id => { const c = cityOf(byId.get(id)); if (!days.has(c)) days.set(c, new Set()); days.get(c).add(i); }));
        const split = [...days].filter(([, set]) => { const a = [...set]; return Math.max(...a) - Math.min(...a) + 1 !== a.length; }).map(([c]) => c);
        return { penalite: TOWN_PENALTY, sans: raw.map(x => x.id).join(">"), avec: pen.map(x => x.id).join(">"), changementsSans: changes(raw), changementsAvec: changes(pen), coupees: split };
    }""")
    check(f"{tag} : pénalité de changement de ville : une ville n'est plus coupée en deux", tp["penalite"] == 600 and tp["changementsSans"] == 2
          and tp["changementsAvec"] == 1 and not tp["coupees"], json.dumps(tp, ensure_ascii=False))

    # 7b. Ville : ses arrêts passent en premier dans tout le bon, choix gardé ; départ réglé à part (V3.10)
    chips = page.eval_on_selector_all("#city-row .chip", "els => els.map(e => e.dataset.city)")
    departs = page.eval_on_selector_all("#start-pick option", "els => els.map(e => e.textContent)")
    check(f"{tag} : « Ville » (Auto et les villes du bon) et « Départ » (dépôt, ma position, un arrêt) séparés", chips[0] == "" and {"Miramas", "Istres"} <= set(chips)
          and departs == ["Dépôt", "Ma position", "Un arrêt choisi"], ", ".join(chips) + " | " + ", ".join(departs))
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
          page.locator("#today-map .map-depot").count() == 1 and page.locator("#today-map path.map-route:not(.est)").count() == 1
          and routes0 + st["route"] >= 1 and st["tiles"] >= 1 and page.evaluate("L.version") == "1.9.4",
          f"{n_list} arrêts, {routes0 + st['route']} trajet(s), {st['tiles']} tuile(s)")
    page.click("#today-map-box .map-open")
    page.wait_for_selector("#dlg-map[open]")
    page.wait_for_function(f"document.querySelectorAll('#map-full .map-pin').length === {n_list}", timeout=10000)
    name1 = page.evaluate("siteById(curTour(), document.querySelector('#today-list li').dataset.site).name")
    page.locator("#map-full .map-pin").first.click()
    page.wait_for_selector("#map-full .leaflet-popup-content")
    pop = page.inner_text("#map-full .leaflet-popup-content")
    page.screenshot(path=str(OUT / f"{engine}_3b_carte_plein_ecran.png"))
    check(f"{tag} : carte en plein écran (arrêt touché → nom et tâches)", pop.startswith("1. " + name1), pop.replace("\n", " | "))
    page.click("#map-full .pop-site")
    page.wait_for_selector("#dlg-site[open]")
    ft = page.inner_text("#site-title")
    page.click("#site-close")
    page.wait_for_function("!document.getElementById('dlg-site').open")
    check(f"{tag} : « Voir la fiche » depuis une épingle (la carte reste ouverte derrière)", ft == name1 and page.locator("#dlg-map[open]").count() == 1, ft)
    page.click("#map-close")
    page.wait_for_function("!document.getElementById('dlg-map').open")

    # 7e. V3.7 : « Commencer par » ma position ou un arrêt, filtre « Travaux » et « À charger », ordre à la main, urgences
    def toggle_urgent(site_id):
        """Fiche d'un arrêt depuis « Arrêts restants » (onglet Bon) : « Marquer urgent » / « Urgent (retirer) », puis retour à « Aujourd'hui »."""
        page.click("#tab-tour")
        page.wait_for_selector("#tour-body:not([hidden])")
        page.evaluate("document.getElementById('rest-sum').closest('details').open = true")
        page.click(f"#rest-list .site-row[data-site='{site_id}']")
        page.wait_for_selector("#dlg-site[open]")
        page.click("#site-urgent")
        page.wait_for_timeout(150)
        got = (page.inner_text("#site-urgent"), page.inner_text("#toast-msg"))
        page.click("#site-close")
        page.wait_for_function("!document.getElementById('dlg-site').open")
        page.click("#tab-today")
        page.wait_for_selector("#panel-today:not([hidden])")
        page.wait_for_timeout(150)
        return got

    ctx.grant_permissions(["geolocation"])
    gare_s = next(x for x in t["sites"] if x["name"].startswith("Gare Rout"))
    ctx.set_geolocation({"latitude": gare_s["lat"], "longitude": gare_s["lon"], "accuracy": 15})
    page.select_option("#start-pick", "pos")
    page.wait_for_selector("#start-note:not([hidden])", timeout=10000)
    mp = page.evaluate("""() => ({ from: !!curTour().draft.from, premier: document.querySelector('#today-list li')?.dataset.site,
        temps: document.getElementById('today-times').textContent, note: document.getElementById('start-note').textContent })""")
    check(f"{tag} : « Ma position » : journée calculée depuis la position (l'arrêt où l'on se trouve en premier)", mp["from"] and mp["premier"] == gare_s["id"]
          and mp["note"].startswith("Ordre calculé depuis la position relevée à"), json.dumps(mp, ensure_ascii=False)[:220])
    # une ville et un départ se combinent ; « Toute la ville » prend tous ses arrêts, quel que soit le temps
    page.click("#city-row [data-city='Miramas']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"Miramas\"]').getAttribute('aria-pressed') === 'true'")
    page.check("#city-all")
    page.wait_for_timeout(200)
    tv = page.evaluate("""() => { const t = curTour(), d = t.draft, want = planSites(t).filter(s => cityOf(s) === 'Miramas').map(s => s.id).sort();
        return { from: !!d.from, tout: JSON.stringify(d.sel.filter(id => want.includes(id)).sort()) === JSON.stringify(want), autres: d.sel.filter(id => !want.includes(id)).length,
                 n: want.length, lbl: document.getElementById('city-all-lbl').textContent }; }""")
    check(f"{tag} : ville et position se combinent ; « Toute la ville » : tous ses arrêts, sans les ajouter un par un", tv["from"] and tv["tout"] and tv["autres"] == 0
          and tv["lbl"] == f"Toute la ville : {tv['n']} arrêts", json.dumps(tv, ensure_ascii=False))
    page.click("#city-row [data-city='']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"\"]').getAttribute('aria-pressed') === 'true'")
    page.select_option("#start-pick", "stop")
    page.wait_for_selector("#first-pick-box:not([hidden])")
    opts = page.eval_on_selector_all("#first-pick option", "els => els.map(e => e.value).filter(Boolean)")
    page.select_option("#first-pick", opts[-1])
    page.wait_for_function(f"document.querySelector('#today-list li')?.dataset.site === {json.dumps(opts[-1])}", timeout=5000)
    check(f"{tag} : « Un arrêt » : l'arrêt choisi passe en premier", page.locator("#today-list li.first").count() == 1
          and page.input_value("#start-pick") == "stop" and not store(page)["tours"][0]["draft"].get("from"), f"{len(opts)} arrêts au choix")
    page.select_option("#start-pick", "depot")
    page.wait_for_selector("#first-pick-box", state="hidden")
    dr = store(page)["tours"][0]["draft"]
    check(f"{tag} : départ « Dépôt » : ordre automatique rétabli après ma position / un arrêt", not dr.get("from") and not dr.get("first") and page.is_hidden("#first-pick-box"))
    page.evaluate("RUN_POS = null")                                       # la journée relèvera sa propre position

    plexi = page.evaluate("workOptions(curTour()).find(w => /plexi/i.test(w.label))")
    page.select_option("#work-pick", plexi["key"])
    page.wait_for_selector("#work-hint:not([hidden])")
    page.wait_for_timeout(200)
    wf = page.evaluate("""() => { const t = curTour(), has = (s, re) => linesOf(t, s).some(L => L.tasks.some(x => re.test(x.label)));
        const sites = [...document.querySelectorAll('#today-list li')].map(li => siteById(t, li.dataset.site)), plan = computePlan(t).order.map(id => siteById(t, id));
        const load = Object.fromEntries([...document.querySelectorAll('#today-load-list li')].map(li => [li.querySelector('span').textContent, +li.querySelector('b').textContent]));
        const want = {};
        for (const s of sites) for (const L of linesOf(t, s)) for (const x of L.tasks) { const k = capFirst(x.label); want[k] = (want[k] || 0) + x.qty - x.done.filter(Boolean).length; }
        return { jour: sites.length, plexi: sites.every(s => has(s, /plexi/i)), bon: plan.length, bonPlexi: plan.every(s => has(s, /plexi/i)),
                 campeou: plan.some(s => s.name.startsWith("Camp") && has(s, /vitre/i)), load, want, cfg: t.cfg.work || "" }; }""")
    check(f"{tag} : filtre « Travaux » (tournée vitres par exemple) : seulement les arrêts avec ce travail, sur plusieurs villes", wf["jour"] >= 1 and wf["plexi"]
          and wf["bon"] == plexi["n"] == 3 and wf["bonPlexi"] and wf["cfg"] == plexi["key"], json.dumps({k: wf[k] for k in ("jour", "bon", "cfg")}, ensure_ascii=False))
    check(f"{tag} : arrêt retenu fait en entier : « À charger » compte tous ses travaux (vitre et plexi à Campéou)", wf["campeou"]
          and wf["load"] == {k: v for k, v in wf["want"].items() if v > 0}, json.dumps(wf["load"], ensure_ascii=False))
    page.select_option("#work-pick", "")
    page.wait_for_selector("#work-hint", state="hidden")

    page.click("#today-edit")
    page.wait_for_selector("#today-editor:not([hidden])")
    while page.locator("#edit-list li").count() < 3 and page.locator("#edit-add [data-add]").count():
        n_e = page.locator("#edit-list li").count()
        page.locator("#edit-add [data-add]").first.click()
        page.wait_for_function(f"document.querySelectorAll('#edit-list li').length === {n_e + 1}", timeout=5000)
    ids0 = page.eval_on_selector_all("#edit-list li", "els => els.map(e => e.dataset.site)")
    page.locator("#edit-list li").last.locator('[data-mv="top"]').click()
    page.wait_for_function(f"document.querySelector('#edit-list li')?.dataset.site === {json.dumps(ids0[-1])}", timeout=5000)
    page.locator("#edit-list li").first.locator('[data-mv="down"]').click()
    page.wait_for_timeout(150)
    ids2 = page.eval_on_selector_all("#edit-list li", "els => els.map(e => e.dataset.site)")
    audit(page, "ordre à la main", a11y)
    check(f"{tag} : ordre à la main : « En premier », « Descendre », gardé sur « Aujourd'hui »", ids2[1] == ids0[-1] and page.is_visible("#edit-auto")
          and store(page)["tours"][0]["draft"].get("manual") == ids2, f"{len(ids0)} arrêts")
    page.click("#edit-auto")
    page.wait_for_selector("#edit-auto", state="hidden", timeout=5000)
    check(f"{tag} : « Revenir à l'ordre automatique »", not store(page)["tours"][0]["draft"].get("manual"))
    page.click("#edit-done")
    page.wait_for_selector("#today-card:not([hidden])")

    day_ids = set(page.eval_on_selector_all("#today-list li", "els => els.map(e => e.dataset.site)"))
    sites_now = store(page)["tours"][0]["sites"]
    cand = next(x for x in sites_now if x["lat"] is not None and x["id"] not in day_ids and x["lineIds"] and not x["done"])
    ub, ut = toggle_urgent(cand["id"])
    li0 = page.locator("#today-list li").first
    check(f"{tag} : arrêt marqué urgent depuis sa fiche : en tête de la prochaine journée, étiquette « Urgent »", ub == "Urgent (retirer)"
          and "en tête de la prochaine journée" in ut and li0.get_attribute("data-site") == cand["id"] and "Urgent" in li0.inner_text(), f"{cand['name']} : {ut}")
    page.screenshot(path=str(OUT / f"{engine}_3c_urgent.png"), full_page=True)
    ub, ut = toggle_urgent(cand["id"])
    check(f"{tag} : « Urgent (retirer) » : l'arrêt n'est plus urgent", ub == "Marquer urgent" and "n'est plus urgent" in ut
          and not next(x for x in store(page)["tours"][0]["sites"] if x["id"] == cand["id"]).get("urgent"), ut)
    imag = next(x for x in sites_now if x["lat"] is None)
    ub, ut = toggle_urgent(imag["id"])
    note = page.inner_text("#today-nopos") if page.is_visible("#today-nopos") else ""
    check(f"{tag} : urgent sans position : rappel sur « Aujourd'hui », ajouté en tête au lancement", "Position inconnue" in ut
          and note.startswith("Urgent sans position, ajouté en tête au lancement : " + imag["name"]), note or ut)
    toggle_urgent(imag["id"])
    check(f"{tag} : rappel retiré avec l'urgence", page.is_hidden("#today-nopos"))

    # 7f. V3.8 : « Ajouter des arrêts » (tous les arrêts restants, filtre par ville, recherche), gardés par « Commencer par » ;
    # « Ajouter à la journée » depuis la fiche et depuis la bulle d'une épingle
    cand_js = """() => { const t = curTour(), sel = new Set(ensureDraft(t).sel);
        return plannable(t).filter(s => !sel.has(s.id)).map(s => ({ id: s.id, name: s.name, commune: s.commune })); }"""
    cand = page.evaluate(cand_js)
    page.click("#today-edit")
    page.wait_for_selector("#today-editor:not([hidden])")
    while len(cand) < 3 and page.locator("#edit-list [data-rm]").count() > 1:   # journée presque pleine : en retirer quelques-uns
        n_e = page.locator("#edit-list [data-rm]").count()
        page.locator("#edit-list [data-rm]").last.click()
        page.wait_for_function(f"document.querySelectorAll('#edit-list [data-rm]').length === {n_e - 1}", timeout=5000)
        cand = page.evaluate(cand_js)
    check(f"{tag} : « Ajouter des arrêts » rangé dans « Modifier la journée » (plus de bouton à part)", page.locator("#today-add").count() == 0
          and page.inner_text("#edit-search").strip() == "Ajouter d'autres arrêts du bon")
    page.click("#edit-search")
    page.wait_for_selector("#dlg-add[open]")
    audit(page, "ajouter des arrêts", a11y)
    towns = page.eval_on_selector_all("#add-towns .chip", "els => els.map(e => e.dataset.town)")
    n_all = page.locator("#add-list [data-addstop]").count()
    target = cand[0]
    page.click(f"#add-towns .chip[data-town={json.dumps(target['commune'])}]")
    in_town = page.evaluate("""() => [...document.querySelectorAll('#add-list li[data-site]')].map(li => siteById(curTour(), li.dataset.site).commune)""")
    page.fill("#add-q", target["name"][:5])
    found = page.eval_on_selector_all("#add-list li[data-site]", "els => els.map(e => e.dataset.site)")
    check(f"{tag} : « Ajouter des arrêts » : tous les arrêts restants, filtre par ville, recherche par nom", towns[0] == "" and n_all == len(cand) >= 3
          and set(in_town) == {target["commune"]} and target["id"] in found, f"{len(cand)} arrêts, {len(towns) - 1} villes")
    page.locator(f"#add-list li[data-site={json.dumps(target['id'])}] [data-addstop]").click()
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('ajouté à la journée')", timeout=5000)
    at = page.inner_text("#toast-msg")
    page.click("#add-done")
    page.wait_for_function("!document.getElementById('dlg-add').open")
    page.click("#edit-done")
    page.wait_for_selector("#today-card:not([hidden])")
    day1 = page.eval_on_selector_all("#today-list li", "els => els.map(e => e.dataset.site)")
    check(f"{tag} : arrêt ajouté à la journée proposée, place annoncée", target["id"] in day1 and ("en position" in at or "en premier" in at), at)
    page.click("#city-row [data-city='Istres']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"Istres\"]').getAttribute('aria-pressed') === 'true'")
    day2 = page.eval_on_selector_all("#today-list li", "els => els.map(e => e.dataset.site)")
    check(f"{tag} : « Commencer par » une ville garde l'arrêt ajouté à la main", target["id"] in day2
          and target["id"] in (store(page)["tours"][0]["draft"].get("added") or []))
    page.click("#city-row [data-city='']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"\"]').getAttribute('aria-pressed') === 'true'")

    cand2 = cand[1]
    page.click("#tab-tour")
    page.wait_for_selector("#tour-body:not([hidden])")
    page.evaluate("document.getElementById('rest-sum').closest('details').open = true")
    page.click(f"#rest-list .site-row[data-site={json.dumps(cand2['id'])}]")
    page.wait_for_selector("#dlg-site[open]")
    lbl = page.inner_text("#site-addday") if page.is_visible("#site-addday") else ""
    page.click("#site-addday")
    page.wait_for_timeout(150)
    ft, sst = page.inner_text("#toast-msg"), page.inner_text("#site-state")
    check(f"{tag} : fiche : « Ajouter à la journée » (sans passer par « Urgent »)", lbl == "Ajouter à la journée" and "ajouté à la journée" in ft
          and page.is_hidden("#site-addday") and sst.startswith("Prévu"), f"{cand2['name']} : {sst}")
    page.click("#site-close")
    page.wait_for_function("!document.getElementById('dlg-site').open")
    cand3 = cand[2]
    page.click("#plan-map-box .map-open")                                 # carte du bon en plein écran : bulles des épingles
    page.wait_for_selector("#dlg-map[open]")
    page.wait_for_function("MAPS.full && document.querySelectorAll('#map-full .map-dot, #map-full .map-pin').length > 0", timeout=10000)
    for _ in range(6):
        page.evaluate(f"""() => {{ const s = siteById(curTour(), {json.dumps(cand3['id'])});
            MAPS.full.group.eachLayer(l => {{ if (l.getLatLng && l.getPopup && l.getPopup()) {{ const q = l.getLatLng(); if (Math.abs(q.lat - s.lat) < 1e-7 && Math.abs(q.lng - s.lon) < 1e-7) l.openPopup(); }} }}); }}""")
        try:
            page.wait_for_selector("#map-full .leaflet-popup [data-popadd]", timeout=1500)
            break
        except Exception:
            pass
    page.click("#map-full .leaflet-popup [data-popadd]")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('ajouté à la journée')", timeout=5000)
    try:
        page.wait_for_function("!document.querySelector('#map-full .leaflet-popup')", timeout=3000)     # fermeture animée
    except Exception:
        pass
    pop_sel, pop_open = cand3["id"] in store(page)["tours"][0]["draft"]["sel"], page.locator("#map-full .leaflet-popup").count()
    check(f"{tag} : bulle d'une épingle : « Ajouter à la journée »", pop_sel and pop_open == 0, f"{cand3['name']} : dans la journée {pop_sel}, bulles ouvertes {pop_open}")
    page.click("#map-close")
    page.wait_for_function("!document.getElementById('dlg-map').open")
    page.click("#tab-today")
    page.wait_for_selector("#today-card:not([hidden])")

    foin = next(x for x in t["sites"] if "Foin" in x["name"])
    page.click("#today-edit")
    page.wait_for_selector("#today-editor:not([hidden])")
    boxes = page.evaluate("['prep-start', 'prep-end', 'prep-pause'].map(id => { const r = document.getElementById(id).getBoundingClientRect(); return [r.left, r.right, r.height, r.top, r.width]; })")
    spread = lambda k: max(b[k] for b in boxes) - min(b[k] for b in boxes)
    check(f"{tag} : Départ, Retour, Pause alignés (même ligne, même largeur, même hauteur, sans chevauchement)", boxes[0][1] <= boxes[1][0] + 0.5
          and boxes[1][1] <= boxes[2][0] + 0.5 and spread(2) < 1 and spread(3) < 1 and spread(4) < 1, json.dumps([[round(v) for v in b] for b in boxes]))
    audit(page, "modifier la journée", a11y)
    before_est = page.inner_text("#edit-estimate")
    page.fill("#prep-end", "08:00")
    page.press("#prep-end", "Tab")
    page.wait_for_function(f"document.getElementById('edit-estimate').textContent !== {json.dumps(before_est)}", timeout=5000)
    check(f"{tag} : heure de retour du jour modifiable", "8 h" in page.inner_text("#edit-estimate"), page.inner_text("#edit-estimate"))
    page.fill("#prep-end", "09:00")
    page.press("#prep-end", "Tab")
    page.wait_for_timeout(200)
    page.fill("#prep-end", "00:00")                                         # retour avant le départ : refusé, l'heure d'avant reste
    page.press("#prep-end", "Tab")
    page.wait_for_selector("#prep-err:not([hidden])", timeout=5000)
    perr, kept = page.inner_text("#prep-err"), store(page)["tours"][0]["draft"]["e"]
    page.fill("#prep-end", "09:00")
    page.press("#prep-end", "Tab")
    page.wait_for_selector("#prep-err", state="hidden", timeout=5000)
    check(f"{tag} : heure de retour impossible refusée (message, heure d'avant gardée)", perr == "Le retour doit être après le départ : corriger l'heure." and kept == 540,
          f"{perr} · {kept}")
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
    ctx.grant_permissions(["geolocation"])
    ctx.set_geolocation({"latitude": foin["lat"] + 0.0135, "longitude": foin["lon"], "accuracy": 20})   # 1,5 km au nord de l'arrêt
    page.click("#today-start")
    page.wait_for_selector("#run:not([hidden])")
    check(f"{tag} : journée commencée par l'arrêt choisi", "Foin" in page.inner_text("#now-name") and f"0 / {n_day} arrêts" in page.inner_text("#run-count"),
          page.inner_text("#now-name") + " · " + page.inner_text("#run-count"))
    check(f"{tag} : heure de retour au dépôt estimée", page.inner_text("#run-eta").startswith("Retour vers ") and "in à 9 h" in page.inner_text("#run-sub"),
          page.inner_text("#run-eta") + " | " + page.inner_text("#run-sub"))

    vs = page.evaluate("""() => { const s = curTour().sites.find(x => x.name.includes('Foin')), sp = document.getElementById('run-speech');
        return { lecture: sp.hidden ? '' : sp.textContent, voix: document.getElementById('run-voice').getAttribute('aria-pressed'),
                 sv: (document.querySelector('#now-pos a.sv') || {}).href || '', gm: !!document.querySelector('#now-pos a.gm'),
                 wz: !!document.querySelector('#now-pos a.wz'), ll: s.lat + ',' + s.lon }; }""")
    check(f"{tag} : bouton texte « Accueil » pour quitter l'écran de la journée, « Modifier la journée » seul sous l'arrêt",
          page.inner_text("#run-exit").strip() == "Accueil" and page.inner_text("#run-edit").strip() == "Modifier la journée" and page.locator("#run-add").count() == 0)
    geo = page.evaluate("""() => { const r = e => document.querySelector(e).getBoundingClientRect(), h = r('#help-btn'), c = r('#run-current .now'), a = r('#run-current .now-actions');
        const bw = parseFloat(getComputedStyle(document.querySelector('#run-current .now')).borderLeftWidth);
        return { help: [Math.round(h.width), Math.round(h.height)], gauche: a.left - c.left, droite: c.right - a.right, bas: c.bottom - a.bottom, bord: bw,
                 partiel: document.getElementById('now-partial').textContent.trim() }; }""")
    check(f"{tag} : « ? » bien rond, barre d'actions dans la bordure de la carte, libellé « Travaux non faits »", geo["help"][0] == geo["help"][1]
          and min(geo["gauche"], geo["droite"], geo["bas"]) >= geo["bord"] - 0.5 and geo["partiel"] == "Travaux non faits", json.dumps(geo, ensure_ascii=False))
    check(f"{tag} : arrêt lu à voix haute dès l'ouverture (transcription affichée)", vs["voix"] == "true" and vs["lecture"].startswith("Lecture : « Arrêt 1 sur")
          and "Foin" in vs["lecture"] and "Travaux :" in vs["lecture"], vs["lecture"][:140])
    vp = re.search(r"map_action=pano&viewpoint=(-?[\d.]+),(-?[\d.]+)$", vs["sv"])
    want_vp = [float(v) for v in vs["ll"].split(",")]
    check(f"{tag} : Google Maps, Waze et Street View (voir l'arrêt avant d'y aller)", vs["gm"] and vs["wz"] and vs["sv"].startswith("https://www.google.com/maps/@?api=1&")
          and bool(vp) and abs(float(vp.group(1)) - want_vp[0]) < 2e-6 and abs(float(vp.group(2)) - want_vp[1]) < 2e-6, vs["sv"])
    page.click("#run-voice")
    page.wait_for_timeout(100)
    vo = [page.get_attribute("#run-voice", "aria-pressed"), page.is_hidden("#run-speech"), page.evaluate("localStorage.getItem('ra3_voix')"), page.inner_text("#run-voice")]
    page.click("#run-voice")
    page.wait_for_timeout(100)
    check(f"{tag} : bouton « Voix » : couper le son puis le remettre (choix gardé)", vo[:3] == ["false", True, "0"] and "Voix coupée" in vo[3]
          and page.get_attribute("#run-voice", "aria-pressed") == "true" and page.is_visible("#run-speech"), json.dumps(vo, ensure_ascii=False))
    guard(page)

    # 7d. Carte de la journée en cours : arrêt en cours en avant, suite numérotée, dépôt, point bleu (position)
    page.wait_for_function(f"document.querySelectorAll('#run-map .map-pin').length === {n_day}", timeout=20000)
    try:
        page.wait_for_function("!!document.querySelector('#run-map .map-me')", timeout=10000)
    except Exception:
        pass
    rm = page.evaluate("""() => ({ encours: [...document.querySelectorAll('#run-map .map-pin.cur')].map(e => e.getAttribute('title')),
        trajet: !!document.querySelector('#run-map path.map-route'), depot: document.querySelectorAll('#run-map .map-depot').length,
        position: document.querySelectorAll('#run-map .map-me').length })""")
    check(f"{tag} : carte de la journée en cours (arrêt en cours en avant, suite, dépôt, ma position)", len(rm["encours"]) == 1 and "Foin" in rm["encours"][0]
          and rm["trajet"] and rm["depot"] == 1 and rm["position"] == 1, json.dumps(rm, ensure_ascii=False))
    rn = page.inner_text("#run-next")
    check(f"{tag} : prestations en mots dans « Ensuite »", not re.search(r"\b\d+\.\d+\b", rn) and any(w in rn for w in words), rn.replace("\n", " | ")[:120])
    audit(page, "journée", a11y)
    bt = big_text(page, "#now-done")
    check(f"{tag} : grand texte : l'écran de la journée suit le réglage et ne déborde pas", bt["ratio"] >= 1.45 and bt["over"] <= 0 and not bt["bad"],
          json.dumps(bt, ensure_ascii=False))
    page.screenshot(path=str(OUT / f"{engine}_4b_journee_carte.png"))
    page.click("#run-map-box .map-open")
    page.wait_for_selector("#dlg-map[open]")
    page.wait_for_function(f"document.querySelectorAll('#map-full .map-pin').length === {n_day}", timeout=10000)
    try:
        page.wait_for_function("document.querySelectorAll('#map-full .map-pin.cur').length === 1 && document.getElementById('dlg-map-title').textContent === 'Journée en cours'", timeout=5000)
    except Exception:
        pass
    check(f"{tag} : carte de la journée en plein écran", page.inner_text("#dlg-map-title") == "Journée en cours" and page.locator("#map-full .map-pin.cur").count() == 1,
          f'{page.inner_text("#dlg-map-title")} : {page.locator("#map-full .map-pin.cur").count()} arrêt en cours')
    audit(page, "carte de la journée", a11y)
    page.click("#map-close")
    page.wait_for_function("!document.getElementById('dlg-map').open")
    guard(page)

    # 8. Autre quai (Foin de Crau 31901 → 31902) + tâche ajoutée sur place (rangés dans « Plus » sur l'écran d'arrêt)
    page.wait_for_function("document.getElementById('now-sisters').textContent.includes('Autre quai')", timeout=20000)
    page.evaluate("document.getElementById('now-more').open = true")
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
    page.evaluate("document.getElementById('now-more').open = false")

    # 9. Validation par exception : on coche, « Terminé », et on ne demande que ce qui bloque
    first = page.locator("#now-lines .line-card").first
    boxes = first.locator("input[data-u], input[data-chk]")
    for i in range(boxes.count()):
        boxes.nth(i).check()
    check(f"{tag} : pas de choix de statut à faire sur l'écran d'arrêt", page.locator("#now-lines input[type=radio]").count() == 0)
    page.screenshot(path=str(OUT / f"{engine}_5_arret.png"), full_page=True)
    page.click("#now-done")                                                 # téléphone à 1,5 km : « Vérifier l'arrêt »
    page.wait_for_selector("#dlg-confirm[open]", timeout=10000)
    first_t = page.inner_text("#dlg-confirm-title")
    if first_t == "Vérifier l'arrêt":
        gps = first_t + " | " + page.inner_text("#dlg-confirm-text")
        audit(page, "confirmation GPS", a11y)
        page.click("#cf-back")                                              # « Ne pas valider »
        page.wait_for_function("!document.getElementById('dlg-confirm').open && !CHECKING")
        page.wait_for_timeout(200)
        check(f"{tag} : valider loin de l'arrêt demande confirmation (« Ne pas valider » ne valide rien)", "Position actuelle à 1,5 km de « Foin" in gps
              and f"0 / {n_day}" in page.inner_text("#run-count") and page.locator("#dlg-reason[open]").count() == 0, gps)
        guard(page)
        page.click("#now-done")
        page.wait_for_function("document.getElementById('dlg-confirm').open && document.getElementById('dlg-confirm-title').textContent === \"Vérifier l'arrêt\"", timeout=10000)
        page.click("#cf-ok")                                                # « Valider quand même »
    else:
        check(f"{tag} : valider loin de l'arrêt demande confirmation (« Ne pas valider » ne valide rien)", False, "pas de confirmation GPS : " + first_t)
    # des cases restent décochées : « Tout a été fait ? » (oui, tout est fait / non, il en reste / revenir à l'arrêt)
    page.wait_for_function("document.getElementById('dlg-confirm').open && document.getElementById('dlg-confirm-title').textContent.startsWith('Tout a été fait')", timeout=10000)
    q = page.inner_text("#dlg-confirm-title") + " | " + page.inner_text("#dlg-confirm-text")
    labels = [page.inner_text(x) for x in ("#cf-ok", "#cf-alt", "#cf-back")]
    audit(page, "tout a été fait ?", a11y)
    page.click("#cf-alt")                                                   # « Non, il en reste »
    page.wait_for_selector("#dlg-reason[open]")
    check(f"{tag} : « Tout a été fait ? » quand des cases restent décochées (ce qui reste est rappelé)", q.startswith("Tout a été fait à Foin")
          and "2 travaux ne sont pas cochés" in q and labels == ["Oui, tout est fait", "Non, il en reste", "Revenir à l'arrêt"], q)
    check(f"{tag} : « Ce qui n'a pas été fait » : seul le mobilier incomplet, quatre raisons en gros boutons", page.locator("#reason-left li").count() == 1
          and page.locator("#dlg-reason .reason-grid input[name=reason]").count() == 4)
    page.click("#dlg-reason button.ok")
    page.wait_for_timeout(200)
    check(f"{tag} : raison obligatoire", page.is_visible("#reason-err") and page.locator("#dlg-reason[open]").count() == 1)
    audit(page, "raisons", a11y)
    page.screenshot(path=str(OUT / f"{engine}_6_raisons.png"))
    page.locator('#dlg-reason label:has(input[value="piece"])').click()
    page.fill("#reason-cmt", "pièce à commander")
    page.click("#dlg-reason button.ok")
    page.wait_for_function(f"document.getElementById('run-count').textContent.includes('1 / {n_day}')", timeout=5000)
    s = store(page)
    lines = s["tours"][0]["lines"]
    nf = [l for l in lines if l["status"] == "non_fait"]
    faits = [l for l in lines if l["status"] == "fait"]
    check(f"{tag} : statuts déduits (fait / non fait + motif + commentaire)", len(faits) == 1 and nf and nf[0]["motif"] == "piece" and nf[0]["comment"] == "pièce à commander",
          f"{len(faits)} fait, {len(nf)} non fait")
    if n_day >= 3:
        page.click("#run-edit")
        page.wait_for_selector("#dlg-suite[open]")
        sr_lbl = page.inner_text("#suite-reorder").strip()
        page.click("#suite-reorder")                                        # V3.9 : résumé avant de changer la journée
        page.wait_for_function("""document.getElementById('dlg-confirm').open
            || /plus proches|réordonnés|moins de deux/.test(document.getElementById('toast-msg').textContent)""", timeout=15000)
        sm = ""
        if page.locator("#dlg-confirm[open]").count():
            sm = page.inner_text("#dlg-confirm-title") + " | " + page.inner_text("#dlg-confirm-text") + " | " + \
                " / ".join(page.inner_text(x) for x in ("#cf-ok", "#cf-alt", "#cf-back"))
            audit(page, "refaire la suite depuis ma position", a11y)
            page.screenshot(path=str(OUT / f"{engine}_9e_suite.png"))
            page.click("#cf-alt")                                           # « Réordonner seulement » : la journée garde ses arrêts
            page.wait_for_function("/réordonnés|moins de deux/.test(document.getElementById('toast-msg').textContent)", timeout=15000)
        ro = page.inner_text("#toast-msg")
        check(f"{tag} : « Refaire la suite depuis ma position » : résumé (Appliquer, Réordonner seulement, Annuler), puis arrêts réordonnés",
              sr_lbl == "Refaire la suite depuis ma position" and ("réordonnés depuis la position actuelle" in ro or "déjà les plus proches" in ro)
              and (not sm or ("dans la suite, retour au dépôt vers" in sm and sm.endswith("Appliquer / Réordonner seulement / Annuler"))), (sm or ro)[:200])
        page.click("#suite-done")
        page.wait_for_function("!document.getElementById('dlg-suite').open")
        guard(page)
    gp = page.evaluate("""async () => {
        // près de l'arrêt, nettement loin, position trop imprécise, écart du même ordre que la précision
        stopRunWatch();
        const saved = RUN_POS, s = curTour().sites.find(x => x.name.includes("Foin")), r = {};
        for (const [k, dlat, acc] of [["pres", 0.001, 15], ["loin", 0.0045, 15], ["imprecise", 0.0045, 300], ["douteuse", 0.00315, 200]]) {
            RUN_POS = { lat: s.lat + dlat, lon: s.lon, acc, at: Date.now() };
            r[k] = Math.round(await farFromSite(s));
        }
        RUN_POS = saved;
        return r;
    }""")
    check(f"{tag} : contrôle GPS : seulement si nettement loin (plus de 300 m et de 2 fois la précision)", gp["pres"] == 0 and 480 <= gp["loin"] <= 520
          and gp["imprecise"] == 0 and gp["douteuse"] == 0, json.dumps(gp))
    ctx.clear_permissions()                                                 # la suite sans localisation : la validation n'est jamais bloquée
    page.evaluate("stopRunWatch(); RUN_POS = null; Object.defineProperty(navigator, 'permissions', { value: undefined, configurable: true })")
    extra_done = 0
    if n_day >= 3:
        cur_name = page.inner_text("#now-name")
        bx = page.locator("#now-lines input[data-u], #now-lines input[data-chk]")
        for i in range(bx.count()):
            bx.nth(i).check()
        guard(page)
        # double appui (150 ms) : le 1er valide, le 2e tombe sur le « Terminé » de l'arrêt suivant et doit être ignoré
        page.evaluate("() => { const b = document.getElementById('now-done'); b.click(); setTimeout(() => b.click(), 150); }")
        page.wait_for_function(f"document.getElementById('run-count').textContent.includes('2 / {n_day}')", timeout=5000)
        page.wait_for_timeout(500)
        check(f"{tag} : tout coché → arrêt validé sans question", page.locator("#dlg-reason[open]").count() == 0 and page.locator("#dlg-confirm[open]").count() == 0, cur_name)
        check(f"{tag} : double appui sur « Arrêt terminé » : un seul arrêt validé", f"2 / {n_day}" in page.inner_text("#run-count") and page.locator("#dlg-reason[open]").count() == 0,
              page.inner_text("#run-count"))
        # « Rouvrir » l'arrêt validé par erreur, puis le revalider
        guard(page)
        rb = page.locator("#run-done li[data-site] [data-undo]").first
        rlab = rb.inner_text() + " · " + rb.get_attribute("aria-label")
        rb.click()
        page.wait_for_function(f"document.getElementById('run-count').textContent.includes('1 / {n_day}')", timeout=5000)
        reopened = page.inner_text("#now-name")
        guard(page)
        page.click("#now-done")
        page.wait_for_function(f"document.getElementById('run-count').textContent.includes('2 / {n_day}')", timeout=5000)
        check(f"{tag} : « Rouvrir » un arrêt validé pour le corriger, puis le revalider", rlab.startswith("Rouvrir · Rouvrir ") and reopened == cur_name, rlab)
        extra_done = 1

    # 10. Reprise après fermeture
    page.reload()
    page.wait_for_selector("#run:not([hidden])")
    check(f"{tag} : journée reprise après rechargement", f"{1 + extra_done} / {n_day} arrêts" in page.inner_text("#run-count"))

    # 11. « Maintenant » sur un arrêt plus loin dans la liste, passer, fin de journée
    guard(page)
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

    # 11a. « Arrêt terminé » sans rien cocher : « Oui, tout est fait » coche tout ; « Pas tout fait » alors que tout est coché ; urgence en cours de journée
    guard(page)
    cur3 = page.evaluate("(() => { const t = curTour(), s = currentSite(t, curDay(t)); return s ? s.id : null; })()")
    if cur3:
        n_before = int(re.match(r"\s*(\d+) /", page.inner_text("#run-count")).group(1))
        page.click("#now-done")
        page.wait_for_selector("#dlg-confirm[open]", timeout=10000)
        qt = page.inner_text("#dlg-confirm-title")
        page.click("#cf-ok")                                                # « Oui, tout est fait »
        page.wait_for_function(f"document.getElementById('run-count').textContent.trim().startsWith('{n_before + 1} /')", timeout=5000)
        st3 = [l["status"] for l in store(page)["tours"][0]["lines"] if l["site"] == cur3]
        check(f"{tag} : « Oui, tout est fait » : toutes les cases cochées, arrêt validé", qt.startswith("Tout a été fait") and st3 and all(x == "fait" for x in st3),
              f"{qt} {st3}")
    guard(page)
    if page.is_visible("#now-done"):
        bx = page.locator("#now-lines input[data-u], #now-lines input[data-chk]")
        for i in range(bx.count()):
            bx.nth(i).check()
        page.click("#now-partial")
        page.wait_for_timeout(200)
        check(f"{tag} : « Travaux non faits » alors que tout est coché : message, rien n'est validé", "Toutes les cases sont cochées" in page.inner_text("#toast-msg")
              and page.locator("#dlg-reason[open]").count() == 0, page.inner_text("#toast-msg"))
    out_ids = page.evaluate("(() => { const t = curTour(), d = curDay(t); return remainingSites(t).filter(s => s.lat != null && !d.order.includes(s.id)).map(s => s.id); })()")
    if out_ids:
        page.click("#run-exit")
        page.wait_for_selector("#panel-today:not([hidden])")
        ub2, ut2 = toggle_urgent(out_ids[0])
        page.click("#today-resume")
        page.wait_for_selector("#run:not([hidden])")
        nx = page.eval_on_selector_all("#run-next li[data-site]", "els => els.map(e => e.dataset.site)")
        check(f"{tag} : urgence pendant la journée : juste après l'arrêt en cours", "juste après l'arrêt en cours" in ut2 and nx[:1] == [out_ids[0]]
              and "Urgent" in page.inner_text("#run-next li[data-site]"), ut2)

    # 11c. « Modifier la suite » : Descendre, En premier, Retirer ; « Ajouter des arrêts » pendant la journée (après l'arrêt en cours)
    guard(page)
    page.click("#run-edit")
    page.wait_for_selector("#dlg-suite[open]")
    audit(page, "modifier la journée lancée", a11y)
    suite = lambda: page.eval_on_selector_all("#suite-list li[data-site]", "els => els.map(e => e.dataset.site)")
    rows0 = suite()
    if len(rows0) >= 3:
        page.locator("#suite-list li[data-site]").first.locator('[data-mv="down"]').click()
        rows1 = suite()
        page.locator("#suite-list li[data-site]").last.locator('[data-mv="top"]').click()
        rows2 = suite()
        cur_after = page.evaluate("(() => { const t = curTour(); return currentSite(t, curDay(t)).id; })()")
        check(f"{tag} : « Modifier la journée » lancée : Descendre, En premier (l'arrêt choisi devient l'arrêt en cours)", rows1[:2] == [rows0[1], rows0[0]]
              and rows2[0] == rows1[-1] and cur_after == rows2[0] and "En cours" in page.inner_text("#suite-list li[data-site]"), f"{len(rows0)} arrêts")
        rm_id = rows2[-1]
        page.locator(f"#suite-list li[data-site={json.dumps(rm_id)}] [data-rm]").click()
        page.wait_for_timeout(150)
        rt, rows3 = page.inner_text("#toast-msg"), suite()
        rm_site = page.evaluate(f"(() => {{ const t = curTour(), s = siteById(t, {json.dumps(rm_id)}); return {{ name: s.name, done: !!s.done, inDay: curDay(t).order.includes(s.id) }}; }})()")
        check(f"{tag} : « Retirer » : l'arrêt quitte la journée et reste dans le bon", rm_id not in rows3 and len(rows3) == len(rows2) - 1
              and "retiré de la journée" in rt and not rm_site["done"] and not rm_site["inDay"], rt)
        page.click("#suite-add")
        page.wait_for_selector("#dlg-add[open]")
        add_title = page.inner_text("#add-title")
        page.fill("#add-q", rm_site["name"])
        page.locator(f"#add-list li[data-site={json.dumps(rm_id)}] [data-addstop]").click()
        page.wait_for_function("document.getElementById('toast-msg').textContent.includes('ajouté à la journée en cours')", timeout=5000)
        at2 = page.inner_text("#toast-msg")
        page.click("#add-done")
        page.wait_for_function("!document.getElementById('dlg-add').open")
        rows4 = suite()
        check(f"{tag} : « Ajouter des arrêts » pendant la journée : inséré après l'arrêt en cours, là où il rallonge le moins",
              add_title == "Ajouter à la journée en cours" and rm_id in rows4 and rows4.index(rm_id) >= 1 and rows4[0] == rows3[0], at2)
        if page.is_visible("#suite-auto"):
            page.click("#suite-auto")
            page.wait_for_timeout(150)
            check(f"{tag} : « Revenir à l'ordre automatique » : l'arrêt en cours reste en tête", suite()[0] == rows4[0]
                  and "Suite recalculée" in page.inner_text("#toast-msg"))
    page.click("#suite-done")
    page.wait_for_function("!document.getElementById('dlg-suite').open")

    # 11b. « Annuler la journée » (confirmation), puis « Rétablir » : tout revient comme avant
    guard(page)
    before = store(page)["tours"][0]
    n_done = sum(1 for x in before["sites"] if x["done"])
    page.click("#cancel-day")
    page.wait_for_selector("#dlg-confirm[open]")
    ctext, alt = page.inner_text("#dlg-confirm-text"), page.inner_text("#cf-alt") if page.is_visible("#cf-alt") else ""
    page.click("#cf-ok")                                                    # « Annuler la journée »
    page.wait_for_selector("#panel-today:not([hidden])")
    tc = store(page)["tours"][0]
    check(f"{tag} : « Annuler la journée » : arrêts validés de nouveau à faire, journée non enregistrée", n_done >= 1 and not tc["days"]
          and not any(x["done"] for x in tc["sites"]) and "redeviendr" in ctext and alt == "Terminer la journée" and page.is_visible("#today-start"), ctext[:110])
    rest_lbl = page.inner_text("#toast-btn")
    page.click("#toast-btn")                                                # « Rétablir »
    page.wait_for_selector("#run:not([hidden])")
    tr = store(page)["tours"][0]
    check(f"{tag} : « Rétablir » remet la journée en cours comme avant", rest_lbl == "Rétablir" and tr["days"] == before["days"]
          and sum(1 for x in tr["sites"] if x["done"]) == n_done and [l["status"] for l in tr["lines"]] == [l["status"] for l in before["lines"]], f"{n_done} arrêts faits")
    guard(page)
    page.click("#end-day")
    page.wait_for_selector("#dlg-endday[open]")
    page.click('#dlg-endday button[value="end"]')
    page.wait_for_function("document.getElementById('finish-title').textContent.includes('terminée')")
    check(f"{tag} : écran de fin : rentrer au dépôt", page.locator("#depot-actions a.wz").count() == 1 and page.is_hidden("#run-edit-box"))
    fs = page.inner_text("#finish-summary")
    check(f"{tag} : écran de fin : bilan (faits, pas tout fait, reportés, durée)", bool(re.match(r"\d+ arrêts? faits?, 1 pas tout fait", fs)) and "Durée" in fs, fs)
    audit(page, "fin de journée", a11y)
    page.screenshot(path=str(OUT / f"{engine}_7_fin.png"), full_page=True)

    # 12. Compte rendu : texte + CSV (sur iPhone : feuille de partage ; ici : CSV téléchargé, résumé copié si possible)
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
    check(f"{tag} : compte rendu CSV (15 lignes, statuts, motif, total)", len(data_r) == 15 and rows[-1][4] == "TOTAL fait"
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
    check(f"{tag} : progression du bon mise à jour", page.inner_text("#st-lines") == f"{treated}/15", page.inner_text("#st-lines"))
    check(f"{tag} : ligne « non faite » dans « À refaire »", page.inner_text("#st-redo") == "1", page.inner_text("#st-redo"))
    check(f"{tag} : journée 1 enregistrée", "J1" in page.text_content("#days-list"))
    wt = page.text_content("#works-title")
    check(f"{tag} : « Travaux du bon » : reste à faire après la journée", wt.startswith("Travaux du bon : reste ") and wt.endswith(" sur 19"), wt)

    # 12b. Journée terminée : carte sur « Aujourd'hui », détail de la journée (carte, travaux, arrêts), historique, texte du compte rendu
    page.click("#tab-today")
    page.wait_for_selector("#today-done:not([hidden])")
    dc = page.inner_text("#today-done")
    check(f"{tag} : journée terminée : carte en haut d'« Aujourd'hui » (bilan, horaires, à refaire)", dc.startswith("Journée 1 terminée")
          and "1 pas tout fait" in dc and "À refaire : Foin" in dc, dc.replace("\n", " | ")[:170])
    page.click("#today-done-view")
    page.wait_for_selector("#dlg-day[open]")
    page.wait_for_function("document.querySelectorAll('#day-map .map-pin').length > 0", timeout=10000)
    r1 = page.evaluate("""() => { const t = curTour(), r = dayReport(t, t.days[0]), placed = a => a.filter(s => s.lat != null).length;
        return { full: placed(r.full), partial: placed(r.partial), later: placed(r.later), n: r.done.length + r.later.length,
                 ok: document.querySelectorAll('#day-map .map-pin.day-ok').length, ko: document.querySelectorAll('#day-map .map-pin.day-ko').length,
                 rep: document.querySelectorAll('#day-map .map-pin.day-later').length, arrets: document.querySelectorAll('#day-list li').length,
                 heures: document.getElementById('day-hours').textContent, tuiles: document.querySelectorAll('#day-works .tile').length }; }""")
    check(f"{tag} : détail de la journée : carte (faits, pas tout faits, reportés), horaires, travaux faits, liste des arrêts", r1["ok"] == r1["full"]
          and r1["ko"] == r1["partial"] == 1 and r1["rep"] == r1["later"] and r1["arrets"] == r1["n"] and r1["heures"].startswith("De ") and r1["tuiles"] >= 1,
          json.dumps(r1, ensure_ascii=False))
    audit(page, "détail de la journée", a11y)
    page.screenshot(path=str(OUT / f"{engine}_8_journee.png"), full_page=True)
    page.click("#day-close")
    page.wait_for_function("!document.getElementById('dlg-day').open")
    page.click("#today-days")
    page.wait_for_selector("#dlg-days[open]")
    hist = page.inner_text("#days-all")
    check(f"{tag} : journées réalisées : historique du bon", hist.startswith("Journée 1,") and page.locator("#days-all [data-dayview]").count() == 1, hist[:100])
    page.click("#days-close")
    page.wait_for_function("!document.getElementById('dlg-days').open")
    rt = page.evaluate("reportText(curTour(), curTour().days[0])")
    check(f"{tag} : texte du compte rendu, prêt à coller dans un message", rt.startswith("bon synthetique, journée 1 du ") and "Pas tout fait à Foin de Craux (Istres) : " in rt
          and "raison : pièce manquante" in rt and "commentaire : « pièce à commander »" in rt and not TU.search(rt), rt.replace("\n", " | ")[:220])

    # 12d. V3.9, journée 2 : « Ajouter un travail » sous les travaux ; « Refaire aujourd'hui » un arrêt fait en journée 1 (cases gardées,
    # historique juste, rien compté deux fois) ; position d'un mobilier corrigée sur place (précision exigée, choix du mobilier) ;
    # arrêt hors du bon et arrêt créé à ma position depuis « Ajouter des arrêts » ; suite refaite depuis ma position ; proposition
    # des arrêts du bon tout près quand le prochain arrêt est loin
    ctx.grant_permissions(["geolocation"])
    # GPS de test identique dans les deux moteurs : l'émulation de WebKit ne transmet pas la précision (« accuracy »),
    # indispensable ici (précision exigée de 25 m). Les vrais appels de localisation sont vérifiés plus haut (journée 1).
    page.evaluate("""() => {
        const pos = () => ({ coords: { latitude: TESTGPS.lat, longitude: TESTGPS.lon, accuracy: TESTGPS.acc }, timestamp: Date.now() });
        window.TESTGPS = { lat: 43.5, lon: 5, acc: 10, n: 0, w: new Map() };
        window.setTestGps = (lat, lon, acc) => { Object.assign(TESTGPS, { lat, lon, acc }); for (const ok of TESTGPS.w.values()) setTimeout(() => ok(pos()), 0); };
        Object.defineProperty(navigator, "geolocation", { configurable: true, value: {
            getCurrentPosition: (ok) => setTimeout(() => ok(pos()), 20),
            watchPosition: (ok) => { const id = ++TESTGPS.n; TESTGPS.w.set(id, ok); setTimeout(() => TESTGPS.w.has(id) && ok(pos()), 20); return id; },
            clearWatch: id => TESTGPS.w.delete(id) } });
        stopRunWatch();
    }""")

    def put_me(lat, lon, acc=10):              # position du téléphone (GPS de test) et position suivie par l'application
        page.evaluate(f"setTestGps({lat}, {lon}, {acc}); RUN_POS = {{ lat: {lat}, lon: {lon}, acc: {acc}, at: Date.now() }}; RUN_POS_AT = Date.now();")

    plain = lambda x: unicodedata.normalize("NFD", x).encode("ascii", "ignore").decode().lower()

    def toast_has(txt, timeout=8000):
        page.wait_for_function(f"document.getElementById('toast-msg').textContent.includes({json.dumps(txt)})", timeout=timeout)
        return page.inner_text("#toast-msg")

    js_site = lambda sid: page.evaluate(f"""(() => {{ const t = curTour(), s = siteById(t, {json.dumps(sid)}), d = curDay(t);
        return {{ id: s.id, name: s.name, done: !!s.done, day: s.day, lat: s.lat, lon: s.lon, passes: (s.passes || []).map(p => p.day),
                  inDay: !!(d && d.order.includes(s.id)), cur: !!(d && currentSite(t, d) && currentSite(t, d).id === s.id),
                  lines: linesOf(t, s).map(L => ({{ id: L.id, lat: L.lat, lon: L.lon, posFix: L.posFix || null, flags: L.flags.map(f => f.k),
                                                    done: L.tasks.map(x => x.done.filter(Boolean).length) }})) }}; }})()""")
    j1 = page.evaluate("""(() => { const t = curTour(), r = dayReport(t, t.days[0]);
        return { full: r.full.filter(s => s.lat != null).map(s => s.id), done: r.done.length, rows: JSON.stringify(r.rows) }; })()""")
    page.evaluate("FIX_WAIT = 1500")
    page.click("#today-start")
    page.wait_for_selector("#run:not([hidden])")
    page.evaluate("(() => { const t = curTour(), d = curDay(t); d.e = minutesNow() + 300; d.p = 0; saveStore(); renderRun(); })()")
    guard(page)
    ab = page.evaluate("""() => { const c = [...document.querySelectorAll('#now-lines .line-card')], b = c.map(x => x.querySelector('[data-works]')), m = document.getElementById('now-more');
        return { txt: [...new Set(b.map(x => x && x.textContent.trim()))], vis: b.every(x => x && x.offsetWidth && x.offsetHeight), more: m.open,
                 sum: m.querySelector('summary').textContent.trim() }; }""")
    page.screenshot(path=str(OUT / f"{engine}_9_arret.png"), full_page=True)
    check(f"{tag} : « Modifier les travaux » sous la liste des travaux de chaque mobilier", ab["txt"] == ["Modifier les travaux"] and ab["vis"]
          and not ab["more"] and "tâche" not in ab["sum"], json.dumps(ab, ensure_ascii=False))

    # « Refaire aujourd'hui » depuis « Ajouter des arrêts » : sur place, l'arrêt devient l'arrêt en cours
    redo_id = j1["full"][0] if j1["full"] else None
    if redo_id:
        r0 = js_site(redo_id)
        put_me(r0["lat"], r0["lon"])
        page.click("#run-edit")
        page.wait_for_selector("#dlg-suite[open]")
        page.click("#suite-add")
        page.wait_for_selector("#dlg-add[open]")
        hint = page.inner_text("#add-hint")
        page.fill("#add-q", r0["name"])
        page.wait_for_selector(f"#add-redo li[data-site={json.dumps(redo_id)}] [data-redo]", timeout=5000)
        audit(page, "ajouter des arrêts (déjà faits, hors du bon)", a11y)
        page.screenshot(path=str(OUT / f"{engine}_9a_refaire.png"))
        rh = page.inner_text("#add-redo-h") + " | " + page.inner_text(f"#add-redo li[data-site={json.dumps(redo_id)}]")
        net_names = page.inner_text("#add-net") if page.is_visible("#add-net") else ""
        page.locator(f"#add-redo li[data-site={json.dumps(redo_id)}] [data-redo]").click()
        rt1 = toast_has("à refaire")
        r1 = js_site(redo_id)
        check(f"{tag} : « Ajouter des arrêts » trie depuis la position actuelle ; un arrêt déjà fait se retrouve en cherchant (« Déjà faits »), pas dans « Hors du bon »",
              "de la position actuelle" in hint and rh.startswith("Déjà faits, à refaire") and "Refaire" in rh and plain(r0["name"]) not in plain(net_names),
              rh.replace("\n", " ")[:120] + (" | hors du bon : " + net_names.replace("\n", " ")[:80] if net_names else ""))
        check(f"{tag} : « Refaire » sur place : arrêt rouvert en arrêt en cours, cases gardées, passage de la journée 1 conservé",
              "c'est l'arrêt en cours" in rt1 and "Les cases déjà cochées le restent" in rt1 and not r1["done"] and r1["cur"] and r1["passes"] == [1]
              and [l["done"] for l in r1["lines"]] == [l["done"] for l in r0["lines"]], rt1)
        page.click("#add-done")
        page.wait_for_function("!document.getElementById('dlg-add').open")
        page.click("#suite-done")
        page.wait_for_function("!document.getElementById('dlg-suite').open")
        guard(page)
        # le travail fait en plus aujourd'hui : « Modifier les travaux », « Autre travail », coché, puis « Arrêt terminé »
        page.locator("#now-lines [data-works]").first.click()
        page.wait_for_selector("#dlg-works[open]")
        audit(page, "modifier les travaux", a11y)
        page.select_option("#we-add", "autre")
        page.fill("#we-other-txt", "Porte changée")
        page.click("#we-other-add")
        tk = [page.inner_text("#we-title"), page.locator("#we-list li").count() == len(r0["lines"][0]["done"]) + 1, page.is_hidden("#we-other")]
        page.screenshot(path=str(OUT / f"{engine}_9c_travaux.png"))
        page.click("#we-ok")
        toast_has("Travaux modifiés")
        nb = page.locator("#now-lines input[data-u]:not(:checked), #now-lines input[data-chk]:not(:checked)")
        n_unchecked = nb.count()
        for i in range(n_unchecked):
            nb.first.check()
        guard(page)
        n_before = int(re.match(r"\s*(\d+) /", page.inner_text("#run-count")).group(1))
        page.click("#now-done")
        page.wait_for_function(f"document.getElementById('run-count').textContent.trim().startsWith('{n_before + 1} /')", timeout=8000)
        r2 = js_site(redo_id)
        rep = page.evaluate("""(id) => { const t = curTour(), a = dayReport(t, t.days[0]), b = dayReport(t, t.days[1]);
            return { j1done: a.done.some(s => s.id === id), j1n: a.done.length, j1rows: JSON.stringify(a.rows), j2done: b.done.some(s => s.id === id),
                     j2rows: b.rows, txt: reportText(t, t.days[1]) }; }""", redo_id)
        csv = page.evaluate("reportCSV(curTour())").split("\r\n")
        hd = csv[0].split(";")
        jcol = {r.split(";")[hd.index("Journée")] for r in csv[1:-1] if r.split(";")[hd.index("Nom de l'arrêt")] and r0["name"].split(" / ")[0] in r}
        check(f"{tag} : « Modifier les travaux » : travail ajouté (« Autre »), cases restées cochées", tk == ["Modifier les travaux", True, True]
              and n_unchecked == 1, json.dumps(tk, ensure_ascii=False))
        check(f"{tag} : arrêt refait validé : date et journée du jour, journée 1 inchangée (historique et travaux), journée 2 ne compte que le travail du jour",
              r2["done"] and r2["day"] == 2 and r2["passes"] == [1] and rep["j1done"] and rep["j1n"] == j1["done"] and rep["j1rows"] == j1["rows"]
              and rep["j2done"] and [(x["label"], x["n"]) for x in rep["j2rows"]] == [("Porte changée", 1)], json.dumps(rep["j2rows"], ensure_ascii=False))
        check(f"{tag} : compte rendu : « Refaits : … (déjà fait le …) », colonne Journée « J1, J2 »", f"Refaits : {r0['name']} (déjà fait le " in rep["txt"]
              and jcol == {"J1, J2"}, f"{sorted(jcol)} | " + rep["txt"].replace("\n", " | ")[-160:])

    # « Refaire aujourd'hui » depuis la fiche, puis « Annuler » : l'arrêt redevient fait comme avant
    other = next((x for x in j1["full"] if x != redo_id), None)
    if other:
        o0 = js_site(other)
        page.evaluate(f"openSite({json.dumps(other)})")
        page.wait_for_selector("#dlg-site[open]")
        fl = [page.inner_text("#site-redo").strip() if page.is_visible("#site-redo") else "", page.inner_text("#site-state")]
        page.click("#site-redo")
        rt2 = toast_has("à refaire")
        o1 = js_site(other)
        page.click("#site-close")
        page.wait_for_function("!document.getElementById('dlg-site').open")
        page.click("#toast-btn")                                                # « Annuler »
        page.wait_for_timeout(150)
        o2 = js_site(other)
        check(f"{tag} : fiche d'un arrêt fait : « Refaire aujourd'hui », puis « Annuler » le remet comme avant", fl[0] == "Refaire aujourd'hui"
              and fl[1].startswith("Fait le") and o1["inDay"] and not o1["done"] and o2["done"] and o2["day"] == 1 and not o2["inDay"] and not o2["passes"],
              f"{fl} | {rt2}")

    # Position d'un mobilier corrigée sur place (écran de l'arrêt) : précision exigée, distance annoncée, compte rendu
    guard(page)
    cur = page.evaluate("(() => { const t = curTour(), s = currentSite(t, curDay(t)); return s && s.lat != null ? s.id : null; })()")
    if cur:
        c0 = js_site(cur)
        put_me(c0["lat"] + 0.001, c0["lon"], 80)
        page.locator("#now-lines [data-fixline]").first.click()
        page.wait_for_function("document.getElementById('dlg-confirm').open", timeout=8000)
        imp = page.inner_text("#dlg-confirm-title") + " | " + page.inner_text("#dlg-confirm-text")
        page.click("#cf-back")
        page.wait_for_function("!document.getElementById('dlg-confirm').open")
        put_me(c0["lat"] + 0.001, c0["lon"], 8)
        page.locator("#now-lines [data-fixline]").first.click()
        page.wait_for_selector("#dlg-fixpos[open]", timeout=8000)
        audit(page, "corriger la position", a11y)
        page.screenshot(path=str(OUT / f"{engine}_9b_position.png"))
        fx_txt, choose = page.inner_text("#fixpos-text"), page.is_visible("#fixpos-lines")
        if choose:
            page.click("#fixpos-ok")
            page.wait_for_selector("#fixpos-err:not([hidden])", timeout=3000)
            page.locator("#fixpos-lines input[name=fixline]").first.check()
        page.click("#fixpos-ok")
        fxt = toast_has("corrigée : déplacée de")
        c1 = js_site(cur)
        moved = [l for l in c1["lines"] if l["posFix"]]
        L1 = moved[0] if moved else {"lat": 0, "posFix": {"d": 0}, "flags": []}
        one = not choose and len(c0["lines"]) == 1                              # un seul mobilier : 111 m annoncés
        check(f"{tag} : « Corriger la position ici » : refusé si le GPS est imprécis (80 m), puis mobilier déplacé (distance annoncée)",
              imp.startswith("Position trop imprécise") and "80 m" in imp and len(moved) == 1 and abs(L1["lat"] - (c0["lat"] + 0.001)) < 1e-9
              and "pos_manuel" in L1["flags"] and abs(c1["lat"] - c0["lat"]) > 1e-6
              and (not one or ("111 m" in fx_txt and "111 m" in fxt and 100 <= L1["posFix"]["d"] <= 125)), f"{imp[:60]} | {fx_txt[:90]} | {fxt}")
        dj = "Position déjà juste"
        if one:
            page.locator("#now-lines [data-fixline]").first.click()             # déjà juste : rien ne change
            dj = toast_has("Position déjà juste")
        rp = page.evaluate("reportText(curTour(), curDay(curTour()))")
        page.evaluate(f"openSite({json.dumps(cur)})")
        page.wait_for_selector("#dlg-site[open]")
        note = page.inner_text("#site-lines")
        page.click("#site-close")
        page.wait_for_function("!document.getElementById('dlg-site').open")
        check(f"{tag} : position corrigée : signalée dans la fiche et le compte rendu", "Position corrigée sur place le" in note
              and "Positions corrigées sur place : " in rp and (not one or "déplacé de 111 m" in rp) and dj.startswith("Position déjà juste"), rp.replace("\n", " | ")[-150:])
    gare = page.evaluate("(() => { const s = curTour().sites.find(x => x.lineIds.length >= 3); return s ? s.id : null; })()")
    if gare:                                                                    # arrêt à plusieurs mobiliers : on choisit lequel
        g0 = js_site(gare)
        put_me(g0["lines"][1]["lat"] + 0.0005, g0["lines"][1]["lon"], 6)
        page.evaluate(f"openFixPos(curTour(), siteById(curTour(), {json.dumps(gare)}))")
        page.wait_for_selector("#dlg-fixpos[open]", timeout=8000)
        n_opts = page.locator("#fixpos-lines input[name=fixline]").count()
        page.click("#fixpos-ok")
        page.wait_for_selector("#fixpos-err:not([hidden])", timeout=3000)
        page.locator("#fixpos-lines input[name=fixline]").nth(1).check()
        page.click("#fixpos-ok")
        toast_has("corrigée : déplacée de")
        g1 = js_site(gare)
        ch = [i for i, (a, b) in enumerate(zip(g0["lines"], g1["lines"])) if a["lat"] != b["lat"]]
        check(f"{tag} : arrêt à plusieurs mobiliers : choix obligatoire, seul le mobilier choisi est déplacé", n_opts == len(g0["lines"]) >= 3 and ch == [1], f"{n_opts} mobiliers, déplacés {ch}")

    # Arrêt hors du bon (réseau) et arrêt créé à ma position, depuis « Ajouter des arrêts »
    guard(page)
    net = page.evaluate("""(() => { const t = curTour();
        const g = GROUPS.find(g => /istres|miramas/i.test(g.commune) && g.name.length > 6 && g.quais.length === 1
            && !t.lines.some(L => L.lat != null && dist(L, g.quais[0]) < 300) && search(g.name, false).length <= 3);
        return g ? { name: g.name, lat: g.quais[0].lat, lon: g.quais[0].lon } : null; })()""")
    if net:
        put_me(net["lat"] + 0.002, net["lon"])
        page.click("#run-edit")
        page.wait_for_selector("#dlg-suite[open]")
        page.click("#suite-add")
        page.wait_for_selector("#dlg-add[open]")
        cur_name = page.evaluate("(() => { const t = curTour(); return currentSite(t, curDay(t)).name; })()")
        page.fill("#add-q", cur_name)
        page.wait_for_timeout(150)
        inday = page.inner_text("#add-inday") if page.is_visible("#add-inday") else ""
        page.fill("#add-q", net["name"])
        page.wait_for_selector("#add-net li[data-net] [data-addnet]", timeout=5000)
        first_net = page.inner_text("#add-net li[data-net]")
        page.locator("#add-net li[data-net] [data-addnet]").first.click()
        page.wait_for_selector("#dlg-task[open]")
        nt = [page.inner_text("#dlg-task-title"), page.is_hidden("#task-quai-row"), page.is_visible("#task-hint"), page.inner_text("#task-ok")]
        audit(page, "arrêt hors du bon", a11y)
        page.screenshot(path=str(OUT / f"{engine}_9c_hors_bon.png"))
        page.select_option("#task-presta", index=0)
        page.click("#dlg-task button.ok")
        nt_toast = toast_has("(hors du bon) ajouté à la journée en cours")
        ns = page.evaluate(f"""(() => {{ const t = curTour(), L = t.lines.find(x => x.manual && x.name === {json.dumps(net['name'])}), s = L && siteById(t, L.site);
            return L ? {{ tasks: L.tasks.length, added: !!L.tasks[0].added, inDay: curDay(t).order.includes(s.id) }} : null; }})()""")
        check(f"{tag} : « Ajouter des arrêts » : arrêt déjà dans la journée signalé ; arrêt du réseau hors du bon ajouté avec son travail",
              inday.startswith("Déjà dans la journée : ") and cur_name in inday and net["name"] in first_net and "à 2" in first_net
              and nt == ["Arrêt hors du bon", True, True, "Ajouter l'arrêt"] and ns and ns["tasks"] == 1 and ns["added"] and ns["inDay"], nt_toast)
        put_me(net["lat"] + 0.004, net["lon"] + 0.004, 6)
        page.click("#add-create")
        page.wait_for_selector("#dlg-task[open]", timeout=8000)
        ct = [page.inner_text("#dlg-task-title"), page.is_visible("#task-name-row"), page.is_hidden("#task-quai-row")]
        audit(page, "créer un arrêt à ma position", a11y)
        page.select_option("#task-presta", "autre")
        page.fill("#task-note", "Poteau à redresser")
        page.click("#dlg-task button.ok")                                       # nom obligatoire
        page.wait_for_timeout(200)
        still = page.locator("#dlg-task[open]").count() == 1
        page.fill("#task-name", "Arrêt test créé")
        page.click("#dlg-task button.ok")
        ctt = toast_has("créé à la position actuelle")
        page.wait_for_function("!document.getElementById('dlg-add').open && !document.getElementById('dlg-suite').open", timeout=5000)
        csv = page.evaluate("reportCSV(curTour())").split("\r\n")
        hd = csv[0].split(";")
        crow = next((r.split(";") for r in csv[1:] if ";Arrêt test créé;" in r), None)
        check(f"{tag} : « Créer un arrêt à ma position » : nom obligatoire, arrêt en cours, compte rendu (ligne ajoutée sur place)",
              ct == ["Créer un arrêt à ma position", True, True] and still and page.inner_text("#now-name") == "Arrêt test créé" and crow
              and crow[hd.index("Ligne ajoutée")] == "oui (sur place)" and crow[hd.index("Position corrigée sur place")].startswith("arrêt créé sur place"), ctt)

    # « Refaire la suite depuis ma position » : arrêt du bon proche ajouté (Appliquer), arrêts éloignés proposés au retrait (Annuler)
    guard(page)
    page.click("#run-edit")
    page.wait_for_selector("#dlg-suite[open]")
    rows_s = page.eval_on_selector_all("#suite-list li[data-site]", "els => els.map(e => e.dataset.site)")
    xs = page.evaluate("""(ids) => { const t = curTour(); return ids.slice(1).map(id => siteById(t, id)).filter(s => s.lat != null).map(s => s.id); }""", rows_s)
    if xs:
        x_id = xs[-1]
        page.locator(f"#suite-list li[data-site={json.dumps(x_id)}] [data-rm]").click()
        toast_has("retiré de la journée")
        x0 = js_site(x_id)
        put_me(x0["lat"], x0["lon"])
        page.click("#suite-reorder")
        page.wait_for_selector("#dlg-confirm[open]", timeout=15000)
        st1 = page.inner_text("#dlg-confirm-text")
        page.click("#cf-ok")                                                    # « Appliquer »
        st1t = toast_has("Suite refaite depuis la position actuelle")
        x1 = js_site(x_id)
        x_first = page.evaluate(f"""(() => {{ const t = curTour(), l = leftOfDay(t, curDay(t)), i = l.findIndex(s => s.id === {json.dumps(x_id)});
            return i >= 0 && l.slice(0, i).every(s => s.urgent); }})()""")
        order_a = page.evaluate("curDay(curTour()).order.slice()")
        page.evaluate("(() => { const d = curDay(curTour()); d.e = minutesNow() + 15; })()")
        page.click("#suite-reorder")
        page.wait_for_selector("#dlg-confirm[open]", timeout=15000)
        st2 = page.inner_text("#dlg-confirm-text")
        page.click("#cf-back")                                                  # « Annuler » : rien ne change
        page.wait_for_function("!document.getElementById('dlg-confirm').open")
        order_b = page.evaluate("curDay(curTour()).order.slice()")
        page.evaluate("(() => { const d = curDay(curTour()); d.e = minutesNow() + 300; saveStore(); })()")
        check(f"{tag} : « Refaire la suite depuis ma position » : l'arrêt du bon où l'on se trouve passe en premier, après les urgences (Appliquer)",
              ("arrêt proche ajouté" in st1 or "arrêts proches ajoutés" in st1) and x0["name"] in st1 and x1["inDay"] and x_first, st1[:160])
        check(f"{tag} : fin de journée proche : arrêts éloignés remis dans le bon (résumé), « Annuler » ne change rien",
              "remis dans le bon" in st2 and order_a == order_b, st2[:160])
    page.click("#suite-done")
    page.wait_for_function("!document.getElementById('dlg-suite').open")

    # Proposition : le prochain arrêt est loin, un arrêt du bon prévu un autre jour est tout près
    guard(page)
    sg = page.evaluate("""(() => { const t = curTour(), d = curDay(t), left = leftOfDay(t, d), c = left[0];
        if (!c || c.lat == null) return null;
        let y = plannable(t).find(s => !d.order.includes(s.id) && s.id !== c.id);
        if (!y) { y = left.slice(1).reverse().find(s => s.lat != null); if (!y) return null; d.order = d.order.filter(id => id !== y.id); }
        y.lat = c.lat + 0.0025; y.lon = c.lon;                                 // à 280 m de l'arrêt en cours (données du test)
        for (const L of linesOf(t, y)) { L.lat = y.lat; L.lon = y.lon; }
        let far = leftOfDay(t, d).slice(1).find(s => s.lat != null && dist(c, s) > 1500);
        if (!far) { far = leftOfDay(t, d).slice(1).find(s => s.lat != null);   // sinon : un arrêt de la journée éloigné de 2 km (données du test)
                    if (far) { far.lat = c.lat + 0.02; far.lon = c.lon; for (const L of linesOf(t, far)) { L.lat = far.lat; L.lon = far.lon; } } }
        if (far) setLeft(t, d, [c.id, far.id, ...leftOfDay(t, d).map(s => s.id).filter(id => id !== c.id && id !== far.id)]);
        for (const s of plannable(t)) if (s !== y && !d.order.includes(s.id) && dist(c, s) <= 500) d.noSuggest = [...(d.noSuggest || []), s.id];
        saveStore(); renderRun();
        return { c: c.id, y: y.id, yname: y.name, far: far ? far.name : null, lat: c.lat, lon: c.lon }; })()""")
    if sg:
        put_me(sg["lat"], sg["lon"])
        bx = page.locator("#now-lines input[data-u]:not(:checked), #now-lines input[data-chk]:not(:checked)")
        while bx.count():
            bx.first.check()
        guard(page)
        page.click("#now-done")
        page.wait_for_selector("#run-suggest:not([hidden])", timeout=8000)
        sug = page.inner_text("#run-suggest")
        audit(page, "proposition d'arrêts tout près", a11y)
        page.locator("#run-suggest").scroll_into_view_if_needed()
        page.screenshot(path=str(OUT / f"{engine}_9d_proposition.png"))
        page.locator(f"#suggest-list li[data-site={json.dumps(sg['y'])}] [data-sugadd]").click()
        sat = toast_has("avant la suite")
        y1 = js_site(sg["y"])
        lead = f"Le prochain arrêt, « {sg['far']} », est à" if sg["far"] else "Les arrêts prévus aujourd'hui sont faits."
        check(f"{tag} : proposition après validation : prochain arrêt loin, arrêt du bon à moins de 500 m, ajouté en arrêt en cours",
              lead in sug and sg["yname"] in sug and "à 2" in sug and y1["cur"] and page.is_hidden("#run-suggest"), sat)
        ign = page.evaluate("""(() => { const t = curTour(), d = curDay(t), z = plannable(t).find(s => !d.order.includes(s.id));
            if (!z) return null; SUGGEST = { day: d.n, ids: [z.id], ref: { lat: z.lat, lon: z.lon }, next: null }; renderRun(); return z.id; })()""")
        if ign:
            page.wait_for_selector("#run-suggest:not([hidden])", timeout=3000)
            page.click("#suggest-no")
            page.wait_for_selector("#run-suggest", state="hidden", timeout=3000)
            check(f"{tag} : « Ignorer » : la proposition disparaît et n'est plus refaite ce jour-là",
                  ign in page.evaluate("curDay(curTour()).noSuggest || []"))
    else:
        check(f"{tag} : proposition après validation (configuration de test introuvable)", False, "aucun arrêt loin")

    # Fin de la journée 2 : compte rendu (refait, position corrigée), journée 1 toujours complète
    guard(page)
    page.click("#end-day")
    page.wait_for_selector("#dlg-endday[open]")
    page.click('#dlg-endday button[value="end"]')
    page.wait_for_function("document.getElementById('finish-title').textContent.includes('terminée')")
    r2t = page.evaluate("reportText(curTour(), curTour().days[1])")
    check(f"{tag} : journée 2 terminée : compte rendu avec « Refaits » et « Positions corrigées sur place »", r2t.startswith("bon synthetique, journée 2 du ")
          and (not redo_id or "Refaits : " in r2t) and (not cur or "Positions corrigées sur place : " in r2t) and not TU.search(r2t), r2t.replace("\n", " | ")[:220])
    page.click("#depot-actions [data-back]")
    page.wait_for_selector("#panel-today:not([hidden])")

    # 12c. Urgence reçue par SMS ou téléphone, hors du bon : « Ajouter en urgence » depuis la recherche (Cougnaou, Bouc-Bel-Air)
    page.click("#tab-search")
    page.fill("#search-input", "23939")
    page.wait_for_selector("#results .urgent-btn", timeout=10000)
    page.locator("#results .urgent-btn").first.click()
    page.wait_for_selector("#dlg-urgent[open]")
    audit(page, "ajout en urgence", a11y)
    page.click("#dlg-urgent button.ok")
    page.wait_for_timeout(150)
    empty_err = page.is_visible("#urgent-err") and page.locator("#dlg-urgent[open]").count() == 1
    page.fill("#urgent-what", "Vitre cassée à remplacer")
    page.click("#dlg-urgent button.ok")
    page.wait_for_function("!document.getElementById('dlg-urgent').open")
    page.wait_for_function("document.getElementById('toast-msg').textContent.startsWith('Urgence ajoutée')", timeout=5000)
    utoast = page.inner_text("#toast-msg")
    page.click("#tab-today")
    page.wait_for_selector("#today-card:not([hidden])")
    first_u = page.inner_text("#today-list li:first-child")
    check(f"{tag} : « Ajouter en urgence » depuis la recherche : travail décrit (obligatoire), arrêt en tête de la prochaine journée",
          empty_err and "en tête de la prochaine journée" in utoast and first_u.split("\n")[1].startswith("Cougnaou") and "Urgent" in first_u
          and "Vitre cassée à remplacer" in first_u, f'{empty_err} : {utoast} : ' + first_u.replace("\n", " | "))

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
    check(f"{tag} : hors ligne, journée et liste disponibles", page.is_visible("#today-card") and re.search(r"\d+ arrêts? faits? sur \d+", page.inner_text("#today-progress")),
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
    jr = page.evaluate("({ url: LOG_URL, robot: navigator.webdriver })")
    check(f"{tag} : journal d'utilisation branché (Google Sheets), muet pendant les tests, signalé à l'écran",
          jr["url"].startswith("https://script.google.com/macros/s/") and (not jr["robot"] or not sent_log) and page.is_visible("#foot-log"),
          f"{len(sent_log)} envois pendant les tests")
    src = page.evaluate("document.documentElement.outerHTML")
    check(f"{tag} : aucun « · » ni « × » dans l'application (page et code)", "·" not in src and "×" not in src,
          ", ".join(sorted({src[max(0, m.start() - 20):m.start() + 5] for m in re.finditer("[·×]", src)}))[:160])
    check(f"{tag} : aucun tutoiement à l'écran", not TU.search(body), (TU.search(body).group(0) if TU.search(body) else ""))
    names = [f"{w} : {m}" for w, r in a11y for m in r["missing"]]
    low = [f"{w} : {m}" for w, r in a11y for m in r["low"]]
    check(f"{tag} : boutons et champs nommés pour VoiceOver / TalkBack ({len(a11y)} écrans)", len(a11y) >= 9 and not names, " | ".join(names[:4]))
    check(f"{tag} : contraste du texte suffisant (WCAG AA, {len(a11y)} écrans)", len(a11y) >= 9 and not low, " | ".join(low[:4]))
    check(f"{tag} : aucune erreur JavaScript", not errors, " | ".join(errors[:3]))
    browser.close()


# ---------------------------------------------------------------- V3.10 : scénario à part (bon synthétique « Bon A », puis « Bon B » qui reprend des mobiliers)
# Heure du téléphone fixée (lundi 21 décembre 2026, fuseau de Paris) : horaires, jours fériés et comptes rendus vérifiés à la minute.
BON_A = """Page;Ligne;Code Pégase;Commune;Nom de l'arrêt;Localisation X WGS84;Localisation Y WGS84;Type de Mobilier;3.1 Fond de cadre poteau;3.2 Plexi poteau;3.3 Porte poteau;2.1 AB fond de cadre;2.2 AB vitre;6.1 Pose d'affiche;Observations URBANEO;Observations METROPOLE;Vérification
1;1;23709;MIRAMAS;Cabasse;5,023534;43,588833;elite;1;1;;;;;;affiche déchirée;
1;2;23709;MIRAMAS;Cabasse;5,023534;43,588833;abri;1;;;;;;;;
1;3;23603;ISTRES;AFPA;4,988757;43,489321;signature;;2;;;;;;;
1;4;20791;ISTRES;Arnavaux quai 1;4,993871;43,514552;Gayant;;;;;;1;;;
1;5;;ISTRES;Arnavaux quai 2;4,993871;43,514957;cirrus;;;;;1;;;;
1;6;22418;ISTRES;Bellons;4,976757;43,527114;signature + abri béton;1;;;;;;;;
1;7;25360;ISTRES;Ajoncs;4,971302;43,503775;;;;;;;1;;;
1;8;22029;ISTRES;Bel Air Manne;4,979198;43,516092;elite;1;;;;;;;;
1;9;22518;FOS-SUR-MER;Arènes;4,946175;43,432711;jade;;;;1;;;;;
1;10;;FOS-SUR-MER;Zone Portuaire Essai;4,9400;43,4500;elite;;;1;;;;;;
1;11;26217;FOS-SUR-MER;Chemin de Bos;4,936433;43,463308;poteau;1;;;;;;;;
1;12;24499;PORT-SAINT-LOUIS;Les Lauriers Roses;4,813496;43,379894;abri;;;;1;;;;;
1;13;21275;PORT-SAINT-LOUIS;Ecole LMichel;4,802417;43,386197;elite;1;1;;;;;;;
1;14;31939;PORT-SAINT-LOUIS;Coeur St Louis;4,814531;43,383735;elite;;1;;;;;;;
1;15;20788;PORT-SAINT-LOUIS;Guy Moquet;4,799424;43,392234;elite mdo;1;;;;;;;;
"""
BON_B = """Page;Ligne;Code Pégase;Commune;Nom de l'arrêt;Localisation X WGS84;Localisation Y WGS84;Type de Mobilier;3.1 Fond de cadre poteau;3.2 Plexi poteau;3.3 Porte poteau;2.1 AB fond de cadre;2.2 AB vitre;Observations URBANEO;Observations METROPOLE;Vérification
1;1;23709;MIRAMAS;Cabasse;5,023534;43,588833;elite;;1;1;;;;;
1;2;23709;MIRAMAS;Cabasse;5,023534;43,588833;abri;;;;;1;;;
1;3;23603;ISTRES;AFPA;4,988757;43,489321;signature;1;;;;;;;
1;4;24542;MIRAMAS;Canadel;5,025929;43,565141;elite;1;;;;;;;
1;5;21594;FOS-SUR-MER;Clément;4,932175;43,462;abri;;;;1;;;;
"""
V310_DEPOT = (43.1165564, 5.8559871)


def road_km(points):
    """Kilomètres attendus : le serveur de test compte 1,4 fois la distance à vol d'oiseau."""
    total = 0
    for (la1, lo1), (la2, lo2) in zip(points, points[1:]):
        dla, dlo = math.radians(la2 - la1), math.radians(lo2 - lo1)
        h = math.sin(dla / 2) ** 2 + math.cos(math.radians(la1)) * math.cos(math.radians(la2)) * math.sin(dlo / 2) ** 2
        total += 2 * 6371 * math.asin(math.sqrt(h)) * 1.4
    return total


def outils(p, engine, version, bons):
    """Navigateur et gestes communs aux scénarios à part (téléphone neuf, import, journée, validation, comptes rendus)."""
    device, tag = DEVICES[engine]
    tag += f" (V{version})"
    kw = {"executable_path": CHROME} if (CHROME and engine == "chromium") else {}
    browser = getattr(p, engine).launch(**kw)
    paths = {}
    for name, txt in bons.items():
        paths[name] = OUT / f"{name.replace(' ', '_').lower()}.csv"
        paths[name].write_text(txt, encoding="utf-8-sig")
    errors, a11y, bodies = [], [], []
    plain = lambda s: re.sub(r"[\u202f\u00a0]", " ", s)

    def phone(now, geo=V310_DEPOT, data=None):
        """Nouveau téléphone, à l'heure et à l'endroit donnés, avec ou sans données déjà enregistrées."""
        ctx = browser.new_context(**p.devices[device], locale="fr-FR", timezone_id="Europe/Paris")
        ctx.route("https://script.google.com/**", lambda r: r.abort())
        ctx.route("**/router.project-osrm.org/**", lambda r: r.abort())
        ctx.set_default_timeout(15000)
        ctx.add_init_script("try { localStorage.setItem('ra3_osrm', location.origin + '/osrm'); localStorage.setItem('ra3_guide', '1'); "
                            "localStorage.setItem('ra3_tuiles', location.origin + '/tiles/{z}/{x}/{y}.png'); } catch (e) {}")
        if data:
            ctx.add_init_script(f"try {{ if (!localStorage.getItem('ra3_tours')) localStorage.setItem('ra3_tours', {json.dumps(data)}); }} catch (e) {{}}")
        ctx.grant_permissions(["geolocation"])
        ctx.set_geolocation({"latitude": geo[0], "longitude": geo[1], "accuracy": 8})
        ctx.clock.set_system_time(f"2026-12-{now}:00+01:00")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(URL)
        page.wait_for_function("() => !document.getElementById('search-input').disabled", timeout=60000)
        return ctx, page

    def at(ctx, now):
        ctx.clock.set_system_time(f"2026-12-{now}:00+01:00")

    def ready(page):
        page.wait_for_function("() => !MX_BUSY && !matrixMissing(curTour())", timeout=30000)

    def imp(page, name, mode=None):
        page.set_input_files("#import-file", str(paths[name]))
        page.wait_for_selector("#dlg-import[open]")
        page.fill("#import-name", name)
        if mode:
            page.check(f'#dlg-import input[value="{mode}"]')
        page.click("#dlg-import button.ok")
        page.wait_for_function("!document.getElementById('dlg-import').open")
        page.wait_for_timeout(200)

    def day(page, names):
        """Journée lancée avec ces arrêts, dans cet ordre."""
        page.evaluate("""(names) => { const t = curTour(), ids = names.map(n => t.sites.find(s => s.name === n).id), d = ensureDraft(t);
            d.sel = ids; d.manual = ids.slice(); d.custom = true; saveStore(); renderToday(); }""", names)
        page.click("#today-start")
        page.wait_for_selector("#run:not([hidden])")
        guard(page)

    def finish(ctx, page, reason=None):
        """Sur place : « Arrêt terminé » (tout est fait) ou « Travaux non faits » avec une raison."""
        p0 = page.evaluate("(() => { const t = curTour(), s = currentSite(t, curDay(t)); return [s.lat, s.lon]; })()")
        ctx.set_geolocation({"latitude": p0[0], "longitude": p0[1], "accuracy": 8})
        page.evaluate("([lat, lon]) => { RUN_POS = { lat, lon, acc: 8, at: Date.now() }; RUN_POS_AT = Date.now(); }", p0)
        guard(page)
        n = page.evaluate("curDay(curTour()).done.length")
        if reason:
            page.click("#now-partial")
            page.wait_for_selector("#dlg-reason[open]")
            page.click(f'#dlg-reason label:has(input[value="{reason}"])')
            page.click("#dlg-reason button.ok")
        else:
            page.click("#now-done")
            page.wait_for_function(f"document.getElementById('dlg-confirm').open || curDay(curTour()).done.length > {n}")
            if page.evaluate("document.getElementById('dlg-confirm').open"):
                page.click("#cf-ok")
        page.wait_for_function(f"curDay(curTour()).done.length > {n}")
        guard(page)

    def end(page, hour=None):
        page.click("#end-day")
        page.wait_for_selector("#dlg-endday[open]")
        got = (page.input_value("#endday-at"), plain(page.inner_text("#endday-note")) if page.is_visible("#endday-note") else "")
        if hour:
            page.fill("#endday-at", hour)
        page.click('#dlg-endday button[value="end"]')
        page.wait_for_function("!curDay(curTour())")
        return got

    def table(text):
        """Compte rendu CSV : une ligne par mobilier, par nom de colonne."""
        return list(csv.DictReader(io.StringIO(plain(text)), delimiter=";"))

    seen_js = """(sel) => { const e = document.querySelector(sel), r = e.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
        const top = r.width && document.elementFromPoint(x, y); return !!top && (e === top || e.contains(top)); }"""
    toast = lambda page: plain(page.inner_text("#toast-msg")) if page.is_visible("#toast") else ""
    report = lambda page, n: plain(page.evaluate(f"(() => {{ const t = curTour(); return reportText(t, t.days[{n}]); }})()"))

    def bilan():
        """Fin d'un scénario : boutons nommés, contraste, ton professionnel, aucune erreur."""
        names = [f"{w} : {m}" for w, r in a11y for m in r["missing"]]
        low = [f"{w} : {m}" for w, r in a11y for m in r["low"]]
        check(f"{tag} : nouveaux écrans : boutons nommés pour VoiceOver / TalkBack, contraste suffisant ({len(a11y)} écrans)", len(a11y) >= 5 and not names and not low, " | ".join((names + low)[:5]))
        tu = [TU.search(b).group(0) for b in bodies if TU.search(b)]
        check(f"{tag} : nouvelles fenêtres au ton professionnel (sans tutoiement)", not tu, ", ".join(tu))
        check(f"{tag} : aucune erreur JavaScript", not errors, " | ".join(errors[:3]))
        browser.close()

    return SimpleNamespace(**{k: v for k, v in locals().items() if k not in ("p", "bons", "name", "txt", "kw")})


def run_v310(p, engine):
    T = outils(p, engine, "3.10", {"Bon A": BON_A, "Bon B": BON_B})
    tag, a11y, bodies, plain, paths = T.tag, T.a11y, T.bodies, T.plain, T.paths
    phone, at, ready, imp, day, finish, end, table, seen_js, toast, report = T.phone, T.at, T.ready, T.imp, T.day, T.finish, T.end, T.table, T.seen_js, T.toast, T.report

    # 1. Type de mobilier : le modèle écrit sur le bon d'abord, les travaux ensuite
    ctx, page = phone("21T06:20")
    imp(page, "Bon A")
    ready(page)
    kinds = page.evaluate("Object.fromEntries(curTour().lines.map(L => [L.ref, mobilierTxt(L)]))")
    want = {"p1 l.1": "Poteau Elite", "p1 l.2": "Abri", "p1 l.3": "Poteau Signature", "p1 l.4": "Poteau Gayant", "p1 l.5": "Abri Cirrus",
            "p1 l.6": "Abri et poteau Signature + abri béton", "p1 l.7": "", "p1 l.9": "Abri Jade", "p1 l.11": "Poteau", "p1 l.15": "Poteau Elite MDO"}
    check(f"{tag} : type du mobilier d'après le modèle du bon (un « fond de cadre poteau » demandé sur un abri reste un abri)",
          all(kinds[k] == v for k, v in want.items()), json.dumps({k: kinds[k] for k, v in want.items() if kinds[k] != v}, ensure_ascii=False))
    chips = page.evaluate("(() => { const t = curTour(), d = document.createElement('div'), f = n => { d.innerHTML = kindTags(t, t.sites.find(s => s.name === n)); return d.textContent; };"
                          " return [f('Cabasse'), f('Arnavaux'), f('Ecole LMichel')]; })()")
    check(f"{tag} : pastilles « Poteau » / « Abri » dans les listes", chips == ["PoteauAbri", "PoteauAbri", "Poteau"] and page.locator("#today-list .kind").count() >= 1, str(chips))

    # 2. Jours fériés, heure de retour identique avant et après « Commencer », « Commencer » visible sans défiler
    dates = page.evaluate("planDays(curTour(), 12).map(x => { const d = new Date(x.date); return `${d.getDate()}/${d.getMonth() + 1}`; })")
    check(f"{tag} : aucune journée prévue le 25 décembre ni le 1er janvier", "25/12" not in dates and "1/1" not in dates and dates[:4] == ["21/12", "22/12", "23/12", "24/12"], ", ".join(dates))
    hol = page.evaluate("[[2026, 3, 6], [2026, 4, 14], [2026, 4, 25], [2027, 2, 29], [2027, 4, 6], [2027, 4, 17], [2026, 6, 14], [2026, 11, 26]].map(([y, m, d]) => isHoliday(new Date(y, m, d)))")
    check(f"{tag} : lundi de Pâques, Ascension, lundi de Pentecôte et 14 juillet reconnus (2026 et 2027)", hol == [True] * 7 + [False], str(hol))
    page.evaluate("window.scrollTo(0, 0)")
    start_seen = page.evaluate(seen_js, "#today-start")
    at(ctx, "21T06:30")
    page.evaluate("renderToday()")
    before = re.findall(r"vers (\d+ h(?: \d+)?)", plain(page.inner_text("#today-times")))
    page.click("#today-start")
    page.wait_for_selector("#run:not([hidden])")
    after, sub = re.findall(r"vers (\d+ h(?: \d+)?)", plain(page.inner_text("#run-eta"))), plain(page.inner_text("#run-sub"))
    check(f"{tag} : « Commencer » visible sans défiler ; même heure de retour avant et après, pause comprise", start_seen and before and before == after
          and sub == "Pause comprise, fin à 14 h 30", f"{before} {after} {sub}")
    at(ctx, "21T13:05")
    page.evaluate("renderRun()")
    check(f"{tag} : pause considérée comme prise après 13 h", plain(page.inner_text("#run-sub")) == "Fin à 14 h 30", page.inner_text("#run-sub"))
    ctx.set_offline(True)
    page.wait_for_function("document.getElementById('run-sub').textContent.includes('Hors ligne')", timeout=5000)
    ctx.set_offline(False)
    page.wait_for_function("!document.getElementById('run-sub').textContent.includes('Hors ligne')", timeout=5000)
    ctx.close()

    # 3. Écran d'un arrêt : itinéraire vers le mobilier, Waze d'abord, « Position exacte » de chaque mobilier
    ctx, page = phone("21T06:30")
    imp(page, "Bon A")
    ready(page)
    day(page, ["Arnavaux", "Cabasse", "AFPA", "Bel Air Manne"])
    nav = page.evaluate("""() => { const q = s => [...document.querySelectorAll(s)].map(a => a.getAttribute('href')), t = curTour(), s = currentSite(t, curDay(t));
        return { actions: [...document.querySelectorAll('#now-pos .actions a')].map(a => a.dataset.action), go: q('#now-pos .actions a'), pins: q('#now-lines [data-action="position_exacte"]'),
                 lines: linesOf(t, s).map(L => `${L.lat},${L.lon}`), note: document.querySelector('#now-pos .nav-to').textContent }; }""")
    check(f"{tag} : Waze d'abord, puis Google Maps et Street View", nav["actions"] == ["waze", "google_maps", "street_view"], str(nav["actions"]))
    check(f"{tag} : itinéraire vers le premier mobilier (et non vers le milieu de l'arrêt), « Position exacte » pour chacun",
          all(nav["lines"][0] in h for h in nav["go"]) and len(nav["pins"]) == 2 and all(ll in h for ll, h in zip(nav["lines"], nav["pins"]))
          and "mobilier 1, Poteau Gayant" in nav["note"], json.dumps(nav, ensure_ascii=False)[:260])
    say = plain(page.evaluate("speechText(curTour(), currentSite(curTour(), curDay(curTour())))"))
    check(f"{tag} : la voix annonce les travaux de chaque mobilier avec son type", "Mobilier 1, poteau gayant : Pose d'affiche." in say and "Mobilier 2, abri cirrus : Vitre." in say, say)
    page.evaluate("window.scrollTo(0, 0)")
    first = page.evaluate("[document.querySelector('#now-pos .actions').getBoundingClientRect().bottom, document.querySelector('.now-actions').getBoundingClientRect().top]")
    check(f"{tag} : boutons d'itinéraire visibles sans défiler", first[0] <= first[1], str([round(x) for x in first]))
    page.screenshot(path=str(OUT / f"{engine}_310_arret.png"))
    audit(page, "arrêt en cours (V3.10)", a11y)
    big = big_text(page, "#now-name")
    check(f"{tag} : écran d'un arrêt en grand texte (150 %) : rien ne dépasse", big["over"] <= 1 and not big["bad"], json.dumps(big, ensure_ascii=False)[:240])

    # 4. « Ensuite » ouvre la fiche ; messages et « Annuler » visibles dans les fenêtres plein écran
    page.click("#run-next li:nth-child(1) .site-row")
    page.wait_for_selector("#dlg-site[open]")
    same = page.locator("#site-lines .pos-same").count()
    page.click("#site-urgent")
    ok1 = page.evaluate(seen_js, "#toast")
    page.click("#site-urgent")
    page.click("#site-close")
    check(f"{tag} : « Ensuite » ouvre la fiche ; deux mobiliers au même point sur le bon : signalé ; message visible dans la fiche", same == 2 and ok1, f"{same} {ok1}")
    page.click("#run-edit")
    page.wait_for_selector("#dlg-suite[open]")
    n0 = page.locator("#suite-list li").count()
    page.click("#suite-list li:nth-child(2) [data-rm]")
    ok2 = page.evaluate(seen_js, "#toast-btn")
    page.click("#toast-btn")
    page.wait_for_function(f"document.querySelectorAll('#suite-list li').length === {n0}")
    in_dlg = page.evaluate("document.getElementById('toasts').parentElement.id")
    page.click("#suite-done")
    page.wait_for_function("document.getElementById('toasts').parentElement === document.body")
    check(f"{tag} : « Annuler » visible et actif dans « Modifier la journée », puis remis dans la page", ok2 and in_dlg == "dlg-suite", f"{ok2} {in_dlg}")

    # 5. « Modifier les travaux » : quantité, retirer, ajouter ; compte rendu et CSV ; « Annuler »
    page.evaluate("(() => { const t = curTour(), d = curDay(t), id = t.sites.find(s => s.name === 'Cabasse').id; d.order = [id, ...d.order.filter(x => x !== id)]; saveStore(); renderRun(); })()")
    was = page.evaluate("JSON.stringify(currentSite(curTour(), curDay(curTour())).lineIds.map(id => lineById(curTour(), id).tasks))")
    page.locator("#now-lines [data-works]").first.click()
    page.wait_for_selector("#dlg-works[open]")
    page.click('#we-list li:nth-child(1) [data-d="1"]')
    page.click('#we-list li:nth-child(2) [data-d="-1"]')
    page.select_option("#we-add", page.evaluate("[...document.querySelectorAll('#we-add option')].find(o => o.textContent.startsWith('Porte poteau')).value"))
    audit(page, "modifier les travaux (V3.10)", a11y)
    bodies.append(page.inner_text("#dlg-works"))
    rows = plain(page.inner_text("#we-list")).split("\n")
    page.screenshot(path=str(OUT / f"{engine}_310_travaux.png"))
    page.click("#we-ok")
    page.wait_for_function("document.getElementById('toast-msg').textContent.startsWith('Travaux modifiés')")
    card = plain(page.inner_text("#now-lines .line-card:nth-child(1)"))
    rep = report(page, 0)
    row = next(r for r in table(page.evaluate("reportCSV(curTour())")) if r["Code Pégase"] == "23709" and r["Type de Mobilier"] == "elite")
    check(f"{tag} : « Modifier les travaux » : quantité changée, travail retiré, travail ajouté", "Retiré" in rows and "Ajouté" in rows
          and "Fond de cadre poteau (2 sur 2)" in card and "Plexi poteau : retiré (1 prévu)" in card and "Porte poteau (ajouté)" in card, card.replace("\n", " | ")[:300])
    check(f"{tag} : travaux modifiés signalés dans le compte rendu et dans le CSV", "Travaux modifiés sur place : Cabasse (Poteau Elite), fond de cadre poteau : 2 au lieu de 1 ; Cabasse (Poteau Elite), plexi poteau : retiré (1 prévu)." in rep
          and row["Travaux modifiés"] == "3.1 Fond de cadre poteau : 2 au lieu de 1 ; 3.2 Plexi poteau : retiré (1 prévu)" and row["Ajouts sur place"] == "3.3 Porte poteau : 0/1", rep[-200:] + " | " + row["Travaux modifiés"])
    page.click("#toast-btn")
    page.wait_for_function("document.querySelectorAll('#now-lines .task-cut').length === 0")
    check(f"{tag} : « Annuler » rend les travaux du bon à l'identique", page.evaluate("JSON.stringify(currentSite(curTour(), curDay(curTour())).lineIds.map(id => lineById(curTour(), id).tasks))") == was)

    # 6. Nouveau bon qui reprend des mobiliers, importé pendant la journée : regroupé, positions gardées, une seule case par travail
    page.evaluate("(() => { const t = curTour(), s = t.sites.find(x => x.name === 'AFPA'), L = linesOf(t, s)[0]; setLinePos(L, { lat: L.lat + 0.0009, lon: L.lon, acc: 5 }); recenterSite(t, s); saveStore(); })()")
    snap = page.evaluate("(() => { const t = JSON.parse(JSON.stringify(curTour())); t.plan = null; return JSON.stringify(t); })()")
    page.set_input_files("#import-file", str(paths["Bon B"]))
    page.wait_for_selector("#dlg-import[open]")
    page.fill("#import-name", "Bon B")
    known = plain(page.inner_text("#import-known-txt"))
    audit(page, "nouveau bon (V3.10)", a11y)
    bodies.append(page.inner_text("#dlg-import"))
    page.screenshot(path=str(OUT / f"{engine}_310_nouveau_bon.png"))
    page.click("#dlg-import button.ok")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('regroupé avec')")
    check(f"{tag} : nouveau bon : mobiliers déjà connus et travaux demandés deux fois annoncés", known == "3 mobiliers sur 5 sont déjà dans « Bon A » : 3 encore à faire. 1 travail est demandé dans les deux bons.", known)
    g = page.evaluate("""() => { const t = curTour(), s = currentSite(t, curDay(t)), A = t.sites.find(x => x.name === 'AFPA');
        return { bons: STORE.tours.length, nom: t.name, jour: !!curDay(t), arret: s.name, mobs: mobsOf(t, s).length, cases: [...document.querySelectorAll('#now-lines .task')].map(e => e.textContent),
                 afpa: linesOf(t, A).map(L => L.lat), charge: Object.fromEntries([...document.querySelectorAll('#now-lines .bon-tag')].map((e, i) => [i, e.textContent])) }; }""")
    check(f"{tag} : regroupé : la journée continue, un seul arrêt et une seule carte par mobilier, chaque travail indique son bon",
          g["bons"] == 1 and g["nom"] == "Bon A + Bon B" and g["jour"] and g["arret"] == "Cabasse" and g["mobs"] == 2
          and g["cases"] == ["Fond de cadre poteauBon A", "Plexi poteauBon A et Bon B", "Porte poteauBon B", "Fond de cadre poteauBon A", "VitreBon B"], json.dumps(g, ensure_ascii=False)[:300])
    check(f"{tag} : position corrigée sur place reprise pour le nouveau bon", len(g["afpa"]) == 2 and g["afpa"][0] == g["afpa"][1], str(g["afpa"]))
    page.click("#toast-btn")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('le bon précédent est comme avant')")
    check(f"{tag} : « Annuler » le regroupement rend le bon précédent à l'identique",
          page.evaluate("(() => { const t = JSON.parse(JSON.stringify(curTour())); t.plan = null; return JSON.stringify(t); })()") == snap)
    imp(page, "Bon B")
    page.evaluate("hideToast()")
    guard(page)
    page.locator("#now-lines .task:has-text('Plexi poteau') input").first.check()
    both = page.evaluate("curTour().lines.filter(L => L.code === '23709' && L.type === 'elite').map(L => L.tasks.find(x => x.c === '3.2').done)")
    finish(ctx, page)
    out = page.evaluate("(() => { const t = curTour(); return bonFiles(t, '2026-12-21').map(({ b, name }) => [name, reportCSV(t, b)]); })()")
    n_rows = [len(table(c)) - 1 for _, c in out]                                  # sans la ligne TOTAL
    st = [[r["Statut"] for r in table(c) if r["Code Pégase"] == "23709"] for _, c in out]
    check(f"{tag} : travail demandé par les deux bons : une seule case, comptée faite dans les deux", both == [[True], [True]], str(both))
    check(f"{tag} : un compte rendu CSV par bon (lignes et statuts de chacun)", [n for n, _ in out] == ["Compte rendu Bon A 2026-12-21.csv", "Compte rendu Bon B 2026-12-21.csv"]
          and n_rows == [15, 5] and st == [["Fait", "Fait"], ["Fait", "Fait"]], f"{n_rows} {st}")
    ctx.close()

    # 7. Nouveau bon gardé à part : la journée en cours reste celle du premier bon
    ctx, page = phone("21T06:30")
    imp(page, "Bon A")
    day(page, ["Cabasse", "AFPA"])
    page.evaluate("(() => { const t = curTour(), s = t.sites.find(x => x.name === 'AFPA'), L = linesOf(t, s)[0]; setLinePos(L, { lat: L.lat + 0.0009, lon: L.lon, acc: 5 }); recenterSite(t, s); saveStore(); })()")
    page.click("#run-exit")
    imp(page, "Bon B", "apart")
    a = page.evaluate("(() => { const [x, y] = STORE.tours, f = t => t.lines.find(L => L.code === '23603'); return [STORE.tours.length, curTour() === x, !!curDay(x), f(x).lat === f(y).lat, f(y).posFix.bon]; })()")
    check(f"{tag} : gardé à part : deux bons, la journée en cours reste ouverte, position corrigée reprise", a == [2, True, True, True, "Bon A"] and page.is_visible("#today-running"), str(a))
    ctx.close()

    # 8. À refaire : journée finie inchangée, rappel sur Aujourd'hui ; route et CO2 dans le compte rendu
    ctx, page = phone("21T06:30")
    imp(page, "Bon A")
    ready(page)
    day(page, ["Cabasse", "AFPA", "Bel Air Manne"])
    at(ctx, "21T08:40")
    finish(ctx, page, "piece")
    at(ctx, "21T09:30")
    finish(ctx, page)
    at(ctx, "21T09:40")
    got = end(page)
    rep = report(page, 0)
    km = road_km([V310_DEPOT, (43.588833, 5.023534), (43.489321, 4.988757), V310_DEPOT])
    road = re.search(r"Route : environ ([\d ]+) km, soit ([\d ]+) kg d'équivalent CO2 \(du dépôt au dépôt sur l'itinéraire calculé, 10 L aux 100 km\)\.", rep)
    nums = [int(x.replace(" ", "")) for x in road.groups()] if road else [0, 0]
    check(f"{tag} : compte rendu : kilomètres de la journée (du dépôt au dépôt) et équivalent CO2", got == ("09:40", "") and abs(nums[0] - km) <= 1.5 and abs(nums[1] - km / 100 * 10 * 3.1) <= 1.5,
          f"{nums} attendu {km:.1f} km, {km * 0.31:.1f} kg")
    fin = plain(page.inner_text("#finish-summary"))
    top = page.evaluate("""() => new Promise(r => { const t0 = Date.now(), k = () => scrollY < 2 ? r(0) : Date.now() - t0 > 4000 ? r(scrollY) : setTimeout(k, 50); k(); })""")
    page.screenshot(path=str(OUT / f"{engine}_310_fin.png"))
    check(f"{tag} : fin de journée : l'écran revient en haut, sur le bilan", top == 0, f"{top} px")
    check(f"{tag} : route et CO2 affichés à la fin de la journée", f"Route : environ {nums[0]} km, soit {nums[1]} kg d'équivalent CO2." in fin, fin)
    page.evaluate("selectView('today')")
    page.wait_for_selector("#today-redo:not([hidden])")
    lbl = page.inner_text("#today-redo-lbl")
    page.click("#today-redo")
    page.wait_for_selector("#redo-list [data-redo]")
    txt = plain(page.inner_text("#redo-list"))
    audit(page, "à refaire (V3.10)", a11y)
    page.locator("#redo-list [data-redo]").first.click()
    page.wait_for_function("document.querySelectorAll('#redo-list [data-redo]').length === 0")
    check(f"{tag} : « À refaire » : rappel sur Aujourd'hui, travaux restants et raison", lbl == "À refaire : 2 mobiliers" and "Reste : Fond de cadre poteau, Plexi poteau" in txt and "Raison : pièce manquante" in txt, txt.replace("\n", " | ")[:220])
    check(f"{tag} : « Remettre à faire » ne change pas le compte rendu de la journée finie", report(page, 0) == rep, report(page, 0).replace("\n", " | ")[:200])
    page.evaluate("document.getElementById('settings-box').open = true")
    page.click("#car-edit")
    page.wait_for_selector("#dlg-car[open]")
    audit(page, "consommation (V3.10)", a11y)
    bodies.append(page.inner_text("#dlg-car"))
    page.fill("#car-conso", "8.5")
    page.click("#dlg-car button.ok")
    page.wait_for_function("document.getElementById('car-label').textContent.startsWith('8,5 L')")
    rep = report(page, 0)
    m = re.search(r"soit ([\d ]+) kg", rep)
    check(f"{tag} : consommation du véhicule réglable, reprise dans le compte rendu", "8,5 L aux 100 km" in rep and abs(int(m.group(1).replace(" ", "")) - km / 100 * 8.5 * 3.1) <= 1.5, m.group(0) if m else rep[-120:])
    page.evaluate("openDayView(1)")
    check(f"{tag} : route et CO2 dans le détail de la journée", "équivalent CO2" in page.inner_text("#day-road") and page.is_visible("#day-road"), page.inner_text("#day-road"))
    page.click("#day-close")

    # 9. Heure de fin : la dernière utilisation quand la journée est terminée le soir ; heure modifiable
    page.evaluate("selectView('today')")
    at(ctx, "22T07:30")
    page.evaluate("renderToday()")
    day(page, ["Ecole LMichel", "Coeur St Louis"])
    at(ctx, "22T11:39")
    finish(ctx, page)
    vis = "(v) => { Object.defineProperty(document, 'visibilityState', { value: v, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }"
    page.evaluate(vis, "hidden")
    at(ctx, "22T19:58")
    page.evaluate(vis, "visible")
    finish(ctx, page)
    page.click("#end-day")
    page.wait_for_selector("#dlg-endday[open]")
    audit(page, "terminer la journée (V3.10)", a11y)
    bodies.append(page.inner_text("#dlg-endday"))
    page.click('#dlg-endday button[value="cancel"]')
    got = end(page)
    rep = report(page, 1)
    check(f"{tag} : journée terminée le soir : heure de la dernière utilisation proposée et reprise", got == ("11:39", "Dernière utilisation de l'application : 11 h 39.") and "De 7 h 30 à 11 h 39." in rep, f"{got} {rep[-160:]}")
    page.evaluate("selectView('today')")
    at(ctx, "23T07:00")
    page.evaluate("renderToday()")
    day(page, ["Chemin de Bos", "Arènes"])
    at(ctx, "23T12:10")
    finish(ctx, page)
    got = end(page, "11:50")
    check(f"{tag} : heure de fin modifiable", got == ("12:10", "") and "De 7 h à 11 h 50." in report(page, 2), report(page, 2)[-170:])
    ctx.close()

    # 10. Journée oubliée : question posée le lendemain, terminée à l'heure du dernier arrêt
    ctx, page = phone("21T06:30")
    imp(page, "Bon A")
    day(page, ["Cabasse", "AFPA", "Bel Air Manne"])
    at(ctx, "21T12:30")
    finish(ctx, page)
    at(ctx, "22T06:35")
    page.reload()
    page.wait_for_selector("#dlg-confirm[open]")
    q = plain(page.inner_text("#dlg-confirm"))
    bodies.append(q)
    page.click("#cf-ok")
    page.wait_for_function("!curDay(curTour())")
    rep = report(page, 0)
    check(f"{tag} : journée oubliée la veille : proposée à terminer à l'heure du dernier arrêt validé", q.startswith("Journée du lundi 21 décembre non terminée") and "Terminer à 12 h 30" in q
          and "De 6 h 30 à 12 h 30." in rep and "1 arrêt fait, 2 reportés" in rep, rep.replace("\n", " | ")[:200])

    # 11. « Maintenant » garde l'urgence juste après ; urgence sur un mobilier du bon : pas de mobilier en plus
    page.evaluate("selectView('today')")
    day(page, ["Bellons", "Arènes", "AFPA", "Bel Air Manne"])
    page.evaluate("(() => { const t = curTour(); setUrgent(t, t.sites.find(s => s.name === 'Arènes'), true); renderRun(); })()")
    guard(page)
    page.click("#run-next li:has-text('Bel Air Manne') [data-now]")
    page.wait_for_function("document.getElementById('now-name').textContent === 'Bel Air Manne'")
    order = page.evaluate("daySites(curTour(), curDay(curTour())).filter(s => !s.done).map(s => s.name)")
    check(f"{tag} : « Maintenant » : l'arrêt choisi, puis l'urgence", order[:2] == ["Bel Air Manne", "Arènes"], ", ".join(order))
    page.evaluate("selectView('search')")
    page.fill("#search-input", "24499")
    page.wait_for_selector("#results [data-urgent]")
    page.locator("#results [data-urgent]").first.click()
    page.wait_for_selector("#dlg-urgent[open]")
    page.fill("#urgent-what", "Porte à refermer")
    page.click("#dlg-urgent button.ok")
    page.wait_for_function("document.getElementById('toast-msg').textContent.startsWith('Urgence ajoutée')")
    u = page.evaluate("(() => { const t = curTour(), s = t.sites.find(x => x.name === 'Les Lauriers Roses'); return [mobsOf(t, s).length, siteTasks(t, s), !!s.urgent]; })()")
    check(f"{tag} : urgence sur un mobilier du bon : même mobilier, travail ajouté", u == [1, "Fond de cadre, Porte à refermer", True], str(u))
    ctx.close()

    # 12. Recherche : les arrêts du bon d'abord, pas de doublon, travail demandé à l'ajout, « Annuler », autre ville signalée, pas de gares
    ctx, page = phone("21T06:30", geo=(43.3922, 4.7994))
    imp(page, "Bon A")
    ready(page)
    page.click("#tab-search")
    page.fill("#search-input", "zone port")
    page.wait_for_selector("#results .hits [data-hit]")
    h1 = plain(page.inner_text("#results .hits"))
    page.click("#results .hits [data-hit]")
    page.wait_for_selector("#dlg-site[open]")
    t1 = page.inner_text("#site-title")
    page.click("#site-close")
    check(f"{tag} : recherche d'un arrêt du bon absent du réseau : trouvé, sa fiche s'ouvre", "Zone Portuaire Essai" in h1 and "Fos-sur-Mer" in h1 and t1 == "Zone Portuaire Essai", h1.replace("\n", " | "))
    page.fill("#search-input", "22518")
    page.wait_for_selector("#results .quai")
    dup = [page.locator("#results .quai [data-hit]").count(), page.locator("#results .quai [data-tour]").count()]
    audit(page, "recherche (V3.10)", a11y)
    page.fill("#search-input", "canadel")
    page.wait_for_selector("#results [data-tour]")
    page.locator("#results [data-tour]").first.click()
    page.wait_for_selector("#dlg-task[open]")
    far = [page.is_visible("#task-warn"), plain(page.inner_text("#task-warn"))]
    page.click("#dlg-task button.ok")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('ajouté à la journée')")
    sel = page.evaluate("[qEl.selectionStart, qEl.selectionEnd, qEl.value.length]")
    n1 = page.evaluate("curTour().lines.length")
    page.click("#toast-btn")
    page.wait_for_function("curTour().lines.length === 15")
    check(f"{tag} : arrêt déjà dans le bon : fiche proposée, pas de doublon ; ajout avec son travail, « Annuler » le retire", dup[0] >= 1 and dup[1] == 0 and n1 == 16
          and page.evaluate("curTour().sites.some(s => s.name === 'Canadel')") is False, f"{dup} {n1}")
    check(f"{tag} : après un ajout, le texte cherché est sélectionné (la lettre suivante le remplace)", sel == [0, sel[2], sel[2]] and sel[2] > 0, str(sel))
    check(f"{tag} : arrêt d'une autre ville signalé avant l'ajout", far[0] and far[1].startswith("Attention : cet arrêt est à Miramas, à "), far[1])
    odd = page.evaluate("""(() => { const bad = new Set(); let rail = 0; for (const g of GROUPS) for (const q of g.quais) { if (q.codes.some(c => /OCE(Train|TGV|OUIGO|ICE|INTERCITES)/.test(c))) rail++;
        for (const c of niceCodes(q.codes)) if (/[:\\-]/.test(c)) bad.add(c); } return [rail, [...bad].slice(0, 4), niceCodes(['22042', 'LA', 'GARE']), niceCodes(['topPoint:OCECar', 'TER-87753566', '87753566'])]; })()""")
    check(f"{tag} : gares SNCF retirées des arrêts, codes techniques masqués", odd == [0, [], ["22042"], []], str(odd))

    # 13. Préparer : ajouter toute une ville, départ de ma position ; la suite depuis ma position garde les arrêts choisis
    page.click("#tab-today")
    page.click("#today-edit")
    page.click("#edit-search")
    page.wait_for_selector("#dlg-add[open]")
    hidden_all = page.is_hidden("#add-all")
    n0 = page.evaluate("ensureDraft(curTour()).sel.length")
    towns = page.evaluate("""() => { const t = curTour(), sel = new Set(ensureDraft(t).sel), c = new Map(); for (const s of plannable(t)) if (!sel.has(s.id)) c.set(s.commune, (c.get(s.commune) || 0) + 1); return [...c].sort((a, b) => b[1] - a[1]); }""")
    if not towns or towns[0][1] < 2:                                             # tout tient dans la journée : en retirer une ville
        page.evaluate("(() => { const t = curTour(), d = ensureDraft(t); d.sel = d.sel.filter(id => siteById(t, id).commune !== 'Istres'); d.custom = true; saveStore(); renderToday(); renderAdd(); })()")
        n0, towns = page.evaluate("ensureDraft(curTour()).sel.length"), [["Istres", 5]]
    page.click(f"#add-towns .chip[data-town={json.dumps(towns[0][0])}]")
    page.wait_for_selector("#add-all:not([hidden])")
    lbl = page.inner_text("#add-all")
    audit(page, "tout ajouter (V3.10)", a11y)
    page.click("#add-all")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('arrêts ajoutés')")
    n1, tt = page.evaluate("ensureDraft(curTour()).sel.length"), toast(page)
    page.click("#toast-btn")
    page.wait_for_function(f"ensureDraft(curTour()).sel.length === {n0}")
    page.click("#add-done")
    page.click("#edit-done")
    check(f"{tag} : « Tout ajouter » : tous les arrêts d'une ville d'un coup, heure de retour annoncée, « Annuler »", hidden_all and lbl == f"Tout ajouter : {towns[0][1]} arrêts"
          and n1 == n0 + towns[0][1] and "Retour vers" in tt, f"{lbl} | {tt}")
    ctx.set_geolocation({"latitude": 43.5145, "longitude": 4.9939, "accuracy": 8})
    pick = page.evaluate("""() => { const t = curTour(); t.plan = null; t.draft = null; const ids = ['Bellons', 'Ajoncs', 'AFPA', 'Bel Air Manne'].map(n => t.sites.find(s => s.name === n).id), d = ensureDraft(t);
        d.sel = ids.slice(); d.added = ids.slice(); d.custom = true; d.manual = null; saveStore(); renderToday(); return ids; }""")
    page.click("#today-start")
    page.wait_for_selector("#run:not([hidden])")
    bad = page.evaluate("""(pick) => { const t = curTour(), day = curDay(t), bad = []; for (const s of t.sites.filter(x => /istres/i.test(x.commune))) for (const e of [600, 720, 870]) {
        const q = suitePlan(t, { ...day, e }, { lat: s.lat, lon: s.lon }), first = siteById(t, q.ids[0]);
        if (pick.some(id => !q.ids.includes(id)) || dist(first, s) > 10000) bad.push([s.name, e, first.name]); } return bad; }""", pick)
    check(f"{tag} : « Refaire la suite depuis ma position » : les arrêts choisis restent, les plus proches d'abord (15 essais depuis Istres)", not bad, str(bad[:3]))
    ctx.close()

    # 14. Mise à jour : données créées avec la V3.9 (tests/donnees_v3.9.json) identiques, la journée continue
    data = (Path(__file__).resolve().parent / "donnees_v3.9.json").read_text(encoding="utf-8")
    ctx, page = phone("21T08:00", data=data)
    page.wait_for_selector("#run:not([hidden])")
    same = page.evaluate("""(d) => { const cut = s => JSON.stringify(s.tours.map(t => ({ ...t, plan: null, draft: null }))); return cut(JSON.parse(d)) === cut(STORE); }""", data)
    got = page.evaluate("[document.getElementById('now-name').textContent, daySites(curTour(), curDay(curTour())).map(s => s.name)]")
    check(f"{tag} : données créées avec la V3.9 identiques après la mise à jour, la journée continue au même arrêt", same and got == ["AFPA", ["AFPA", "Arnavaux", "CTM", "Guy Moquet", "Bellons", "Chemin de Bos"]], str(got))
    head = page.evaluate("reportCSV(curTour())").split("\r\n")[0].split(";")
    finish(ctx, page)
    for v in ("today", "tour", "search", "run"):
        page.evaluate(f"selectView('{v}')")
    check(f"{tag} : arrêt validé après la mise à jour, tous les écrans s'ouvrent, colonnes du CSV gardées (une de plus à la fin)", page.inner_text("#now-name") == "Arnavaux"
          and head[-2:] == ["Position corrigée sur place", "Travaux modifiés"], str(head[-3:]))
    ctx.close()

    T.bilan()


# ---------------------------------------------------------------- V3.11 : saisir un bon papier (mobiliers connus à cocher), arrêts pas tout faits signalés
BON_C = """Page;Ligne;Code Pégase;Commune;Nom de l'arrêt;Localisation X WGS84;Localisation Y WGS84;Type de Mobilier;3.1 Fond de cadre poteau;3.2 Plexi poteau;3.3 Porte poteau;2.1 AB fond de cadre;9.1 Pose de sérigraphies;9.2 sérigraphies 500x500;Observations URBANEO
1;1;22518;FOS-SUR-MER;Arènes;4,946175;43,432711;jade;;;;1;2;2;
1;2;26217;FOS-SUR-MER;Chemin de Bos;4,936433;43,463308;poteau;1;1;;;;;
1;3;21594;FOS-SUR-MER;Clément;4,932175;43,462;abri;;;;;1;1;
1;4;23603;ISTRES;AFPA;4,988757;43,489321;signature;1;2;;;;;
1;5;;ISTRES;Arnavaux quai 10;4,993871;43,514957;cirrus;;;;1;;;
1;6;20791;ISTRES;Arnavaux quai 2;4,993871;43,514552;Gayant;1;;;;;;
1;7;25360;ISTRES;Ajoncs;4,971302;43,503775;;;;;;;;
1;8;23709;MIRAMAS;Cabasse;5,023534;43,588833;elite;1;;1;;;;
1;9;23709;MIRAMAS;Cabasse;5,023534;43,588833;abri;;;;1;;;
1;10;24542;MIRAMAS;Canadel;5,025929;43,565141;elite;;1;;;;;
"""
BON_LONG = "Page;Ligne;Code Pégase;Commune;Nom de l'arrêt;Localisation X WGS84;Localisation Y WGS84;Type de Mobilier;3.1 Fond de cadre poteau;3.2 Plexi poteau;3.3 Porte poteau\n" + "".join(
    f"1;{i};;FOS-SUR-MER;Essai {i:02d};{4.90 + i * 0.002:.4f};{43.43 + i * 0.001:.4f};elite;1;;\n".replace(".", ",") for i in range(1, 31))


def run_v311(p, engine):
    T = outils(p, engine, "3.11", {"Bon C": BON_C, "Bon long": BON_LONG})
    tag, a11y, bodies, plain, toast = T.tag, T.a11y, T.bodies, T.plain, T.toast

    def row(page, name, n=0):
        return page.locator("#paper-list li").filter(has=page.locator(".en-name", has_text=re.compile("^" + re.escape(name)))).nth(n)

    def tick(page, name, n=0):
        row(page, name, n).locator(".en-name").click()

    def work(page, name, times=1):
        for _ in range(times):
            page.locator("#paper-list li.open .en-w button[data-d='1'], #paper-list li.open .en-w [data-type]").filter(has_text=re.compile("^" + re.escape(name))).first.click()

    opened = lambda page: [plain(x) for x in page.eval_on_selector_all("#paper-list li.open .en-w .wk:not(select)", "els => els.map(e => e.textContent.trim())")]
    count = lambda page: plain(page.inner_text("#paper-count"))
    names = lambda page: page.eval_on_selector_all("#paper-list .en-name", "els => els.map(e => e.firstChild.textContent)")
    towns = lambda page: page.eval_on_selector_all("#paper-towns .chip", "els => els.map(e => e.textContent)")
    under = lambda page, name: plain(row(page, name).locator(".en-name small").inner_text())

    # 1. Mobiliers connus, par ville et par ordre alphabétique ; travaux les plus demandés selon le type
    ctx, page = T.phone("21T06:20")
    T.imp(page, "Bon C")
    T.ready(page)
    page.click("#tab-tour")
    lbl0, plus = page.inner_text("#paper-btn"), page.locator("#list-new").count()
    page.click("#paper-btn")
    page.wait_for_selector("#dlg-paper[open]")
    first = [towns(page), names(page), page.is_disabled("#paper-ok"), count(page)]
    check(f"{tag} : bouton « Saisir un bon papier » dans l'onglet Bon (à la place du « + »)", lbl0 == "Saisir un bon papier" and plus == 0, f"{lbl0} {plus}")
    check(f"{tag} : mobiliers des bons du téléphone, par ville et par ordre alphabétique", first == [["Fos-sur-Mer 3", "Istres 4", "Miramas 3"], ["Arènes", "Chemin de Bos", "Clément"], True, "Cocher les mobiliers du bon."],
          json.dumps(first, ensure_ascii=False))
    tick(page, "Arènes")
    abri = opened(page)
    work(page, "Sérigraphie 500", 2)
    work(page, "Fond de cadre")
    pose = page.locator("#paper-list li.open .en-w .hint").inner_text()
    audit(page, "saisie d'un bon papier (V3.11)", a11y)
    bodies.append(page.inner_text("#dlg-paper"))
    page.screenshot(path=str(OUT / f"{engine}_311_saisie.png"))
    tick(page, "Chemin de Bos")
    poteau = opened(page)
    closed = under(page, "Arènes")
    check(f"{tag} : travaux proposés selon le type (poteau, abri), un appui ajoute 1, résumé une fois replié", abri == ["Fond de cadre", "Sérigraphie 500"] and poteau == ["Fond de cadre", "Plexi", "Porte"]
          and pose == "La pose est comptée avec les sérigraphies." and closed == "Fond de cadre, Sérigraphie 500 (2)", f"{abri} {poteau} | {pose} | {closed}")
    work(page, "Plexi", 3)
    page.click("#paper-list li.open .wk.on [data-d='-1']")
    three = opened(page)
    page.select_option("#paper-list li.open [data-pick]", label="Fond de cadre (2.1)")
    page.wait_for_function("document.querySelectorAll('#paper-list li.open .wk.on').length === 2")
    work(page, "Fond de cadre poteau")
    page.select_option("#paper-list li.open [data-pick]", value="libre")
    page.wait_for_selector("#dlg-name[open]")
    page.fill("#dlg-name-input", "remplacer la poubelle")
    page.click("#dlg-name button.ok")
    page.wait_for_function("document.querySelector('#paper-list li.open').textContent.includes('Remplacer la poubelle')")
    more = opened(page)
    check(f"{tag} : le moins retire 1, « Autre » ajoute une prestation ou un travail à préciser, noms jamais confondus", three == ["Fond de cadre", "Plexi 2", "Porte"]
          and more == ["Fond de cadre poteau 1", "Plexi 2", "Porte", "Fond de cadre 1", "Remplacer la poubelle 1"], f"{three} | {more}")
    tick(page, "Clément")
    tick(page, "Clément")                                   # replié sans travail : signalé
    check(f"{tag} : mobilier coché sans travail signalé", under(page, "Clément") == "Aucun travail" and count(page) == "3 mobiliers cochés, dont 1 sans travail", f"{under(page, 'Clément')} | {count(page)}")
    row(page, "Clément").locator("input").click()
    undo = toast(page)
    lift = page.evaluate("document.getElementById('toast').getBoundingClientRect().bottom <= document.querySelector('.en-bar').getBoundingClientRect().top + 1")
    page.click("#toast-btn")
    back = count(page)
    row(page, "Clément").locator("input").click()
    check(f"{tag} : décocher : « Annuler » visible au-dessus des boutons et actif", undo == "« Clément » décoché." and lift and back.startswith("3 mobiliers") and count(page) == "2 mobiliers cochés, 6 travaux", f"{undo} {lift} {back} | {count(page)}")
    page.click("#paper-towns .chip:has-text('Istres')")
    quais = names(page)
    big = big_text(page, "#paper-list .en-name")
    check(f"{tag} : quai 2 avant quai 10, villes entamées signalées", quais == ["AFPA", "Ajoncs", "Arnavaux quai 2", "Arnavaux quai 10"] and towns(page)[0] == "Fos-sur-Mer 2/3", f"{quais} {towns(page)}")
    check(f"{tag} : saisie en grand texte (150 %) : rien ne dépasse", big["over"] <= 1 and not big["bad"], json.dumps(big, ensure_ascii=False)[:240])
    tick(page, "Ajoncs")
    unknown = page.locator("#paper-list li.open [data-type]").count()
    work(page, "Abri")
    kind = page.locator("#paper-list li.open .kind").inner_text()
    work(page, "Fond de cadre")
    check(f"{tag} : type inconnu : « Poteau » ou « Abri » à choisir", unknown == 2 and kind == "Abri" and opened(page)[:2] == ["Poteau", "Abri"], f"{unknown} {kind} {opened(page)}")

    # 2. Saisie gardée : fermeture, rechargement, « Effacer » puis « Annuler »
    page.click("#paper-close")
    page.wait_for_function("document.getElementById('toast-msg').textContent.startsWith('Saisie gardée')")
    kept, lbl = toast(page), page.inner_text("#paper-btn")
    page.reload()
    page.wait_for_function("() => !document.getElementById('search-input').disabled", timeout=60000)
    page.click("#tab-tour")
    lbl2 = page.inner_text("#paper-btn")
    page.click("#paper-btn")
    page.wait_for_selector("#dlg-paper[open]")
    same = [towns(page), count(page)]
    page.click("#paper-close")
    page.wait_for_function("document.getElementById('toast-msg').textContent.startsWith('Saisie gardée')")
    page.click("#toast-btn")
    gone = page.inner_text("#paper-btn")
    page.click("#toast-btn")
    check(f"{tag} : saisie gardée à la fermeture et après un rechargement, « Effacer » puis « Annuler »", kept == "Saisie gardée : 3 mobiliers cochés." and lbl == lbl2 == page.inner_text("#paper-btn") == "Reprendre la saisie (3 mobiliers)"
          and gone == "Saisir un bon papier" and same == [["Fos-sur-Mer 2/3", "Istres 1/4", "Miramas 3"], "3 mobiliers cochés, 7 travaux"], f"{kept} | {lbl} | {gone} | {same}")

    # 3. Mobilier absent de la liste : autre ville, arrêt du réseau (par son code), introuvable
    page.click("#paper-btn")
    page.wait_for_selector("#dlg-paper[open]")
    page.click("#paper-other")
    page.wait_for_selector("#dlg-paper-add[open]")
    page.fill("#pa-q", "canadel")
    page.wait_for_selector("#pa-known [data-tick]")
    page.click("#pa-known [data-tick]")
    page.wait_for_function("!document.getElementById('dlg-paper-add').open")
    known = page.evaluate("[PAPER.town, document.querySelector('#paper-list li.open .en-name').firstChild.textContent]")
    work(page, "Plexi")
    page.click("#paper-other")
    page.fill("#pa-q", "24499")
    page.wait_for_selector("#pa-net [data-addnet]")
    audit(page, "autre mobilier (V3.11)", a11y)
    bodies.append(page.inner_text("#dlg-paper-add"))
    net = plain(page.inner_text("#pa-net li:first-child .txt"))
    page.click("#pa-net [data-addnet]")
    page.wait_for_function("!document.getElementById('dlg-paper-add').open")
    work(page, "Abri")
    work(page, "Sérigraphie 500")
    added = towns(page)
    page.click("#paper-towns .chip:has-text('Miramas')")
    page.click("#paper-other")
    page.fill("#pa-q", "stade xyzessai")
    page.wait_for_selector("#pa-free:not([hidden])")
    free = plain(page.inner_text("#pa-free"))
    page.click("#pa-free")
    page.wait_for_function("!document.getElementById('dlg-paper-add').open")
    work(page, "Poteau")
    work(page, "Plexi")
    check(f"{tag} : « Autre mobilier » : une autre ville du bon, un arrêt du réseau par son code, un arrêt introuvable sans position",
          known == ["miramas", "Canadel"] and "Lauriers Roses" in net and "code 24499" in net and added[-1] == "Port-Saint-Louis-du-Rhône 1/1" and len(added) == 4
          and free == "Introuvable : ajouter « Stade xyzessai » (Miramas) sans position" and names(page) == ["Cabasse", "Cabasse", "Canadel", "Stade xyzessai"], f"{known} | {net} | {added} | {free} | {names(page)}")

    # 4. Création : même écran que l'import, « Regrouper », lignes et colonnes du nouveau bon, « Annuler »
    before = page.evaluate("JSON.stringify({ ...curTour(), plan: null, draft: null })")
    draft = page.evaluate("localStorage.getItem('ra3_saisie')")
    page.click("#paper-ok")
    page.wait_for_selector("#dlg-import[open]")
    box = plain(page.inner_text("#dlg-import"))
    name0 = page.input_value("#import-name")
    audit(page, "nouveau bon papier (V3.11)", a11y)
    bodies.append(box)
    page.click('#dlg-import button[value="cancel"]')
    page.wait_for_function("!document.getElementById('dlg-import').open")
    still = [page.locator("#dlg-paper[open]").count(), count(page)]
    page.click("#paper-ok")
    page.wait_for_selector("#dlg-import[open]")
    page.fill("#import-name", "Bon papier")
    page.click("#dlg-import button.ok")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('regroupé')")
    check(f"{tag} : création par le même écran que l'import ; « Annuler » revient à la saisie", box.startswith("Nouveau bon") and "Créer le bon" in box and name0 == "Bon du 21 décembre" and still[0] == 1 and still[1].startswith("6 mobiliers cochés")
          and "4 mobiliers sur 6 sont déjà dans « Bon C » : 4 encore à faire." in box and "1 ligne sans position" in box, f"{name0} | {still} | {box[:260]}")
    got = page.evaluate("""() => { const t = curTour(), b = t.bons[1], ls = t.lines.filter(L => L.bon === b.id);
        return { nom: t.name, presta: b.presta.map(p => prestaTxt(p)), lignes: ls.map(L => [L.ref, prettyCommune(L.commune), L.name, L.code, L.type, L.tasks.map(x => `${x.label} ${x.qty}`).join(', '), L.lat != null]),
                 saisie: localStorage.getItem('ra3_saisie'), ouverte: document.getElementById('dlg-paper').open, vue: currentView, communs: ls.flatMap(L => L.tasks).filter(x => x.dup).length }; }""")
    csv_c = T.table(page.evaluate("reportCSV(curTour(), curTour().bons[1])"))
    want = [["l.1", "Fos-sur-Mer", "Arènes", "22518", "jade", "AB fond de cadre 1, Pose de sérigraphies 2, sérigraphies 500x500 2", True],
            ["l.2", "Fos-sur-Mer", "Chemin de Bos", "26217", "poteau", "Fond de cadre poteau 1, Plexi poteau 2, AB fond de cadre 1, Remplacer la poubelle 1", True],
            ["l.3", "Istres", "Ajoncs", "25360", "abri", "AB fond de cadre 1", True],
            ["l.4", "Miramas", "Canadel", "24542", "elite", "Plexi poteau 1", True],
            ["l.5", "Miramas", "Stade xyzessai", "", "poteau", "Plexi poteau 1", False]]
    check(f"{tag} : nouveau bon : une ligne par mobilier, dans l'ordre de la feuille, pose comptée avec les sérigraphies", got["nom"] == "Bon C + Bon papier" and got["lignes"][:5] == want and len(got["lignes"]) == 6
          and got["lignes"][5][5:] == ["Pose de sérigraphies 1, sérigraphies 500x500 1", True] and got["communs"] == 6, json.dumps(got["lignes"], ensure_ascii=False)[:600] + f" communs {got['communs']}")
    check(f"{tag} : compte rendu CSV du bon papier : ses propres colonnes, dans l'ordre du bon précédent", got["presta"] == ["3.1 Fond de cadre poteau", "3.2 Plexi poteau", "2.1 AB fond de cadre", "9.1 Pose de sérigraphies", "9.2 sérigraphies 500x500", "Remplacer la poubelle"]
          and "Remplacer la poubelle (fait)" in csv_c[0] and csv_c[1]["Nom de l'arrêt"] == "Chemin de Bos" and csv_c[1]["Ligne"] == "2", str(got["presta"]))
    check(f"{tag} : saisie terminée : effacée du téléphone, retour à la journée", got["saisie"] is None and not got["ouverte"] and got["vue"] == "today", str([got["saisie"], got["ouverte"], got["vue"]]))
    page.click("#toast-btn")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('retiré')")
    check(f"{tag} : « Annuler » : bon précédent identique, saisie rendue", page.evaluate("JSON.stringify({ ...curTour(), plan: null, draft: null })") == before and page.evaluate("localStorage.getItem('ra3_saisie')") == draft, toast(page))

    # 5. Garder à part, puis la même saisie une deuxième fois ; bon supprimé : ses mobiliers restent proposés
    page.click("#tab-tour")
    page.click("#paper-btn")
    page.click("#paper-ok")
    page.wait_for_selector("#dlg-import[open]")
    page.check('#dlg-import input[value="apart"]')
    page.fill("#import-name", "Bon à part")
    page.click("#dlg-import button.ok")
    page.wait_for_function("document.getElementById('toast-msg').textContent.includes('créé')")
    apart = [toast(page), page.evaluate("[STORE.tours.length, curTour().name, curTour().sites.length, remainingSites(curTour()).length]")]
    page.evaluate("(d) => localStorage.setItem('ra3_saisie', d)", draft)
    page.click("#tab-tour")
    page.click("#paper-btn")
    page.click("#paper-ok")
    page.wait_for_selector("#dlg-confirm[open]")
    twin = plain(page.inner_text("#dlg-confirm"))
    page.click("#cf-ok")
    page.wait_for_function("!document.getElementById('dlg-paper').open")
    check(f"{tag} : gardé à part : un bon de plus ; la même saisie deux fois est signalée", apart[0].startswith("« Bon à part » créé : 6 arrêts, 6 lignes.") and apart[1] == [2, "Bon à part", 6, 6]
          and twin.startswith("Bon déjà créé") and page.evaluate("STORE.tours.length") == 2, f"{apart} | {twin[:120]}")
    for _ in range(2):
        page.click("#tab-tour")
        page.click("#list-delete")
        page.wait_for_selector("#dlg-delete[open]")
        said = page.inner_text("#dlg-delete-text")
        page.click('#dlg-delete button[value="delete"]')
        page.wait_for_function("document.getElementById('toast-msg').textContent.includes('supprimé')")
    page.click("#paper-btn")
    page.wait_for_selector("#dlg-paper[open]")
    left = [page.evaluate("STORE.tours.length"), towns(page)]
    page.click("#paper-towns .chip:has-text('Fos')")
    tick(page, "Chemin de Bos")
    codes = page.eval_on_selector_all("#paper-list li.open [data-pick] option", "els => els.map(e => e.textContent)")
    work(page, "Fond de cadre")
    page.click("#paper-ok")
    page.wait_for_selector("#dlg-import[open]")
    page.click("#dlg-import button.ok")
    page.wait_for_function("STORE.tours.length === 1 && !!curTour()")
    solo = page.evaluate("(() => { const L = curTour().lines[0]; return [L.name, L.tasks[0].c, +L.lat.toFixed(4), curTour().sites.length]; })()")
    check(f"{tag} : bons supprimés : leurs mobiliers et leurs prestations restent proposés, avec leur position", "restent proposés" in said and left[0] == 0 and len(left[1]) == 4 and any("2.1" in c for c in codes)
          and solo == ["Chemin de Bos", "3.1", 43.4633, 1], f"{left} {solo}")
    ctx.close()

    # 6. Téléphone neuf, sans aucun bon : tout se cherche dans les arrêts du réseau
    ctx, page = T.phone("21T06:20")
    page.click("#today-paper")
    page.wait_for_selector("#dlg-paper[open]")
    empty = [page.is_visible("#paper-empty"), page.is_disabled("#paper-ok"), count(page)]
    audit(page, "saisie sans bon (V3.11)", a11y)
    page.click("#paper-first")
    page.fill("#pa-q", "20791")
    page.click("#pa-net [data-addnet]")
    work(page, "Poteau")
    base = opened(page)
    work(page, "Plexi")
    page.click("#paper-ok")
    page.wait_for_selector("#dlg-import[open]")
    alone = [page.is_visible("#import-known"), page.is_visible("#import-more"), page.is_visible("#import-check")]
    page.click("#dlg-import button.ok")
    page.wait_for_selector("#today-card:not([hidden])")
    T.ready(page)
    head = page.evaluate("reportCSV(curTour())").split("\r\n")[0].split(";")
    made = page.evaluate("(() => { const L = curTour().lines[0]; return [L.name, L.code, L.type, L.tasks.length, L.lat != null, curTour().lines.length]; })()")
    check(f"{tag} : sans aucun bon : arrêts cherchés par leur code, travaux courants proposés, journée prête", empty == [True, True, ""] and base == ["Poteau", "Abri", "Fond de cadre", "Plexi", "Porte"] and not any(alone)
          and made[1:] == ["20791", "poteau", 1, True, 1] and head[8] == "Plexi poteau (fait)" and page.locator("#today-list li").count() == 1, f"{empty} {base} {alone} {made} {head[8]}")
    ctx.close()

    # 7. Longue liste : le mobilier touché reste sous le doigt quand le précédent se replie
    ctx, page = T.phone("21T06:20")
    T.imp(page, "Bon long")
    page.click("#tab-tour")
    page.click("#paper-btn")
    page.wait_for_selector("#dlg-paper[open]")
    tick(page, "Essai 08")
    work(page, "Fond de cadre")
    move = []
    for n, where in (("Essai 10", "center"), ("Essai 12", "center"), ("Essai 14", "start"), ("Essai 20", "end"), ("Essai 30", "end")):
        move.append(page.evaluate("""([name, block]) => { const li = () => [...document.querySelectorAll('#paper-list li')].find(x => x.querySelector('.en-name').firstChild.textContent === name);
            li().scrollIntoView({ block }); const y0 = li().getBoundingClientRect().top; li().querySelector('.en-name').click();
            const r = li().getBoundingClientRect(), b = document.getElementById('paper-body').getBoundingClientRect(); return [Math.round(r.top - y0), r.bottom <= b.bottom + 1 && r.top >= b.top - 1]; }""", [n, where]))
        work(page, "Plexi")
    check(f"{tag} : le mobilier touché reste sous le doigt quand le précédent se replie, ses travaux visibles en entier", all(ok for _, ok in move) and [abs(d) <= 1 for d, _ in move[:3]] == [True] * 3, str(move))
    page.click("#paper-close")
    ctx.close()

    # 8. Pendant la journée et à la fin : un arrêt pas tout fait n'a plus de coche verte
    ctx, page = T.phone("21T07:00", geo=(43.4327, 4.9462))
    T.imp(page, "Bon C")
    T.ready(page)
    T.day(page, ["Arènes", "Clément", "AFPA"])
    T.finish(ctx, page)
    T.finish(ctx, page, reason="piece")
    marks = """() => [...document.querySelectorAll('#run-done li')].map(li => [li.querySelector('.txt').firstChild.textContent, li.className.split(' ')[0], li.querySelector('.n use').getAttribute('href')])"""
    during = [page.evaluate(marks), page.inner_text("#done-title").lower()]
    T.end(page)
    page.evaluate("window.scrollTo(0, 0)")
    after = page.evaluate(marks)
    audit(page, "fin de journée (V3.11)", a11y)
    page.locator("#run-done").scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / f"{engine}_311_traites.png"))
    check(f"{tag} : arrêts traités : coche verte si tout est fait, croix rouge sinon, pendant la journée et à la fin",
          during == [[["Clément", "is-part", "#i-x"], ["Arènes", "is-done", "#i-check"]], "traités aujourd'hui"] and after == during[0], f"{during} {after}")
    ctx.close()
    T.bilan()


with sync_playwright() as p:
    engines = ["chromium", "webkit"] if ENGINES == "tous" else [ENGINES]
    for e in engines:
        for scenario in (run, run_v310, run_v311):
            try:
                scenario(p, e)
            except Exception as ex:
                check(f"{e} : test interrompu ({scenario.__name__})", False, str(ex)[:300])

ok = sum(r["ok"] for r in results)
print(f"\n{ok}/{len(results)} vérifications réussies", flush=True)
sys.exit(0 if ok == len(results) else 1)
