# Guide utilisateur de Garonne numérique

Ce guide explique comment utiliser chaque notebook du parcours. Il grandit avec le projet : une section
par étape, ajoutée quand l'étape est prête.

**Première installation** : suivre d'abord [DEMARRAGE.md](../DEMARRAGE.md), à la racine du dépôt (pas à pas
à partir de zéro : dépôt, fichier `.env`, clés, fichiers Giros, ordre des notebooks). Les sections
« Installation » ci-dessous en sont le résumé.

## Installation

### Récupérer le dépôt

Dans un terminal, depuis le dossier où l'on range ses projets :

```bash
git clone https://github.com/FelixBesancon/Garonne_numerique.git garonne-numerique
cd garonne-numerique
pip install --user -r requirements.txt
```

Pour récupérer une nouvelle version, après fusion d'une branche sur GitHub :

Depuis le dossier du projet :

```bash
git pull
```

### Configurer le fichier `.env`

Le fichier `.env` dit où sont les données et les clés sur votre compte. Il n'est jamais versionné.

```bash
cp .env.exemple .env
```

Puis l'ouvrir et l'adapter. En général, rien à changer :

| Variable | Rôle | Par défaut |
|---|---|---|
| `GARONNE_DONNEES` | le dossier des données du projet (`entrees/` et `exports/`) | `~/data/garonne_numerique` |
| `GARONNE_CLE_VIGIE` | clé d'accès au bucket Vigie | `~/.secrets/vigie-jupyter-storage.json` |
| `GARONNE_GIROS_BRUT`, `GARONNE_SOCLE`, `GARONNE_GEOMETRIE_PARENT` | facultatifs : mettre ces dossiers ailleurs que dans `GARONNE_DONNEES` | dans `entrees/` et `exports/` |
| `GARONNE_JETON_GITLAB` | jeton GitLab (étape 4) | vide |
| `GARONNE_TELEMAC` | installation de TELEMAC | `/usr/local/gpmb/telemac_mascaret` |

⚠️ Une clé ou un jeton ne se range jamais dans le dossier du dépôt, ni ne se colle dans un message.

### Vérifier l'installation

```bash
python -m pytest tests -q
```

Tous les tests doivent passer (certains sont ignorés s'il leur manque une variable d'environnement).

## Principes communs à tous les notebooks

- Les cellules de code sont repliées (cliquer sur la barre à gauche pour les déplier) ; les explications
  sont dépliées.
- On ouvre le notebook, puis *Run → Run All Cells* : la première cellule installe ce qui manque et
  demande, si besoin, de redémarrer le noyau.
- Les notebooks ont tous la même présentation : une introduction (ce que produit le notebook, mode
  d'emploi, sommaire), puis des sections numérotées. **C'est dans le formulaire qu'on lance.**
- Rien n'est écrit sans un **aperçu** et des **contrôles** :

  | Voyant | Sens |
  |---|---|
  | 🟢 | rien à signaler |
  | 🟠 | l'export est possible, mais un point mérite d'être regardé |
  | 🔴 | l'export est refusé tant que le problème n'est pas réglé |

- Chaque export est un dossier qui contient ses données, un `manifeste.json` (d'où il vient, avec
  quels réglages, quels contrôles) et un `rapport.html` (lisible dans n'importe quel navigateur).
  Le notebook affiche un lien vers ce rapport.
- **Format de l'export** (sous le formulaire, au moins une case cochée) : **Dossier** (par défaut, lu par
  les étapes suivantes), **Archive .zip** (un seul fichier à télécharger, rangé à côté du dossier), ou les
  deux. Avec le zip seul, le dossier est supprimé après l'archivage : l'export n'apparaît plus dans les
  notebooks suivants. Un essai TELEMAC (étape 4) garde toujours son dossier, puisqu'il se lance depuis là.
- Les exports sont rangés par étape sous `~/data/garonne_numerique/exports/`. Le notebook `outils/nettoyage` (à venir) permet
  de faire de la place.

## Parcours types

Le parcours est le même pour toutes les études ; ce qui change, ce sont trois choix : le **maillage**
(étape 2), l'**objectif** des forçages (étape 3) et la **sortie** du calcul complet (étape 5).

| Étude | Maillage | Objectif (étape 3) | Essai (étape 4) | Calcul complet (étape 5) |
|---|---|---|---|---|
| Courants au poste pour Tension d'amarres | zone du poste, Standard ou Fin (la souille doit être décrite) | Tension d'amarres : recalage pleines et basses mers avec la forme du SHOM, 24 h au moins, début après la première basse mer observée | obligatoire la première fois | sur le hub, puis envoi |
| Étude libre d'une zone | zone | Étude libre | obligatoire la première fois | hub, ou Lisos au-delà de quelques heures de calcul |
| Estuaire complet | Estuaire complet | Étude libre (l'objectif Tension d'amarres refuse ce maillage) | essai court sur le hub si le temps estimé le permet | dépôt Lisos |
| Même modèle, autre date | maillage existant | selon l'étude | peut être sauté | case « Modèle déjà éprouvé » (notée en orange dans le manifeste) |

**Ce qui fait « le même modèle »** : maillage, forçages, frottement, pas de calcul et nombre de plans.
Ensemble, ils forment l'**empreinte du modèle**, inscrite dans chaque manifeste ; c'est elle qui relie un
calcul complet à son essai. Changer de date, c'est changer de forçages, donc d'empreinte : d'où la case
« Modèle déjà éprouvé » quand on sait que le réglage tient.

**Étude répétée (à l'étude)** : un calcul quotidien comme Gironde XL demanderait de repartir de l'état
de la veille, de recaler chaque jour sur le SHOM et de lancer les calculs à heure fixe. Pas encore
disponible.

## Étape 1 : fond à date (`1_bathymetrie/1_fond_a_date.ipynb`)

Reconstitue le fond de l'estuaire tel qu'on le connaissait à une date, à partir des levés des
hydrographes.

1. *Run → Run All Cells*.
2. Dans le formulaire (section 4), choisir la **date cible** et, si besoin, les réglages. Les valeurs
   par défaut sont celles de NOUVEAU_bathymetrie : socle Giros, levé le plus récent avant la date,
   carrés de 5 m, lissage sur 100 m, méthode `grille_priorite_carre`.
   Les **méthodes d'export** se choisissent en deux temps : une **représentation**, **grille** (moyenne
   par carré, par défaut) ou **points bruts** (les sondages d'origine, jamais modifiés), puis une ou
   plusieurs **exclusions des levés secondaires**, un sous-dossier chacune : **sans exclusion**, **par
   carré** (grille seulement : la famille prioritaire du carré) ou **par emprise** (tout ce qui est dans
   l'emprise d'un levé prioritaire est retiré, par exemple les généraux intercalés entre les lignes du
   chenal). Cases proposées : par carré + par emprise (grille), sans exclusion + par emprise (points bruts). Ordre de priorité : 1. souilles, 2. chenal,
   3. généraux. Le lissage ne touche que les grilles.
3. Cliquer sur **« Calculer l'aperçu »** (une dizaine de secondes). Rien n'est encore écrit. S'affichent :
   les contrôles, les points d'attention (zones sans levé, frontières et recouvrements en alerte) et la
   carte du fond.
4. Si l'aperçu convient, cliquer sur **« Exporter ce fond »**, puis ouvrir le **📊 Tableau de bord**.
5. La section 6 liste tous les fonds déjà exportés, avec leur voyant et leur lien.

**Ce que vérifient les contrôles** : qu'il y a bien des carrés ; que toutes les sources demandées ont
été lues (Vigie sans clé : voyant orange) ; les zones sans levé ou avec un levé postérieur à la date ;
la distance entre carrés sondés voisins ; que les profondeurs restent dans l'ordre de grandeur de
l'estuaire ; les frontières et recouvrements en alerte (décalage possible entre deux levés).

**Pour aller plus loin** : la méthode d'assemblage, les limites connues et les corrections apportées
sont dans [fond_a_date.md](fond_a_date.md). Chaque export contient aussi une page « Comprendre les
paramètres », avec des schémas.

**À ne pas confondre** : `1_bathymetrie/etudes/etude_masquage_generaux.ipynb` est une étude ponctuelle du
réglage de masquage. Elle ne produit pas de fond et ne valide pas un modèle.

### Étape 0 : reconstruire le socle Giros

Une fois à l'installation (puis seulement si Giros a des levés absents de Vigie) : `0_socle/0_socle.ipynb`
(*Run → Run All Cells*, puis trois boutons : « Ranger les téléchargements », « 1. Analyser les fichiers »,
« 2. Construire le socle »). Les archives `.zip` de Giros se déposent telles quelles dans
`entrees/giros_telechargements/`. Si le socle manque, le notebook 1 s'arrête et le rappelle.
Le socle est entièrement reconstruit ; le rapport (contrôles, nouveaux levés, corrections, couverture) s'affiche
dans le notebook. Les choix manuels (zone, date, exclusion d'un fichier) se font
dans `0_socle/corrections_giros.csv`, jamais dans le socle.

## Étape 2 : maillage (`2_maillage/2_maillage.ipynb`)

Construit le maillage TELEMAC d'une zone (un ou plusieurs postes, un tronçon de chenal) à partir d'un
fond exporté à l'étape 1. Il faut avoir renseigné `GARONNE_GEOMETRIE_PARENT` dans le `.env` : c'est
le fichier `girxl_GC_MOR1808tm_93V5.slf` du dépôt Gironde XL 3D, qui donne les rives.

1. *Run → Run All Cells*.
2. Dans le formulaire (section 4), choisir le **fond**, avec sa **méthode d'export** (une ligne par
   méthode ; la grille proposée par le fond vient en tête), et la **zone** : une zone de la bibliothèque
   (par exemple « Ambès, postes 501 à 512 ») ou une zone personnalisée (centre en Lambert-93, cap du
   fleuve vers l'aval, étendue de la zone d'intérêt, marge jusqu'aux sections ouvertes).
3. Cliquer sur **« Valider la zone »** : la carte montre le domaine, les deux sections ouvertes
   (rouge : amont, bleu : aval) et les levés du fond. L'estimation du nombre de nœuds et de la durée
   d'un calcul de 48 h s'affiche, et suit en direct les curseurs de finesse.
4. Choisir un **préréglage** (Économique, Standard, Fin) ou ajuster les curseurs : toucher un curseur passe en mode expert.
5. Cliquer sur **« Mailler (aperçu) »** : le maillage, le fond aux nœuds, sa fiabilité et les contrôles
   s'affichent. Rien n'est encore écrit.
6. Si les contrôles conviennent, **« Exporter ce maillage »**, puis ouvrir le **📊 Rapport**.

**Ce que vérifient les contrôles** : nombre de nœuds et durée de calcul, qualité des triangles, taille
des mailles, sections bien en travers du fleuve, deux frontières liquides (amont et aval), part du fond
qui vient du modèle parent plutôt que des sondages, nœuds découverts à basse mer.

**Pour aller plus loin** : méthode, réglages par défaut et limites dans [maillage.md](maillage.md).
Le fichier `controle_fond.slf` de l'export s'ouvre dans QGIS ou BlueKenue pour voir où le fond est fiable.

## Étape 3 : forçages (`3_forcages/3_forcages.ipynb`)

Prépare la cote et les courants à imposer aux deux sections ouvertes du maillage pendant la période
étudiée, à partir de Gironde XL recalé sur le marégraphe du SHOM le plus proche. Il faut avoir déposé
une **simulation de Gironde XL qui couvre la période** (fichiers 2D et 3D) dans
`~/data/garonne_numerique/entrees/gironde_xl/simulations/` : voir `DEMARRAGE.md`, étape 7.

1. *Run → Run All Cells* : la préparation liste les simulations déposées et la période fiable de chacune.
2. Dans le formulaire (section 4), choisir d'abord l'**objectif** : « Étude libre », ou « Tension
   d'amarres » si les résultats doivent y être envoyés. Ce dernier fixe les choix dont Tension d'amarres a
   besoin (recalage pleines et basses mers avec la forme du SHOM, période de 24 h au moins qui commence
   après la première basse mer observée, maillage de zone) ; il ne fixe pas le choix entre le hub et
   Lisos, qui se fait à l'étape 5. Puis le **maillage**, la **simulation**, le **début** de la période
   d'intérêt (jour et heure, en UTC) et sa **durée**.
3. Garder le recalage par défaut (pleines et basses mers séparées, au marégraphe le plus proche). Pour une
   période sans observation SHOM (prévision), cocher **« Saisir les écarts »** : au Marquis, les valeurs
   du 09/09/2026 sont proposées.
4. Cliquer sur **« Calculer l'aperçu »** : contrôles, niveaux au marégraphe (Gironde XL brut, recalé,
   SHOM) et débits aux sections s'affichent. Rien n'est écrit.
4bis. **Vent et pression** : garder la source **Open-Meteo** et la finesse **grille 2,5 km** (par défaut : une dizaine de points sur un tronçon) ; « 1 point » donne un vent uniforme ; « Gironde XL » reprend le vent de la simulation (un point pour tout l'estuaire) ; « Sans vent » pour un calcul sans vent.
5. Si les contrôles conviennent, **« Exporter ces forçages »**, puis ouvrir le **📊 Rapport**.

**Ce que vérifient les contrôles** : la simulation couvre la période, le recalage a trouvé assez de
pleines et basses mers, l'écart restant au SHOM, les vitesses imposées, les débits aux sections.

**Pour aller plus loin** : méthode, recalage, et pourquoi Gironde XL est indispensable (et comment il
s'alimente lui-même) dans [forcages.md](forcages.md).

## Étape 4 : essai (`4_essai/4_essai.ipynb`)

Assemble un maillage et des forçages faits pour lui en un modèle TELEMAC-3D, le fait tourner sur une courte
durée, puis le compare aux marégraphes du SHOM.

1. *Run → Run All Cells*.
2. Dans le formulaire (section 4), choisir le **maillage** et les **forçages**. Garder le frottement et le
   pas de calcul proposés ; régler le **pas des sorties** (10 min par défaut). La **durée de l'essai** est
   proposée pour couvrir la chauffe, puis la première pleine mer et la première basse mer de la période
   (plus 2 h) ; on peut l'allonger. Le temps de calcul estimé s'affiche dessous.
3. **« 1. Préparer l'essai »** : contrôles et fichier de calcul. Rien n'est écrit.
4. **« 2. Lancer l'essai »** : le dossier est écrit, le calcul part sur le hub ; une barre d'avancement se
   met à jour toute seule, et le calcul continue si le notebook est fermé. En cas d'erreur de TELEMAC, le
   calcul est arrêté et le dossier supprimé (journal gardé dans `exports/4_essai/echecs/`).
5. À la fin du calcul, section 5 : **« ↻ Actualiser »**, choisir l'essai, **« Calculer la validation »**,
   puis **« Exporter cette validation »**. L'essai est alors **allégé** : on ne garde que son rapport, son
   manifeste, son fichier de calcul et son journal.

**Le verdict** : 🟢 favorable (tous les seuils respectés), 🟠 à revoir (le rapport dit lequel est dépassé,
ou qu'il manque une pleine ou une basse mer), ⚪ non évaluable (pas d'observation SHOM). Les indicateurs
(biais, RMSE, corrélation, écarts aux pleines et basses mers) sont expliqués dans le notebook, au-dessus
du formulaire de validation, et dans [validation.md](validation.md). Un verdict
favorable ouvre le calcul complet du **même modèle** à l'étape 5.

**Pour aller plus loin** : [modelisation.md](modelisation.md) et [validation.md](validation.md).

## Étape 5 : modélisation (`5_modelisation/5_modelisation.ipynb`)

Le calcul complet d'un modèle essayé à l'étape 4, puis sa validation et, si besoin, l'envoi vers Tension
d'amarres.

1. *Run → Run All Cells*.
2. Choisir le **maillage**, les **forçages**, et **le même frottement et le même pas de calcul que
   l'essai**. Le voyant « Essai validé » dit si ce modèle a un essai validé : 🟢 favorable, 🟠 à revoir,
   🔴 aucun. Sans essai, on peut cocher **« Modèle déjà éprouvé : calculer sans essai validé »** (par
   exemple, le même modèle sur les mêmes données qu'un calcul passé) ; c'est noté en orange dans les
   contrôles et dans le manifeste.
3. **« 1. Préparer le modèle »**, puis **« Lancer le calcul complet »** (sur le hub, avec la barre
   d'avancement) ou **« Préparer le dépôt Lisos »** (archive .zip cochée d'office, pour la télécharger ;
   les commandes GitLab sont dans le rapport).
4. À la fin d'un calcul sur le hub, section 5 : **« ↻ Actualiser »**, choisir le calcul, **« Calculer la
   validation »**, **« Exporter cette validation »**, puis, pour des forçages faits avec l'objectif
   « Tension d'amarres » (🎯), **« Envoyer vers Tension d'amarres »**.

**Pour aller plus loin** : [modelisation.md](modelisation.md), [validation.md](validation.md),
[echanges.md](echanges.md).

Félix Besançon
