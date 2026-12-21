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
- V2.3 — option « Commencer par le plus loin et revenir vers ma position » (seulement avec « Partir de ma position
  actuelle », choix gardé dans `ra_far_first`) : premier arrêt = le plus loin en temps de route, puis le chemin qui revient
  vers la position (retour compté dans le calcul, total affiché retour compris). Sans l'option, calcul inchangé
- V2.3 — cartes, comme dans la V3 : liste de l'onglet Tournées (sous « Démarrer la tournée ») et tournée en cours
  (au-dessus de l'arrêt en cours : en cours en vert, suite numérotée, passés en jaune, faits en gris, position en point
  bleu, « Ma position »), plein écran au toucher (« Ma position » aussi pendant la tournée), point de départ quand l'ordre
  a été calculé depuis la position. [Leaflet 1.9.4](https://leafletjs.com) (licence BSD-2, même copie que la V3 dans
  `v2/vendor/leaflet/`, chargé seulement quand une carte s'affiche, gardé par le service worker) ; fond Plan IGN
  (© IGN, Licence Ouverte) ; trajets : service `route` d'OSRM, gardés dans le cache `arrets-v2-trajets` (20 derniers),
  lignes droites en pointillés hors ligne. Les cartes lisent les listes sans jamais écrire dans `ra_tournees_v2`
- `v2/manifest.webmanifest` + `v2/icons/` : installation sur l'écran d'accueil
- Données : GTFS RTCM + Mistral + Zou! (limités au 13, 83 et Pertuis) + OSM 13/83/Pertuis, archivées dans `data/v2/`
- Tests : `tests/test_v2.py` (Playwright, WebKit = iOS et Chromium = Android) lancés à chaque publication, résultats dans `data/tests/` ;
  `tests/v2_2.2.1/` garde la V2.2.1 pour vérifier que les tournées d'un téléphone resté sur cette version sont identiques
  après la mise à jour
- Modifier `v2/index.html` → augmenter `VERSION` dans `v2/sw.js` pour forcer la mise à jour sur les téléphones

## V3 — tournées sur plusieurs jours à partir d'un bon de commande

- `v3/index.html` : import d'un bon de commande en CSV (séparateur `;`, UTF-8 ou Windows-1252), fait **dans le
  téléphone** : le fichier n'est envoyé nulle part et aucun bon de commande n'est mis dans ce dépôt
- Colonnes reconnues : code, commune, nom de l'arrêt, X/Y (virgule ou point, colonnes inversées, degrés-minutes-secondes),
  type de mobilier, observations ; chaque colonne « `5.14 Plexi poteau` » (numéro + libellé) devient une prestation ;
  la ligne TOTAL est ignorée
- Rapprochement avec la liste des arrêts (même fichier que la V2) : position par le code quand la feuille n'en a pas,
  alertes « À vérifier » (code absent, code à plus de 150 m des coordonnées, position déduite, doublon, ligne vide)
- Trois onglets : « Aujourd'hui » (la journée proposée, prête dès l'import : heure de retour, ville, départ, filtre
  « Travaux », « À charger », carte de la journée, les 3 premiers arrêts, « Modifier la journée » pour les heures, le premier
  arrêt, l'ordre à la main, retirer des arrêts et en ajouter ; « Commencer » reste visible en bas), « Bon » (calendrier prévu
  avec sa carte, à vérifier, à refaire, journées, réglages repliés) et « Recherche »
- Ville et départ, deux réglages qui se combinent (V3.10). Départ : dépôt, « Ma position » (la journée part de la position
  relevée) ou un arrêt choisi en premier. Ville : Auto ou une ville ; « Toute la ville » prend tous ses arrêts, quel que soit le
  temps disponible. Les arrêts ajoutés ou retirés à la main
  restent ajoutés ou retirés quand on change ces choix (« Revenir à la proposition de l'application » efface tout). La ville choisie passe en premier dans tout le bon (on en sort par l'arrêt le plus proche du reste),
  choix gardé dans le bon (`cfg.startCity`) jusqu'à ce que la ville soit finie, puis retour à « Auto ». Sous les villes,
  le coût du choix par rapport à « Auto » (journées, minutes de route sur tout le bon). « Auto » essaie la boucle la plus
  courte et chaque ville en premier, et garde le moins de journées puis le moins de route (idée « et si… ? » reprise
  d'OptiGuide, sans modèle de langage : on relance l'optimisation et on compare)
- « Travaux du bon » (onglet Bon, et gros postes dès l'import) : quantité de chaque prestation de la feuille, rangée par
  poteaux / abris / sérigraphies / autres d'après le libellé, vitres additionnées avec le détail par type, reste à faire
  pendant la tournée ; toucher une ligne ouvre la carte de ses arrêts (chiffre = quantité restante). Remarques de la
  Métropole et d'Urbanéo regroupées quand le texte est identique. Ligne TOTAL de la feuille contrôlée (total de page ou
  général) : un écart est signalé à l'import et dans la carte
- Filtre « Travaux » (ex. les vitres, transportées en une fois) : seuls les arrêts qui ont ce travail sont prévus, sur
  plusieurs villes si besoin, et chaque arrêt retenu est fait en entier (ses autres travaux aussi). « À charger » donne les
  quantités de la journée par type de travaux
- Ordre à la main dans « Modifier la journée » : « Monter », « Descendre », « En premier », puis « Revenir à l'ordre
  automatique »
- Ajouter des arrêts, dans « Modifier la journée » (avant et pendant la journée) : tous les arrêts restants du bon, les
  plus proches d'abord (de la position actuelle pendant la journée si la localisation est autorisée, sinon de l'arrêt en
  cours ; de la journée proposée avant), filtre par ville et recherche (nom, commune, code). L'arrêt ajouté se place là où
  il rallonge le moins le trajet (insertion la moins chère ; pendant la journée, après l'arrêt en cours), puis se déplace à
  la main. « Tout ajouter » (V3.10) prend d'un coup les arrêts de la ville choisie, ou ceux que la recherche a trouvés. Aussi « Ajouter à la journée » dans la fiche d'un arrêt et dans la bulle d'une épingle de la carte.
  En cherchant, la même fenêtre montre aussi : les arrêts déjà dans la journée (pour ne pas les chercher ailleurs), les
  arrêts déjà faits (« Refaire »), les arrêts du réseau hors du bon (« Ajouter » demande le travail à faire : prestation du
  bon ou « Autre »). Pendant la journée, « Arrêt introuvable : créer un arrêt à ma position » (nom, travail ; précision GPS
  de 25 m exigée) : l'arrêt créé devient l'arrêt en cours
- « Refaire aujourd'hui » (V3.9) : un arrêt validé un autre jour (porte changée le lendemain, par exemple) revient dans la
  journée, depuis sa fiche ou « Refaire » dans la recherche. Les cases restent cochées : cocher ce qui est fait en plus ou
  « Ajouter un travail ». Sur place (moins de 150 m), il devient l'arrêt en cours, sinon il passe juste après ; sans journée
  lancée, il va dans la prochaine journée. L'état du passage précédent est gardé (`passes`) : la journée d'origine reste
  juste, chaque journée ne compte que les cases cochées ce jour-là, « Annuler » (10 s) ou « Annuler la journée » le
  remettent fait comme avant ; une fois revalidé, il prend la date et la journée du jour
- Journée lancée : « Modifier la journée » (Monter, Descendre, En premier qui en fait l'arrêt en cours, Retirer qui le remet
  dans le bon, « Revenir à l'ordre automatique » à partir de l'arrêt en cours) ; bouton texte « Accueil » pour revenir à
  l'écran du jour, la journée restant en cours
- « Refaire la suite depuis ma position » (V3.9, dans « Modifier la journée ») : tous les arrêts restants du bon, pas
  seulement ceux du jour, les plus proches de la position d'abord, tant que la journée le permet (heure de fin moins la
  pause, gardée comme marge) ; les urgences restent en tête, l'arrêt où l'on se trouve (150 m) passe en premier, les arrêts
  choisis à la main ne sont jamais retirés (V3.10, `day.added`). Avant la V3.10, la sélection suivait le plus court circuit de
  tout le bon, coupé à la fin de la journée : elle pouvait envoyer dans la ville la plus lointaine (`nearestFit`). Résumé
  avant tout changement (arrêts proches ajoutés, arrêts éloignés remis dans le bon, heure de retour) : « Appliquer »,
  « Réordonner seulement » (garder les arrêts prévus) ou « Annuler » ; « Annuler » aussi pendant 10 s après
- Proposition (V3.9) : après chaque arrêt validé, si le prochain arrêt est à plus de 1 km (ou s'il n'y en a plus) et que des
  arrêts du bon prévus un autre jour sont à moins de 500 m, une carte les propose au-dessus de l'arrêt en cours
  (« Ajouter » un par un, « Tout ajouter », « Ignorer » qui ne les repropose plus ce jour-là). Les arrêts ajoutés passent
  avant la suite, là où ils rallongent le moins le trajet
- Position exacte (V3.10) : pour chaque mobilier, « Position exacte » (épingle Google Maps), Waze dans la fiche, et « Corriger ».
  L'itinéraire de l'arrêt (Waze d'abord, puis Google Maps, Street View) mène au premier mobilier qui reste à faire, et non au milieu de
  l'arrêt. Deux mobiliers au même point sur le bon : signalé, chacun se corrige sur place
- Position corrigée sur place (V3.9) : « Corriger » sur l'écran de l'arrêt et pour chaque mobilier de la
  fiche (« Enregistrer la position ici » s'il n'en a pas, aussi dans « À vérifier »). Précision GPS de 25 m exigée (sinon
  « Réessayer »), distance annoncée avant de déplacer, choix du mobilier quand l'arrêt en a plusieurs, rien ne change si la
  position est déjà juste (à moins de 10 m ou de la précision). Les alertes de position de la ligne disparaissent ; la
  fiche, le compte rendu de la journée (« Positions corrigées sur place ») et la colonne CSV « Position corrigée sur place »
  le signalent ; « Annuler » pendant 10 s
- Urgences (annoncées par SMS ou par téléphone) : « Marquer urgent » dans la fiche d'un arrêt du bon, ou « Ajouter en
  urgence » depuis la recherche pour un arrêt hors du bon (avec la description du travail). L'arrêt passe en tête de la
  prochaine journée, ou juste après l'arrêt en cours si la journée est commencée ; étiquette « Urgent » dans les listes.
  Un urgent sans position est ajouté en tête au lancement, position à enregistrer sur place
- Les temps de trajet se calculent tout seuls (import, changement de dépôt, retour du réseau) ; plus de bouton à toucher
- Lignes proches regroupées en arrêts à visiter ; sur place : une case par unité (quantité 2 = deux cases), puis
  « Arrêt terminé », « Travaux non faits » ou « Faire plus tard » (fin de journée). Statut déduit : tout coché = fait ; sinon
  « Tout a été fait ? » (« Oui, tout est fait » coche tout), puis « Ce qui n'a pas été fait » : une raison en gros bouton
  (pièce manquante, accès impossible, déjà fait, autre raison) et un commentaire pour le chef. « Maintenant » sur un arrêt
  suivant recalcule la suite à partir de lui.
  « Modifier les travaux » de chaque mobilier (V3.10, avant ou pendant la journée) : quantité, retirer, rétablir, ajouter (une
  prestation du bon, pour qu'elle compte dans sa colonne, ou un travail à préciser), « Annuler » ; la quantité du bon est gardée
  (`q0`) et le compte rendu signale ce qui a changé. « Autres quais » de l'arrêt (réseau, < 150 m) dans « Plus ». Carte de la journée en
  cours : arrêt en cours en vert, la suite numérotée, arrêts faits en gris, point bleu de la position (si la localisation
  est autorisée, demandée au démarrage de la journée), « Ma position », plein écran. Google Maps, Waze et Street View
  (voir l'arrêt et l'endroit avant d'y aller)
- Voix : à chaque arrêt, l'application lit l'arrêt, la commune et, pour chaque mobilier, son type et ses travaux (synthèse vocale
  du téléphone, voix française), lecture automatique comme un GPS ; haut-parleur pour couper le son (choix gardé, clé
  `ra3_voix`), « Réécouter »
- Fiche d'un arrêt : toucher un arrêt dans la liste d'Aujourd'hui, dans « Arrêts restants » (onglet Bon) ou « Voir la fiche »
  dans la bulle d'une épingle, avant comme pendant la tournée. État (prévu, en cours, fait), et pour chaque mobilier : type,
  travaux en mots avec les quantités, remarques, points à vérifier, épingle
  numérotée sur la carte de la fiche, « Position exacte » / Waze / Copier, « Modifier les travaux ». Les mobiliers proches et de même
  nom (quais d'une gare routière) restent un seul arrêt pour l'itinéraire
- Type de mobilier en évidence (V3.10) : pastille « Poteau » ou « Abri » en couleur, avec le modèle, sur l'écran d'un arrêt, dans la
  fiche et dans les listes. Le modèle écrit sur le bon d'abord (`MODEL_ABRI`, `MODEL_POTEAU`), les prestations ensuite
- Nouveau bon sur des mobiliers déjà connus (V3.10) : à l'import, chaque ligne est rapprochée des mobiliers du téléphone (même code
  et type compatible, sinon même nom à moins de 25 m). « Regrouper » (proposé) : les deux bons partagent les arrêts, un seul passage,
  chaque travail indique son bon, un travail demandé par les deux n'a qu'une case (`dup`) et compte dans les deux comptes rendus ; un
  mobilier « à refaire » redevient à faire. « Garder à part » : deux listes. Dans les deux cas, les positions corrigées sur place sont
  reprises et un travail déjà fait est signalé. Une journée en cours continue ; une seule journée ouverte à la fois
- Saisir un bon papier (V3.11, onglet « Bon », à la place du bon vide) : les mobiliers connus du téléphone, par ville et par ordre
  alphabétique, à cocher ; pour chacun, les travaux les plus demandés sur ce type (poteau ou abri), un appui ajoute 1, le moins
  retire 1, « Autre » donne les autres prestations ou un travail à préciser. La pose est comptée avec les sérigraphies quand le bon a
  les deux colonnes. « Autre mobilier » cherche dans les autres villes, puis dans les arrêts du réseau (nom ou code) ; introuvable, il
  est ajouté sans position. La saisie est gardée (clé `ra3_saisie`) jusqu'à la création, qui passe par le même écran que l'import
  (`createBon` : bon déjà créé, « Regrouper » ou « Garder à part », « Annuler » qui rend la saisie). Un mobilier connu garde les
  coordonnées de la feuille et la position corrigée sur place. Bon supprimé : ses mobiliers restent proposés (clé `ra3_mobiliers`).
  Téléphone sans aucun bon : travaux courants, sans numéro de prestation (`PAPER_BASE`)
- Recherche (V3.10) : les arrêts du bon d'abord (certains n'existent pas dans les données du réseau), avec leur état ; un quai déjà
  dans le bon ouvre sa fiche au lieu d'être ajouté en double ; un arrêt ajouté l'est avec son travail, à la journée, « Annuler »
  possible ; un arrêt à plus de 5 km est signalé (même nom dans une autre ville). Gares SNCF retirées, codes techniques masqués
- Garde-fous contre les erreurs : « Annuler » pendant 10 s après « Terminé » ou « Passer », « Rouvrir » sur un arrêt fait ;
  un 2e appui dans les 0,6 s qui suivent une validation est ignoré ; valider à plus de 300 m de l'arrêt (et à plus de
  2 fois la précision du GPS) demande « Vérifier l'arrêt » ; heures impossibles refusées avec un message ; un bon déjà
  importé est reconnu (empreinte des lignes) ; « Annuler la journée » remet ses arrêts à faire, « Rétablir » pendant 10 s
- Prise en main : textes au ton professionnel (infinitif, sans tutoiement), écran d'import qui décrit le fichier attendu,
  guide en 4 écrans au premier lancement, bouton « ? » pour le revoir ; prestations écrites
  en mots dans les listes ; bouton technique rangé dans les réglages ; le texte suit la taille choisie dans le téléphone
  (Dynamic Type sur iPhone, tailles en `rem`) ; noms lus par VoiceOver / TalkBack et contrastes vérifiés par les tests
- Plusieurs jours : matrice des temps de trajet OSRM calculée une fois (par blocs de 50 sur 50 au-delà de 100 points),
  grand circuit dépôt → arrêts → dépôt (plus proche voisin + 2-opt + déplacement de segments), découpé en journées
  remplies dans l'ordre (chacune prend le plus d'arrêts que ses horaires permettent, la dernière reçoit le reste ; le
  « split » au moins de journées reste en garde-fou) selon le temps prévu sur place de chaque arrêt : 5 min pour se garer,
  accéder et contrôler, plus ses travaux restants (vitre 15 min, plexi 10, fond de cadre 5, sérigraphie 5 avec sa
  fourniture, cadre horaire 15, tête de poteau ou connecteurs 20, autres 10, d'après le libellé de la prestation). C'est
  une estimation, plus apprise des journées passées (le froid, le vent ou le type d'abri changent trop les temps) : la
  journée proposée se corrige en retirant ou en ajoutant des arrêts.
  Pendant l'optimisation, passer d'une ville à une autre coûte 10 min de plus (`TOWN_PENALTY`) : les arrêts d'une ville
  restent ensemble au lieu d'être coupés sur plusieurs journées (cas de Fos-sur-Mer, traversée deux fois à cause du
  cul-de-sac de Port-Saint-Louis) ; les temps affichés restent les vrais temps de route
- Horaires par jour de la semaine (départ / retour au dépôt / pause, clé `ra3_horaires`, par défaut lun.–jeu. 6 h 30–14 h 30
  avec 30 min de pause, ven. 7 h–12 h) : chaque journée du découpage a sa propre durée ; ceux du jour se changent à la préparation.
  Aucune journée prévue les jours fériés, sauf réglage (V3.10, clé `ra3_feries`). L'heure de retour affichée pendant la journée
  compte la pause jusqu'à 13 h
- Dépôt par défaut : dépôt Urbanéo de La Seyne-sur-Mer (43.1165564, 5.8559871), modifiable
- Heure de fin modifiable en terminant la journée (V3.10). Application rouverte le soir (plus d'une heure après la fin prévue) : la
  dernière utilisation est proposée ; journée oubliée : le lendemain, l'application propose de la terminer à l'heure du dernier
  arrêt validé
- Journée terminée : carte en haut d'« Aujourd'hui » (bilan faits / pas tout faits / reportés, horaires, à refaire),
  détail de la journée (carte des arrêts par état, travaux faits, liste des arrêts) et « Journées réalisées » pour tout le bon
- Compte rendu : résumé de la journée en texte, prêt à coller dans un message (pas tout faits, reportés, refaits, travaux modifiés,
  positions corrigées sur place, travaux faits ce jour-là, ajouts compris, horaires, route et CO2), et un fichier CSV par bon (une ligne par ligne du bon : unités faites
  par prestation, statut, motif, commentaire, date de passage, journée ou journées pour un arrêt refait « J1, J2 », ajouts
  sur place, position retenue, position corrigée sur place), envoyés ensemble par la feuille de partage du téléphone ;
  sinon résumé copié et CSV téléchargé
- Route et CO2 de la journée (V3.10) : distances par la route de l'itinéraire des arrêts traités, dans l'ordre où ils ont été validés, du
  dépôt au dépôt, sans trace GPS ; consommation du véhicule dans les réglages (10 L aux 100 km par défaut, clé `ra3_conso`) et
  3,1 kg d'équivalent CO2 par litre de gazole (ADEME)
- Barre d'état iOS 26/27 : pas de `apple-mobile-web-app-status-bar-style` (avec `black-translucent`, iOS garde un flou blanc
  au-dessus de la page) ; WebKit remplit alors la barre d'état avec la couleur de l'en-tête fixe. Le réglage est lu à
  l'installation : supprimer l'icône de l'écran d'accueil et la rajouter
- Stockage séparé de la V1/V2 : localStorage `ra3_*`, caches `arrets-v3-*`, service worker limité à `/v3/`
- Serveur d'itinéraires : public par défaut ; clé localStorage `ra3_osrm` pour utiliser un OSRM hébergé
- Cartes : [Leaflet 1.9.4](https://leafletjs.com) (licence BSD-2, copié tel quel dans `v3/vendor/leaflet/`, empreinte
  vérifiée contre le registre npm, chargé seulement quand une carte s'affiche et gardé par le service worker) ; fond
  Plan IGN de la Géoplateforme (Licence Ouverte, sans clé, mention « © IGN ») ; clé `ra3_tuiles` pour un autre modèle
  d'URL `{z}/{x}/{y}`. Trajets : service `route` du même serveur OSRM, une requête par journée affichée, gardés dans
  `ra3_trajets` (16 derniers) ; hors ligne, lignes droites en pointillés. Carte du bon : une journée mise en avant à la
  fois (numérotée, avec son trajet), les autres arrêts en gris : 7 couleurs de journées se confondraient
- Tests : `tests/test_v3.py` (bon de commande synthétique) servis par `tests/server_v3.py` (OSRM `table` et `route` simulés
  et tuiles neutres sur la même origine, ce qui marche aussi avec WebKit), résultats dans `data/tests/v3/` ;
  `tests/donnees_v3.9.json` : données créées avec la V3.9 (bon synthétique), pour vérifier qu'une mise à jour ne change rien

## Licence

Tous droits réservés, Riad DRAOUI (voir le fichier LICENSE). Le code peut être consulté et l'application publiée utilisée ;
toute reproduction, modification ou utilisation commerciale demande l'accord écrit de l'auteur.
