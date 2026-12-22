# Étape 1 : fond à date

Documentation de l'étape 1 du parcours Garonne numérique (`1_bathymetrie/1_fond_a_date.ipynb`, code dans
`garonne/fond/`). Elle reprend le projet **NOUVEAU_bathymetrie** (novembre 2026) sans retirer de
fonctionnalité : mêmes réglages, mêmes rapports, même résultat carré par carré (voir
[Reprise dans Garonne numérique](#reprise-dans-garonne-numérique)).

## À quoi ça sert

Les hydrographes du Port ne mesurent pas tout l'estuaire d'un coup : ils lèvent une zone à la fois
(une passe du chenal, une souille, une feuille de généraux), chacune à sa date. Ce projet
**reconstitue le fond de l'estuaire tel qu'on le connaissait à une date donnée** en assemblant,
pour chaque zone, le levé le plus pertinent.

1. **Catalogue** : réunir tous les levés des sources choisies (socle Giros, et Vigie en option), sans doublon.
2. **Sélection** : pour la date choisie, retenir un levé par zone (le plus récent avant la date).
3. **Méthodes d'export** : une ou plusieurs, au choix. Points bruts ou grille de 5 m, avec ou sans
   exclusion des levés secondaires (souilles > chenal > généraux), voir « Les méthodes d'export ».
4. **Lissage** (grilles seulement) : adoucir les petites marches entre levés voisins d'âges différents.
5. **Recouvrement** : comparer les levés là où ils se superposent (contrôle qualité).

Résultat : un sous-dossier par méthode (`<methode>/<methode>.xyz` / `.parquet`), un manifeste, un tableau
de bord (`rapport.html`), une carte interactive des levés et des rapports HTML communs, dans un dossier
d'export daté. Par défaut, une seule méthode : `grille_priorite_carre`, la grille historique
(l'ancien `bathy_globale`).

## Les méthodes d'export

Une méthode combine deux choix, faits en deux temps dans le formulaire : **une représentation** (une
seule par export), puis **une ou plusieurs exclusions**. Une seule exécution produit toutes les
exclusions cochées, un sous-dossier chacune ; la sélection des levés, les contrôles et les rapports sont
communs, et le rapport d'assemblage décrit chaque méthode en entier (cotes, familles, ce qui a été
retiré, lissage). Pour avoir des points bruts et une grille, faire deux exports.

**Axe 1, la représentation**
- `bruts` : les sondages d'origine, un point par mesure, **jamais modifiés** (ni moyenne, ni lissage).
  Colonnes du Parquet : `x, y, z, famille, zone_projet, date_mesure, origine, identifiant`.
- `grille` : carrés de 5 m (2,5 ou 10 m au choix), z = moyenne des sondages gardés dans le carré,
  **sans interpolation** (un carré sans sondage n'existe pas). Colonnes : `x, y, z, priorite`.

**Axe 2, l'exclusion des levés secondaires** (ordre de priorité : souilles > chenal > généraux)
- `aucune` : on garde tout ;
- `priorite_carre` (grille seulement) : dans chaque carré, seule la famille prioritaire qui y a des sondages
  est gardée ;
- `emprise` : tout point ou carré d'un levé secondaire situé dans l'**emprise** d'un levé prioritaire est
  retiré (voir « Les étapes », point 3).

| Méthode | Contenu |
|---|---|
| `bruts_aucune` | tous les sondages des levés retenus (ex-« sondages bruts ») |
| `bruts_emprise` | les sondages, sauf ceux d'un levé secondaire dans l'emprise d'un levé prioritaire (simple filtrage) |
| `grille_aucune` | moyenne de tous les sondages du carré, toutes familles confondues |
| `grille_priorite_carre` | **par défaut** : moyenne des sondages de la famille prioritaire du carré (ex-`bathy_globale`, identique à NOUVEAU_bathymetrie) |
| `grille_emprise` | comme `grille_priorite_carre`, sans les carrés d'un levé secondaire dans l'emprise d'un levé prioritaire (ex-« masquage ») |

Cases proposées dans le formulaire : par carré + par emprise pour une grille, sans exclusion + par emprise
pour des points bruts. Sans choix explicite (scripts), la méthode est `grille_priorite_carre`.

Le **lissage** des raccords ne s'applique qu'aux grilles : pour des points bruts, `lisser` vaut `false`
dans les fichiers exportés et le guide l'affiche « sans objet ».

**Chiffres des fichiers exportés.** Tout chiffre correspond à une méthode livrée, ou dit à quoi il se
rapporte : `carres_masques_par_methode` et `points_masques_par_methode` (retirés par l'emprise),
`resume_methodes` (taille de chaque méthode), et `grille_controle` (la grille des contrôles d'espacement
et de profondeur, avec `livree` à `false` si elle n'est pas dans l'export : « grille de contrôle
interne, non livrée, utilisée uniquement pour les contrôles qualité »). Le guide des paramètres donne
le lissage, le relief et le masquage méthode par méthode. Pour `bruts_emprise`, l'emprise d'un levé est
calculée sur les carrés que couvrent ses sondages ; pour `grille_emprise`, sur les carrés qu'il a gardés
dans la grille par priorité (comme le masquage d'avant) : les deux ne diffèrent que là où un levé
secondaire a lui-même été recouvert par un levé prioritaire.

Les contrôles d'espacement et de profondeur portent sur une grille de **référence** : la première grille
demandée, ou `grille_priorite_carre` pour des points bruts (calculée alors pour les contrôles, sans être
exportée). En script : `chaine.calculer(date, representation="grille", exclusions=["priorite_carre",
"emprise"])`. Le manifeste liste les méthodes
produites (`methodes`) et celle proposée pour le maillage (`methode_maillage`, la première grille).

Les méthodes demandées entrent dans l'identifiant de l'export : une autre liste crée un autre dossier, si
bien qu'un maillage ne perd jamais son fond. Le notebook 2 propose une ligne par fond et par méthode.

Les exports d'avant le 11/12/2026 (`bathy_globale` à la racine, et éventuellement `sondages_bruts`)
restent lisibles par le notebook 2.

## Démarrage rapide

1. Ouvrir **`1_bathymetrie/1_fond_a_date.ipynb`**, puis *Run → Run All Cells* (installe ce qui manque et affiche le formulaire).
2. Choisir la date et les réglages, cliquer sur **« Calculer l'aperçu »** (une dizaine de secondes) :
   la carte et les contrôles s'affichent, rien n'est encore écrit.
3. Cliquer sur **« Exporter ce fond »**, puis sur le lien **📊 Tableau de bord** qui s'affiche.

Le socle Giros suffit (source par défaut). Pour utiliser Vigie, il faut en plus la clé d'accès :
voir [Accès à Vigie](#Accès-à-Vigie).

## Comment ça marche

```
 SOURCES DES LEVÉS
 ┌─────────────────────────────────┐   ┌──────────────────────────────────┐
 │ Vigie (bucket Google Cloud)     │   │ Socle Giros (~/data/garonne_numerique/exports/0_socle)       │
 │ levés au fil de l'eau (option)  │   │ 2022-2026 + généraux (défaut)    │
 │ sources/vigie.py                │   │ sources/socle.py                 │
 └───────────────┬─────────────────┘   └─────────────────┬────────────────┘
                 └─────────┬─────────────────────────────┘
                           │  noms de zones unifiés par zones.py + referentiels/zones.json
                           ▼
 1. CATALOGUE     catalogue.py     les levés des sources choisies, doublons écartés (Vigie prioritaire)
                           ▼
 2. SÉLECTION     selection.py     pour la DATE CIBLE : un levé par zone (le plus récent avant)
                           ▼
 3. ASSEMBLAGE    assemblage.py    grille de carrés de 5 m – souilles > chenal > généraux
                           ▼
 4. LISSAGE       assemblage.py    petites marches adoucies, frontières suspectes signalées
                           ▼
 5. RECOUVREMENT  recouvrement.py  levés superposés comparés au même endroit + carte des levés
                           ▼
 6. CONTRÔLES     controles.py     voyants vert / orange / rouge, affichés AVANT l'export
                           ▼
 7. EXPORT        chaine.py + rapports.py
                           ▼
 RÉSULTATS  ~/data/garonne_numerique/exports/1_bathymetrie/AAAAMMJJ_<sources>_<id>/   (AAAAMMJJ = date cible)
```

`1_fond_a_date.ipynb` calcule le fond en mémoire (`chaine.calculer`), affiche l'aperçu et les contrôles,
puis l'exporte (`chaine.exporter`). `chaine.lancer` fait les deux d'un coup, comme avant.

## Arborescence

```
garonne-numerique/
├── 1_bathymetrie/1_fond_a_date.ipynb     ← point d'entrée : formulaire, aperçu, contrôles, export, bilan
├── 1_bathymetrie/etudes/etude_masquage_generaux.ipynb ← étude ponctuelle du masquage (ex-validation_masquage)
├── garonne/fond/                     ← le code (ex-package bathymetrie/)
│   ├── config.py                ← chemins (lus dans le .env), clé Vigie, fuseau horaire, paramètres communs
│   ├── chaine.py                ← la chaîne complète : calculer(), exporter(), lancer()
│   ├── controles.py             ← les contrôles avant export (nouveau)
│   ├── models.py                ← le vocabulaire : passes du chenal, Zone, DataFile…
│   ├── zones.py                 ← reconnaître une zone quelle que soit son écriture (référentiel)
│   ├── catalogue.py             ← étape 1 : tous les levés, doublons, emprises
│   ├── selection.py             ← étape 2 : un levé par zone à la date cible
│   ├── assemblage.py            ← étapes 3-4 : grille par priorité + lissage des transitions
│   ├── recouvrement.py          ← étape 5 : comparaison des levés superposés + carte
│   ├── rapports.py              ← rapports HTML et rapport.html (ex-index.html)
│   ├── guide.py                 ← la page « Comprendre les paramètres » (schémas, valeurs du fond)
│   └── sources/                 ← d'où viennent les levés
│       ├── vigie.py             ← consolidé Vigie (bucket GCS)
│       ├── socle.py             ← lecture d'un socle Parquet (socle Giros)
│       └── giros.py             ← lecture des .xyz bruts de Giros (pour 0_socle)
├── 0_socle/                     ← préparer les données, en amont du parcours (rarement)
│   ├── 0_socle.ipynb            ← range les téléchargements Giros et fabrique le socle (une fois à l'installation)
│   └── corrections_giros.csv    ← choix manuels pour le socle (zone, date, exclusion), avec leur motif
├── referentiels/
│   ├── README.md                ← documentation du référentiel des zones
│   └── zones.json               ← liste officielle des zones Vigie et leurs autres écritures
└── outils/comparer_fond_ancien.py ← comparaison carré par carré avec NOUVEAU_bathymetrie
```

## Données (hors du dossier de code)

```
~/data/
└── garonne_numerique/
    ├── entrees/giros_telechargements/     ← les .zip téléchargés de Giros, à ranger (étape 0)
    ├── entrees/giros/                     ← les fichiers de Giros, rangés par l'étape 0 (jamais modifiés)
    ├── exports/0_socle/                   ← le socle, produit par 0_socle/0_socle.ipynb (reconstruit à chaque exécution ; obligatoire avant l'étape 1)
    │   └── emprises_leves.parquet         ← rectangle de chaque levé (calculé une fois, effacé avec le socle)
    └── exports/1_bathymetrie/AAAAMMJJ_<sources>_<id>/   ← un dossier par fond exporté
        ├── rapport.html                   ← tableau de bord, à ouvrir en premier (ex-index.html)
        ├── manifeste.json                 ← origine, réglages, contrôles : lu par le notebook 2
        ├── guide_parametres.html          ← comprendre les paramètres (schémas, valeurs de ce fond)
        ├── carte_emprises.html            ← carte interactive des levés et des alertes
        ├── rapport_selection.html / rapport_assemblage.html
        ├── <methode>/                     ← un sous-dossier par méthode d'export, par exemple :
        │   ├── <methode>.xyz / .parquet   ←   le résultat de cette méthode
        │   ├── masquage.csv               ←   (méthodes « emprise ») ce qui a été retiré, par levé
        │   └── frontieres.csv             ←   (grilles lissées) le bilan des frontières
        ├── selection.csv / recouvrements.csv
        └── parametres.json                ← réglages utilisés (pour refaire à l'identique)
```

Le code et les données sont séparés volontairement : une copie ou une archive du dépôt
n'embarque ni résultats ni clé. Les chemins viennent du fichier `.env` (variables `GARONNE_DONNEES`,
`GARONNE_SOCLE`, `GARONNE_GIROS_BRUT`, `GARONNE_CLE_VIGIE`, voir `.env.exemple`).

L'identifiant `<id>` dépend des réglages et des levés retenus : le même fond recalculé remplace son
export, un autre réglage (ou un socle reconstruit avec de nouveaux levés) crée un export à côté.

**Sources :**

| Source | Contenu | Statut |
|---|---|---|
| Vigie (`vigie-bathymetrie-prd-bucket`, `consolide/points.parquet`) | Chenal et souilles, au fil de l'eau (GPS WGS84, reprojeté en Lambert 93) | Source cible |
| Socle Giros (`~/data/garonne_numerique/exports/0_socle`) | Les fichiers `.xyz` de la plateforme Giros (1 029 fichiers, 2022-2026 : chenal, souilles P501 et P800, généraux), nettoyés par `0_socle/0_socle.ipynb` | **Source par défaut** |

Le **socle Giros de bathymétrie** est construit depuis Giros à l'initialisation du projet (étape 0) : c'est obligatoire,
le notebook 1 s'arrête s'il manque. Il remplace la base Parquet du projet précédent, qui n'est plus lue ni versionnée.

Les noms de zones diffèrent d'une source à l'autre (`St-Estèphe`, `saint_estephe`,
`Bassin_a_Flot_N1`/`BAF1`…) : `zones.py` les unifie grâce à `referentiels/zones.json`
(voir `referentiels/README.md`).

## Méthode d'assemblage

### Ordre de priorité : levé prioritaire, levé secondaire

| Rang | Famille | Pourquoi |
|---|---|---|
| 1 | souilles | levées le plus souvent (souvent plusieurs fois par an), lignes serrées, au pied des quais où le fond change vite |
| 2 | chenal | levé régulièrement pour la navigation (environ tous les mois), lignes d'environ 10 à 25 m |
| 3 | généraux | grandes feuilles levées rarement (tous les 2 à 5 ans), lignes espacées de 18 à 40 m |

Quand deux levés couvrent le même endroit, celui de rang le plus petit est le **levé prioritaire**,
l'autre le **levé secondaire**. Ce n'est pas la précision du sondeur (souvent le même) : c'est un ordre de
confiance fondé sur la fréquence des levés, la densité des lignes et l'âge des données. (Avant le
11/12/2026, la documentation parlait de levés « plus fiables » et « moins fiables » : même ordre.)

### Les étapes

1. **Sélection** : pour chaque zone, le levé le plus récent avant la date cible
   (mode `STRICT_ANTE`, recommandé ; deux autres modes autorisent un levé postérieur, avec alerte).
2. **Grille par priorité** (méthode `grille_priorite_carre`, identique à l'ancien projet) : carrés de 5 m
   par défaut (2,5 ou 10 m au choix dans le formulaire ; la parité avec l'ancien projet n'est garantie qu'à
   5 m) ; dans chaque carré, seule la famille prioritaire est gardée (voir « Ordre de priorité »
   ci-dessous), Z = moyenne. Seuls les carrés contenant un sondage existent (**pas d'interpolation**).
   Les autres méthodes (« Les méthodes d'export » ci-dessus) partent des mêmes sondages.
3. **Exclusion par emprise** (méthodes `grille_emprise` et `bruts_emprise`, ex-« masquage ») : tout
   carré ou point d'un levé secondaire situé dans l'**emprise** d'un levé prioritaire est retiré du résultat
   (généraux sous le chenal ou sous une souille, chenal sous une souille). L'emprise d'un levé est la
   zone qu'il couvre, trous entre ses lignes de sondage compris : ses carrés sont élargis du
   **comblement entre lignes** (25 m par défaut), puis resserrés d'autant (trous de moins de 50 m
   comblés, sans déborder vers l'extérieur ; au bout des lignes, l'emprise s'arrête à quelques mètres
   près). Indépendant du lissage et de l'écart de profondeur.
4. **Lissage des transitions** (grilles seulement) : le long des frontières entre un levé secondaire et un levé
   prioritaire, les petites marches sont adoucies sur une bande de **100 m**.
   - Seul le levé secondaire est modifié.
   - Les marches de **plus de 1 m** sont du vrai relief (berges, talus) : laissées intactes.
   - Les bords des **souilles** (fosses draguées) ne sont jamais lissés.
   - Une frontière dont la marche médiane dépasse **0,5 m** (mesurée sur les 50 premiers mètres,
     sur au moins **500 m²**, soit 20 carrés de 5 m, hors relief) est signalée.
5. **Recouvrements** (contrôle qualité) : là où deux levés ont mesuré au même endroit, on compare
   leurs profondeurs (référence = le levé prioritaire, ou à famille égale le plus récent). Alerte si
   l'écart médian dépasse 0,5 m sur une surface commune d'au moins **500 m²** (souilles comprises :
   un dragage entre les deux levés explique alors l'écart).
6. **Seuil de surface** : 500 m² quelle que soit la taille des carrés (80 carrés de 2,5 m, 20 de 5 m,
   5 de 10 m), avec un plancher de 3 carrés : jamais d'alerte sur 1 ou 2 carrés.

> L'ancien projet comportait une « transition IDW » qui, en pratique, ne modifiait aucun point
> (frontières mal calculées, stratégie « maximum » au lieu d'un mélange). Elle a été remplacée.
> Ses alertes de raccord reposaient souvent sur 1 à 4 carrés : d'où les minimums ci-dessus.

Une **alerte ne bloque rien** : elle signale un raccord à examiner (évolution des fonds
entre deux levés d'âges différents, ou décalage de référence entre levés).

## Validation et constats

- **Parité avec l'ancien projet** : au 01/06/2025, sans lissage, `bathy_globale` est identique
  à celui de l'ancien projet (120 383 carrés, 0 différence de Z). Avec lissage : 10 % des carrés lissés,
  correction max 0,95 m, aucune alerte.
- **Cohérence Vigie / socle** : sur les 13 zones présentes dans les deux sources, les écarts au
  même endroit vont de -0,53 m à +0,49 m, médiane -0,02 m → pas de décalage systématique
  entre les sources, les différences sont des évolutions des fonds.
- **Au 01/10/2026** : 60 zones (42 de Vigie, 18 du socle), 1 frontière en alerte
  (`GXF08 ↔ la_marechale`, +0,57 m) et 1 recouvrement (`pontaillac 2026 ↔ GXF10 2024`, +0,51 m).
  Toute la zone GXF08/GXF09 (levée en 2023) est 30 à 60 cm moins profonde que le chenal levé
  en 2026 : probablement l'évolution des fonds (dragage du chenal), à confirmer.
- **Recouvrements chenal / généraux** importants (> 80 carrés) : tous concordent à moins de 30 cm.

**Limites connues :**
- Généraux : seule l'année est connue, le levé est daté du 1er janvier.
- Un seul levé par zone : un levé partiel plus récent remplace entièrement l'ancien.
  Cas actuel : `GXF11` → levé 2025 « Pontaillac » (partiel) retenu, la partie sud n'est
  couverte que par un levé 2005-2008 « non validé », donc absente des assemblages récents.
- Socle : certaines dates de fin sont fausses (ex. `2025_04_28_et_05_12_14_Bassens` → fin lue au 14/04).
  Sans impact : la sélection n'utilise que la date de début.
- Chevauchement Vigie / socle sur l'été 2026 : en cas de doublon (même zone, même date), Vigie est prioritaire.
- `bathy_globale` est un **nuage de carrés**, pas une surface continue (trous entre les lignes de sondage
  des généraux, espacées de 18 à 40 m).

## Installation

Automatique : la première cellule de `1_fond_a_date.ipynb` installe ce qui manque dans `requirements.txt`,
puis demande de redémarrer le noyau. À la main, dans une cellule de notebook :

```python
%pip install --user -r ../requirements.txt
```

Puis **redémarrer le noyau** (*Kernel → Restart Kernel*).

## Accès à Vigie

Le projet lit le consolidé Vigie dans un bucket Google Cloud. Il faut pour cela une
**clé de compte de service** (fichier JSON), à demander à Fabrice.

⚠️ **La clé ne doit JAMAIS être rangée dans le dossier du dépôt** : elle partirait
avec toute archive ou copie du dépôt et donnerait accès au bucket de production.

Dans un terminal :

```bash
mkdir -p ~/.secrets
mv chemin/de/la/cle.json ~/.secrets/vigie-jupyter-storage.json
chmod 600 ~/.secrets/vigie-jupyter-storage.json
```

Un autre emplacement se déclare dans le fichier `.env` (`GARONNE_CLE_VIGIE`). Sans clé, le projet
fonctionne quand même avec le socle seul : si « Socle Giros + Vigie » est demandé, le contrôle
« Sources des levés » passe à l'orange et le manifeste indique que Vigie n'a pas été lu.

## Conventions

- Les **fonctions** sont dans les `.py` (une étape = un module). Les **notebooks** sont organisés
  **par usage** (construire, explorer, comparer, exporter…) et ne contiennent que les choix et l'affichage.
- Tous les chemins sont dans `garonne/fond/config.py` (lus dans le `.env`) ; les réglages de calcul en haut de leur module
  (ex. `BANDE_M` dans `assemblage.py`) – jamais recopiés ailleurs.
- Noms en français, minuscules, `_`, sans accents ni espaces.
- Coordonnées en Lambert 93 (EPSG:2154), Z = profondeur en mètres (positive vers le bas).

## Checklist – parité avec l'ancien projet

- [x] Choix d'une date et d'un mode de sélection
- [x] Rapport de sélection (levé retenu par zone et pourquoi)
- [x] Carte des emprises des levés
- [x] Analyse des recouvrements et écarts aux frontières + rapport
- [x] Assemblage par priorité avec transition lissée
- [x] Export `bathy_globale` en parquet et xyz + rapport
- [x] `index.html` (aujourd'hui `rapport.html`) regroupant les rapports d'un assemblage
- [x] Accès aux rapports depuis le notebook (liens cliquables)
- [x] Branchement sur le consolidé Vigie
- [x] **Validation : `bathy_globale` identique à l'ancien projet pour la date du 01/06/2025**
- [ ] Inventaire de la base
- [ ] Export d'une zone (rectangle → parquet / csv / geojson)
- [ ] Visualiseur d'évolution d'une zone dans le temps

## Chantiers à l'étude (réflexion du 30/11/2026)

Quatre chantiers à l'étude pour dépasser ce que faisait l'ancien projet, en complément de la
[feuille de route](#Feuille-de-route) ci-dessous (certains points y sont déjà listés en une ligne ;
cette section détaille les grandes étapes). Rien n'est encore codé : elle sert à fixer les grandes lignes
avant de s'y mettre.

### A. Lever la limite « un seul levé par zone »

Le problème le plus pressant, parce qu'il est en amont de tout le reste (contours, export, exploration,
comparaison) : un levé partiel plus récent remplace entièrement un levé plus ancien, même si ce dernier
couvre une zone que le nouveau ne couvre pas (cas `GXF11`, voir [Limites connues](#Limites-connues)).
Comme le contour calculé (enveloppe convexe) reste « propre » même pour un levé partiel, le trou ne saute
pas aux yeux sur la carte : plus insidieux que dans l'ancien projet.

- [ ] Dans `selection.py` : détecter qu'un levé retenu ne couvre qu'une fraction de l'emprise historique
      connue de sa zone (`catalogue.ajouter_emprises` donne déjà cette emprise).
- [ ] Si c'est le cas, compléter avec le(s) levé(s) antérieur(s) qui couvrent la partie manquante, en
      gardant la trace de quel point vient de quel levé (déjà possible via `identifiant`).
- [ ] Vérifier l'impact sur le lissage des transitions (`assemblage.py`) : ne pas lisser bêtement entre
      deux parties d'une même zone mais d'âges très différents.
- [ ] Rejouer la checklist de parité (`bathy_globale` identique à l'ancien projet au 01/06/2025) pour
      s'assurer que l'union ne casse rien.
- [ ] Vérifier l'interaction avec le **masquage** (« Méthode d'assemblage », point 3) : avec un levé
      partiel, masquer les généraux sous son emprise avant d'avoir comblé la partie manquante créerait
      un vrai trou. À régler avant d'activer le masquage par défaut sur une zone ayant ce cas (ex. GXF11).

### B. Page d'exploration (nouvelle)

Une page HTML séparée (fichier autonome, pas un notebook, pas de widgets) pour explorer les levés et le
résultat assemblé avec une échelle de couleur pour la profondeur. Rejoint les notebooks `2_explorer` et
`5_inventaire` déjà prévus dans la feuille de route.

- [ ] Rastériser `bathy_globale` (déjà une grille régulière) en image colorée (colormap profondeur)
      plutôt qu'un nuage de points : plus rapide à afficher, et réutilisable pour l'export GeoTIFF de
      `4_exporter`.
- [ ] Superposer cette image sur le fond IGN déjà en place dans `recouvrement.py`, avec une légende de
      couleur (`branca.colormap`).
- [ ] Filtres par calque Folium (famille, source Vigie / socle) plutôt que des widgets ipywidgets.
- [ ] Reprendre le style déjà écrit dans `rapports.py` (`_STYLE`, `_page`) pour que la page s'intègre
      visuellement au reste.

### C. Évolution des souilles (reprise de l'ancien `visualisateur_évolution`)

Deux bugs identifiés dans l'ancienne version expliquent pourquoi elle fonctionnait mal : le sélecteur de
dates retombait par défaut sur la même date des deux côtés (comparaison silencieusement ignorée), et le
zoom de la carte dépendait du rendu asynchrone du widget dans le navigateur (`fit_bounds`), ce qui le
laissait parfois bien trop dézoomé pour voir quoi que ce soit.

- [ ] Notebook de pilotage dans `1_bathymetrie/` (choix de la zone et des deux dates, lancement) : pas de
      carte interactive dans le notebook : il ne fait que choisir les paramètres et appeler le code.
- [ ] Résultat en page HTML statique, documentée et légendée (même esprit que les rapports existants),
      avec zoom et cadrage calculés une fois en Python : jamais de dépendance au rendu du navigateur.
- [ ] Choix de dates par défaut sans risque d'égalité (la plus ancienne / la plus récente disponibles
      pour la zone).
- [ ] Calculer le volume gagné/perdu en m³ entre les deux levés (pas seulement une carte de différence) :
      c'est l'info actionnable pour vérifier un volume de dragage déclaré.

### D. Pistes à explorer (pas encore de chantier défini)

- Un module `cartes.py` commun (fond IGN, légende, rampe de couleur, popups) partagé par
  `recouvrement.py`, l'exploration et la comparaison des souilles, pour ne pas dupliquer la logique carte
  à plusieurs endroits (ce qui a justement causé les bugs de fond de carte chassés dans l'ancien projet).
- Un test de non-régression qui vérifie aussi la plausibilité des coordonnées sur tout le socle
  (aurait détecté le cas `GXF11` plus tôt).
- Exposer la traçabilité jusqu'au point (quel fichier source a produit telle profondeur) dans la page
  d'exploration, au clic : utile dans un contexte d'audit portuaire.
- Un export stylé pour QGIS (fichier `.qml` à côté du GeoTIFF) pour que la colormap soit correcte dès
  l'ouverture, en plus de l'export brut déjà prévu dans `4_exporter`.

## Feuille de route

### 1. Données et référentiel (court terme, peu de code)
- [x] **Socle depuis Giros** : `0_socle/0_socle.ipynb` (rangement des téléchargements, inventaire, corrections, écriture dans `~/data/garonne_numerique/exports/0_socle`).
- [x] **Choix des sources** dans `1_fond_a_date` : socle Giros (par défaut), socle Giros + Vigie, Vigie seul (plus tard). Le choix est enregistré dans `parametres.json` et affiché dans les rapports.
- [x] Le socle Giros remplace la base du projet précédent : elle n'est plus lue par le code (dossier à supprimer à la main).
- [ ] **Levés partiels** (étiquette `partiel` dans le socle : Caillou AVD 2024, Chambrette 10/2025, GXF10 2016-2019) :
      compléter la partie manquante avec le levé précédent de la même zone.
- [ ] **Levés « non validé »** : décider de les écarter dès le catalogue (3 lignes dans
      `catalogue.py`, recommandé) ou de les garder. Cas actuel : `GXF11_2005-2008_SUD_non validé`,
      utilisé seulement pour des dates antérieures à 2025.
- [ ] **Questions aux hydrographes** :
      - les 4 hypothèses du référentiel (`Passe Sud` = chenal ; `Port Bloc`, `Queyries`, `EBAF`,
        `ECLU` = souilles), voir `referentiels/README.md` ;
      - la marche de 30 à 60 cm entre GXF08/GXF09 (2023) et le chenal 2026 : évolution des fonds
        ou décalage de référence ?
- [ ] **Après la reconstruction du consolidé par Vigie-Bathymétrie** (lecture des métadonnées) :
      - retirer l'entrée temporaire `au_06_23_Pontaillac` de `zones.json` ;
      - vérifier le nouveau schéma de `points.parquet` dans `sources/vigie.py`
        (date de fin → colonne `date_fin`, `sha256` → identifiant du levé, colonnes renommées) ;
      - attention : les levés 2026 actuels du consolidé n'existent pas dans `landing/` et
        disparaîtront à la vidange tant qu'ils ne sont pas renvoyés (le socle prendra le relais).
- [ ] **Quand Vigie contiendra les généraux et l'historique** : supprimer `sources/socle.py`.

### 2. Outils (notebooks par usage, code dans des modules)
| Notebook | Rôle | Sorties |
|---|---|---|
| `2_explorer` | Liste des assemblages déjà construits (date, alertes, liens), carte navigable d'un assemblage, profil en travers | Affichage, liens |
| `3_comparer` | Évolution d'une zone entre deux dates (ex-`visualisateur_évolution`) | Carte des différences (envasement / approfondissement), volume gagné ou perdu (m³) |
| `4_exporter` | Sortir une zone ou tout l'estuaire | XYZ, CSV, GeoJSON, GeoTIFF (raster SIG), PNG, carte HTML autonome |
| `5_inventaire` | Ce que contient la base | Tableau zones × années, carte de fraîcheur (âge du dernier levé par zone), part Vigie / socle |

Modules associés : `exports.py`, `exploration.py`, `inventaire.py`, et `affichage.py` (fonctions
d'affichage communes, aujourd'hui dans `1_fond_a_date`). Formulaires en ipywidgets comme `1_fond_a_date`.
La liste des fonds exportés (premier point de `2_explorer`) est déjà dans `1_fond_a_date`, section 6.
Ordre proposé : `4_exporter`, puis `3_comparer`.

### 3. Rapports
- [x] **Guide des paramètres** (`guide_parametres.html`) : sources, principe, taille des carrés, sélection, priorité,
      frontière / recouvrement, lissage, relief, alertes, zéro d'étiage, lexique.
- [x] **Guide général des réglages, tous les cas** (`docs/guide_reglages.html`, versionné, lien en haut du formulaire du
      notebook 1) : les mêmes schémas sans les valeurs d'un export, plus deux cartes sur des sondages d'exemple fabriqués
      (points bruts et grilles de 2,5, 5 et 10 m à deux niveaux de zoom ; exclusions sans, par carré, par emprise). Le
      dépôt est public : aucune donnée du Port dans ce guide. Les mêmes cartes s'affichent sous l'aperçu, sur les vrais
      sondages du fond en cours (`garonne/fond/illustrations.py`). À regénérer avec `python outils/generer_guide_reglages.py`
      après une modification de `guide.py` ou `illustrations.py`.
- [x] Tableaux des frontières et recouvrements : familles (S/C/G), tri par fiabilité, lignes de moins de 500 m² grisées,
      écart max ; les souilles comptent dans les alertes de recouvrement.
- [x] **Masquage** des levés secondaires sous l'emprise des levés prioritaires (option du formulaire,
      décochée par défaut). Première version (novembre 2026) : liée au lissage, rayon de 20 m autour de
      chaque carré prioritaire, souilles exclues. **Refaite le 11/12/2026** (`assemblage.masquer_emprises`) :
      indépendante du lissage, emprise calculée par fermeture sur la grille (trous entre lignes comblés
      jusqu'à 2 × 25 m), souilles prises comme référence. L'ancienne version reste disponible pour l'étude
      `1_bathymetrie/etudes/etude_masquage_generaux`. À valider sur des cas connus (ex. GXF08/GXF09) avant
      d'en faire le réglage par défaut.
- [ ] Marche moyenne **par feuille de généraux** (fait ressortir d'un coup les feuilles qui vieillissent,
      comme GXF08).

### 4. Modèle Gironde XL 3D (à cadrer avec Fabrice / LISOS)

Pris en charge par la suite du parcours Garonne numérique : `2_maillage` interpole le fond sur les
nœuds du maillage TELEMAC et convertit la profondeur ZH en cote IGN69 (`garonne/references/verticales.py`).

- [ ] **Format attendu** : nuage de points (actuel), grille continue (raster) ou fond interpolé
      sur le maillage TELEMAC (`.slf`) ?
- [ ] Si TELEMAC : interpoler `bathy_globale` sur les nœuds du maillage, en gérant
      **le signe** (profondeur → cote) et **la référence verticale** (zéro d'étiage → NGF : le zéro d'étiage
      dépend de la station marégraphique, de -2,871 m au Verdon à -1,812 m à Bordeaux par rapport à l'IGN69,
      donc une conversion par point kilométrique).
      Les notebooks Giros `plot_caract` (`data_manip`, `postel`) savent déjà lire le maillage.

### 5. Qualité et industrialisation
- [x] Mettre le projet sous **Git** (dépôt Garonne numérique, 10/12/2026).
- [x] **Test automatique de non-régression** avec NOUVEAU_bathymetrie (`tests/test_fond.py`,
      `outils/comparer_fond_ancien.py`). Reste à faire : le même test contre l'ancien projet
      `scripts-jupyter/bathy/` au 01/06/2025.
- [x] Reprise du projet (restructuration, tests) dans Garonne numérique ; [ ] réintégration dans Giros.
- [ ] Assemblage automatique périodique (tâche planifiée), si utile.
- [ ] Archiver l'ancien dossier `scripts-jupyter/bathy/` une fois le projet validé par l'équipe.

## Reprise dans Garonne numérique

Le 10/12/2026, le package `bathymetrie/` est devenu `garonne/fond/`. Ce qui change :

- **aucune fonctionnalité retirée** : mêmes réglages, mêmes valeurs par défaut, mêmes rapports ;
- le calcul et l'écriture sont séparés : aperçu et contrôles avant l'export ;
- chaque export a un `manifeste.json` et un `rapport.html` (le tableau de bord, ex-`index.html`) ;
- les dossiers viennent du fichier `.env` ; `google-cloud-storage` n'est plus nécessaire sans Vigie ;
- `validation_masquage.ipynb` devient `1_bathymetrie/etudes/etude_masquage_generaux.ipynb` (étude ponctuelle,
  à ne pas confondre avec la validation des étapes 4 et 5, qui valide un modèle TELEMAC contre les marégraphes) ;
- **non-régression** : sur un même socle, la grille est identique carré par carré à celle de
  NOUVEAU_bathymetrie (5 jeux de réglages testés : défaut, sans lissage, masquage, carrés de 2,5 m,
  mode PROCHE). Sur le hub, avec le vrai socle :

  ```bash
  python outils/comparer_fond_ancien.py ~/NOUVEAU_bathymetrie 2026-12-08
  ```

## Corrections du 10/12/2026

Neuf bugs relevés le 20/11/2026, chacun avec son test dans `tests/test_fond.py`.

| N° | Où | Problème | Correction |
|---|---|---|---|
| 1 | `catalogue.ajouter_emprises` | utilisait `config.FICHIER_EMPRISES`, qui n'existait pas : fonction inutilisable | fichier défini (`exports/0_socle/emprises_leves.parquet`, à côté du socle) |
| 2 | `sources/vigie.py` | identifiant d'un levé = nom du fichier : un fichier déposé sur deux zones rendait les points des deux zones pour chacune (points en double, mauvaise zone) | identifiant « fichier # zone # date » |
| 3 | `assemblage.lisser_transitions` | carrés repérés par position mais modifiés par étiquette d'index (`.loc`) : faux résultat, ou plantage, si l'index n'est pas 0, 1, 2… | index renuméroté en entrée |
| 4 | `chaine.lancer` | une clé de sources inconnue donnait une `KeyError` obscure avant le message prévu | message clair avant tout calcul |
| 5 | `construction_socle`, cellule 6 | un `.xyz` à 2 colonnes arrêtait tout l'inventaire | fichier noté illisible, l'inventaire continue |
| 6 | `construction_socle`, cellule 12 | relancer la cellule créait `chemin_socle_x` / `_y` et l'écriture plantait | cellule relançable |
| 7 | `catalogue._lister_source` | une source indisponible (Vigie sans clé) n'était qu'affichée : le fond restait noté « socle + Vigie » | sources lues et indisponibles écrites dans les réglages, le manifeste et les contrôles (voyant orange) |
| 8 | `rapports.rapport_assemblage` | sans lissage, la numérotation sautait de 3 à 6 | numéro calculé |
| 9 | `zones.py` | « quai P501 » n'était pas reconnu comme souille | numéro de poste reconnu après tout séparateur, rattaché à la souille du référentiel si elle existe |

Les bugs 2 et 3 ont été reproduits sur l'ancien code avant correction (5 points rendus au lieu de 3 et 2 ;
`KeyError` sur un index décalé).

Ce qui reste du relevé du 20/11 sans être un bug : `models.py` contient des classes inutilisées (`Point`,
`DateRange`, `Zone`, `DataFile`), `config.VIGIE_PROJET` n'est lu nulle part, `ipyleaflet` et `pillow` ne
servent pas encore. Conservés pour les outils à venir.

## Historique

- 2025-2026 : chaîne initiale (`scripts-jupyter/bathy/`) (par Ayman),
- puis passage partiel à l'organisation `zone/year/month` (Sacha).
- 11/2026 : refonte (modules Python, `00_LANCER`), branchement sur Vigie, référentiel des zones,
  lissage et contrôles de recouvrement (Félix Besançon).
- 12/2026 : reprise dans Garonne numérique (étape 1), aperçu et contrôles avant export, 9 corrections (Félix Besançon).

Félix Besançon
