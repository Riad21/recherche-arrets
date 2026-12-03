# Recherche d'arrêts de bus — 13 & limitrophes

- V1 : https://riad21.github.io/recherche-arrets/
- V2 (PWA hors ligne, OSM 13 + 83) : https://riad21.github.io/recherche-arrets/v2/

Page mobile : nom ou code d'arrêt → coordonnées GPS + liens Google Maps / Waze.

- Données : GTFS RTCM (Métropole Aix-Marseille-Provence, data.gouv.fr, Licence Ouverte 2.0)
- `build_stops.py` génère `stops.json` (stdlib Python, aucune dépendance)
- GitHub Actions régénère les données chaque lundi et publie sur GitHub Pages

## Journal d'utilisation (version de test)

La page envoie à un Google Sheet : ouverture, recherches (texte, nom/code, nb de résultats),
clics Google Maps / Waze / copie, type d'appareil, système, navigateur, écran.
Pas de position GPS, pas d'adresse IP. Identifiant d'appareil aléatoire (8 caractères).

Mise en place : voir `apps-script/Code.gs`, puis renseigner `LOG_URL` dans `index.html`.

## V2 — application hors ligne (PWA)

- `v2/index.html` : même recherche que la V1 + statut hors ligne, date de la liste, mise à jour automatique
- `v2/sw.js` : service worker (page et liste enregistrées dans le téléphone, vérification d'une nouvelle liste en arrière-plan)
- `v2/manifest.webmanifest` + `v2/icons/` : installation sur l'écran d'accueil
- Données : GTFS officiel + OSM sur les départements 13 et 83 entiers (`--osm-mode depts`), archivées dans `data/v2/`
- Modifier `v2/index.html` → augmenter `VERSION` dans `v2/sw.js` pour forcer la mise à jour sur les téléphones
