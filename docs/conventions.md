# Conventions de Garonne numérique

## Références verticales

| Grandeur | Référence | Sens |
|---|---|---|
| Profondeur des levés | zéro hydrographique local (ZH) | positive vers le bas |
| Niveau des marégraphes SHOM | zéro hydrographique local (ZH) | positif vers le haut |
| Cotes des modèles TELEMAC (fond, surface libre) | IGN69 | positives vers le haut |

Le zéro hydrographique (ou zéro d'étiage) varie le long de l'estuaire : il est à 2,871 m sous l'IGN69
au Verdon, 1,878 m au Marquis (Ambès) et 1,812 m à Bordeaux.

    cote IGN69 = cote ZH - écart(y)

L'écart est interpolé selon l'ordonnée Lambert-93 entre les stations de référence, avec exactement la
table utilisée par Gironde XL pour intégrer de nouveaux levés. Toutes les conversions du projet
passent par `garonne/references/verticales.py`.

## Coordonnées

Lambert-93 (EPSG:2154), en mètres. Les fichiers Sélafin écrits en simple précision stockent une
origine (IPARAM 3 et 4) pour garder une précision millimétrique.

## Heures

UTC partout : modèles, marégraphes SHOM, météo. Les dates d'origine des fichiers TELEMAC sont en UTC.

## Vocabulaire

| Terme | Sens dans le projet |
|---|---|
| fond | grille bathymétrique assemblée à une date (étape 1) |
| maillage | géométrie TELEMAC d'une zone, avec ses frontières (étape 2) |
| forçages | données imposées aux limites de la zone et en surface (étape 3) |
| modèle d'essai | modèle complet lancé sur le JupyterHub pour être validé (étape 4) |
| dépôt Lisos | dossier prêt à pousser sur GitLab et à lancer sur Lisos (étape 4) |
| export | dossier produit par une étape : données, manifeste.json, rapport.html |
| chauffe | premières heures d'un calcul, écartées de l'analyse |
| étale | moment où le courant de marée s'inverse |
| PM, BM | pleine mer, basse mer |

## Codes des frontières (.cli)

| Type | Codes | Usage |
|---|---|---|
| mur | 2 2 2 | rives |
| cote et vitesses | 5 6 6 | frontières liquides lues dans le fichier binaire de bord (par défaut) |
| cote seule | 5 4 4 | historique (modèle Ambès v1) |
| débit | 4 5 5 | historique (modèle Ambès v0) |

Félix Besançon
