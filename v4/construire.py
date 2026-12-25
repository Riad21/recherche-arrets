"""Construit les styles de la V4 : une même page (source/page.html), une base commune (source/base.css) et une feuille de style par version.
Usage : python v4/construire.py <dossier du site>     → <site>/v4/verre/, sobre/, horaire/, nuit/, ligne/ et la page de choix <site>/v4/index.html
La liste d'arrêts (stops.json, stops-meta.json) est copiée à part dans <site>/v4/ : tous les styles lisent la même.
Sans dépendance : Python 3 suffit.
"""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
SRC = ICI / "source"
LEAFLET = ICI.parent / "v3" / "vendor"              # même Leaflet que la V3
BARLOW, SOFIA = ("Barlow Semi Condensed", "barlow-semi-condensed"), ("Sofia Sans Semi Condensed", "sofia-sans-semi-condensed")
STYLES = {
    "verre": dict(nom="Verre", couleur="#f2f2f7", mode="light", police=None, texte="La carte partout, la journée dans une feuille en verre, comme sur iPhone."),
    "sobre": dict(nom="Sobre", couleur="#ffffff", mode="light", police=BARLOW, texte="Fond blanc, trait fin, bouton vert."),
    "horaire": dict(nom="Horaire", couleur="#ffffff", mode="light", police=SOFIA, texte="L'heure d'arrivée à gauche, comme une fiche horaire."),
    "nuit": dict(nom="Nuit", couleur="#101a21", mode="dark", police=BARLOW, texte="Fond sombre, pour les départs avant le jour."),
    "ligne": dict(nom="Ligne", couleur="#ffffff", mode="light", police=BARLOW, texte="Un plan de ligne de bus : l'arrêt en cours s'élargit, avec son zigzag jaune."),
}
GRAISSES = (500, 600, 700)


def remplir(texte, valeurs):
    texte = re.sub(r"\{\{([A-Z]+)\}\}", lambda m: valeurs[m.group(1)], texte)
    assert "{{" not in texte, "un repère {{…}} n'est pas rempli"
    return texte


def verifier_variables(css, style):
    """Une variable oubliée dans un style donnerait un texte ou un fond sans couleur : la construction s'arrête."""
    definies = set(re.findall(r"(--[\w-]+)\s*:", css))
    manquent = sorted(v for v in set(re.findall(r"var\((--[\w-]+)\)", css)) if v not in definies)
    assert not manquent, f"style {style} : variables non définies {manquent}"


def construire(site):
    page, sw, base = ((SRC / f).read_text(encoding="utf-8") for f in ("page.html", "sw.js", "base.css"))
    app_version = re.search(r'const APP_VERSION = "([^"]+)"', page).group(1)
    for style, s in STYLES.items():
        out = Path(site) / "v4" / style
        if out.exists():
            shutil.rmtree(out)
        (out / "icons").mkdir(parents=True)
        fichiers, police_css, police_html = [], "", ""
        if s["police"]:
            famille, slug = s["police"]
            (out / "polices").mkdir()
            shutil.copy(SRC / "polices" / f"LICENCE-{slug.split('-semi')[0]}.txt", out / "polices" / "LICENCE.txt")      # la licence des polices (OFL) les accompagne
            for g in GRAISSES:
                f = f"polices/{slug}-{g}.woff2"
                shutil.copy(SRC / f, out / f)
                fichiers.append(f"./{f}")
                police_css += f'@font-face {{ font-family:"{famille}"; font-weight:{g}; font-display:swap; src:url("{f}") format("woff2"); }}\n'
                police_html += f'<link rel="preload" href="{f}" as="font" type="font/woff2" crossorigin>\n'
        css = police_css + base + "\n" + (SRC / "styles" / f"{style}.css").read_text(encoding="utf-8")
        verifier_variables(css, style)
        html = remplir(page, dict(STYLE=style, NOM=s["nom"], COULEUR=s["couleur"], MODE=s["mode"], POLICES=police_html.rstrip(), CSS="\n" + css))
        (out / "index.html").write_text(html, encoding="utf-8")
        shutil.copytree(LEAFLET, out / "vendor")
        for f in ("icon-192.png", "icon-512.png", "apple-touch-icon.png"):
            shutil.copy(SRC / "icones" / f"{style}-{f}", out / "icons" / f)
        manifeste = {
            "id": f"/recherche-arrets/v4/{style}/", "name": f"Tournées et arrêts de bus (V4 {s['nom']})", "short_name": s["nom"],
            "description": "Bons de commande importés en tâches par quai, statuts sur place, tournée sur plusieurs jours depuis le dépôt. Fonctionne hors ligne.",
            "lang": "fr", "start_url": "./", "scope": "./", "display": "standalone", "orientation": "portrait",
            "background_color": s["couleur"], "theme_color": s["couleur"],
            "icons": [{"src": f"icons/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"} for n in (192, 512)],
        }
        (out / "manifest.webmanifest").write_text(json.dumps(manifeste, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        liste = ["./", "./manifest.webmanifest", "./icons/icon-192.png", "./icons/icon-512.png", "./icons/apple-touch-icon.png",
                 "./vendor/leaflet/leaflet.js", "./vendor/leaflet/leaflet.css", *fichiers, "./logo-urbaneo.png"]
        empreinte = hashlib.sha256()
        for f in sorted(p for p in out.rglob("*") if p.is_file()):
            empreinte.update(f.read_bytes())
        version = f"{app_version}-{empreinte.hexdigest()[:8]}"
        (out / "sw.js").write_text(remplir(sw, dict(STYLE=style, NOM=s["nom"], VERSION=version, FICHIERS=json.dumps(liste, indent=2))), encoding="utf-8")
        print(f"v4/{style} : {version}, page {len(html.encode()) // 1024} Ko")
    liens = "\n".join(f'<li><a href="{k}/"><img src="{k}/icons/icon-192.png" alt="" width="56" height="56"><span><b>{s["nom"]}</b>{s["texte"]}</span></a></li>' for k, s in STYLES.items())
    choix = (SRC / "choix.html").read_text(encoding="utf-8").replace("{{LIENS}}", liens)
    (Path(site) / "v4" / "index.html").write_text(choix, encoding="utf-8")


if __name__ == "__main__":
    construire(sys.argv[1] if len(sys.argv) > 1 else "site")
