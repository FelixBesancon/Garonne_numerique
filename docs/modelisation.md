# Étapes 4 et 5 : essai et modélisation

Deux notebooks assemblent un **maillage** (étape 2) et des **forçages** faits pour ce maillage (étape 3) en
un modèle **TELEMAC-3D** :

- `4_essai/4_essai.ipynb` : un **essai** court sur le hub, puis sa validation contre le SHOM ;
- `5_modelisation/5_modelisation.ipynb` : le **calcul complet** du même modèle, sur le hub ou en dépôt
  Lisos, puis sa validation et l'envoi vers Tension d'amarres.

L'étape 6 (à venir) refera le calcul avec un navire à quai.

## Trois sorties

| | Essai (étape 4) | Calcul complet sur le hub (étape 5) | Dépôt Lisos (étape 5) |
|---|---|---|---|
| Dossier | `exports/4_essai/essais/` | `exports/5_modelisation/calculs/` | `exports/5_modelisation/lisos/` |
| Durée simulée | la chauffe, puis jusqu'à 2 h après la première pleine mer **et** la première basse mer de la période (réglable vers le haut) | toute la période des forçages | toute la période |
| En plus du modèle | `lancer.sh` (environnement TELEMAC du hub, 4 cœurs, en arrière-plan) | `lancer.sh` | `lisos.json`, `.lisos.toml`, `README.md` ; archive .zip cochée d'office |
| Après la validation | **allégé** : ne garde que `manifeste.json`, `rapport.html`, `calcul.log` et le fichier de calcul | gardé en entier (résultats envoyés à Tension d'amarres) | (calcul fait ailleurs) |

**Pourquoi une pleine et une basse mer dans l'essai** : la validation juge le modèle à chaque pleine et
basse mer ; sans l'une des deux, son verdict reste « à revoir ». La durée proposée vient des heures de
marée des forçages (`duree_essai_court`, d'après les étales enregistrées dans leur manifeste). À Ambès,
11 h simulées prennent environ 7 min sur 4 cœurs.

**Pourquoi un essai avant le calcul complet** : il vérifie en quelques minutes que le modèle tourne et
reproduit la marée. Le calcul complet (voyant « Essai validé ») est vert si un essai du **même modèle** a un
verdict favorable, orange s'il est « à revoir », et **bloqué** sinon. La case **« Modèle déjà éprouvé :
calculer sans essai validé »** lève le blocage (le voyant reste orange, et `sans_essai` est noté dans le
manifeste) : utile quand on refait un calcul déjà éprouvé, aux mêmes endroits et sur les mêmes données.

Le modèle de chaque sortie contient : le fichier de calcul `t3d_<zone>.cas`, `geometrie.slf` et
`conditions.cli` (copiés du maillage), `bord.slf` (copié des forçages), `user_fortran/user_mesh_transf.f`
(répartition des plans), `manifeste.json` et `rapport.html`.

## Le fichier de calcul

Il est tiré du gabarit `gabarits/t3d.cas`, qui reprend **tous** les mots-clés du modèle Ambès v3.1 (même
liste, mêmes valeurs numériques). Seules changent les valeurs propres à chaque modèle, lues dans les
manifestes :

| Mot-clé | D'où vient la valeur |
|---|---|
| `ORIGINAL DATE OF TIME`, `ORIGINAL HOUR OF TIME` | départ des forçages (étale avant la période d'intérêt) |
| `TIME STEP` | proposé par le maillage (modifiable) |
| `NUMBER OF TIME STEPS` | durée simulée / pas de temps |
| `GRAPHIC PRINTOUT PERIOD` | une sortie toutes les 10 min par défaut, réglable (curseur « Pas des sorties », de 1 à 60 min) |
| `NUMBER OF HORIZONTAL LEVELS` | couches du maillage |
| `INITIAL ELEVATION` | cote moyenne des sections au départ (forçages) |
| `PRESCRIBED ELEVATIONS`, `OPTION FOR LIQUID BOUNDARIES` | une valeur par section ouverte |
| `FRICTION COEFFICIENT FOR THE BOTTOM` | ks en mm (7 mm par défaut, comme v3.1 ; Gironde XL : ks par zones, de 0,01 à 73 mm) |
| `CORIOLIS COEFFICIENT` | 2 Ω sin(latitude) au centre de la zone |
| `WIND`, `AIR PRESSURE`, `ASCII ATMOSPHERIC DATA FILE` ou `BINARY ATMOSPHERIC DATA FILE` | `meteo.dat` (un point, Open-Meteo ou Gironde XL) : mêmes réglages que Gironde XL ; `meteo.slf` (grille Open-Meteo) : fichier binaire, `OPTION FOR WIND = 3` ; sinon sans vent |

Le fichier est écrit **sans accents** : Lisos le relit, et TELEMAC n'aime pas les caractères spéciaux.

## Les contrôles

| Contrôle | Bloquant si |
|---|---|
| Forçages faits pour ce maillage | les forçages viennent d'un autre maillage |
| Fichier de bord | ses nœuds ne sont pas ceux des sections du `.cli`, il n'a pas autant de plans que le maillage, sa date ne correspond pas au départ, ou il ne couvre pas la durée simulée |
| Pas de temps et durée | (attention si le pas dépasse 1,5 fois celui proposé) ; donne la durée de calcul estimée |
| Chauffe | (attention sous 30 min) |
| Caractères du fichier de calcul | (attention si un caractère non ASCII reste) |
| Mots-clés | un mot-clé est absent du dictionnaire de TELEMAC-3D installé (`GARONNE_TELEMAC`, sur le hub) |
| Essai validé (étape 5) | aucun essai du même modèle n'a de validation exportée, et « Modèle déjà éprouvé » n'est pas cochée (orange si la validation est « à revoir » ou si la case est cochée) |

## L'empreinte du modèle

Un essai, un calcul complet et un dépôt Lisos faits avec les mêmes maillage, forçages, frottement, pas de
temps et couches ont la même **empreinte du modèle** (dans le manifeste et le rapport). C'est elle qui
relie le calcul complet de l'étape 5 à l'essai validé de l'étape 4. La durée et le pas des sorties n'entrent
pas dans l'empreinte, puisque l'essai sert justement à valider le modèle complet.

## Lancer et suivre un calcul (essai ou complet)

Les boutons « 2. Lancer l'essai » et « Lancer le calcul complet » exécutent `lancer.sh`, qui charge l'environnement TELEMAC du hub (configuration
`gfortranHPC`) et lance `telemac3d.py --ncsize 4` en arrière-plan. Le calcul **continue** si le notebook
ou le navigateur est fermé. L'avancement se lit dans `calcul.log` : il s'affiche tout seul sous les boutons
(mis à jour toutes les 30 s), dans la liste en bas du notebook, ou par `tail -f calcul.log` dans un terminal.

Un calcul est **en erreur** seulement si son calcul ne tourne plus sans avoir écrit sa fin normale
(`CORRECT END OF RUN`), ou si le script Python de TELEMAC a planté (`Traceback`). Les mots « ERROR » ou
« ARRET » seuls ne suffisent pas : la compilation du Fortran en écrit sans qu'il y ait d'erreur. En cas
d'erreur, le notebook arrête tous les processus du calcul (`lancer.sh` les lance dans un groupe à part,
`setsid`), garde une copie de `calcul.log` dans `exports/4_essai/echecs/` (ou `5_modelisation/echecs/`) et supprime
le dossier du calcul (`chaine.nettoyer_echec`).

## Pousser un dépôt sur Lisos

Les commandes sont dans le rapport du dépôt : copier le dossier dans le clone du dépôt GitLab de l'étude,
retirer `manifeste.json` et `rapport.html` (propres à Garonne numérique), `git add`, `git commit`,
`git push`. Sur Lisos : réglage « Steering File » = le nom du fichier de calcul, puis « Run Job ». Les
résultats (`r2d_…`, `r3d_…`) sont ceux listés dans `.lisos.toml`.

## Limites

- Hydrodynamique seule : pas de sédiments (GAIA) ni de qualité d'eau (WAQTEL).
- Le navire à quai (pression sous la coque, version non hydrostatique) viendra avec l'étape 6.

Félix Besançon
