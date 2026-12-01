# Recherche d'arrêts de bus — 13 & limitrophes

Page mobile : nom ou code d'arrêt → coordonnées GPS + liens Google Maps / Waze.

- Données : GTFS RTCM (Métropole Aix-Marseille-Provence, data.gouv.fr, Licence Ouverte 2.0)
- `build_stops.py` génère `stops.json` (stdlib Python, aucune dépendance)
- GitHub Actions régénère les données chaque lundi et publie sur GitHub Pages

## Journal d'utilisation (version de test)

La page envoie à un Google Sheet : ouverture, recherches (texte, nom/code, nb de résultats),
clics Google Maps / Waze / copie, type d'appareil, système, navigateur, écran.
Pas de position GPS, pas d'adresse IP. Identifiant d'appareil aléatoire (8 caractères).

Mise en place : voir `apps-script/Code.gs`, puis renseigner `LOG_URL` dans `index.html`.
