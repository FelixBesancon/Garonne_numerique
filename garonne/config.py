"""Configuration locale : chemins des données et accès, lus dans le fichier .env.

Le fichier `.env` (non versionné) se trouve à la racine du dépôt. Il n'est jamais copié dans un
export ni dans un dépôt généré. Modèle à recopier : `.env.exemple`.

Variables reconnues (toutes facultatives) :

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| GARONNE_DONNEES | dossier racine des exports | ~/data/garonne |
| GARONNE_CLE_VIGIE | clé du compte de service Vigie (JSON) | ~/.secrets/vigie-jupyter-storage.json |
| GARONNE_SOCLE | socle des levés Giros (étape 1, lecture seule) | ~/data/socle |
| GARONNE_SOCLE_ANCIEN | ancien socle, pour comparaison (lecture seule) | ~/data/parquet-bathy |
| GARONNE_GIROS_BRUT | fichiers bruts de Giros (0_socle/construction_socle) | ~/data/giros_brut |
| GARONNE_GEOMETRIE_PARENT | géométrie du modèle parent Gironde XL (étape 2) | ~/gironde-xl3d/girxl_GC_MOR1808tm_93V5.slf |
| GARONNE_JETON_GITLAB | jeton GitLab (scopes read_api, read_repository) | aucun |
| GARONNE_TELEMAC | dossier d'installation de TELEMAC (HOMETEL) | /usr/local/gpmb/telemac_mascaret |
"""
from __future__ import annotations

import os
from pathlib import Path

RACINE_PROJET = Path(__file__).resolve().parent.parent
FICHIER_ENV = RACINE_PROJET / ".env"

# Noms des dossiers d'export, un par étape du parcours : les mêmes que les dossiers des notebooks
# (11/12/2026 ; avant : 1_fonds, 2_maillages, 4_modeles, 5_validations). Voir ARCHITECTURE.md, section 3.2.
ETAPES = {
    "fonds": "1_bathymetrie",
    "maillages": "2_maillage",
    "forcages": "3_forcages",
    "essais": "4_modelisation/essais",
    "lisos": "4_modelisation/lisos",
    "validations": "5_validation",
    "cache": "cache",
}


def lire_env(fichier: Path = FICHIER_ENV) -> dict[str, str]:
    """Lit un fichier .env simple (CLE=valeur, lignes # ignorées). Ne modifie pas os.environ."""
    valeurs: dict[str, str] = {}
    if not fichier.exists():
        return valeurs
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, valeur = ligne.split("=", 1)
        valeurs[cle.strip()] = valeur.strip().strip('"').strip("'")
    return valeurs


def reglage(nom: str, defaut: str | None = None) -> str | None:
    """Valeur d'un réglage : variable d'environnement, sinon fichier .env, sinon valeur par défaut."""
    return os.environ.get(nom) or lire_env().get(nom) or defaut


def dossier_donnees() -> Path:
    return Path(reglage("GARONNE_DONNEES", "~/data/garonne")).expanduser()


def dossier_etape(etape: str) -> Path:
    """Dossier d'export d'une étape (fonds, maillages, forcages, essais, lisos, validations, cache)."""
    if etape not in ETAPES:
        raise ValueError(f"Étape inconnue : {etape!r} (attendu : {', '.join(ETAPES)})")
    return dossier_donnees() / ETAPES[etape]


def creer_dossiers() -> None:
    for etape in ETAPES:
        dossier_etape(etape).mkdir(parents=True, exist_ok=True)


def cle_vigie() -> Path:
    """Chemin de la clé Vigie. Erreur explicite si elle est absente."""
    chemin = Path(reglage("GARONNE_CLE_VIGIE", "~/.secrets/vigie-jupyter-storage.json")).expanduser()
    if not chemin.exists():
        raise FileNotFoundError(
            f"Clé Vigie introuvable : {chemin}. Renseigner GARONNE_CLE_VIGIE dans le fichier .env "
            "(voir .env.exemple), ou utiliser la source « socle Giros » seule.")
    return chemin


def jeton_gitlab() -> str | None:
    return reglage("GARONNE_JETON_GITLAB")


def dossier_telemac() -> Path:
    return Path(reglage("GARONNE_TELEMAC", "/usr/local/gpmb/telemac_mascaret"))
