# Guide utilisateur de Garonne numérique

Ce guide explique comment installer le projet sur le JupyterHub du Port et comment utiliser chaque
notebook du parcours. Il grandit avec le projet : une section par étape, ajoutée quand l'étape est prête.

## Installation

### Récupérer le dépôt

Dans un terminal du JupyterHub :

```bash
cd ~
git clone https://github.com/FelixBesancon/Garonne_num-rique.git garonne-numerique
cd garonne-numerique
pip install --user -r requirements.txt
```

Pour récupérer une nouvelle version, après fusion d'une branche sur GitHub :

```bash
cd ~/garonne-numerique
git pull
```

### Configurer le fichier `.env`

Le fichier `.env` dit où sont les données et les clés sur votre compte. Il n'est jamais versionné.

```bash
cp .env.exemple .env
```

Puis l'ouvrir et l'adapter. Les valeurs par défaut conviennent sur le compte de Félix :

| Variable | Rôle | Par défaut |
|---|---|---|
| `GARONNE_DONNEES` | où ranger les exports | `~/data/garonne` |
| `GARONNE_SOCLE` | socle des levés Giros (lecture seule) | `~/data/socle` |
| `GARONNE_SOCLE_ANCIEN` | ancien socle, pour comparaison | `~/data/parquet-bathy` |
| `GARONNE_GIROS_BRUT` | fichiers bruts téléchargés de Giros | `~/data/giros_brut` |
| `GARONNE_CLE_VIGIE` | clé d'accès au bucket Vigie | `~/.secrets/vigie-jupyter-storage.json` |
| `GARONNE_JETON_GITLAB` | jeton GitLab (étape 4) | vide |
| `GARONNE_TELEMAC` | installation de TELEMAC | `/usr/local/gpmb/telemac_mascaret` |

⚠️ Une clé ou un jeton ne se range jamais dans le dossier du dépôt, ni ne se colle dans un message.

### Vérifier l'installation

```bash
python -m pytest tests -q
```

Tous les tests doivent passer (certains sont ignorés s'il leur manque une variable d'environnement).

## Principes communs à tous les notebooks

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
- Les exports sont rangés par étape sous `~/data/garonne/`. Le notebook `0_nettoyage` (à venir) permet
  de faire de la place.

## Étape 1 : fond à date (`notebooks/1_fond_a_date.ipynb`)

Reconstitue le fond de l'estuaire tel qu'on le connaissait à une date, à partir des levés des
hydrographes.

1. *Run → Run All Cells*.
2. Dans le formulaire (section 4), choisir la **date cible** et, si besoin, les réglages. Les valeurs
   par défaut sont celles de NOUVEAU_bathymetrie : socle Giros, levé le plus récent avant la date,
   carrés de 5 m, lissage sur 100 m, pas de masquage.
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

**À ne pas confondre** : `notebooks/etudes/etude_masquage_generaux.ipynb` est une étude ponctuelle du
réglage de masquage. Elle ne produit pas de fond et ne valide pas un modèle.

### Reconstruire le socle Giros

Après un nouveau téléchargement des fichiers de Giros : `preparation/construction_socle.ipynb`.
Le socle est entièrement reconstruit. Les choix manuels (zone, date, exclusion d'un fichier) se font
dans `preparation/corrections_giros.csv`, jamais dans le socle.

Félix Besançon
