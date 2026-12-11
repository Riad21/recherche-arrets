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
Code de sortie 1 en cas d'échec.
"""
import json
import math
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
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
        JSON.stringify(Object.fromEntries([0,1,2,3,4,5,6].map(d => [d, {s: '00:00', e: '09:00', p: 0}])))); } catch (e) {}""")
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
        lignes: [...document.querySelectorAll('#site-lines .site-line')].map(x => ({ nom: x.querySelector('h2').textContent.slice(1),
            meta: x.querySelector('.line-meta').textContent, travaux: [...x.querySelectorAll('.site-works li')].map(l => l.textContent).join(' ; '),
            maps: (x.querySelector('a.gm') || {}).href || '', waze: !!x.querySelector('a.wz'), copier: !!x.querySelector('.coords') })),
        epingles: [...document.querySelectorAll('#site-map .map-pin')].map(e => e.getAttribute('title')) })""")
    want_ll = ["43.585,5.001", "43.5852,5.0013", "43.5849,5.002"]
    check(f"{tag} : fiche d'un arrêt regroupé : chaque mobilier (quai) avec son type, ses travaux, son épingle et ses liens", fg["titre"] == "Gare Routière"
          and fg["sous"].startswith("Miramas, 3 mobiliers") and [x["meta"].split(", ")[0] for x in fg["lignes"]] == ["Poteau", "Poteau", "Abri"]
          and [x["travaux"] for x in fg["lignes"]] == ["Pose affiche, 4.5", "Pose affiche, 4.5", "Nettoyage vitre, 1.1"]
          and fg["epingles"] == ["1. Gare Routière quai 1", "2. Gare Routière quai 4", "3. Gare Routière Quai 7"]
          and [x["maps"].endswith("query=" + w) for x, w in zip(fg["lignes"], want_ll)] == [True] * 3 and all(x["waze"] and x["copier"] for x in fg["lignes"])
          and "81 m" in fg["indice"], json.dumps(fg, ensure_ascii=False)[:300])
    audit(page, "fiche d'un arrêt", a11y)
    bt = big_text(page, "#site-title")
    check(f"{tag} : grand texte : la fiche suit le réglage et ne déborde pas", bt["over"] <= 0 and not bt["bad"], json.dumps(bt, ensure_ascii=False))
    page.screenshot(path=str(OUT / f"{engine}_2d_fiche_gare.png"))
    page.click("#site-close")
    page.wait_for_function("!document.getElementById('dlg-site').open")
    pe = page.evaluate("""() => { const t = curTour(), sp = x => { const ls = linesOf(t, x); return ls.map(L => lineCardHtml(L, siteSpread(ls)).includes('Point exact')); };
        return { gare: sp(t.sites.find(x => x.name.startsWith('Gare Rout'))), campeou: sp(t.sites.find(x => x.name.startsWith('Camp'))) }; }""")
    check(f"{tag} : pendant la journée : « point exact » par mobilier seulement s'ils sont éloignés (plus de 15 m)",
          pe["gare"] == [True] * 3 and pe["campeou"] == [False, False], json.dumps(pe))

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
          "maps": page.locator("#site-lines a.gm").count()}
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

    # 7b. « Commencer par » une ville : ses arrêts passent en premier dans tout le bon, choix gardé
    chips = page.eval_on_selector_all("#city-row .chip", "els => els.map(e => e.dataset.city ?? ('départ:' + e.dataset.start))")
    check(f"{tag} : « Commencer par » : Auto, ma position, les villes du bon, un arrêt", chips[:2] == ["", "départ:pos"] and chips[-1] == "départ:stop"
          and {"Miramas", "Istres"} <= set(chips), ", ".join(chips))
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
    page.click('#city-row [data-start="pos"]')
    page.wait_for_function("document.querySelector('#city-row [data-start=\"pos\"]')?.getAttribute('aria-pressed') === 'true'", timeout=10000)
    mp = page.evaluate("""() => ({ from: !!curTour().draft.from, premier: document.querySelector('#today-list li')?.dataset.site,
        temps: document.getElementById('today-times').textContent, cout: document.getElementById('city-cost').textContent })""")
    check(f"{tag} : « Ma position » : journée calculée depuis la position (l'arrêt où l'on se trouve en premier)", mp["from"] and mp["premier"] == gare_s["id"]
          and "de la position actuelle" in mp["temps"] and mp["cout"].startswith("Ordre calculé depuis la position relevée à"), json.dumps(mp, ensure_ascii=False)[:220])
    page.click('#city-row [data-start="stop"]')
    page.wait_for_selector("#first-pick-box:not([hidden])")
    opts = page.eval_on_selector_all("#first-pick option", "els => els.map(e => e.value).filter(Boolean)")
    page.select_option("#first-pick", opts[-1])
    page.wait_for_function(f"document.querySelector('#today-list li')?.dataset.site === {json.dumps(opts[-1])}", timeout=5000)
    check(f"{tag} : « Un arrêt » : l'arrêt choisi passe en premier", page.locator("#today-list li.first").count() == 1
          and page.get_attribute('#city-row [data-start="stop"]', "aria-pressed") == "true" and not store(page)["tours"][0]["draft"].get("from"), f"{len(opts)} arrêts au choix")
    page.click("#city-row [data-city='']")
    page.wait_for_function("document.querySelector('#city-row [data-city=\"\"]').getAttribute('aria-pressed') === 'true'")
    dr = store(page)["tours"][0]["draft"]
    check(f"{tag} : « Auto » rétablit l'ordre automatique après ma position / un arrêt", not dr.get("from") and not dr.get("first") and page.is_hidden("#first-pick-box"))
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
    check(f"{tag} : heure de retour au dépôt estimée", "Retour au dépôt estimé vers" in page.inner_text("#run-eta") and "fin prévue 9 h" in page.inner_text("#run-eta"),
          page.inner_text("#run-eta"))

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
    ab = page.evaluate("""() => { const b = document.getElementById('now-addtask'), m = document.getElementById('now-more');
        return { txt: b.textContent.trim(), vis: !!(b.offsetWidth && b.offsetHeight), inMore: !!b.closest('#now-more'), more: m.open,
                 sum: m.querySelector('summary').textContent.trim() }; }""")
    page.screenshot(path=str(OUT / f"{engine}_9_arret.png"), full_page=True)
    check(f"{tag} : « Ajouter un travail » sous la liste des travaux (plus dans « Plus »)", ab["txt"] == "Ajouter un travail" and ab["vis"]
          and not ab["inMore"] and not ab["more"] and "tâche" not in ab["sum"], json.dumps(ab, ensure_ascii=False))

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
        # le travail fait en plus aujourd'hui : « Ajouter un travail », coché, puis « Arrêt terminé »
        page.click("#now-addtask")
        page.wait_for_selector("#dlg-task[open]")
        tk = [page.inner_text("#dlg-task-title"), page.is_visible("#task-quai-row"), page.is_hidden("#task-name-row")]
        page.select_option("#task-presta", "autre")
        page.fill("#task-note", "Porte changée")
        page.click("#dlg-task button.ok")
        toast_has("Travail ajouté")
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
        check(f"{tag} : « Ajouter un travail » (boîte « Ajouter un travail », prestation ou « Autre »), cases restées cochées", tk == ["Ajouter un travail", True, True]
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
        page.click("#now-pos [data-fixpos]")
        page.wait_for_function("document.getElementById('dlg-confirm').open", timeout=8000)
        imp = page.inner_text("#dlg-confirm-title") + " | " + page.inner_text("#dlg-confirm-text")
        page.click("#cf-back")
        page.wait_for_function("!document.getElementById('dlg-confirm').open")
        put_me(c0["lat"] + 0.001, c0["lon"], 8)
        page.click("#now-pos [data-fixpos]")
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
        one = not choose                                                        # un seul mobilier : 111 m annoncés
        check(f"{tag} : « Corriger la position ici » : refusé si le GPS est imprécis (80 m), puis mobilier déplacé (distance annoncée)",
              imp.startswith("Position trop imprécise") and "80 m" in imp and len(moved) == 1 and abs(L1["lat"] - (c0["lat"] + 0.001)) < 1e-9
              and "pos_manuel" in L1["flags"] and abs(c1["lat"] - c0["lat"]) > 1e-6
              and (not one or ("111 m" in fx_txt and "111 m" in fxt and 100 <= L1["posFix"]["d"] <= 125)), f"{imp[:60]} | {fx_txt[:90]} | {fxt}")
        dj = "Position déjà juste"
        if one:
            page.click("#now-pos [data-fixpos]")                                # déjà juste : rien ne change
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
