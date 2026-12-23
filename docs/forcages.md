# Étape 3 : forçages

Documentation de l'étape 3 du parcours Garonne numérique (`3_forcages/3_forcages.ipynb`, code dans
`garonne/forcages/`).

## À quoi ça sert

Un maillage (étape 2) ne couvre qu'un morceau du fleuve, fermé par deux **sections ouvertes**, l'une en
amont, l'autre en aval. Pour simuler une période, il faut dire au modèle, à chaque instant et sur ces
deux sections, **la cote de l'eau et les courants sur toute la hauteur**. C'est ce que prépare cette
étape, sous la forme du fichier binaire de bord de TELEMAC-3D (`bord.slf`).

## Pourquoi il faut une simulation de Gironde XL sur la période

Les valeurs aux sections viennent du modèle **Gironde XL 3D**, qui couvre tout l'estuaire.

- Le **SHOM** ne suffit pas seul : ses marégraphes donnent un **niveau**, en quelques points, et
  **aucun courant**. Imposer seulement des niveaux aux deux bords rend le modèle instable (constaté avec
  la version 1 du modèle Ambès : vitesses jusqu'à 50 m/s à la première basse mer).
- Le **service des JNDF** (API `/point`) ne garde qu'un nœud sur 11 du maillage de Gironde XL : trop
  grossier pour décrire une section de quelques centaines de mètres.
- Les **stations hydrométriques** ne donnent pas de débit dans la partie de l'estuaire soumise à la marée
  (pas de relation hauteur-débit quand le courant s'inverse).

Il faut donc, pour chaque période étudiée, **une simulation de Gironde XL qui la couvre** : les fichiers
`…gir2d…_AAAAMMJJ_3j.slf` (2D) et `…gir3d…_AAAAMMJJ_3j.slf` (3D, 9 plans ; un extrait autour de la zone
suffit), déposés dans `~/data/garonne_numerique/entrees/gironde_xl/simulations/` (voir `DEMARRAGE.md`, étape 7).

Chaque simulation couvre J 00 h → J+3 00 h UTC au pas horaire, mais **repart d'un état figé** (le
16/02/2025) : ses 5 premières heures ne sont pas fiables et ne sont jamais utilisées. Le fichier 3D n'a
pas de date : on prend celle du 2D de même date AAAAMMJJ.

### Et Gironde XL, d'où tire-t-il ses propres conditions ?

Gironde XL s'alimente lui-même, à partir de données qui existent pour n'importe quelle date (d'après son
fichier de calcul et `sources-forcages.json`) :

| Limite | Ce qui est imposé | Source |
|---|---|---|
| En mer (au large du Verdon) | la **marée astronomique**, calculée à partir de constantes harmoniques (atlas régional, base de données de marée n° 3 de TELEMAC, fichier `GRGCNEA.CL`), avec un coefficient de calage du marnage (0,95) | prédiction : aucune observation nécessaire, passé comme futur |
| Garonne et Dordogne, en amont | les **débits** des rivières | stations hydrométriques (Hub'Eau) |
| Surface | vent et pression | Open-Meteo |
| Qualité de l'eau | salinité, température, oxygène | Copernicus, MAGEST |

C'est possible parce que ses limites sont **hors de la zone où la marée et le courant se mélangent** :
en mer, la marée se prédit ; loin en amont, le débit de la rivière se mesure. Nos sections, elles, sont
en plein estuaire (à Ambès), où ni l'une ni l'autre de ces sources ne s'applique directement.

### Pistes pour s'affranchir d'une simulation existante

Gardées pour plus tard, à étudier :

1. **Un modèle intermédiaire de toute la Gironde**, maillé par notre étape 2, et alimenté comme
   Gironde XL (marée harmonique en mer, débits Hub'Eau en amont) : c'est refaire un modèle régional,
   ce que fait aujourd'hui le bureau d'études qui révise Gironde XL.
2. **Des prédictions de marée du SHOM** aux marégraphes voisins (niveaux prédits pour n'importe quelle
   date), avec des courants déduits de la variation du niveau (prisme de marée : le volume qui entre
   par une section est celui qui fait monter l'eau en amont). Demande un modèle de débit à caler sur
   des simulations existantes, puis sur des mesures de courant (demandées à Ambès).
3. **Des mesures de courant** (ADCP) aux sections, s'il en existe un jour en continu.

## L'objectif : étude libre ou Tension d'amarres

Le formulaire commence par l'**objectif**, enregistré dans le manifeste des forçages.

- **Étude libre** : tous les réglages restent ouverts.
- **Tension d'amarres** : les forçages sont faits pour être calculés en entier à l'étape 5 puis envoyés à
  Tension d'amarres. Le formulaire fixe ce qui, sinon, bloquerait la suite : recalage « pleines et basses
  mers » au marégraphe, sans saisie d'écarts et avec la forme du SHOM (les basses mers comptent pour le clair
  sous quille) ; durée d'au moins 24 h ; début après la première basse mer observée (avant, le recalage
  n'a pas de basse mer d'appui) ; maillage d'une zone, pas de l'estuaire complet. Le contrôle « Objectif
  Tension d'amarres » bloque l'export si l'un de ces points manque.

L'objectif ne fixe pas **où** se fera le calcul complet : sur le hub ou sur Lisos, au choix à l'étape 5.
Seul l'envoi vers Tension d'amarres demande des forçages faits avec cet objectif.

## Comment ça marche

```
 maillage (étape 2)    période      simulation Gironde XL (entrees)    SHOM (API, entrees/shom)
         │                │                     │                                       │
         └────────────────┴─────────────────────┴───────────────────────────────────────┘
                                         ▼
 1. RECALAGE     recalage.py     écarts Gironde XL - SHOM aux pleines et basses mers, au marégraphe
                                 le plus proche de la zone
                                         ▼
 2. DÉPART       chaine.py       l'étale (pleine ou basse mer) qui précède (début - chauffe) ;
                                 chauffe sur Gironde XL, ou complétée par la marée recopiée
                                         ▼
 3. CONDITIONS   conditions.py   cote des plans, U, V aux nœuds des sections, toutes les 10 min
                                         ▼
 4. CONTRÔLES, puis EXPORT       ~/data/garonne_numerique/exports/3_forcages/<zone>_AAAAMMJJ_<id>/
```

### 1. Le recalage sur le SHOM

Gironde XL est **en avance** sur la marée observée (15 min à Royan, environ 1 h 30 au Marquis, près de
2 h à Bordeaux) et son **marnage est trop grand** en amont de Pauillac (constats du 09/09/2026 sur 7
marégraphes). On le corrige au marégraphe du SHOM le plus proche de la zone :

| Mode | Principe |
|---|---|
| **Pleines et basses mers séparées** (par défaut, modèle Ambès v3.1) | on apparie chaque pleine mer (PM) et chaque basse mer (BM) de Gironde XL à celle du SHOM ; on en tire une avance et un écart de niveau moyens **pour les PM** et **pour les BM**. Le temps de Gironde XL est « déformé » pour que chaque PM et chaque BM tombe à l'heure observée, et les niveaux sont corrigés demi-marée par demi-marée. Avec des observations, l'avance est aussi mesurée **à mi-marée** (montée, descente), où l'heure se lit à la minute : ces passages deviennent des repères de la déformation. La basse mer, longue et plate à Ambès, a une heure mal définie : si la caler comprimait ou étirait le temps de plus de 30 % jusqu'à une mi-marée voisine (montée trop rapide, débits et vitesses gonflés), son avance devient celle des mi-marées voisines ; elle garde son rôle pour la cote. Enfin, une **correction de forme** (`corriger_forme`, activée par défaut) : à Ambès, la descente est longue et ralentit en fin de course, et la remontée part d'un coup ; Gironde XL (sorties horaires, mailles de 60 m) arrondit tout ça. Sur les demi-marées observées, on mesure l'écart moyen entre la cote du SHOM et la cote recalée, en fraction du marnage, à 25 instants de la montée et de la descente (demi-marées de l'horloge des niveaux), on lisse légèrement et on raccorde les deux courbes aux extrema (la cote reste continue), puis on l'ajoute à la cote imposée. Le temps n'est pas touché : débits et vitesses restent ceux de Gironde XL. Il n'y a qu'un recalage, calculé en une fois : décalage du temps, marnage, forme. **Deux horloges** : celle des niveaux suit toutes les heures observées (basse mer tardive comprise) ; celle des courants (débits, vitesses) est la même sauf autour des basses mers plates, où elle suit les mi-marées voisines pour ne pas comprimer la montée. Là où le SHOM a observé, chaque pleine et basse mer prend sa **cote observée**. Sur l'horloge des niveaux, chaque extremum et passage à mi-marée observé garde **son heure** (le SHOM mesure à la minute) ; la correction de forme est **nulle aux pleines et basses mers** et ne corrige que l'entre-deux. Contrôle « Basses mers » : cote imposée à 10 cm au plus du SHOM (au-dessus ou en dessous, sens indiqué) et heure à 20 min au plus |
| **Global** | une seule avance (moyenne des PM et des BM) et une correction linéaire des niveaux (marnage et niveau moyen) |
| **Aucun** | Gironde XL tel quel (voyant orange) |

Les écarts sont mesurés sur les heures fiables de la simulation où le SHOM a des observations (il en
faut au moins 2 PM et 2 BM). Pour une période **sans observation** (prévision), on saisit les écarts à
la main ; au Marquis, le formulaire propose ceux du 09/09/2026 (avance 104 min aux PM, 141 min aux BM ;
Gironde XL 0,58 m trop haut aux PM, 1,04 m trop bas aux BM).

Les observations SHOM sont en m ZH : elles sont converties en IGN69 avec l'écart propre à chaque
marégraphe (`garonne/references/maregraphes.py`). Elles sont gardées dans
`~/data/garonne_numerique/entrees/shom/`, pour ne pas les télécharger deux fois.

### 2. L'heure de départ et la chauffe

On choisit le **début de la période d'intérêt** et sa durée. Le calcul démarre à l'**étale** (pleine mer
ou basse mer au marégraphe, après recalage) qui précède le début moins la **chauffe** : à l'étale, les
courants sont faibles et le modèle démarre calmement depuis un plan d'eau horizontal (cote initiale =
moyenne de la surface aux sections au départ). Accepter les basses mers comme les pleines mers limite
l'attente avant le départ à environ 6 h (au lieu de 12 h 25 avec les seules pleines mers). La chauffe proposée dépend du maillage : **1 h** pour un tronçon de
quelques kilomètres (avec le premier modèle local d'Ambès, la chauffe utile était d'environ 30 min),
**6 h** pour l'estuaire complet, où la marée doit parcourir plus de 150 km. Le formulaire donne un avis :
conseillé de 0,5 à 3 h pour un tronçon, de 6 à 12 h pour l'estuaire complet (au-delà, pas de gain).

**La chauffe ne prend rien sur la période étudiée, mais elle a besoin de conditions elle aussi.** Or la
partie lisible de Gironde XL ne commence pas au début du fichier : ses 5 premières heures sont écartées
(état de départ figé), et le recalage décale sa marée. À Ambès, Gironde XL est en avance d'environ
1 h 45 : pour imposer la marée réelle de 06 h 00, il faut lire Gironde XL vers 04 h 15. La **plage lisible
en heure réelle** commence donc un peu après 05 h 00 ; le formulaire la calcule (`chaine.preparer`) et
ne propose que les débuts et les durées qu'elle permet. Deux méthodes de chauffe :

- **Sur Gironde XL** (`methode_chauffe="modele"`) : toute la chauffe est lue dans Gironde XL. Le début de
  la période est alors au plus tôt la première étale lisible plus la chauffe.
- **Marée recopiée** (`methode_chauffe="recopiee"`) : ce qui manque avant la plage lisible est pris sur la
  marée **12 h 25 plus tard** (une période de l'onde M2 : la marée revient presque identique). Deux marées
  successives ne sont pas égales (inégalité diurne, vives-eaux et mortes-eaux : jusqu'à 0,5 m d'écart au
  raccord à Ambès) ; un **fondu d'une heure** passe donc progressivement de la marée recopiée à la vraie,
  pour la cote comme pour les vitesses. On peut commencer la période une heure après la première heure
  lisible, pour que le fondu reste dans la chauffe. Le contrôle « Chauffe » donne la durée recopiée (une
  information, pas une alerte) ; le manifeste garde `methode_chauffe` et `prechauffe_h`.

Pourquoi ne pas prendre le SHOM pour la chauffe ? Il ne donne que le niveau, en un point. Les forçages
demandent la cote et les courants sur toute la hauteur, à chaque section : il faudrait inventer le reste,
et le raccord avec Gironde XL ferait un saut. La marée recopiée garde toutes les grandeurs cohérentes.

### Et pour l'estuaire complet ?

Gironde XL prend de l'avance sur la marée en remontant l'estuaire (de quelques minutes vers Royan à près
de 2 h à Ambès). Pour un tronçon, le recalage corrige cette erreur **là où le tronçon commence** : c'est
ce qu'on impose à ses sections. Pour l'estuaire complet, il n'y a rien à recaler aux frontières : la marée
en mer et les débits des fleuves sont ceux de Gironde XL, et l'avance qui grandit vers l'amont naît **dans
le modèle** (frottement sur le fond, bathymétrie). Elle se corrige par le **calage du frottement**,
zone par zone, en comparant aux marégraphes tout le long de l'estuaire (ce que fait déjà la validation,
étape 5) ; c'est une étape à ajouter. Notre fond à jour et notre maillage plus fin peuvent déjà réduire
l'écart : la validation le dira.

### 3. Les conditions aux sections

Méthode du modèle Ambès v3.1, rendue générique :

1. Gironde XL (cote des 9 plans, U, V) est interpolé aux nœuds des sections, aux instants de Gironde XL
   qui correspondent aux instants réels (déformation du temps) ;
2. la surface est corrigée de l'écart de niveau du marégraphe (la même correction sur les deux sections)
   et les plans sont redistribués entre le fond de Gironde XL et la nouvelle surface ;
3. sur les bancs, la vitesse est réduite sous 1 m d'eau chez nous ;
4. les vitesses de chaque section sont ajustées pour que son **débit** soit celui de Gironde XL, corrigé
   du rapport de marnage et de la déformation du temps. Le fond de Gironde XL est nettement plus profond
   que les levés à Ambès (section 35 à 55 % plus grande) : sans cet ajustement, le débit entrant serait
   trop faible (constaté avec la version 2 du modèle Ambès, débit environ moitié de celui de Gironde XL).

### 4. Les contrôles

| Contrôle | Orange si | Rouge si |
|---|---|---|
| Simulation du parent | | elle ne couvre pas la période (le calcul s'arrête avec un message) |
| Recalage SHOM | mode « aucun » | |
| Écart au SHOM sur la période | écart quadratique recalé - SHOM au-dessus de 0,30 m | |
| Vitesses imposées | au-delà de 4 m/s | |
| Débit de chaque section | facteur sur les vitesses en butée (0,3 ou 3) plus de 10 % du temps | |
| Cote initiale | (information) | |

## Vent et pression

Le formulaire propose trois sources (menu « Source ») :

| Source | Ce qu'on obtient | Fichier |
|---|---|---|
| **Open-Meteo** (par défaut) | nos propres appels à Open-Meteo, modèle AROME HD de Météo-France (mailles d'environ 1,5 km) | `meteo.dat` (un point) ou `meteo.slf` (grille) |
| **Gironde XL** | le vent de la simulation : un seul point Open-Meteo (-0,8° E, 45,4° N) pour tout l'estuaire | `meteo.dat` |
| **Sans vent** | ni vent ni pression | aucun |

**Open-Meteo, la finesse** (curseur visible seulement avec cette source) :

- **1 point** : le vent est pris au centre de la zone et reste uniforme, comme dans Gironde XL, mais sur place
  et non à une vingtaine de kilomètres. Même fichier `meteo.dat` que Gironde XL, mêmes réglages de TELEMAC.
- **grille 2,5 km** (par défaut) ou **grille 1,5 km** : des points tous les 2,5 ou 1,5 km sur le domaine (une maille de
  marge, sans les points loin de tout nœud), interpolés sur les nœuds du maillage, heure par heure, dans
  `meteo.slf` (`WIND VELOCITY U`, `WIND VELOCITY V` en m/s selon les axes Lambert-93, `SURFACE PRESSURE` en Pa, `AIR TEMPERATURE` en °C : les noms que TELEMAC cherche dans un fichier atmosphérique binaire). Sur un
  tronçon de quelques kilomètres, la grille ne compte qu'une dizaine de points : le téléchargement est
  immédiat, et le vent varie un peu d'une rive à l'autre.

Détails :

- Open-Meteo compte **un appel par point** (600 par minute, 10 000 par jour). Au-delà de 2 500 points, la
  grille est élargie de 25 % en 25 % ; le formulaire et le contrôle le disent. Pour l'estuaire complet, cela
  donne une grille d'environ 3 km et quelques minutes de téléchargement.
- Les dates passées viennent de l'archive des prévisions d'Open-Meteo (AROME HD depuis le 13/11/2022), les
  dates récentes de l'API des prévisions. Une variable absente d'AROME HD (la pression, souvent) est reprise du
  mélange Météo-France d'Open-Meteo.
- Open-Meteo donne la direction d'où vient le vent par rapport au **nord géographique** ; elle est remise
  selon le nord du quadrillage Lambert-93 (écart d'environ 2,5° à Bordeaux).
- Les téléchargements sont gardés dans `~/data/garonne_numerique/entrees/open_meteo/` : une relance sur la même
  période ne retélécharge rien. Si Open-Meteo est injoignable, le message propose la source « Gironde XL ».
- Le rapport montre le vent au centre de la zone pendant le calcul, celui de Gironde XL en pointillé pour
  comparer, et, avec une grille, une carte des flèches de vent à l'heure du vent le plus fort.

Le vent est pris **à l'heure réelle** : le recalage décale la marée de Gironde XL pour coller au SHOM, pas la
météo. Avec Gironde XL, avant le début de son fichier (chauffe sur la marée recopiée), la première valeur est
gardée.

**Aux étapes 4 et 5**, le fichier de calcul active le vent :

- avec `meteo.dat` : comme Gironde XL (`ASCII ATMOSPHERIC DATA FILE`, `OPTION FOR WIND = 2`) ;
- avec `meteo.slf` : `BINARY ATMOSPHERIC DATA FILE`, format `SERAFIN`, `OPTION FOR WIND = 3`. Mots-clés
  reconnus par le dictionnaire du hub (23/12/2026) ; un premier essai a montré que TELEMAC cherche les
  variables `WIND VELOCITY U`, `WIND VELOCITY V`, `SURFACE PRESSURE` (et non les noms de ses résultats).

Dans les deux cas : coefficient variable avec la vitesse, `AIR PRESSURE = YES`, et les résultats 2D contiennent
le vent et la pression (`X`, `Y`, `P`), utiles pour les efforts de vent dans Tension d'amarres.

## Ce que contient un export

```
~/data/garonne_numerique/exports/3_forcages/<zone>_AAAAMMJJ_<id>/
├── bord.slf          fichier binaire de bord de TELEMAC-3D (BINARY BOUNDARY DATA FILE)
├── maregraphe.csv    niveaux au marégraphe : Gironde XL brut, recalé (imposé), SHOM (m IGN69)
├── extrema.csv       pleines et basses mers appariées qui ont servi au recalage
├── debits.csv        débits visés et imposés à chaque section (m³/s, positifs vers l'aval)
├── manifeste.json    maillage utilisé, simulation, recalage, départ, durée, chauffe, cote initiale
└── rapport.html      figures (niveaux, débits), chiffres clés, contrôles
```

## Comparaison avec le modèle Ambès v3.1

Sur le maillage `ambes_501_512` (préréglage Standard), la simulation de Gironde XL du 09/09/2026 et un
début au 09/09 18 h UTC : départ à 16 h 50 UTC (v3.1 : 16 h 40), cote initiale 3,265 m IGN69 (v3.1 :
3,250 m), surface moyenne imposée à moins de 6 cm de celle de v3.1 en moyenne quadratique (12 cm au plus).
Les écarts restants viennent des écarts SHOM mesurés à nouveau (et non recopiés) et du nouveau maillage.

## Limites connues

- **Une seule simulation** de Gironde XL par forçage : une période qui chevauche deux simulations n'est
  pas encore recollée (choisir la simulation qui commence la veille ; 67 h utilisables).
- **Vent en grille (`meteo.slf`)** : mots-clés de TELEMAC à confirmer par un premier essai sur le hub.
- Le recalage suppose des écarts **réguliers** d'une marée à l'autre (vérifier le tableau des extrema) ;
  il est fait à un seul marégraphe, appliqué aux deux sections.

Félix Besançon
