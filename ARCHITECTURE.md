# Garonne numérique : architecture du projet

**Reconstitution du fond, construction de modèles et simulation des courants de l'estuaire de la Gironde**

Version de travail du 10/12/2026, relue et complétée le jour même.
Auteur : Félix Besançon (stage GPMB).

---

## 1. Objectif

Disposer d'un parcours complet, en quelques notebooks, qui part des levés bathymétriques et aboutit à un
dépôt prêt à pousser sur GitLab et à lancer sur Lisos, pour n'importe quelle zone de l'estuaire.

Le parcours doit garantir que chaque simulation produite reste cohérente avec les réglages déjà mis au
point sur le modèle local d'Ambès (version 3.1 du 09/12/2026) :

- maillage fin construit sur les levés récents ;
- niveaux et courants du modèle parent imposés point par point aux deux extrémités (fichier binaire de bord),
  conditions de Thompson ;
- forçage recalé sur les marégraphes du SHOM, séparément aux pleines et aux basses mers ;
- frottement réaliste, 9 couches verticales comme Gironde XL.

Principe directeur : **on ajoute et on recadre, on n'enlève aucune fonctionnalité existante**
(chaîne bathymétrique, notebook de validation SHOM, modèle Ambès).

## 2. Le parcours

Chaque notebook part du livrable du précédent, propose ses réglages par formulaire (widgets), montre
un aperçu et des contrôles avant d'exporter, puis donne un lien vers ce qu'il a produit.

Chaque étape a son dossier à la racine du dépôt (`0_socle/`, `1_bathymetrie/`, `2_maillage/`…), et
ses exports un dossier du même nom sous `~/data/garonne_numerique/exports/` : on suit le parcours dans l'ordre des
numéros (organisation du 11/12/2026).

| N° | Notebook | Part de | Livrable |
|---|---|---|---|
| 0 | `0_socle/construction_socle` | fichiers .xyz téléchargés de Giros | le **socle** des levés (à refaire après chaque téléchargement) |
| 1 | `1_bathymetrie/1_fond_a_date` | levés socle Giros et Vigie | un **fond** : grille de 5 m à une date |
| 2 | `2_maillage/2_maillage` | un fond | un **maillage** TELEMAC pour une zone |
| 3 | `3_forcages/3_forcages` | un maillage et une période | des **forçages** : bords, météo, recalage SHOM |
| 4 | `4_essai/4_essai` | un maillage et des forçages | un **essai** court sur le hub et son **rapport de validation** contre le SHOM |
| 5 | `5_modelisation/5_modelisation` | un modèle dont l'essai est validé | le **calcul complet** (hub ou dépôt Lisos), sa validation, l'envoi vers Tension d'amarres |
| 6 | à venir | idem, plus un scénario navire | le même calcul, avec la trace du navire à quai |
| outil | `outils/nettoyage` | tous les exports | inventaire et suppression des exports et de leurs rapports |

La validation contre le SHOM n'est plus une étape à part : elle suit chaque calcul, dans le notebook qui l'a lancé.

### 2.1 Le parcours idéal

```
1 fond -> 2 maillage -> 3 forçages (objectif : étude libre ou Tension d'amarres)
       -> 4 essai sur le hub -> validation (verdict favorable)
       -> 5 calcul complet sur le hub -> validation -> envoi vers Tension d'amarres
         ou 5 dépôt Lisos -> GitLab -> Lisos
```

Sans essai validé, le calcul complet est bloqué, sauf si on coche « Modèle déjà éprouvé » (noté en orange
et dans le manifeste).

### 2.2 Rôle de chaque étape

**1. Fond à date** (reprend `00_LANCER` de `NOUVEAU_bathymetrie`, sans perte de fonction)
Catalogue des levés, sélection d'un levé par zone à la date choisie, assemblage par priorité
(souilles, chenal, généraux), lissage des transitions, contrôle des recouvrements.
Ajout prévu : complément des parties découvrantes (bancs, berges) par un modèle numérique de terrain IGN.

**2. Maillage**
Choix de la zone sur une carte (bibliothèque de zones ou contour dessiné), proposition automatique des
sections ouvertes en travers du fleuve, finesse par famille de fond, nombre de couches, estimation du
coût de calcul en direct, aperçu du maillage avant export.

**3. Forçages**
Tout ce qui vient de l'extérieur et dépend de la période : données du modèle parent (fichiers ou API),
découpe autour de la zone, recalage sur les marégraphes SHOM, météo (vent et pression), choix de
l'heure de départ (étale) et de la chauffe. Les appels aux API et les données téléchargées sont faits
ici et gardés dans `entrees/`, pour être réutilisés par plusieurs modélisations.

**4. Modélisation**
Assemble un maillage et des forçages en un modèle TELEMAC-3D complet (fichier de calcul à partir d'un
gabarit, fichier binaire de bord, conditions aux limites, routines Fortran). Sortie au choix :
modèle d'essai (dossier local, commande de lancement sur le hub) ou dépôt Lisos (dossier prêt à pousser).

**6. Modélisation avec navire (à venir)**
Reçoit un scénario navire exporté par Tension d'amarres (poste, position le long du quai, coque,
tirant d'eau) et le transforme en champ de pression sous la coque (« trace » du navire). Active la
version non hydrostatique.

**Validation (dans les étapes 4 et 5)**
Compare les résultats d'un calcul (essai ou complet) aux marégraphes SHOM situés dans la zone, et au modèle
parent. Produit un **fichier HTML unique et autonome** (tableaux, figures, verdict) et un verdict lisible
par l'étape 5, qui demande un essai validé avant le calcul complet.

**0. Nettoyage**
Inventaire des exports et de leurs rapports (taille, date, utilisation par d'autres exports),
proposition de suppression de ceux qui ne servent plus. Les modèles validés sont aussi proposés, mais
avec un avertissement : une fois téléchargés ou poussés sur GitLab, ils n'ont plus de raison de rester
dans Jupyter, mais leur suppression empêche de les relancer ou de les revalider depuis le hub.
Avant toute suppression, le notebook affiche la liste exacte et demande une confirmation.

### 2.3 Notebooks du parcours et notebooks d'étude

Le projet distingue deux sortes de notebooks :

- **les notebooks du parcours** (0 à 5) : permanents, à formulaire, ils produisent un export ;
- **les notebooks d'étude** (dossier `etudes/` de l'étape concernée, par exemple `1_bathymetrie/etudes/`) : ponctuels, ils répondent à une question
  précise sur un réglage, sans rien exporter ni modifier le code.

Pour éviter toute confusion entre les deux « validations » du projet :

| Notebook | Ce qu'il vérifie | Sur quoi | Quand l'utiliser |
|---|---|---|---|
| `etudes/etude_masquage_generaux` (ancien `validation_masquage`) | que le rayon de masquage des généraux le long du chenal (20 m) n'efface pas d'information utile | un fond (étape 1), cas des feuilles GXF08 et GXF09 | une fois, avant d'activer le masquage par défaut, ou si ce réglage change |
| `4_essai` et `5_modelisation` (section 5) | que les niveaux d'eau simulés collent aux marégraphes du SHOM | les résultats d'un essai ou d'un calcul complet | après chaque calcul ; l'essai validé ouvre le calcul complet |

### 2.4 Présentation commune à tous les notebooks

Tous les notebooks du projet, parcours et études, suivent la même présentation :

1. **Titre** : numéro et nom de l'étape (par exemple « 2. Maillage »).
2. **Introduction** : à quoi sert le notebook, de quoi il part, ce qu'il produit et où
   (dossier d'export), durée indicative.
3. **Mode d'emploi** en trois ou quatre lignes.
4. **Sections numérotées**, toujours dans cet ordre quand elles existent :
   Dépendances, Préparation, Formulaire, Aperçu et contrôles, Export, Résultats et liens.
5. Chaque cellule de code commence par un titre en majuscules souligné (`# FORMULAIRE` puis `# ---`),
   et chaque section par une phrase qui dit si la cellule calcule quelque chose ou non.
6. Même vocabulaire partout (fond, maillage, forçages, modèle d'essai, dépôt Lisos, export, rapport),
   mêmes conventions d'unités et d'heures (section 6).

## 3. Organisation des fichiers

### 3.1 Le code (le dépôt)

```
garonne-numerique/
├── README.md                    présentation
├── DEMARRAGE.md                 pas à pas à partir de zéro : installation, clés, ordre des notebooks
├── ARCHITECTURE.md              ce document
├── docs/
│   ├── guide_utilisateur.md     utilisation de chaque notebook
│   ├── conventions.md           références verticales, unités, repères, heures
│   ├── fond_a_date.md           étape 1 : méthode, limites, corrections (ex-README de NOUVEAU_bathymetrie)
│   ├── maillage.md              étape 2 : domaine, finesse, triangulation, fond aux nœuds, contrôles
│   ├── forcages.md              étape 3 : simulation Gironde XL nécessaire, recalage SHOM, conditions aux sections
│   └── historique.md            versions du modèle Ambès, décisions prises
├── 0_socle/                     construction_socle.ipynb, corrections_giros.csv (rarement)
├── 1_bathymetrie/               1_fond_a_date.ipynb
│   └── etudes/                  notebooks d'étude ponctuels (voir section 2.3) : etude_masquage_generaux
├── 2_maillage/                  2_maillage.ipynb
├── 3_forcages/                  3_forcages.ipynb
├── 4_essai/                     4_essai.ipynb
├── 5_modelisation/              5_modelisation.ipynb
├── outils/                      nettoyage.ipynb, scripts de contrôle (comparaison avec NOUVEAU_bathymetrie)
├── garonne/                     le package Python
│   ├── config.py                chemins, lecture du fichier .env
│   ├── exports.py               manifestes, liens, inventaire (commun à toutes les étapes)
│   ├── controles.py             contrôles avant export : voyants vert, orange, rouge (commun)
│   ├── references/              références verticales, marégraphes, zones, repères
│   ├── fond/                    reprise du package bathymetrie de NOUVEAU_bathymetrie
│   ├── maillage/                domaines, tailles et coût, triangulation, fond aux nœuds, contrôles, rapport
│   ├── forcages/                modèle parent, recalage SHOM, météo, navire
│   ├── telemac/                 lecture et écriture Sélafin, conditions aux limites, gabarits
│   ├── validation/              comparaison SHOM, rapport HTML
│   └── rapports/                pièces communes des rapports HTML
├── referentiels/                zones des levés, bibliothèque de domaines (domaines.json), marégraphes
├── gabarits/                    fichier de calcul TELEMAC, lisos.json, .lisos.toml, README de dépôt
├── tests/                       tests unitaires, non-régression NOUVEAU_bathymetrie et Ambès v3.1
├── .env.exemple                 modèle du fichier de configuration locale (sans secret)
└── requirements.txt
```

### 3.2 Les données (hors du dépôt)

Un seul dossier, deux parties : ce qui **entre** (déposé à la main ou téléchargé, jamais modifié par
les calculs) et ce qui **sort** (les exports des notebooks). Organisation du 11/12/2026, qui remplace
`~/data/socle`, `~/data/giros_brut` et `~/data/garonne/` (commandes de déplacement dans `DEMARRAGE.md`).

```
~/data/garonne_numerique/              (GARONNE_DONNEES, modifiable dans .env)
├── entrees/                           ce qu'on dépose, ou que le projet télécharge
│   ├── giros/                         fichiers .xyz de Giros, tels que téléchargés
│   ├── gironde_xl/geometrie/          géométrie de Gironde XL (étape 2)
│   ├── gironde_xl/simulations/        simulations de Gironde XL de chaque période (étape 3)
│   └── shom/                          observations SHOM téléchargées
└── exports/                           ce que produisent les notebooks, un dossier par étape
    ├── 0_socle/                    le socle des levés (sans manifeste), emprises des levés
    ├── 1_bathymetrie/              AAAAMMJJ_<sources>_<id>/
    ├── 2_maillage/                 <zone>_<préréglage>_<id>/
    ├── 3_forcages/                 <zone>_AAAAMMJJ_<id>/
    ├── 4_essai/
    │   ├── essais/                 <zone>_AAAAMMJJ_<id>/ (allégé après validation)
    │   └── validations/            <zone>_AAAAMMJJ_<id>/
    └── 5_modelisation/
        ├── calculs/                <zone>_AAAAMMJJ_<id>/
        ├── lisos/                  <zone>_AAAAMMJJ_<id>/
        └── validations/            <zone>_AAAAMMJJ_<id>/
```

Les clés (Vigie, jeton GitLab) ne sont jamais dans ce dossier : elles restent dans `~/.secrets/` et
le fichier `.env`.

`<id>` est un identifiant court calculé à partir des données d'entrée et des réglages. Deux exports
identiques portent donc le même identifiant, ce qui évite les doublons.

### 3.3 Contenu d'un export

Chaque export contient toujours trois choses :

1. **les fichiers de données** de l'étape (grille, maillage, fichiers TELEMAC) ;
2. **`manifeste.json`** : d'où vient l'export (identifiants des exports utilisés), réglages, date,
   versions du code, contrôles passés. C'est ce fichier que les notebooks suivants lisent ;
3. **`rapport.html`** : un rapport unique et autonome pour un humain (carte, chiffres clés, contrôles,
   lien vers l'export parent).

## 4. Réglages par défaut

Les valeurs par défaut reprennent celles du modèle Ambès v3.1 et, à défaut, celles de Gironde XL.

### 4.1 Maillage

| Réglage | Défaut | Plage proposée | Origine |
|---|---|---|---|
| Souilles et quais | 5 m | 3 à 10 m | Ambès v3.1 |
| Chenal | 15 m | 10 à 30 m | Ambès v3.1 |
| Généraux et bancs | 30 m | 20 à 80 m | Ambès v3.1 (27 m) |
| Rives | 50 m | 30 à 100 m | proposition |
| Progressivité (rapport entre mailles voisines) | 1,2 | 1,1 à 1,4 | qualité des triangles |
| Couches verticales | 9 | 5 à 12 | Gironde XL |
| Répartition des couches | resserrées près du fond, raison 1,2 | | Gironde XL (`user_mesh_transf.f`) |
| Marge entre la zone d'intérêt et les sections ouvertes | 500 m | 300 à 1 000 m | Ambès v3.1 |

Trois préréglages : *Économique*, *Standard* (valeurs ci-dessus) et *Fin*, plus un mode *Expert*.

**Garde-fous** : sous 5 m, aucune information supplémentaire sur le fond (la grille fait 5 m), seulement
utile pour la forme d'un navire ; au-delà d'environ 150 000 nœuds, alerte sur le temps de calcul.

**Estimation du coût**, affichée en direct :

- nombre de nœuds : environ 1,15 × surface / taille², somme sur les familles de fond ;
- coût de calcul proportionnel à nœuds × couches × nombre de pas de temps, calé sur l'essai Ambès
  (25 694 nœuds, 9 couches, 6 480 pas : 20 min sur 4 cœurs du hub), recalé à chaque nouveau calcul.

### 4.2 Forçages et modélisation

| Réglage | Défaut | Origine |
|---|---|---|
| Modèle parent | Gironde XL 3D | remplaçable par le modèle révisé du bureau d'études |
| Recalage SHOM | séparé PM / BM, marégraphe le plus proche, interpolé entre deux marégraphes si besoin | Ambès v3.1 |
| Conditions aux bords | cote et courants point par point, Thompson | Ambès v2 et suivantes |
| Débit aux bords | débit parent × rapport de marnage recalé | Ambès v3.1 |
| Départ | étale de pleine mer, chauffe 1 h | Ambès v3.1 |
| Durée | 48 h | Ambès v3.1 |
| Pas de temps | 5 s pour des mailles de 5 m, adapté à la plus petite maille | Ambès |
| Sorties | toutes les 10 min, 2D (U, V, H, S, B) et 3D (Z, U, V) | Ambès v3.1 |
| Frottement | Nikuradse, ks = 7 mm | Ambès v2 et suivantes |
| Turbulence | longueur de mélange (Tsanis), comme Gironde XL | Gironde XL |
| Météo | vent et pression AROME (environ 1,5 km, horaire) ; vent uniforme pour une petite zone | proposition |
| Non hydrostatique | désactivé ; activé avec un navire (étape 6) | proposition |

## 5. Contrôles et alertes

### 5.1 Avant chaque export

Chaque notebook affiche un aperçu et une liste de contrôles avant le bouton d'export :

- **1. Fond** : couverture, distance au sondage le plus proche, frontières suspectes entre levés ;
- **2. Maillage** : carte du maillage et du fond, taille et qualité des triangles, sections ouvertes bien
  en travers, nœuds secs, nombre de nœuds et coût estimé ;
- **3. Forçages** : période couverte par le modèle parent (hors chauffe du parent), écart entre les
  niveaux aux deux extrémités, marégraphes utilisés pour le recalage, données météo complètes ;
- **4. Modélisation** : cohérence des dates entre fichiers, vérification du fichier de bord
  (nœuds, couches, pas de temps), lecture du fichier de calcul par le dictionnaire TELEMAC.

### 5.2 Liens

Chaque export affiche un lien vers son `rapport.html`, et chaque rapport renvoie vers les exports dont
il dépend.

### 5.3 Voyants du dépôt Lisos (notebook 4)

- **vert** : un modèle d'essai identique (même maillage, mêmes forçages, mêmes réglages) a reçu un
  verdict favorable dans le notebook 5 ;
- **orange** : pas d'essai validé, chauffe courte, données parent incomplètes sur la période ;
- **rouge** : incohérence bloquante (dates hors des données parent, maillage invalide).

## 6. Références et conventions

Un seul module (`garonne/references/`) gère les conversions, utilisé par toutes les étapes.

- **Verticale** : les levés et les marégraphes sont rapportés au zéro hydrographique local (zéro
  d'étiage), qui varie le long de l'estuaire (2,99 m sous l'IGN69 à Royan, 1,81 m à Bordeaux).
  Les modèles TELEMAC travaillent en IGN69. La conversion interpole entre les stations de référence.
- **Horizontal** : Lambert-93.
- **Heures** : UTC partout.
- **Profondeurs** des levés : positives vers le bas ; **cotes** des modèles : positives vers le haut.

## 7. Configuration locale et secrets

Un fichier `.env` (non versionné) indique les chemins et les accès propres à chaque environnement :
dossier des données, emplacement de la clé Vigie, jeton GitLab. Un fichier `.env.exemple` (versionné,
sans secret) sert de modèle. Aucun secret n'est jamais copié dans un export ni dans un dépôt généré.

## 8. Lien avec Tension d'amarres

- **Vers Garonne numérique** : Tension d'amarres exporte un scénario navire (`scenario_navire.json` :
  poste, position, coque, tirant d'eau), lu par l'étape 6 (à venir).
- **Depuis Garonne numérique** : Tension d'amarres lit les courants au poste dans les résultats d'un
  modèle (fichiers Sélafin ou API selafapi avec l'identifiant de l'activité Lisos).

## 9. Ordre de réalisation

1. Socle commun : configuration, manifestes et liens, références verticales, lecture et écriture TELEMAC.
2. Reprise de la chaîne bathymétrique en notebook 1, sans perte de fonction.
3. Notebooks 2, 3 et 4, jusqu'au **test de non-régression** : regénérer le modèle Ambès v3.1 à l'identique.
4. Validation (rapport HTML unique), notebook de nettoyage (`outils/`).
5. Météo, complément IGN des parties découvrantes.
6. Étape 6 (navire) et lien avec Tension d'amarres.
7. Documentation utilisateur.

## 10. Points ouverts

- Données du modèle parent : fichiers ou API, cadence horaire aujourd'hui, 10 min prévues.
- Accès au modèle numérique de terrain IGN depuis le hub (service altimétrique de la Géoplateforme).
- Format du champ de vent variable accepté par TELEMAC v8p2 (à vérifier dans le dictionnaire).
- Triangulation en Python pur (bibliothèque `triangle`), à valider sur le hub.
- Mesures de courant à Ambès pour valider les vitesses.
