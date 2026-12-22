# Démarrer avec Garonne numérique, pas à pas

Ce guide part de zéro : un compte sur le JupyterHub du Port, et rien d'autre. Il dit quoi installer,
où ranger chaque fichier, et quels notebooks lancer dans quel ordre. Il ne détaille pas les réglages
des notebooks : pour cela, voir [docs/guide_utilisateur.md](docs/guide_utilisateur.md).

Compter environ une heure la première fois (surtout le téléchargement des levés Giros). Les fois
suivantes, on ouvre directement le notebook de l'étape voulue.

**Sommaire**
1. [Ce qu'il faut avant de commencer](#1-ce-quil-faut-avant-de-commencer)
2. [Récupérer et installer le projet](#2-récupérer-et-installer-le-projet)
3. [Créer le fichier `.env`](#3-créer-le-fichier-env)
4. [Ranger la clé Vigie](#4-ranger-la-clé-vigie)
5. [Ranger les fichiers Giros et construire le socle](#5-ranger-les-fichiers-giros-et-construire-le-socle)
6. [Récupérer la géométrie de Gironde XL](#6-récupérer-la-géométrie-de-gironde-xl)
7. [Déposer une simulation de Gironde XL](#7-déposer-une-simulation-de-gironde-xl)
8. [Le parcours : quels notebooks, dans quel ordre](#8-le-parcours--quels-notebooks-dans-quel-ordre)
9. [Où sont les résultats, et comment faire de la place](#9-où-sont-les-résultats-et-comment-faire-de-la-place)
10. [Mettre à jour le projet](#10-mettre-à-jour-le-projet)
11. [Si ça ne marche pas](#11-si-ça-ne-marche-pas)

---

## 1. Ce qu'il faut avant de commencer

| Quoi | Où le trouver | Pour quelle étape |
|---|---|---|
| Un compte sur le JupyterHub du Port | service informatique | toutes |
| Un accès à la plateforme Giros (SFTPGo) | Fabrice | étape 0 (socle des levés) |
| La **clé Vigie** (un fichier `.json`) | Fabrice | étape 1, seulement pour utiliser les levés Vigie |
| Le dépôt **Gironde XL 3D** (ou au moins son fichier `girxl_GC_MOR1808tm_93V5.slf`) | Fabrice, GitLab du Port | étape 2 (maillage) |
| Une **simulation de Gironde XL** qui couvre la période étudiée (fichiers `gir2d…` et `gir3d…`) | équipe JNDF, via Fabrice | étape 3 (forçages) |

La clé Vigie est facultative : sans elle, on travaille avec les levés Giros seuls.

**Ouvrir un terminal sur le JupyterHub** : menu *File → New → Terminal*. Les commandes de ce guide se
copient dans ce terminal, une ligne après l'autre, puis *Entrée*.

## 2. Récupérer et installer le projet

Dans le terminal, aller dans le dossier où vous rangez vos projets (`cd chemin/du/dossier`), puis :

```bash
git clone https://github.com/FelixBesancon/Garonne_numerique.git garonne-numerique
cd garonne-numerique
pip install --user -r requirements.txt
```

Le projet est alors dans le sous-dossier `garonne-numerique`. Dans la suite, « le dossier du projet »
désigne ce dossier (par exemple `~/scripts-jupyter/garonne-numerique`).

La dernière commande installe les bibliothèques Python du projet (quelques minutes). Si elle affiche
des avertissements en jaune, ce n'est pas grave ; une ligne rouge `ERROR` l'est.

Vérification :

```bash
python -m pytest tests -q
```

La dernière ligne doit dire `passed` (et éventuellement `skipped`), sans `failed`.

## 3. Créer le fichier `.env`

Le fichier `.env` dit au projet où sont les données et les clés **sur votre compte**. Il reste sur votre
compte : il n'est jamais envoyé sur GitHub ni GitLab.

Dans le terminal, depuis le dossier du projet :

```bash
cp .env.exemple .env
```

Pour l'ouvrir : le navigateur de fichiers de Jupyter cache les fichiers qui commencent par un point.
Utiliser le menu *File → Open from Path…* et taper le chemin du fichier depuis votre dossier personnel,
par exemple `scripts-jupyter/garonne-numerique/.env`.

Les valeurs par défaut conviennent si vous rangez tout aux emplacements de ce guide. En général, il n'y
a **rien à changer** :

| Ligne | Rôle |
|---|---|
| `GARONNE_DONNEES=~/data/garonne_numerique` | le dossier de toutes les données du projet (voir ci-dessous) |
| `GARONNE_CLE_VIGIE=~/.secrets/vigie-jupyter-storage.json` | où est la clé Vigie (étape 4) |

Les autres lignes, en commentaire (`#`), ne servent que pour mettre un dossier ailleurs.

**Le dossier des données** a deux parties : ce qu'on y **dépose** (`entrees/`) et ce que produisent les
notebooks (`exports/`). Les étapes suivantes de ce guide disent quoi déposer où.

```
~/data/garonne_numerique/
├── entrees/                   ce qu'on dépose (ou que le projet télécharge)
│   ├── giros_telechargements/ les .zip téléchargés de Giros, à ranger (étape 5)
│   ├── giros/                 les fichiers .xyz de Giros, rangés par le notebook 0 (étape 5)
│   ├── gironde_xl/
│   │   └── simulations/       les simulations de Gironde XL de chaque période (étape 7)
│   └── shom/                  observations SHOM téléchargées par le notebook 3 (rien à faire)
└── exports/                   ce que produisent les notebooks, un dossier par étape
    ├── 0_socle/  1_bathymetrie/  2_maillage/  3_forcages/  4_essai/  5_modelisation/
```

Pour créer tous ces dossiers d'un coup (sinon, les notebooks les créent eux-mêmes) :

```bash
mkdir -p ~/data/garonne_numerique/entrees/{giros,giros_telechargements,gironde_xl/simulations,shom}
mkdir -p ~/data/garonne_numerique/exports
```

Enregistrer (*Ctrl + S*), puis fermer l'onglet.

## 4. Ranger la clé Vigie

*Facultatif : seulement pour utiliser les levés Vigie en plus des levés Giros.*

1. Demander la clé à Fabrice (fichier `vigie-jupyter-storage.json`).
2. La déposer dans votre dossier personnel du JupyterHub : dans le navigateur de fichiers, revenir à la
   racine (icône du dossier), puis bouton *Upload* (flèche vers le haut).
3. La ranger dans un dossier caché, lisible par vous seul. Dans le terminal :

   ```bash
   mkdir -p ~/.secrets
   mv ~/vigie-jupyter-storage.json ~/.secrets/
   chmod 600 ~/.secrets/vigie-jupyter-storage.json
   ```

⚠️ La clé donne accès aux données de production. Ne jamais la ranger dans le dossier du projet, ne
jamais la coller dans un message, un mail ou une conversation, ne jamais la mettre sur GitHub ou GitLab.

Vérification : le notebook `1_bathymetrie/1_fond_a_date` affiche « Clé Vigie : ✓ » à la préparation.

## 5. Ranger les fichiers Giros et construire le socle

Le **socle Giros de bathymétrie** rassemble tous les levés des hydrographes (chenal, souilles, généraux, depuis 2022)
dans un format rapide à lire. **Il est obligatoire** : on le construit une fois, à l'installation, avec tout
l'historique de Giros, et l'étape 1 s'arrête tant qu'il manque. Les levés suivants arrivent par **Vigie**, que
l'étape 1 lit directement. On ne le refait que si de nouveaux levés apparaissent sur Giros sans passer par Vigie, ou si
l'on change une correction.

1. **Télécharger** sur Giros (SFTPGo) **un dossier à la fois** : cocher un dossier (`2022`, …, `2026`,
   `GENERAUX`, `QUAIS`, `ZONE TERMINAL VERDON`), cliquer sur **Download Zip** (en haut à gauche de la liste),
   puis passer au suivant. Tout d'un coup fait une archive trop lourde.

   <a href="docs/images/giros_telechargement.png"><img src="docs/images/giros_telechargement.png" width="700" alt="Capture 1 : Giros, Download Zip"></a>

2. **Ouvrir** dans JupyterLab le dossier `data/garonne_numerique/entrees/giros_telechargements/` (créé à l'étape 3, sinon par le notebook),
   et **y glisser** les `.zip` tels quels, sans les ouvrir ni les renommer.

   <a href="docs/images/giros_dossier_depot.png"><img src="docs/images/giros_dossier_depot.png" width="300" alt="Capture 2 : le dossier de dépôt"></a>
   <a href="docs/images/giros_glisser_zip.png"><img src="docs/images/giros_glisser_zip.png" width="300" alt="Capture 3 : glisser le zip"></a>

3. **Ouvrir `0_socle/0_socle.ipynb`**, *Run → Run All Cells*, puis, dans l'ordre :
   - **« Ranger les téléchargements »** : le bilan dit ce qui a été déposé, ce qui a été rangé dans
     `entrees/giros/` et ce qui est à regarder (un fichier déjà présent n'est jamais écrasé ; les dossiers de Giros
     qui manquent encore sont signalés) ;
   - parcourir la section 4, qui explique chaque choix fait sur les fichiers (un clic par genre de choix) ;
   - **« 1. Analyser les fichiers »** : rien n'est écrit, il dit ce qui sera gardé ou exclu et pourquoi ;
   - **« 2. Construire le socle »** : le socle est écrit dans `~/data/garonne_numerique/exports/0_socle/`, avec
     son rapport (bilan affiché dans le notebook). Compter quelques minutes.

On ne modifie jamais le socle ni les fichiers téléchargés à la main. Pour corriger une zone, une date ou
écarter un fichier, on écrit une ligne dans `0_socle/corrections_giros.csv` (avec le motif) : l'analyse
propose une ligne toute prête pour chaque fichier qu'elle ne sait pas ranger.

## 6. La géométrie de Gironde XL : rien à faire

*Utilisée par l'étape 2 (maillage).* Le maillage reprend les rives du modèle Gironde XL 3D : son fichier de géométrie
`girxl_GC_MOR1808tm_93V5.slf` et, pour la zone « Estuaire complet », ses frontières ouvertes `girgc93.cli`. Les deux sont
**versionnés dans le dépôt**, dans `referentiels/gironde_xl/` : le `git clone` (ou le `git pull`) les apporte.

Ils ne changent pas d'une date à l'autre (à ne pas confondre avec les **simulations** de l'étape 7, qui changent à
chaque période). D'où ils viennent et comment les mettre à jour : `referentiels/gironde_xl/README.md`.

## 7. Déposer une simulation de Gironde XL

*Nécessaire pour l'étape 3 (forçages).* Notre modèle ne couvre qu'un morceau du fleuve : à ses deux
limites, il faut lui donner à chaque instant le niveau et les courants, et c'est la simulation de
Gironde XL **de la même période** qui les fournit. Les marégraphes du SHOM servent ensuite à la corriger,
mais ne peuvent pas la remplacer (ils ne donnent pas les courants). Explications : `docs/forcages.md`.

**Quelle date ?** Gironde XL tourne **chaque jour** sur Lisos. Le calcul « forcage - AAAA-MM-JJ » couvre 3 jours à
partir du jour J à 0 h (UTC), mais ses 5 premières heures ne sont pas fiables. Pour étudier le 09/09 à partir de 6 h,
celui du 09/09 suffit ; pour le 09/09 avant 6 h, prendre celui du 08/09.

1. **Ouvrir l'étude Gironde XL 3D sur Lisos** :
   [lisos-fleuve.jumeaux-numeriques.fr, étude Gironde XL 3D](https://lisos-fleuve.jumeaux-numeriques.fr/studies/fd3ef491-2797-40ef-aefa-eb716f6118b1)
   (compte Lisos nécessaire). L'onglet **History** liste un calcul par jour ; **More…** en bas affiche les plus anciens.

   <a href="docs/images/lisos_historique.png"><img src="docs/images/lisos_historique.png" width="600" alt="Lisos : l'historique des calculs de Gironde XL"></a>

2. **Cliquer sur le calcul du jour voulu** (« forcage - AAAA-MM-JJ », statut *passed*), puis sur l'onglet **Results**.
   Sous **Downloads**, télécharger les **deux** fichiers : `RESULT-gir2d…_AAAAMMJJ_3j.slf` (environ 150 Mo) et
   `RESULT-gir3d…_AAAAMMJJ_3j.slf`. Ils arrivent dans le dossier *Téléchargements* de l'ordinateur.

   <a href="docs/images/lisos_resultats.png"><img src="docs/images/lisos_resultats.png" width="600" alt="Lisos : les deux fichiers à télécharger"></a>

3. **Les déposer** dans JupyterLab, tels quels (sans les renommer), dans
   `data/garonne_numerique/entrees/gironde_xl/simulations/` : ouvrir ce dossier dans le navigateur de fichiers, puis y
   glisser les deux fichiers depuis *Téléchargements* (ou bouton *Upload*, flèche vers le haut). Compter quelques
   minutes pour le 2D.

   <a href="docs/images/simulations_glisser.png"><img src="docs/images/simulations_glisser.png" width="350" alt="Les deux fichiers glissés dans simulations"></a>

Le notebook `3_forcages` liste les simulations déposées, avec la période que chacune couvre, et dit s'il en manque une.

## 8. Le parcours : quels notebooks, dans quel ordre

Les dossiers du projet sont numérotés dans l'ordre du parcours. Chaque notebook s'utilise de la même
façon :

1. l'ouvrir (double clic dans le navigateur de fichiers) ;
2. *Run → Run All Cells* ;
3. si la première cellule installe des bibliothèques, elle demande de **redémarrer le noyau**
   (*Kernel → Restart Kernel*) : le faire, puis refaire *Run All Cells* ;
4. descendre jusqu'au **formulaire** (section 4), choisir les réglages, cliquer sur les boutons dans
   l'ordre : aperçu, puis export ;
5. ouvrir le **rapport** avec le lien qui s'affiche.

Les **cellules de code sont repliées** (une ligne grise « … ») : les explications restent lisibles, et le
code s'exécute quand même. Pour le voir, cliquer sur la barre bleue à gauche de la cellule.

| Ordre | Notebook | Quand | Ce qu'on obtient |
|---|---|---|---|
| 0 | `0_socle/0_socle.ipynb` | une fois à l'installation (puis seulement si Giros a des levés absents de Vigie) | le socle des levés |
| 1 | `1_bathymetrie/1_fond_a_date.ipynb` | pour chaque date étudiée | le fond de l'estuaire à cette date (fichier `.xyz`) |
| 2 | `2_maillage/2_maillage.ipynb` | pour chaque zone étudiée | le maillage TELEMAC de la zone, avec le fond |
| 3 | `3_forcages/3_forcages.ipynb` | pour chaque période étudiée | la marée et les courants aux limites, recalés sur le SHOM |
| 4 | `4_essai/4_essai.ipynb` | pour chaque nouveau modèle | un essai court sur le hub, comparé aux marégraphes du SHOM, avec un verdict |
| 5 | `5_modelisation/5_modelisation.ipynb` | après un essai validé | le calcul complet (sur le hub ou en dépôt Lisos), sa validation, et l'envoi vers Tension d'amarres |

Chaque notebook se termine par une cellule **« Et ensuite ? »** qui dit comment vérifier le résultat et
quel notebook ouvrir après. S'il manque quelque chose (socle, clé, géométrie, fond…), le notebook
s'arrête dès la préparation avec un message qui dit quoi faire.

### Quel parcours pour quelle étude ?

Tout part du même parcours ; seuls quelques choix changent selon le but. Repérer son cas, puis suivre
la ligne.

| Mon but | Étape 2 : maillage | Étape 3 : objectif des forçages | Étape 4 | Étape 5 |
|---|---|---|---|---|
| **Courants au poste pour Tension d'amarres** | la zone du poste (ex. Ambès), préréglage Standard ou Fin | **Tension d'amarres** (24 h au moins) | essai, puis validation | calcul complet **sur le hub**, validation, puis **« Envoyer vers Tension d'amarres »** |
| **Étude libre d'une zone** (un tronçon, un chenal) | la zone | Étude libre | essai, puis validation | calcul complet sur le hub, ou dépôt Lisos si c'est long |
| **Estuaire complet** | Estuaire complet | Étude libre | essai court, puis validation | **dépôt Lisos** (trop lourd pour le hub) |
| **Refaire un calcul déjà éprouvé** (même zone, mêmes réglages, autre date) | maillage existant | selon le but | *peut être sauté* | cocher **« Modèle déjà éprouvé »** |

Une **étude qui se répète chaque jour** (comme Gironde XL) n'est pas encore possible : elle est à
l'étude.

**Exemple pas à pas : les courants au poste 511 pour Tension d'amarres**

1. `2_maillage` : zone « Ambès, postes 501 à 512 », exporter (une seule fois : le maillage resservira).
2. `3_forcages` : objectif **Tension d'amarres**, le maillage d'Ambès, la simulation de Gironde XL
   de la date, la période (début, durée), puis « Calculer l'aperçu » et « Exporter ces forçages ».
3. `4_essai` : les mêmes maillage et forçages, « 1. Préparer l'essai », « 2. Lancer l'essai »
   (environ 20 min à Ambès ; la barre avance seule). À la fin, section 5 : « ↻ Actualiser »,
   « Calculer la validation », « Exporter cette validation ».
4. Si le verdict est 🟢 (ou 🟠 après lecture du rapport) : `5_modelisation`, **les mêmes** maillage,
   forçages, frottement et pas de calcul (le voyant « Essai validé » doit être vert ou orange),
   « 1. Préparer le modèle », « Lancer le calcul complet ».
5. À la fin, section 5 de `5_modelisation` : validation, export, puis **« Envoyer vers Tension
   d'amarres »**. Les fichiers vont dans `~/data/echanges/simulations/`, où Tension d'amarres les lit
   ([docs/echanges.md](docs/echanges.md)).

**Lire un verdict de validation** : 🟢 le modèle colle au marégraphe ; 🟠 un seuil est dépassé (le
rapport dit lequel : souvent un retard du début du flot, juste après la basse mer) ; ⚪ pas
d'observation à comparer. Un 🟠 n'empêche pas le calcul complet : il demande de regarder les courbes
avant.

Les notebooks du dossier `1_bathymetrie/etudes/` sont des **études ponctuelles** d'un réglage : ils ne
font pas partie du parcours.

## 9. Où sont les résultats, et comment faire de la place

Tous les résultats sont rangés hors du projet, dans `~/data/garonne_numerique/exports/`, un dossier par
étape :

```
~/data/garonne_numerique/exports/
├── 0_socle/          le socle des levés (reconstruit en entier à chaque fois)
├── 1_bathymetrie/    un dossier par fond (date, sources, identifiant)
├── 2_maillage/       un dossier par maillage (zone, préréglage, identifiant)
├── 3_forcages/       un dossier par forçage (zone, date, identifiant)
├── 4_essai/          essais/ (allégés après validation) et validations/ (rapport.html unique, verdict)
└── 5_modelisation/   calculs/ (calculs complets sur le hub, avec leurs résultats), lisos/ (dépôts)
                      et validations/
```

Dans chaque dossier de résultat :
- `rapport.html` : **le fichier à ouvrir en premier**. Depuis le notebook, cliquer sur le lien. Depuis le
  navigateur de fichiers, clic droit sur le fichier, puis *Open in New Browser Tab* (un double clic
  l'ouvre en texte).
- `manifeste.json` : d'où vient le résultat et avec quels réglages (lu par l'étape suivante).
- les données (`.xyz`, `.slf`…).

Pour **récupérer un export sur son ordinateur**, cocher **« Archive .zip »** dans le format de l'export
(sous le formulaire) : le notebook affiche un lien vers `<nom de l'export>.zip`, rangé à côté du dossier ;
un clic le télécharge. Garder aussi la case « Dossier » cochée si l'export doit servir à l'étape suivante.

Pour faire de la place : un notebook `outils/nettoyage` est prévu. En attendant, supprimer le dossier
d'un résultat dont on n'a plus besoin (clic droit, *Delete*). Attention : un maillage a besoin du fond
dont il vient pour être refait.

### Si vous aviez déjà des données aux anciens emplacements

Avant le 11/12/2026, le projet rangeait ses données ailleurs. Pour les déplacer (à faire une seule fois,
en sautant les lignes des dossiers que vous n'avez pas) :

```bash
mkdir -p ~/data/garonne_numerique/entrees/gironde_xl ~/data/garonne_numerique/exports
mv ~/data/giros_brut ~/data/garonne_numerique/entrees/giros
mv ~/data/socle ~/data/garonne_numerique/exports/0_socle
mv ~/data/garonne/1_bathymetrie ~/data/garonne/2_maillage ~/data/garonne/3_forcages ~/data/garonne_numerique/exports/
mv ~/data/garonne/entrees/gironde_xl ~/data/garonne_numerique/entrees/gironde_xl/simulations
```

Puis vérifier que `~/data/garonne/` est vide avant de le supprimer. Les exports déplacés réapparaissent
dans les listes des notebooks.

## 10. Exécuter les notebooks sans gêner git

Quand on exécute un notebook, Jupyter enregistre ses sorties dans le fichier : git le voit alors
« modifié » et `git pull` peut refuser. Le filtre **nbstripout** fait ignorer les sorties à git (elles
restent visibles dans Jupyter). À faire une fois, dans le dossier du projet :

```bash
pip install --user nbstripout
python3 -m nbstripout --install
git config filter.nbstripout.clean "python3 -m nbstripout --keep-id"
git config diff.ipynb.textconv "python3 -m nbstripout -t --keep-id"
git status
```

Les deux lignes `git config` sont nécessaires : sans `--keep-id`, nbstripout renumérote les cellules et
git croit tous les notebooks modifiés (et l'option `--install --keep-id` ne l'enregistre pas). Si
`git status` liste encore des notebooks juste après, et que vous n'y avez rien changé : `git restore .`.

## 10bis. Mettre à jour le projet

Quand une nouvelle version est disponible sur GitHub :

Depuis le dossier du projet :

```bash
git pull
pip install --user -r requirements.txt
```

Puis, dans les notebooks ouverts : *Kernel → Restart Kernel*.

Si `git pull` refuse parce qu'un notebook a été modifié (ses sorties ont été enregistrées) : **fermer
l'onglet du notebook**, puis

```bash
git checkout -- NOM_DU_NOTEBOOK.ipynb
git pull
```

## 11. Si ça ne marche pas

| Message ou symptôme | Que faire |
|---|---|
| « Bibliothèques manquantes… Redémarrez le noyau » | normal la première fois : *Kernel → Restart Kernel*, puis *Run All Cells* |
| « Socle introuvable ou vide » | faire l'étape 5 (construire le socle) |
| « Fichiers Giros introuvables » | ranger d'abord les téléchargements (étape 5, bouton « Ranger les téléchargements ») |
| « Clé Vigie : ✗ absente » | choisir « Socle Giros » dans le formulaire, ou faire l'étape 4 |
| « Géométrie de Gironde XL introuvable » | faire un `git pull` : elle est versionnée dans `referentiels/gironde_xl/` (étape 6) |
| « Aucun fond exporté » (notebook 2) | exporter d'abord un fond avec le notebook 1 |
| « Aucune simulation complète de Gironde XL » (notebook 3) | faire l'étape 7 (les deux fichiers 2D et 3D) |
| « La simulation du parent ne couvre pas la période » | déposer la simulation qui commence la veille, ou décaler le début |
| « Pas d'observation SHOM… saisir les écarts » | période sans observation (prévision) : cocher « Saisir les écarts » |
| `ModuleNotFoundError: garonne` | le notebook a été copié hors du projet : l'ouvrir depuis le dossier du projet |
| Le bouton d'export reste grisé | un contrôle est rouge : le tableau des contrôles dit lequel et pourquoi |
| Un rapport s'ouvre en texte brut | clic droit, *Open in New Browser Tab* |
| Autre erreur | copier le message d'erreur complet (la dernière ligne rouge et celles au-dessus) et l'envoyer à Félix |

Félix Besançon
