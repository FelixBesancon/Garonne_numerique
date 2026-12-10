"""
socle.py – Lecture d'un socle (base Parquet de levés), en LECTURE SEULE.

Le socle apporte ce que Vigie n'a pas encore : les généraux (GXF) et l'historique.
Deux socles existent (voir config.py) :
- config.DOSSIER_SOCLE        : le socle construit depuis Giros (preparation/construction_socle.ipynb)
- config.DOSSIER_SOCLE_ANCIEN : l'ancien socle, gardé pour comparaison
Les deux ont la même organisation, lue par les mêmes fonctions.

Organisation attendue des fichiers :
    generaux/zone=GXF03/year=2024/2024-01-01.parquet
    chenal/zone=bacalan/year=2025/month=05/2025-05-28.parquet
    souilles/zone=P501/year=2025/month=05/2025-05-27.parquet
L'ancienne organisation (feuille=… / passe=… / souille=… / annee=… / mois=…) est aussi acceptée.

Deux fonctions publiques :
- lister_leves(dossier)   : un tableau léger, une ligne par levé (sans lire les points)
- charger_points(chemins) : les points des levés choisis
"""

from datetime import date
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from garonne.fond import config
from garonne.fond.zones import identifier_zone

# Noms des clés de dossier selon l'ancienne et la nouvelle organisation
_CLES_ZONE = ("zone", "feuille", "passe", "souille")


def _cles_du_chemin(fichier: Path) -> dict[str, str]:
    """Extrait les clés 'nom=valeur' des dossiers. Ex : zone=P501 -> {'zone': 'P501'}."""
    return dict(partie.split("=", 1) for partie in fichier.parts if "=" in partie)


def _zone_projet(famille: str, zone_brute: str) -> str | None:
    """Met le nom de zone au format du projet (même référentiel que pour Vigie, voir zones.py)."""
    if famille == "generaux":            # 'GXF_01', 'GXF01' -> 'GXF01' (les GXF ne sont pas dans le référentiel)
        return zone_brute.replace("_", "").upper()
    famille_trouvee, zone, _ = identifier_zone(zone_brute)
    return zone if famille_trouvee == famille else None


def _decrire_fichier(fichier: Path, famille: str, dossier: Path, origine: str) -> dict:
    """Une ligne du catalogue pour un fichier, en lisant seulement son en-tête (rapide)."""
    cles = _cles_du_chemin(fichier.relative_to(dossier))
    zone_brute = next((cles[c] for c in _CLES_ZONE if c in cles), None)
    meta = {k.decode(): v.decode() for k, v in (pq.read_schema(fichier).metadata or {}).items()}

    # Date du levé : métadonnées si présentes, sinon déduite des dossiers (année, mois)
    if "debut_mesures" in meta:
        date_debut = date.fromisoformat(meta["debut_mesures"])
    else:
        annee = int(cles.get("year", cles.get("annee", 0)))
        mois = int(cles.get("month", cles.get("mois", 1)))
        date_debut = date(annee, mois, 1) if annee else None
    date_fin = date.fromisoformat(meta["fin_mesures"]) if "fin_mesures" in meta else date_debut

    return {
        "origine": origine,
        "famille": famille,
        "zone": zone_brute,
        "zone_projet": _zone_projet(famille, zone_brute) if zone_brute else None,
        "date_mesure": date_debut,
        "date_fin": date_fin,
        "source": meta.get("source", fichier.name),
        "etiquette": meta.get("etiquette") or None,
        "nb_points": pq.ParquetFile(fichier).metadata.num_rows,
        "identifiant": str(fichier),
    }


def lister_leves(dossier: Path | None = None, origine: str = "socle") -> pd.DataFrame:
    """Le catalogue d'un socle : une ligne par levé, sans charger les points.

    dossier : le socle à lire (par défaut config.DOSSIER_SOCLE)
    origine : le nom de la source, reporté dans la colonne « origine » (« socle », « ancien_socle »)
    Signale les fichiers dont la zone ou la date n'a pas pu être déterminée.
    """
    dossier = Path(dossier or config.DOSSIER_SOCLE)
    if not any(dossier.glob("*/**/*.parquet")):
        raise FileNotFoundError(f"Socle introuvable ou vide : {dossier}")

    lignes = [
        _decrire_fichier(fichier, famille, dossier, origine)
        for famille in config.FAMILLES
        for fichier in sorted((dossier / famille).rglob("*.parquet"))
    ]
    leves = pd.DataFrame(lignes)

    incomplets = leves[leves["zone_projet"].isna() | leves["date_mesure"].isna()]
    if not incomplets.empty:
        print(f"⚠️ {len(incomplets)} fichier(s) du socle mal identifié(s) :")
        print(incomplets[["famille", "zone", "date_mesure", "identifiant"]].to_string(index=False))
    return leves


def charger_points(identifiants: list[str]) -> pd.DataFrame:
    """Charge les points (x, y, z) des fichiers demandés, avec le chemin d'origine de chaque point."""
    morceaux = [
        pq.read_table(chemin, columns=["x", "y", "z"]).to_pandas().assign(identifiant=chemin)
        for chemin in identifiants
    ]
    return pd.concat(morceaux, ignore_index=True)
