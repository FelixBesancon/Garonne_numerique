# Étape 2 : maillage

Documentation de l'étape 2 du parcours Garonne numérique (`2_maillage/2_maillage.ipynb`, code dans
`garonne/maillage/`).

## À quoi ça sert

Construire le maillage TELEMAC d'une zone de l'estuaire (un ou plusieurs postes, un tronçon de chenal)
à partir d'un fond exporté par l'étape 1. Le maillage exporté contient tout ce que l'étape 3 (forçages)
doit savoir : la géométrie avec le fond, les deux sections ouvertes et leur ordre dans le fichier des
conditions aux limites.

## Comment ça marche

```
 fond à date (étape 1)        zone (bibliothèque ou saisie)        modèle parent (Gironde XL)
 une méthode d'export         centre, cap vers l'aval,             géométrie : rives, îles,
 carrés de 5 m par famille    zone d'intérêt, marge                fond loin des sondages
          │                            │                                    │
          └──────────────┬─────────────┴────────────────────────────────────┘
                         ▼
 1. DOMAINE      domaines.py      le fleuve entre deux sections en travers (s_min - marge, s_max + marge)
                         ▼
 2. ESTIMATION   tailles.py       taille cible en tout point, nombre de nœuds, coût (en direct)
                         ▼
 3. MAILLAGE     triangulation.py triangle : bords redécoupés, triangles d'au moins 28°, raffinement
                         ▼
 4. FOND         fond.py          interpolation des sondages, modèle parent loin des sondages, cote IGN69
                         ▼
 5. CONTRÔLES    controles.py     voyants vert / orange / rouge, AVANT l'export
                         ▼
 6. EXPORT       chaine.py + rapport.py   ~/data/garonne_numerique/exports/2_maillage/<zone>_<préréglage>_<lin|moy|cub>_<id>/
```

### 1. Le domaine

Une zone est décrite par un repère le long du fleuve : un **centre** (Lambert-93), un **cap** (direction
de l'axe du fleuve vers l'aval, en degrés depuis le nord Lambert) et une **zone d'intérêt** de s_min à
s_max, en mètres le long de l'axe (négatif vers l'amont). Les sections ouvertes sont placées à une
**marge** de part et d'autre (500 m par défaut) : les conditions imposées aux limites n'atteignent pas
la zone étudiée.

Les rives viennent du contour du modèle parent : on reconstitue la zone en eau de Gironde XL (rives et
îles), puis on garde la partie comprise entre les deux sections qui contient le centre de la zone. Les
îles sont conservées comme des trous du maillage.

**Extension aux levés** (case « Étendre le domaine aux levés », cochée pour un tronçon, décochée pour
l'estuaire complet). Les rives de Gironde XL ont des mailles de 50 à 100 m : des bords de souilles et des pieds de
quais sondés tombent hors du contour, et leur fond serait mal pris en compte, là où l'on étudie justement les
écoulements. Avant la découpe, on ajoute au fleuve les carrés sondés qui débordent de ses rives (dans la bande
de la zone), élargis de 12,5 m, puis lissés (fermeture de 5 m). Garde-fous :

- seuls les morceaux qui touchent le fleuve sont gardés ;
- un morceau qui s'éloigne de plus de 150 m des rives est écarté en entier (bassin derrière une écluse, darse,
  ancien levé d'une zone remblayée) ; les morceaux de moins de 200 m² sont ignorés ;
- la carte du domaine montre les ajouts en vert et les morceaux écartés en rouge ; le rapport, le manifeste
  (`extension_leves`) et le contrôle « Extension aux levés » les chiffrent (🟠 au-delà de 10 % du domaine, ou
  s'il y a des morceaux écartés).

Le nouveau bord est une paroi, comme un quai. Le fond y prolonge le dernier sondage : contre un quai c'est
juste, ailleurs le talus est raidi sur quelques mètres.

La bibliothèque de zones est `referentiels/domaines.json`. Elle contient la zone du modèle Ambès v3.1
(`ambes_501_512`) et l'estuaire complet ; on y ajoute une zone en recopiant le même format.

**Estuaire complet** (zone `estuaire_complet`, type `complet`). Le domaine est tout celui de Gironde XL,
avec ses propres frontières ouvertes, lues dans son fichier de conditions aux limites `girgc93.cli`
(rangé à côté de la géométrie, ou `GARONNE_CLI_PARENT`) : **la mer** (la plus longue), **la Garonne**
(la plus au sud) et **la Dordogne**. Loin des sondages, la taille des mailles suit celle de Gironde XL
(jamais plus fine que le réglage « Rives ») : au large, les mailles font plusieurs kilomètres, comme dans
Gironde XL. Aux étapes suivantes : les forçages imposent les cotes et vitesses de Gironde XL **telles
quelles** à ses propres frontières (recalage « aucun » proposé, pas d'ajustement de débit), et la
validation compare l'essai à tous les marégraphes du domaine.

**La carte.** Le formulaire montre la zone sur une carte : contour en eau de Gironde XL, zone d'intérêt
(orange) et sections ouvertes (pointillés), puis le domaine et ses frontières ouvertes. Pour définir une
zone, faire glisser les repères **Amont** (rouge) et **Aval** (bleu) aux deux bouts du tronçon étudié, ou
tracer un **rectangle** autour (outil carré) : les repères se placent aux deux bouts de la partie en eau
du rectangle (selon son axe principal). Le repère **Aval est toujours le plus près de la mer, en suivant
le fleuve** : posés à l'envers, les repères s'échangent. La distance à la mer est mesurée le long du
maillage de Gironde XL depuis sa frontière en mer (méandre de Bordeaux et bras de la Dordogne compris) ;
sans `girgc93.cli`, à vol d'oiseau depuis l'embouchure. La zone d'intérêt va d'un repère à
l'autre, la **marge** place les sections au-delà ; centre, cap, s min et s max se remplissent et restent
modifiables. Le reste du temps, la carte sert seulement à naviguer. Fond de carte (plan
OpenStreetMap ou photos aériennes IGN) et couches affichées : bouton en haut à droite de la carte.

### 2. La finesse

La taille visée des mailles dépend du fond le plus proche, avec une croissance progressive entre deux
familles :

    taille(x) = min(rives, min sur les familles (taille de la famille + (progressivité - 1) × distance))

| Réglage | Économique | Standard | Fin | Plage du formulaire |
|---|---|---|---|---|
| Souilles et quais | 10 m | 5 m | 3 m | 3 à 10 m |
| Chenal | 25 m | 15 m | 10 m | 10 à 30 m |
| Généraux et bancs | 50 m | 30 m | 20 m | 20 à 80 m |
| Rives et zones non sondées | 80 m | 50 m | 30 m | 30 à 100 m |
| Progressivité | 1,3 | 1,2 | 1,15 | 1,1 à 1,4 |
| Couches verticales | 7 | 9 | 12 | 5 à 12 |

Sous 5 m, le fond (grille de 5 m) n'apporte plus d'information : le contrôle « Taille des mailles »
passe à l'orange. Une maille plus fine ne sert que pour la forme d'un navire (étape 4.1).

**Estimation du coût.** Le nombre de nœuds est estimé en intégrant la taille cible sur le domaine
(nœuds ≈ 2 × surface / taille², facteur calé sur la zone d'Ambès, écart de -6 % à +4 % sur les trois
préréglages). Le pas de temps proposé vaut environ 1 s par mètre de la plus petite maille (5 s pour des
mailles de 5 m, comme Ambès v3.1). La durée est proportionnelle à nœuds × couches × pas de temps, calée
sur l'essai Ambès (25 694 nœuds, 9 couches, 6 480 pas : 20 min sur 4 cœurs du hub).

**Aperçu local.** Après « Valider la zone », le notebook dessine le vrai maillage sur un carré (600 m
de côté par défaut, au milieu de la zone d'intérêt ; on le déplace sur une petite carte du domaine, et un curseur
vertical règle sa taille, jusqu'à toute la zone dans la limite de 5 km), recalculé à chaque changement de finesse en une fraction
de seconde : de quoi juger un réglage avant de mailler tout le domaine. Le carré est maillé seul (ses bords
sont des murs), donc la taille des mailles y est exacte, mais pas leur disposition au bord du carré.

### 3. La triangulation

La bibliothèque `triangle` (Python, installée par pip, sans dépendance système) :

1. les bords (rives, îles, sections) sont redécoupés avec un pas égal à la taille cible locale ;
2. première triangulation de qualité (angles d'au moins 28°), sans plus toucher aux bords : les nœuds
   des sections restent exactement sur les droites des sections ;
3. raffinement en quelques passes des triangles trop grands pour la taille cible.

Le contour est rangé comme TELEMAC l'attend : contour extérieur dans le sens trigonométrique, en
commençant par la section amont (frontière liquide 1 = amont, 2 = aval), puis chaque île dans le sens
horaire. Les deux nœuds au pied d'une section sont rangés avec la section.

### 4. Le fond aux nœuds

| Origine | Quand | Variable ORIGINE FOND |
|---|---|---|
| levé | carré sondé à moins de 2 tailles de carré | 1 |
| interpolé | entre sondages, à moins de 60 m | 2 |
| modèle parent | à plus de 60 m de tout sondage (rives, bancs non sondés) | 3 |

Interpolation entre les carrés du fond (et les nœuds du modèle parent loin des sondages), selon la méthode
choisie dans le formulaire :

| Méthode | Nom de l'export | Principe |
|---|---|---|
| Linéaire (par défaut) | `_lin` | interpole entre les carrés voisins du nœud |
| Moyenne locale | `_moy` | moyenne des carrés compris dans la maille du nœud (rayon = la moitié de la taille de maille visée) ; utile quand les mailles sont bien plus grandes que les carrés |
| Cubique | `_cub` | surface plus lisse, mais peut créer des creux ou des bosses entre des lignes de sondage espacées : surtout pour comparer |

La méthode est notée dans le rapport et le manifeste (`interpolation_fond`). Puis
conversion de la profondeur ZH en cote IGN69 avec la table de Gironde XL
(`garonne/references/verticales.py`). La distance au sondage le plus proche est gardée en chaque nœud :
c'est l'indicateur de fiabilité du fond (`controle_fond.slf`, à ouvrir dans QGIS ou BlueKenue).

### 5. Les contrôles

| Contrôle | Orange si | Rouge si |
|---|---|---|
| Nœuds et coût | plus de 150 000 nœuds | aucun triangle |
| Qualité des triangles | plus de 1 % des triangles avec un angle sous 20° | un triangle plat |
| Taille des mailles | taille plancher sous 5 m | |
| Sections ouvertes en travers | angle avec les rives sous 60° | une section absente |
| Frontières liquides | | pas exactement deux frontières (amont, aval) |
| Fond aux nœuds | plus de 25 % des nœuds de la zone d'intérêt loin de tout sondage | |
| Nœuds découvrants | (information) part des nœuds au-dessus du ZH | |

## Ce que contient un export

```
~/data/garonne_numerique/exports/2_maillage/<zone>_<préréglage>_<lin|moy|cub>_<id>/
├── geometrie.slf        maillage et fond (BOTTOM, cote IGN69) : fichier de géométrie de TELEMAC
├── conditions.cli       rives 2 2 2, sections amont et aval 5 6 6 (cote et vitesses imposées)
├── controle_fond.slf    BOTTOM, PROFONDEUR ZH, DIST SONDAGE, ORIGINE FOND, TAILLE CIBLE
├── domaine.geojson      domaine, sections ouvertes, zone d'intérêt (Lambert-93)
├── manifeste.json       fond utilisé, réglages, frontières liquides, couches, pas de temps, contrôles
└── rapport.html         figures, chiffres clés, contrôles, lien vers le rapport du fond
```

L'identifiant `<id>` dépend du fond utilisé, de la zone et de la finesse : refaire le même maillage
remplace l'export, un autre réglage en crée un autre à côté.

## Comparaison avec le modèle Ambès v3.1

- **Domaine** : la zone `ambes_501_512` redonne exactement le domaine de v3.1 (même contour, mêmes
  sections à s = -1 426 m et s = 935 m) ; c'est vérifié par un test (`tests/test_maillage.py`, actif
  avec `GARONNE_TEST_AMBES` et `GARONNE_GEOMETRIE_PARENT`).
- **Maillage** : v3.1 avait été maillé avec gmsh, en raffinant selon la distance au quai (5 m jusqu'à
  150 m du quai) : 25 694 nœuds. Le préréglage Standard raffine selon la famille du fond (5 m sur les
  souilles) : environ 18 000 nœuds sur le même domaine. Les deux maillages ne sont donc pas identiques ;
  le préréglage Fin (environ 46 000 nœuds) est plus fin que v3.1 partout.
- **Fond** : même principe (sondages, modèle parent loin des sondages), même conversion ZH vers IGN69.

## Limites connues

- Les rives sont celles de Gironde XL (mailles d'environ 60 m à Ambès), étendues aux levés qui débordent
  (case cochée par défaut pour un tronçon) : un quai non sondé, plus fin que ce contour, n'est pas dessiné. À
  reprendre si besoin avec un contour IGN.
- Les sections ouvertes sont des droites perpendiculaires à l'axe de la zone : dans un méandre serré,
  choisir un cap qui suit le fleuve, sinon le contrôle des sections passe à l'orange.
- Le fond du modèle parent est nettement plus profond que les levés à Ambès (jusqu'à 6 m dans le chenal) :
  il ne sert que loin de tout sondage.
- Pas encore de carte interactive pour dessiner une zone : saisie du centre et du cap en Lambert-93
  (Géoportail affiche ces coordonnées).

Félix Besançon
