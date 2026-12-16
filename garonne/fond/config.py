"""
config.py : chemins et paramètres communs de l'étape 1 (fond à date).

Repris de NOUVEAU_bathymetrie/bathymetrie/config.py. Les chemins ne sont plus écrits en dur :
ils viennent du fichier .env du dépôt (voir garonne/config.py et .env.exemple), avec les mêmes
valeurs par défaut qu'avant.

| Variable du .env | Rôle | Valeur par défaut |
|---|---|---|
| GARONNE_SOCLE | socle construit depuis Giros (lu par l'étape 1) | <données>/exports/0_socle |
| GARONNE_SOCLE_ANCIEN | ancien socle, pour comparaison (lecture seule) | ~/data/parquet-bathy |
| GARONNE_GIROS_BRUT | fichiers .xyz de Giros, tels que téléchargés | <données>/entrees/giros |
| GARONNE_CLE_VIGIE | clé du compte de service Vigie | ~/.secrets/vigie-jupyter-storage.json |
"""

from pathlib import Path
from zoneinfo import ZoneInfo

from garonne import config as config_projet

# ── Dossiers du code ─────────────────────────────────────────────────────────
RACINE_PROJET = config_projet.RACINE_PROJET
DOSSIER_REFERENTIELS = RACINE_PROJET / "referentiels"

# ── Dossiers des données (hors du code) ──────────────────────────────────────
# Les fonds produits vont dans le dossier d'export de l'étape 1 (<données>/exports/1_bathymetrie/).
DOSSIER_TRAVAIL = config_projet.dossier_etape("fonds")

# Socle : les levés de la plateforme Giros (chenal, souilles, généraux, historique depuis 2022),
# construit par 0_socle/0_socle.ipynb (<données>/exports/0_socle). Lu en LECTURE SEULE par
# l'assemblage.
DOSSIER_SOCLE = Path(config_projet.reglage("GARONNE_SOCLE") or config_projet.dossier_etape("socle")).expanduser()
# Fichiers .xyz de Giros, tels que téléchargés (entrée de 0_socle, rangés par son bouton « Ranger »)
DOSSIER_GIROS_BRUT = Path(config_projet.reglage("GARONNE_GIROS_BRUT") or config_projet.dossier_entree("giros")).expanduser()
# Ancien socle (base Parquet du projet précédent), gardé pour comparaison. LECTURE SEULE.
DOSSIER_SOCLE_ANCIEN = Path(config_projet.reglage("GARONNE_SOCLE_ANCIEN", "~/data/parquet-bathy")).expanduser()

# Emprises des levés (rectangle de chaque levé), calculées une fois puis gardées à côté du socle
# (effacées quand le socle est reconstruit). Correction du 10/12/2026 : ce fichier était utilisé par
# catalogue.ajouter_emprises() sans être défini.
FICHIER_EMPRISES = DOSSIER_SOCLE / "emprises_leves.parquet"

# ── Fuseau horaire (le serveur est en UTC) ───────────────────────────────────
FUSEAU = ZoneInfo("Europe/Paris")

# ── Familles de levés ────────────────────────────────────────────────────────
# Ordre = priorité croissante à l'assemblage (souilles > chenal > généraux)
FAMILLES = ("generaux", "chenal", "souilles")

# ── Systèmes de coordonnées ──────────────────────────────────────────────────
CRS_PROJET = "EPSG:2154"  # Lambert 93 : format interne de tout le projet
CRS_VIGIE = "EPSG:4326"   # GPS (WGS84) : format du consolidé Vigie

# ── Accès à Vigie (bucket Google Cloud) ──────────────────────────────────────
VIGIE_PROJET = "vigie-bathymetrie-prd"      # pour mémoire (projet Google Cloud du bucket)
VIGIE_BUCKET = "vigie-bathymetrie-prd-bucket"
VIGIE_CONSOLIDE = "consolide/points.parquet"


def verifier_cle_vigie() -> Path:
    """Chemin de la clé d'accès à Vigie, avec une erreur explicite si elle est absente."""
    return config_projet.cle_vigie()


def creer_dossiers() -> None:
    """Crée les dossiers de données s'ils n'existent pas (sans rien effacer)."""
    for dossier in (DOSSIER_TRAVAIL, DOSSIER_SOCLE):
        dossier.mkdir(parents=True, exist_ok=True)
