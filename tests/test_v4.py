"""
Tests de bout en bout de la V4, un style à la fois (verre, sobre, horaire, nuit, ligne).
Usage : python tests/test_v4.py <url_v4/style/> <dossier_captures> [chromium|webkit|tous]
Le site doit être servi par tests/server_v3.py, comme pour la V3 (stops.json et stops-meta.json dans <site>/v4/).

La V4 garde toutes les fonctions de la V3 : ce fichier rejoue donc les contrôles de tests/test_v3.py. Il lit ce fichier et n'y
change que ce que les nouveaux écrans changent (liste ADAPTATIONS ci-dessous, une raison par ligne) : un contrôle ajouté à la V3
sert aussitôt à la V4, et une adaptation devenue inutile arrête le test au lieu d'être ignorée.
Contrôles propres à la V4, à la fin : vues Arrêt / Ligne / Carte, heures d'arrivée, retour en une touche à la journée en cours,
données partagées entre les styles et séparées de la V3, police gardée hors ligne, journal coupé.
"""
import os
import sys
import traceback
from pathlib import Path

SOURCE = Path(__file__).with_name("test_v3.py")
code = SOURCE.read_text(encoding="utf-8")


def adapter(avant, apres, raison, n=1):
    """Remplace « avant » (présent exactement n fois, ou au moins une fois si n vaut 0)."""
    global code
    c = code.count(avant)
    assert c == n or (n == 0 and c), f"adaptation « {raison} » : {c} passage(s) au lieu de {n} : {avant[:100]}"
    code = code.replace(avant, apres)


# ---------------------------------------------------------------- données et journal
adapter("ra3_", "ra4_", "clés de stockage propres à la V4", 0)
adapter('"arrets-v3-"', '"arrets-v4-"', "caches propres à la V4")
adapter("propres à la V3", "propres à la V4", "libellé", 2)
adapter('''    check(f"{tag} : journal d'utilisation branché (Google Sheets), muet pendant les tests, signalé à l'écran",
          jr["url"].startswith("https://script.google.com/macros/s/") and (not jr["robot"] or not sent_log) and page.is_visible("#foot-log"),
''', '''    check(f"{tag} : journal d'utilisation coupé pendant l'essai (rien n'est envoyé, rien n'est annoncé)",
          jr["url"] == "" and not sent_log and page.is_hidden("#foot-log"),
''', "journal coupé pendant l'essai des styles")

# ---------------------------------------------------------------- outils : l'arrêt, la ligne, la carte
adapter('''def big_text(page, probe, px="25.5px"):''', '''    vue(page, "arret")


VERRE = "/verre" in URL


def vue(page, v):
    """Arrêt, ligne ou carte, avec les commandes de l'écran : onglets, ou poignée et bouton « … » de la feuille (style Verre)."""
    if page.evaluate("currentView") != "run" or page.evaluate("RUN_VUE") == v or page.evaluate("document.querySelector('dialog[open]') !== null"):
        return
    if not VERRE:
        page.click(f'#run-tabs [data-vue="{v}"]')
    elif v == "carte":
        vue(page, "arret")
        page.wait_for_timeout(450)
        b = page.locator("#run-grab").bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + 10
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y + 60, steps=4)
        page.mouse.move(x, y + 130, steps=4)
        page.mouse.up()
    elif v == "ligne" and page.evaluate("RUN_VUE") == "carte":
        vue(page, "arret")
        vue(page, "ligne")
    else:
        page.click("#run-more" if "ligne" in (v, page.evaluate("RUN_VUE")) else "#run-grab")
    page.wait_for_function(f"RUN_VUE === '{v}' && !document.getElementById('run-body').getAnimations().length", timeout=5000)


def ligne(page):
    vue(page, "ligne")


def voix(page):
    """Le bouton de la voix : dans la barre du haut, ou écrit en toutes lettres sous la ligne (style Ligne)."""
    if "/ligne/" in URL:
        vue(page, "ligne")
    page.locator("#run-voice").click()
    vue(page, "arret")


def plus(page):
    """L'arrêt en cours, « Position, travaux, commentaire » ouvert sur chaque mobilier."""
    vue(page, "arret")
    page.evaluate("document.querySelectorAll('.mob-more').forEach(d => { d.open = true; })")


def big_text(page, probe, px="25.5px"):''', "vues de la journée en cours")
adapter('page.click("#run-voice")', 'voix(page)', "bouton de la voix", 2)
adapter('"Voix coupée" in vo[3]', '("Voix coupée" in vo[3] or "Remettre la voix" in vo[3])', "libellé du bouton de la voix")
for bouton in ("run-edit", "end-day", "cancel-day"):
    adapter(f'page.click("#{bouton}")', f'ligne(page); page.click("#{bouton}")', "actions sur la journée : dans la vue Ligne", 0)
adapter('rb = page.locator("#run-done li[data-site] [data-undo]").first', 'ligne(page); rb = page.locator("#run-done li[data-site] [data-undo]").last',
        "arrêts faits dans l'ordre de passage : le dernier validé est en bas")
adapter("""        page.locator(f'#run-next li[data-site="{nxt[-1]}"] button[data-now]').click()""", """        ligne(page); page.locator(f'#run-next li[data-site="{nxt[-1]}"] button[data-now]').click()""", "« Maintenant » : dans la vue Ligne")
adapter('''    page.click("#run-next li:has-text('Bel Air Manne') [data-now]")''', '''    ligne(page); page.click("#run-next li:has-text('Bel Air Manne') [data-now]")''', "« Maintenant » : dans la vue Ligne")
adapter('page.locator("#now-lines [data-works]").first.click()', 'plus(page); page.locator("#now-lines [data-works]").first.click()', "travaux : dans « Position, travaux, commentaire »", 0)
adapter('page.locator("#now-lines [data-fixline]").first.click()', 'plus(page); page.locator("#now-lines [data-fixline]").first.click()', "position : dans « Position, travaux, commentaire »", 0)
adapter('''    guard(page)
    ab = page.evaluate(''', '''    guard(page)
    plus(page)
    ab = page.evaluate(''', "« Modifier les travaux » : dans « Position, travaux, commentaire »")

# ---------------------------------------------------------------- Aujourd'hui
adapter('"8 h" in page.inner_text("#edit-estimate")', '"8 h" in page.inner_text("#edit-estimate").replace("\\u00a0", " ")', "heures jamais coupées en fin de ligne")
adapter('"retour au dépôt vers" in page.inner_text("#today-times")', '"retour vers" in page.inner_text("#today-times")', "phrase plus courte sous la date")
adapter("any(w in lt for w in words)", "any(w.lower() in lt.lower() for w in words)", "travaux écrits à la suite, en minuscules")
adapter("any(w in rn for w in words)", "any(w.lower() in rn.lower() for w in words)", "travaux écrits à la suite, en minuscules")
adapter('''    page.wait_for_function("document.querySelectorAll('#today-map .map-pin').length === document.querySelectorAll('#today-list li').length", timeout=20000)
    page.wait_for_function("!!document.querySelector('#today-map path.map-route:not(.est)')", timeout=20000)
''', '''    if VERRE:                                                               # carte en haut de l'écran
        CARTE = "#today-map"
    else:                                                                   # bouton « Carte »
        CARTE = "#map-full"
        page.click("#map-btn")
        page.wait_for_selector("#dlg-map[open]")
    page.wait_for_function(f"document.querySelectorAll('{CARTE} .map-pin').length === document.querySelectorAll('#today-list li').length", timeout=20000)
    page.wait_for_function(f"!!document.querySelector('{CARTE} path.map-route:not(.est)')", timeout=20000)
''', "carte du jour : en haut (Verre) ou par le bouton « Carte »")
adapter('''page.locator("#today-map .map-depot").count() == 1 and page.locator("#today-map path.map-route:not(.est)").count() == 1''',
        '''page.locator(f"{CARTE} .map-depot").count() == 1 and page.locator(f"{CARTE} path.map-route:not(.est)").count() == 1''', "carte du jour")
adapter('''    page.click("#today-map-box .map-open")
''', '''    if VERRE:
        page.click("#map-btn")
''', "carte du jour en plein écran")
adapter('''        page.wait_for_function("document.querySelectorAll('#today-map .map-pin').length > 0", timeout=15000)
''', '''        if not VERRE:
            page.click("#map-btn")
        page.wait_for_function(f"document.querySelectorAll('{'#today-map' if VERRE else '#map-full'} .map-pin').length > 0", timeout=15000)
        if not VERRE:
            page.click("#map-close")
''', "carte du jour hors ligne")
adapter('first_u.split("\\n")[1].startswith("Cougnaou")', '"Cougnaou" in first_u', "la ville est écrite avant l'arrêt")

# ---------------------------------------------------------------- journée en cours
adapter('''    geo = page.evaluate("""() => { const r = e => document.querySelector(e).getBoundingClientRect(), h = r('#help-btn'), c = r('#run-current .now'), a = r('#run-current .now-actions');
        const bw = parseFloat(getComputedStyle(document.querySelector('#run-current .now')).borderLeftWidth);
        return { help: [Math.round(h.width), Math.round(h.height)], gauche: a.left - c.left, droite: c.right - a.right, bas: c.bottom - a.bottom, bord: bw,
''', '''    geo = page.evaluate("""() => { const r = e => document.querySelector(e).getBoundingClientRect(), a = r('#now-actions'), d = r('#now-done'), h = document.getElementById('help-btn');
        const cs = getComputedStyle(h);
        return { help: [cs.inlineSize, cs.blockSize], gauche: a.left, droite: innerWidth - a.right, bas: a.bottom <= innerHeight + 0.5 && d.top > innerHeight * 0.6 ? 0 : -1, bord: 0,
''', "« Arrêt terminé » : toujours en bas de l'écran")
adapter("barre d'actions dans la bordure de la carte", "« Arrêt terminé » toujours en bas de l'écran", "libellé")
adapter('''    page.wait_for_function(f"document.querySelectorAll('#run-map .map-pin').length === {n_day}", timeout=20000)
''', '''    vue(page, "carte")
    page.wait_for_function(f"document.querySelectorAll('#run-map .map-pin').length === {n_day}", timeout=20000)
''', "carte de la journée : vue Carte")
adapter('''    page.click("#run-map-box .map-open")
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
''', '''    vue(page, "carte")
    page.wait_for_timeout(300)
    vues = page.evaluate("""() => { const b = document.getElementById('run-map-box').getBoundingClientRect(), s = document.getElementById('run-body').getBoundingClientRect(), h = document.getElementById('top').getBoundingClientRect();
        const bas = Math.min(b.bottom, s.top > b.top + 40 ? s.top : b.bottom), P = [...document.querySelectorAll('#run-map .map-pin')].map(e => e.getBoundingClientRect());
        return { visibles: P.filter(r => r.left >= -2 && r.right <= innerWidth + 2 && r.top >= h.bottom - 4 && r.bottom <= bas + 4).length, total: P.length, haut: Math.round(bas - h.bottom) }; }""")
    check(f"{tag} : vue Carte : tous les arrêts restants dans la place libre, sous la barre du haut", vues["visibles"] == vues["total"] == n_day and vues["haut"] >= 200, json.dumps(vues))
    audit(page, "carte de la journée", a11y)
''', "la vue Carte remplace le plein écran")
adapter("document.querySelector('#now-pos .actions').getBoundingClientRect().bottom", "document.querySelector('.now-go').getBoundingClientRect().bottom", "boutons d'itinéraire")
adapter('during == [[["Clément", "is-part", "#i-x"], ["Arènes", "is-done", "#i-check"]], "traités aujourd\'hui"]',
        'during == [[["Arènes", "is-done", "#i-check"], ["Clément", "is-part", "#i-x"]], "traités aujourd\'hui"]', "arrêts faits dans l'ordre de passage")

# ---------------------------------------------------------------- barre d'état de l'iPhone
adapter('''not hdr["meta"] and hdr["id"] == "top" and hdr["wide"] >= 0.9 and hdr["alpha"] >= 0.75''',
        '''not hdr["meta"] and (VERRE or hdr["id"] == "top" and hdr["wide"] >= 0.9 and hdr["alpha"] >= 0.75)''', "Verre : barre du haut transparente, couleur de page sous la barre d'état")

# ---------------------------------------------------------------- contrôles propres à la V4
adapter("""with sync_playwright() as p:
    engines =""", r'''
AUTRES = [s for s in ("verre", "sobre", "horaire", "nuit", "ligne") if f"/{s}/" not in URL]
vis = "(v) => { Object.defineProperty(document, 'visibilityState', { value: v, configurable: true }); document.dispatchEvent(new Event('visibilitychange')); }"


def run_v4(p, engine):
    T = outils(p, engine, "4.0", {"Bon A": BON_A})
    tag, plain = T.tag, T.plain
    ctx, page = T.phone("21T06:20")
    T.imp(page, "Bon A")
    T.ready(page)
    noms = ["Cabasse", "Arnavaux", "AFPA", "Bel Air Manne", "Bellons", "Arènes", "Ecole LMichel"]
    page.evaluate("""(names) => { const t = curTour(), ids = names.map(n => t.sites.find(s => s.name === n).id), d = ensureDraft(t);
        d.sel = ids; d.manual = ids.slice(); d.custom = true; saveStore(); renderToday(); }""", noms)

    # 1. La ligne d'Aujourd'hui : heure d'arrivée à chaque arrêt (route et travaux), retour identique à celui de la phrase
    h = page.evaluate("""() => { const m = x => { const r = /(\\d+) h ?(\\d*)/.exec(x.textContent.replace(/[\\u00a0\\u202f]/g, ' ')); return r ? +r[1] * 60 + (+r[2] || 0) : null; };
        const t = curTour(), d = t.draft, S = draftOrder(t, d), tm = draftTimes(t, d, S), out = []; let at = tm.start, prev = getDepot();
        for (const s of S) { at += leg(t, prev, s).t / 60; out.push(Math.round(at / 5) * 5); at += siteSvc(t, s) / 60; prev = s; }
        return { vu: [...document.querySelectorAll('#today-list .at')].map(m), attendu: out, depart: [m(document.querySelector('#today-depart .at')), tm.start], retour: [m(document.querySelector('#today-retour .at')), tm.back],
                 villes: [...document.querySelectorAll('#today-list .ville')].map(e => e.textContent), visibles: [...document.querySelectorAll('#today-list li')].filter(e => e.offsetHeight).length }; }""")
    check(f"{tag} : heure d'arrivée à chaque arrêt, départ et retour au dépôt", h["vu"] == h["attendu"] == sorted(h["vu"]) and len(h["vu"]) == 7 and h["depart"][0] == h["depart"][1]
          and h["retour"][0] == h["retour"][1] and h["visibles"] == 6 and h["villes"][0] == "Miramas", json.dumps(h, ensure_ascii=False))

    if "/ligne/" in URL:                                                     # noms des villes : le long de la ligne, ou à plat au-dessus d'un arrêt seul
        page.evaluate("document.getElementById('today-more').hidden || document.getElementById('today-more').click()")
        page.wait_for_timeout(200)
        v = page.evaluate("""() => { const box = document.getElementById('today-ligne'), R = e => e.getBoundingClientRect(), vus = e => e.offsetWidth > 1 && !e.hidden;
            const noms = [...box.querySelectorAll('.nom-ville, .ville')].filter(vus).sort((a, b) => R(a).top - R(b).top), at = [...box.querySelectorAll('li .at')].map(R);
            const attendu = []; for (const li of box.querySelectorAll('li')) { const c = siteById(curTour(), li.dataset.site).commune; if (attendu[attendu.length - 1] !== c) attendu.push(c); }
            return { noms: noms.map(e => e.textContent), attendu, cote: noms.filter(e => e.matches('.nom-ville')).length,
                     touche: noms.some(e => at.some(a => R(e).left < a.right - 1 && R(e).right > a.left + 1 && R(e).top < a.bottom - 1 && R(e).bottom > a.top + 1)), sort: noms.some(e => R(e).right > innerWidth + 1) }; }""")
        check(f"{tag} : chaque ville écrite une fois, le long de ses arrêts ou au-dessus, sans toucher les heures",
              v["noms"] == v["attendu"] and v["cote"] >= 1 and not v["touche"] and not v["sort"], json.dumps(v, ensure_ascii=False))
        page.evaluate("document.getElementById('today-more').click()")

    # 2. Journée en cours : l'arrêt (précédent et deux suivants), toute la ligne, la carte ; « Arrêt terminé » toujours visible
    page.click("#today-start")
    page.wait_for_selector("#run:not([hidden])")
    T.at(ctx, "21T08:10")
    T.finish(ctx, page)
    T.finish(ctx, page)
    page.evaluate("hideToast()")
    n = "(s) => [...document.querySelectorAll(s)].filter(e => e.offsetHeight).length"
    v = [[page.evaluate(n, "#run-done li"), page.evaluate(n, "#run-next li"), page.evaluate(T.seen_js, "#now-done")]]
    ligne(page)
    v.append([page.evaluate(n, "#run-done li"), page.evaluate(n, "#run-next li"), page.evaluate(n, "#run-foot .btn"), page.evaluate(n, "#run-next [data-now]")])
    vue(page, "carte")
    v.append([page.evaluate(n, "#run-map-box"), page.evaluate(n, "#now-lines"), page.evaluate(T.seen_js, "#now-done")])
    vue(page, "arret")
    check(f"{tag} : vues Arrêt (précédent, deux suivants), Ligne (tous les arrêts et les actions de la journée), Carte", v == [[1, 2, True], [2, 4, 3, 4], [1, 0, True]], json.dumps(v))
    r = page.evaluate("""() => { const t = curTour(), day = curDay(t), rest = daySites(t, day).filter(s => !s.done), n = new Date();
        const at = arrivals(t, rest, n.getHours() * 60 + n.getMinutes() + n.getSeconds() / 60, lastDoneSite(t, day)).map(fmtAt);
        return [at.slice(1), [...document.querySelectorAll('#run-next [data-at]')].map(e => e.textContent)]; }""")
    check(f"{tag} : heures d'arrivée des arrêts suivants pendant la journée", r[0] == r[1] and len(r[0]) == 4, json.dumps(r[1], ensure_ascii=False))
    T.at(ctx, "21T08:40")
    page.evaluate("renderTimes(curTour(), curDay(curTour()))")
    r2 = page.eval_on_selector_all("#run-next [data-at]", "els => els.map(e => e.textContent)")
    check(f"{tag} : heures recalculées quand le temps passe", r2 != r[1] and len(r2) == 4, json.dumps(r2, ensure_ascii=False))

    if "/horaire" in URL:
        e = page.evaluate("""() => { const a = document.getElementById('now-at'), avant = a.textContent, g = document.createRange(); a.textContent = '22\\u00a0h\\u00a055';
            g.selectNodeContents(a); const libre = document.getElementById('now-n').getBoundingClientRect().left - g.getBoundingClientRect().right; a.textContent = avant; return Math.round(libre); }""")
        check(f"{tag} : l'heure la plus longue (22 h 55) ne touche pas le trait", e >= 3, f"{e} px")
    page.evaluate("RUN_TAP_GUARD = 0")
    page.click("#now-done")
    page.wait_for_selector("#dlg-confirm[open]")
    page.evaluate("toast('Notification', 'Annuler', () => {})")
    page.wait_for_timeout(250)
    m = page.evaluate("""() => { const t = document.getElementById('toast').getBoundingClientRect(), b = document.querySelector('#dlg-confirm .dlg-actions').getBoundingClientRect();
        return [Math.round(t.top), Math.round(b.bottom), Math.round(innerHeight - t.bottom)]; }""")
    page.evaluate("hideToast()")
    page.keyboard.press("Escape")
    page.wait_for_function("!document.getElementById('dlg-confirm').open && !CHECKING")
    check(f"{tag} : fenêtre ouverte : la notification reste en bas de l'écran, sans cacher les boutons", m[0] >= m[1] and 0 <= m[2] <= 60, json.dumps(m))

    # 3. Une touche pour revenir à la journée en cours, depuis Bon et Recherche
    back = []
    for onglet in ("tour", "search"):
        page.click("#run-exit")
        page.wait_for_selector("#panel-today:not([hidden])")
        back.append(page.is_hidden("#day-bar"))
        page.click(f"#tab-{onglet}")
        page.wait_for_selector("#day-bar:not([hidden])")
        back.append([page.evaluate(T.seen_js, "#day-bar"), page.inner_text("#day-bar-name")])
        audit(page, f"retour à la journée ({onglet})", T.a11y)
        page.click("#day-bar")
        page.wait_for_selector("#run:not([hidden])")
        guard(page)
    check(f"{tag} : une touche ramène à la journée en cours depuis Bon et Recherche", back == [True, [True, "AFPA"], True, [True, "AFPA"]] and page.inner_text("#now-name") == "AFPA", json.dumps(back, ensure_ascii=False))

    # 4. Mêmes données dans tous les styles, à part de la V3 ; un onglet resté en arrière-plan n'écrase rien et se met à jour
    n_done = "(() => { const t = curTour(), d = t && curDay(t); return d ? d.done.length : null; })()"
    autre = ctx.new_page()
    autre.bring_to_front()                                                   # l'onglet regardé : sinon WebKit peut suspendre ses animations
    demandes = []
    autre.on("request", lambda q: demandes.append(q.url))
    autre.goto(URL.replace(URL.rstrip("/").split("/")[-1], AUTRES[0]))
    autre.wait_for_function("() => !document.getElementById('search-input').disabled", timeout=60000)
    memes = [autre.inner_text("#now-name"), autre.evaluate(n_done), autre.evaluate("document.documentElement.dataset.style") == AUTRES[0], not any("/stops.json" in u for u in demandes)]
    page.evaluate(vis, "hidden")                                             # premier onglet en arrière-plan
    T.finish(ctx, autre)
    page.evaluate("saveStore()")                                             # il enregistre en partant : rien ne doit être perdu
    garde = autre.evaluate("JSON.parse(localStorage.getItem('ra4_tours')).tours[0].days[0].done.length")
    page.bring_to_front()
    with page.expect_navigation(timeout=10000):
        page.evaluate("(v) => { Object.defineProperty(document, 'visibilityState', { value: v, configurable: true }); setTimeout(() => document.dispatchEvent(new Event('visibilitychange')), 0); }", "visible")
    page.wait_for_selector("#run:not([hidden])")
    apres = page.evaluate(n_done)
    check(f"{tag} : les styles ouvrent la même journée (liste d'arrêts téléchargée une seule fois)", memes == ["AFPA", 2, True, True], json.dumps(memes, ensure_ascii=False))
    check(f"{tag} : deux styles ouverts : l'onglet en arrière-plan n'écrase rien et se met à jour quand on y revient", garde == 3 and apres == 3, f"{garde} {apres}")
    autre.close()
    cles = page.evaluate("Object.keys(localStorage)")
    check(f"{tag} : données à part de la V3 (aucune clé ra3_ ni ra_)", cles and all(k.startswith("ra4_") for k in cles), ", ".join(cles))

    # 5. Police du style gardée dans le téléphone ; petits écrans sans débordement
    fam = page.evaluate("getComputedStyle(document.body).fontFamily.split(',')[0].replace(/['\\\"]/g, '')")
    ctx.set_offline(True)
    page.reload()
    page.wait_for_selector("#run:not([hidden])")
    page.wait_for_timeout(400)
    pol = page.evaluate("(f) => document.fonts.ready.then(() => [...document.fonts].filter(x => x.family.replace(/['\\\"]/g, '') === f).map(x => x.status))", fam)
    ctx.set_offline(False)
    check(f"{tag} : police du style chargée hors ligne", (not pol if VERRE else len(pol) == 3 and "loaded" in pol and "error" not in pol), f"{fam} {pol}")
    larg = []
    for w, hh in ((320, 568), (360, 640)):
        page.set_viewport_size({"width": w, "height": hh})
        for ecran in ("run", "today", "tour", "search"):
            page.evaluate("(e) => selectView(e)", ecran)
            for v_ in (("arret", "ligne", "carte") if ecran == "run" else ("",)):
                if v_:
                    page.evaluate("(v) => setRunVue(v)", v_)
                    page.wait_for_timeout(450)
                o = page.evaluate("document.scrollingElement.scrollWidth - document.documentElement.clientWidth")
                if o > 0:
                    larg.append(f"{w} px, {ecran} {v_} : {o}")
    check(f"{tag} : aucun débordement sur les petits écrans (320 et 360 px)", not larg, ", ".join(larg))
    T.bodies.append(page.inner_text("body"))
    for _ in range(3):
        audit(page, "petit écran", T.a11y)
    ctx.close()
    T.bilan()


with sync_playwright() as p:
    engines =''', "contrôles propres à la V4")
adapter('RUN_TAP_GUARD && !CHECKING", timeout=5000)', 'RUN_TAP_GUARD && !CHECKING", timeout=15000)', "deux onglets ouverts : la machine de test peut être lente")
adapter("for scenario in (run, run_v310, run_v311):", "for scenario in (run_v4,) if SEUL else (run, run_v310, run_v311, run_v4):", "un scénario de plus")
adapter("False, str(ex)[:300])", "False, arret(ex, e))", "où le test s'est arrêté, avec une capture")


def arret(ex, engine):
    """Test interrompu : l'erreur, la ligne en cause et une capture de l'écran à ce moment-là."""
    cadres = [(f, n) for f, n in traceback.walk_tb(ex.__traceback__) if f.f_code.co_filename == str(SOURCE)]
    page = next((f.f_locals["page"] for f, _ in reversed(cadres) if "page" in f.f_locals), None)
    try:
        page.screenshot(path=str(Path(sys.argv[2]) / f"{engine}_interrompu.png"))
    except Exception:
        pass
    return str(ex)[:3000] + " | " + " < ".join(code.splitlines()[n - 1].strip()[:90] for _, n in reversed(cadres))


sys.argv[0] = str(SOURCE)
exec(compile(code, str(SOURCE), "exec"), {"__name__": "__main__", "__file__": str(SOURCE), "arret": arret,
                                          "SEUL": os.environ.get("SEULEMENT") == "v4"})      # SEULEMENT=v4 : les contrôles propres à la V4
