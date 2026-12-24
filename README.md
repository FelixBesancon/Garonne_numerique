# Garonne numérique

**Reconstitution du fond, construction de modèles et simulation des courants de l'estuaire de la Gironde**

Projet du Grand Port Maritime de Bordeaux, porté par Félix Besançon (stage GPMB, 2026-2027).

> **État : en construction (décembre 2026).** Le socle commun est en place (configuration, exports,
> contrôles, références verticales, fichiers TELEMAC). **Étapes disponibles** : `0_socle`, `1_fond_a_date`, `2_maillage`, `3_forcages`, `4_essai`, `5_modelisation`.
> Les autres notebooks du parcours (étape 6 avec navire) arrivent étape par étape.
> Le détail des choix est dans [ARCHITECTURE.md](ARCHITECTURE.md), le mode d'emploi dans
> [docs/guide_utilisateur.md](docs/guide_utilisateur.md).
>
> **Première fois ? Commencer par [DEMARRAGE.md](DEMARRAGE.md)** : installation pas à pas et ordre des notebooks.

## À quoi ça sert

Partir des levés bathymétriques du Port et aboutir, en quelques notebooks, à un modèle TELEMAC-3D
prêt à lancer sur Lisos, pour n'importe quelle zone de l'estuaire :

1. reconstituer **le fond** tel qu'on le connaissait à une date ;
2. construire **un maillage** fin sur une zone (un ou plusieurs postes, un tronçon de chenal) ;
3. préparer **les forçages** : marée et courants aux limites de la zone, recalés sur les
   marégraphes du SHOM, et météo ;
4. lancer **un essai** court sur le hub et le **valider** contre les marégraphes ;
5. faire **le calcul complet**, sur le hub ou sur Lisos, le valider, et l'envoyer si besoin à
   Tension d'amarres.

Quel parcours selon l'étude (poste pour Tension d'amarres, zone libre, estuaire complet) :
[DEMARRAGE.md, section 8](DEMARRAGE.md#8-le-parcours--quels-notebooks-dans-quel-ordre).

Le parcours reprend les réglages mis au point sur le modèle local d'Ambès (postes 501, 511 et 512),
validé en décembre 2026 : pleines et basses mers à moins de 17 min et 10 cm du marégraphe du Marquis
sur quatre marées.

## Le plus simple : le parcours simplifié

`parcours_simplifie.ipynb`, à la racine du projet, est la porte d'entrée : il fait les étapes 0 à 5 avec des
réglages choisis d'avance, sans avoir à ouvrir les notebooks de chaque étape.

1. Ouvrir le notebook et cliquer sur ⏩ « Restart the kernel and run all cells ».
2. Faire ses choix : les **sources** des levés (socle Giros, Vigie ou les deux), le **but** (étude de tensions
   d'amarres ou simulation libre), la **sortie** (calcul sur le hub ou dépôt Lisos ; pour une étude de tensions,
   toujours le hub), la **zone** et la **date** (de 2 ans en arrière à la veille ; les jours dont la simulation de
   Gironde XL est déjà rangée sont proposés en un clic).
3. Cliquer sur « Vérifier » : le notebook contrôle le fichier `.env`, le socle Giros (sources avec Giros), la clé
   Vigie (sources avec Vigie) et la simulation de Gironde XL du jour choisi. S'il manque quelque chose, il dit quoi
   faire (par exemple le lien Lisos et les deux fichiers à télécharger) ; une fois fait, relancer le notebook.
4. Cliquer sur les boutons des étapes, de haut en bas : fond à date, maillage, forçages, essai et sa validation,
   calcul complet et sa validation (puis l'envoi vers Tension d'amarres pour une étude de tensions). Chaque bouton
   s'ouvre quand l'étape d'avant est faite ; les calculs TELEMAC continuent si le notebook est fermé.

Chaque étape écrit ses fichiers exactement comme son notebook dédié : on peut la reprendre en détail dans ce
notebook (d'autres réglages), puis revenir. Une étape déjà faite avec les mêmes choix est reprise, pas refaite.
Les réglages choisis d'avance sont listés en tête du notebook ; le code est dans `garonne/parcours.py`.

## Le parcours, étape par étape

| N° | Notebook | Part de | Produit |
|---|---|---|---|
| 1 | `1_fond_a_date` | levés socle Giros et Vigie | un fond : grille de 5 m à une date |
| 2 | `2_maillage` | un fond | un maillage TELEMAC pour une zone |
| 3 | `3_forcages` | un maillage et une période | des forçages : limites, météo, recalage SHOM |
| 4 | `4_essai` | un maillage et des forçages | un essai court sur le hub et sa validation contre le SHOM |
| 5 | `5_modelisation` | un modèle dont l'essai est validé | le calcul complet (hub ou dépôt Lisos), sa validation, l'envoi vers Tension d'amarres |
| 6 | à venir | idem, plus un scénario navire | idem, avec la trace du navire à quai |
| 0 | `outils/nettoyage` | tous les exports | la suppression des exports qui ne servent plus |

Chaque notebook montre un aperçu et des contrôles avant d'exporter, puis donne un lien vers le
rapport de ce qu'il a produit.

## Démarrage

1. Copier `.env.exemple` en `.env` et l'adapter (dossier des données, clé Vigie si besoin).
2. Ouvrir le notebook de l'étape voulue, puis *Run > Run All Cells* : la première cellule installe
   ce qui manque.
3. Remplir le formulaire, vérifier l'aperçu et les contrôles, exporter.

## Où sont les résultats

Les données ne sont jamais dans le dépôt. Elles sont rangées dans un seul dossier, en deux parties :
ce qu'on dépose (`entrees/`) et ce que produisent les notebooks (`exports/`).

```
~/data/garonne_numerique/              (GARONNE_DONNEES, modifiable dans .env)
├── entrees/                           ce qu'on dépose, ou que le projet télécharge
│   ├── giros/                         fichiers .xyz de Giros, tels que téléchargés
│   ├── gironde_xl/simulations/        simulations de Gironde XL de chaque période (étape 3)
│   └── shom/                          observations SHOM téléchargées
└── exports/                           ce que produisent les notebooks, un dossier par étape
    ├── 0_socle/  1_bathymetrie/  2_maillage/  3_forcages/
    ├── 4_essai/essais/  4_essai/validations/
    └── 5_modelisation/calculs/  5_modelisation/lisos/  5_modelisation/validations/
```

Chaque export contient ses fichiers de données, un `manifeste.json` (d'où il vient, avec quels
réglages) et un `rapport.html` (lisible sans Jupyter).

## Organisation du dépôt

```
garonne-numerique/
├── README.md, DEMARRAGE.md, ARCHITECTURE.md
├── 0_socle/         rangement des téléchargements Giros et socle des levés (une fois à l'installation)
├── 1_bathymetrie/   1_fond_a_date : le fond à une date (+ etudes/ : études ponctuelles)
├── 2_maillage/      2_maillage : le maillage TELEMAC d'une zone
├── 3_forcages/      3_forcages : marée et courants aux limites, recalés sur le SHOM
├── 4_essai/         4_essai : essai court sur le hub, validé contre les marégraphes SHOM
├── 5_modelisation/  5_modelisation : calcul complet (hub ou Lisos), validation, puis envoi vers
│                    Tension d'amarres (docs/echanges.md) ; navire : étape 6, à venir
├── parcours_simplifie.ipynb  la porte d'entrée : les étapes 0 à 5 avec des réglages choisis d'avance
├── outils/          nettoyage des exports, scripts de contrôle
├── docs/            guide utilisateur, méthode de chaque étape, conventions
├── garonne/         le code (package Python)
├── referentiels/    zones des levés, bibliothèque de domaines
├── gabarits/        modèles de fichiers TELEMAC et Lisos
└── tests/           tests unitaires et tests de non-régression (NOUVEAU_bathymetrie, modèle Ambès)
```

## Conventions

- Niveaux des levés et des marégraphes : zéro hydrographique local (ZH). Modèles TELEMAC : IGN69.
  Une seule conversion pour tout le projet (`garonne/references/verticales.py`).
- Coordonnées : Lambert-93. Heures : UTC.
- Détail dans [docs/conventions.md](docs/conventions.md).

## Tests

```bash
python -m pytest tests -q
```

Deux tests de non-régression s'activent avec une variable d'environnement : `GARONNE_TEST_ANCIEN_BATHY`
(dossier NOUVEAU_bathymetrie, comparaison du fond carré par carré) et `GARONNE_TEST_AMBES` (fichiers
du modèle Ambès v3.1).

## Historique

Le projet reprend et rassemble :

- `NOUVEAU_bathymetrie` (novembre 2026), qui devient l'étape 1 sans perte de fonction ;
- le modèle local d'Ambès (versions 0 à 3.1, 8 et 9 décembre 2026), qui sert de test de non-régression ;
- le notebook de validation des niveaux contre le SHOM (9 décembre 2026), repris dans la validation des étapes 4 et 5.

Félix Besançon
