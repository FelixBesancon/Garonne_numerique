# Étape 4 : modélisation

Le notebook `4_modelisation/4_modelisation.ipynb` assemble un **maillage** (étape 2) et des **forçages**
faits pour ce maillage (étape 3) en un modèle **TELEMAC-3D** prêt à calculer. Il ne calcule rien
lui-même : il écrit le dossier du modèle et, pour un essai, lance le calcul sur le hub.

## Deux sorties

| | Essai sur le hub | Dépôt Lisos |
|---|---|---|
| Dossier | `exports/4_modelisation/essais/` | `exports/4_modelisation/lisos/` |
| Durée simulée | **courte (9 h)** par défaut, ou toute la période des forçages | toujours toute la période |
| En plus du modèle | `lancer.sh` (environnement TELEMAC du hub, 4 cœurs, en arrière-plan) | `lisos.json`, `.lisos.toml`, `README.md` |
| Suite | « Lancer l'essai », « Suivre l'essai », puis `5_validation` | pousser sur le dépôt GitLab de l'étude, puis « Run Job » sur Lisos |

L'essai court de 9 h passe la première basse mer : c'est le moment où un modèle mal réglé décroche
(bancs découvrants, vitesses de jusant). À Ambès, il dure environ 20 min sur 4 cœurs, comme l'essai du
modèle v3.1.

Le modèle de chaque sortie contient : le fichier de calcul `t3d_<zone>.cas`, `geometrie.slf` et
`conditions.cli` (copiés du maillage), `bord.slf` (copié des forçages), `user_fortran/user_mesh_transf.f`
(répartition des plans), `manifeste.json` et `rapport.html`.

## Le fichier de calcul

Il est tiré du gabarit `gabarits/t3d.cas`, qui reprend **tous** les mots-clés du modèle Ambès v3.1 (même
liste, mêmes valeurs numériques). Seules changent les valeurs propres à chaque modèle, lues dans les
manifestes :

| Mot-clé | D'où vient la valeur |
|---|---|
| `ORIGINAL DATE OF TIME`, `ORIGINAL HOUR OF TIME` | départ des forçages (pleine mer avant la période d'intérêt) |
| `TIME STEP` | proposé par le maillage (modifiable) |
| `NUMBER OF TIME STEPS` | durée simulée / pas de temps |
| `GRAPHIC PRINTOUT PERIOD` | une sortie toutes les 10 min |
| `NUMBER OF HORIZONTAL LEVELS` | couches du maillage |
| `INITIAL ELEVATION` | cote moyenne des sections au départ (forçages) |
| `PRESCRIBED ELEVATIONS`, `OPTION FOR LIQUID BOUNDARIES` | une valeur par section ouverte |
| `FRICTION COEFFICIENT FOR THE BOTTOM` | ks en mm (7 mm par défaut, comme v3.1 ; Gironde XL : ks par zones, de 0,01 à 73 mm) |
| `CORIOLIS COEFFICIENT` | 2 Ω sin(latitude) au centre de la zone |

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
| Essai validé (dépôt Lisos) | jamais : **orange** tant qu'aucun essai identique n'a été validé à l'étape 5 |

## L'empreinte du modèle

Un essai et un dépôt Lisos faits avec les mêmes maillage, forçages, frottement, pas de temps et couches
ont la même **empreinte du modèle** (dans le manifeste et le rapport). C'est elle qui permet à l'étape 5
de dire qu'un dépôt Lisos correspond à un essai déjà validé : le voyant du dépôt passe alors au vert. La
durée n'entre pas dans l'empreinte, puisque l'essai court sert justement à valider le modèle complet.

## Lancer et suivre un essai

Le bouton « Lancer l'essai » exécute `lancer.sh`, qui charge l'environnement TELEMAC du hub (configuration
`gfortranHPC`) et lance `telemac3d.py --ncsize 4` en arrière-plan. Le calcul **continue** si le notebook
ou le navigateur est fermé. L'avancement se lit dans `calcul.log` : bouton « Suivre l'essai », section 6
du notebook, ou `tail -f calcul.log` dans un terminal.

## Pousser un dépôt sur Lisos

Les commandes sont dans le rapport du dépôt : copier le dossier dans le clone du dépôt GitLab de l'étude,
retirer `manifeste.json` et `rapport.html` (propres à Garonne numérique), `git add`, `git commit`,
`git push`. Sur Lisos : réglage « Steering File » = le nom du fichier de calcul, puis « Run Job ». Les
résultats (`r2d_…`, `r3d_…`) sont ceux listés dans `.lisos.toml`.

## Limites

- Hydrodynamique seule : pas de sédiments (GAIA), de qualité d'eau (WAQTEL) ni de vent.
- Le navire à quai (pression sous la coque, version non hydrostatique) viendra avec `4.1_modelisation_navire`.

Félix Besançon
