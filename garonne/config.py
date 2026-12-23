"""Configuration locale : chemins des données et accès, lus dans le fichier .env.

Le fichier `.env` (non versionné) se trouve à la racine du dépôt. Il n'est jamais copié dans un
export ni dans un dépôt généré. Modèle à recopier : `.env.exemple`.

Organisation des données (11/12/2026) : un seul dossier, deux parties.

    ~/data/garonne_numerique/              (GARONNE_DONNEES)
    ├── entrees/                           ce qu'on apporte, ou que le projet télécharge
    │   ├── giros/                         fichiers .xyz de Giros, tels que téléchargés
    │   ├── gironde_xl/simulations/        gir2d / gir3d de chaque période (étape 3)
    │   └── shom/                          observations SHOM téléchargées
    └── exports/                           ce que produisent les notebooks, un dossier par étape
        ├── 0_socle/  1_bathymetrie/  2_maillage/  3_forcages/  4_essai/  5_modelisation/

Variables reconnues (toutes facultatives : seule GARONNE_DONNEES sert d'habitude, les autres
permettent de mettre un dossier ailleurs) :

| Variable | Rôle | Valeur par défaut |
|---|---|---|
| GARONNE_DONNEES | dossier racine des données | ~/data/garonne_numerique |
| GARONNE_CLE_VIGIE | clé du compte de service Vigie (JSON) | ~/.secrets/vigie-jupyter-storage.json |
| GARONNE_SOCLE | socle des levés Giros | <données>/exports/0_socle |
| GARONNE_GIROS_BRUT | fichiers bruts de Giros | <données>/entrees/giros |
| GARONNE_GEOMETRIE_PARENT | géométrie de Gironde XL (étape 2), pour en utiliser une autre que celle du dépôt | referentiels/gironde_xl/girxl_GC_MOR1808tm_93V5.slf |
| GARONNE_JETON_GITLAB | jeton GitLab (scopes read_api, read_repository) | aucun |
| GARONNE_TELEMAC | dossier d'installation de TELEMAC (HOMETEL) | /usr/local/gpmb/telemac_mascaret |
"""
from __future__ import annotations

import os
from pathlib import Path

RACINE_PROJET = Path(__file__).resolve().parent.parent
FICHIER_ENV = RACINE_PROJET / ".env"

# Dossiers d'export, un par étape du parcours : les mêmes noms que les dossiers des notebooks.
# Voir ARCHITECTURE.md, section 3.2.
ETAPES = {
    "socle": "exports/0_socle",
    "fonds": "exports/1_bathymetrie",
    "maillages": "exports/2_maillage",
    "forcages": "exports/3_forcages",
    "essais": "exports/4_essai/essais",                    # essais courts sur le hub (allégés une fois validés)
    "validations_essais": "exports/4_essai/validations",   # validations des essais
    "calculs": "exports/5_modelisation/calculs",           # calculs complets sur le hub
    "lisos": "exports/5_modelisation/lisos",               # dépôts Lisos
    "validations": "exports/5_modelisation/validations",   # validations des calculs complets
}

# Dossiers des entrées : ce qu'on dépose (ou que le projet télécharge), jamais modifié par les calculs
ENTREES = {
    "giros": "entrees/giros",
    "giros_telechargements": "entrees/giros_telechargements",   # les .zip de Giros, déposés tels quels
    "gironde_xl_geometrie": "entrees/gironde_xl/geometrie",
    "gironde_xl_simulations": "entrees/gironde_xl/simulations",
    "shom": "entrees/shom",
    "open_meteo": "entrees/open_meteo",      # vent et pression téléchargés (cache, étape 3)
}
FICHIER_GEOMETRIE_PARENT = "girxl_GC_MOR1808tm_93V5.slf"
# La géométrie de Gironde XL et ses frontières ouvertes sont versionnées dans le dépôt (referentiels/gironde_xl/README.md)
DOSSIER_GIRONDE_XL_DEPOT = RACINE_PROJET / "referentiels" / "gironde_xl"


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
    return Path(reglage("GARONNE_DONNEES", "~/data/garonne_numerique")).expanduser()


def dossier_etape(etape: str) -> Path:
    """Dossier d'export d'une étape (socle, fonds, maillages, forcages, essais, lisos, validations)."""
    if etape not in ETAPES:
        raise ValueError(f"Étape inconnue : {etape!r} (attendu : {', '.join(ETAPES)})")
    return dossier_donnees() / ETAPES[etape]


def dossier_entree(nom: str) -> Path:
    """Dossier d'une entrée (giros, gironde_xl_geometrie, gironde_xl_simulations, shom, open_meteo)."""
    if nom not in ENTREES:
        raise ValueError(f"Entrée inconnue : {nom!r} (attendu : {', '.join(ENTREES)})")
    return dossier_donnees() / ENTREES[nom]


def creer_dossiers() -> None:
    for etape in ETAPES:
        dossier_etape(etape).mkdir(parents=True, exist_ok=True)
    for nom in ENTREES:
        dossier_entree(nom).mkdir(parents=True, exist_ok=True)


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
