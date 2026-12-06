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

- `v2/index.html` : recherche (nom/code), onglet « Ma tournée » (enregistrée dans le téléphone), barre de progression,
  liste téléchargée une fois puis mise à jour seulement si `stops-meta.json` annonce une nouvelle version
- `v2/sw.js` : service worker (garde l'application dans le téléphone pour l'ouvrir sans réseau)
- Tournées : plusieurs listes (localStorage `ra_tournees_v2`), ordre optimisé avec les temps de trajet réels
  (service `table` d'OSRM, puis plus proche voisin + 2-opt dans le navigateur), écran « tournée en cours »
  (arrêt fait / passer / rétablir, reprise automatique après fermeture)
- OSRM : serveur public de démonstration (router.project-osrm.org, 1 requête/s, sans garantie) — suffisant
  pour un test ; pour un usage régulier, héberger son propre OSRM. Sans réseau : ordre approximatif à vol d'oiseau, signalé
- `v2/manifest.webmanifest` + `v2/icons/` : installation sur l'écran d'accueil
- Données : GTFS RTCM + Mistral + Zou! (limités au 13, 83 et Pertuis) + OSM 13/83/Pertuis, archivées dans `data/v2/`
- Tests : `tests/test_v2.py` (Playwright, WebKit = iOS et Chromium = Android) lancés à chaque publication, résultats dans `data/tests/`
- Modifier `v2/index.html` → augmenter `VERSION` dans `v2/sw.js` pour forcer la mise à jour sur les téléphones

## V3 — tournées sur plusieurs jours à partir d'un bon de commande

- `v3/index.html` : import d'un bon de commande en CSV (séparateur `;`, UTF-8 ou Windows-1252), fait **dans le
  téléphone** : le fichier n'est envoyé nulle part et aucun bon de commande n'est mis dans ce dépôt
- Colonnes reconnues : code, commune, nom de l'arrêt, X/Y (virgule ou point, colonnes inversées, degrés-minutes-secondes),
  type de mobilier, observations ; chaque colonne « `5.14 Plexi poteau` » (numéro + libellé) devient une prestation ;
  la ligne TOTAL est ignorée
- Rapprochement avec la liste des arrêts (même fichier que la V2) : position par le code quand la feuille n'en a pas,
  alertes « À vérifier » (code absent, code à plus de 150 m des coordonnées, position déduite, doublon, ligne vide)
- Trois onglets : « Aujourd'hui » (la journée proposée, prête dès l'import : liste ordonnée, heure de retour,
  premier arrêt au choix du technicien, « Modifier la journée » pour retirer / ajouter les arrêts les plus proches),
  « Bon » (calendrier prévu, à vérifier, à refaire, journées, réglages repliés) et « Recherche »
- Les temps de trajet se calculent tout seuls (import, changement de dépôt, retour du réseau) ; plus de bouton à toucher
- Lignes proches regroupées en arrêts à visiter ; sur place : une case par unité (×2 = deux cases) puis « Terminé ».
  Statut déduit : tout coché = fait ; sinon « Qu'est-ce qui bloque ? » demande un motif (et un commentaire) seulement
  pour les mobiliers incomplets. « Maintenant » sur un arrêt suivant recalcule la suite à partir de lui.
  « Autres quais » de l'arrêt (réseau, < 150 m) et « Tâche en plus » pour ajouter une tâche
- Plusieurs jours : matrice des temps de trajet OSRM calculée une fois (par blocs de 50 × 50 au-delà de 100 points),
  grand circuit dépôt → arrêts → dépôt (plus proche voisin + 2-opt + déplacement de segments), découpé en journées
  (algorithme « split ») selon la durée de journée et le temps moyen par arrêt ; ce temps est mesuré à chaque fin de journée
- Horaires par jour de la semaine (départ / retour au dépôt / pause, clé `ra3_horaires`, par défaut lun.–jeu. 6 h 30–14 h 30
  avec 30 min de pause, ven. 7 h–12 h) : chaque journée du découpage a sa propre durée ; ceux du jour se changent à la préparation
- Dépôt par défaut : dépôt Urbanéo de La Seyne-sur-Mer (43.1165564, 5.8559871), modifiable
- Compte rendu CSV (une ligne par ligne du bon : unités faites par prestation, statut, motif, commentaire, date de passage,
  journée, ajouts sur place), partagé par la feuille de partage du téléphone ou téléchargé
- Barre d'état iOS 26/27 : pas de `apple-mobile-web-app-status-bar-style` (avec `black-translucent`, iOS garde un flou blanc
  au-dessus de la page) ; WebKit remplit alors la barre d'état avec la couleur de l'en-tête fixe. Le réglage est lu à
  l'installation : supprimer l'icône de l'écran d'accueil et la rajouter
- Stockage séparé de la V1/V2 : localStorage `ra3_*`, caches `arrets-v3-*`, service worker limité à `/v3/`
- Serveur d'itinéraires : public par défaut ; clé localStorage `ra3_osrm` pour utiliser un OSRM hébergé
- Tests : `tests/test_v3.py` (bon de commande synthétique) servis par `tests/server_v3.py` (OSRM simulé sur la même origine,
  ce qui marche aussi avec WebKit), résultats dans `data/tests/v3/`
