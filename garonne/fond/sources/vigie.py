"""
vigie.py – Lecture du consolidé Vigie et traduction au format du projet.

Le consolidé (consolide/points.parquet dans le bucket) n'a pas le même format
que le reste du projet. Ce module fait la traduction :
- coordonnées GPS (WGS84)  -> Lambert 93
- colonne date_levee       -> date_mesure
- zone brute (texte libre) -> famille et identifiant unique (voir zones.py et referentiels/zones.json)

Le reste de la chaîne ne lit jamais le consolidé directement : il passe par charger_vigie().
"""

import io

import pandas as pd
import pyarrow.parquet as pq

from pyproj import Transformer
from functools import lru_cache

from garonne.fond import config
from garonne.fond.zones import identifier_zone

# always_xy=True : on donne (longitude, latitude) dans cet ordre, comme x et y
_VERS_LAMBERT93 = Transformer.from_crs(config.CRS_VIGIE, config.CRS_PROJET, always_xy=True)


def telecharger_consolide() -> pd.DataFrame:
    """Télécharge le consolidé depuis le bucket, tel quel (sans traduction)."""
    # Importé ici (et non en tête du fichier) : sans google-cloud-storage, le socle reste utilisable.
    from google.cloud.storage import Client

    client = Client.from_service_account_json(str(config.verifier_cle_vigie()))
    blob = client.bucket(config.VIGIE_BUCKET).blob(config.VIGIE_CONSOLIDE)
    return pq.read_table(io.BytesIO(blob.download_as_bytes())).to_pandas()


def reprojeter(df: pd.DataFrame) -> pd.DataFrame:
    """Convertit les colonnes x, y de GPS (WGS84) vers Lambert 93."""
    x, y = _VERS_LAMBERT93.transform(df["x"].to_numpy(), df["y"].to_numpy())
    return df.assign(x=x, y=y)


def classer_zones(df: pd.DataFrame) -> pd.DataFrame:
    """Ajoute les colonnes famille et zone_projet (voir zones.py). Signale les zones à vérifier.

    La colonne zone d'origine est conservée pour pouvoir retrouver les cas non reconnus.
    """
    classement = {z: identifier_zone(z) for z in df["zone"].unique()}
    inconnues = sorted(z for z, (_, _, comment) in classement.items() if comment is None)
    hors_referentiel = sorted(z for z, (_, _, comment) in classement.items() if comment == "regle")
    if inconnues:
        print(f"⚠️ {len(inconnues)} zone(s) Vigie non reconnue(s), ignorée(s) : {inconnues}")
    if hors_referentiel:
        print(f"ℹ️ {len(hors_referentiel)} zone(s) Vigie absente(s) du référentiel (reconnue(s) par la règle "
              f"de secours) – à ajouter dans referentiels/zones.json : {hors_referentiel}")
    return df.assign(
        famille=df["zone"].map(lambda z: classement[z][0]),
        zone_projet=df["zone"].map(lambda z: classement[z][1]),
    )


@lru_cache(maxsize=1)
def _consolide() -> pd.DataFrame:
    """Le consolidé traduit, téléchargé UNE seule fois puis gardé en mémoire.

    lru_cache mémorise le résultat : les appels suivants ne retéléchargent rien.
    Pour forcer un nouveau téléchargement : rafraichir().
    """
    df = telecharger_consolide()
    df = reprojeter(df)
    df = classer_zones(df)
    return df.rename(columns={"date_levee": "date_mesure"})


def charger_vigie() -> pd.DataFrame:
    """Le consolidé Vigie complet, prêt à l'emploi (une copie, qu'on peut modifier sans risque)."""
    return _consolide().copy()


def rafraichir() -> None:
    """Oublie le consolidé en mémoire : le prochain appel le retéléchargera."""
    _consolide.cache_clear()


def lister_leves() -> pd.DataFrame:
    """Le catalogue Vigie : une ligne par levé (même format que socle.lister_leves()).

    Un levé = un fichier d'origine (colonne source) dans une zone et à une date. Les zones non
    reconnues sont exclues (elles sont signalées au chargement).

    Correction du 10/12/2026 : l'identifiant d'un levé était le seul nom du fichier. Un fichier
    déposé sur deux zones donnait deux levés de même identifiant, et charger_points() rendait alors
    les points des DEUX zones pour chacun (points en double, rattachés à la mauvaise zone).
    L'identifiant est maintenant « fichier # zone # date » (voir identifiant_leve()).
    """
    df = charger_vigie()
    leves = (
        df.dropna(subset=["famille"])
        .groupby(["famille", "zone", "zone_projet", "date_mesure", "source"], as_index=False)
        .size()
        .rename(columns={"size": "nb_points"})
    )
    return leves.assign(
        origine="vigie",
        date_fin=leves["date_mesure"],   # Vigie ne fournit pas (encore) de date de fin
        identifiant=identifiant_leve(leves),   # fichier # zone # date : unique pour chaque levé
    )[["origine", "famille", "zone", "zone_projet", "date_mesure", "date_fin",
       "source", "nb_points", "identifiant"]]


SEPARATEUR = " # "


def identifiant_leve(df: pd.DataFrame) -> pd.Series:
    """Identifiant d'un levé Vigie : « fichier # zone brute # date » (une valeur par ligne de df)."""
    return (df["source"].astype(str) + SEPARATEUR + df["zone"].astype(str) + SEPARATEUR
            + pd.to_datetime(df["date_mesure"]).dt.strftime("%Y-%m-%d"))


def charger_points(identifiants: list[str]) -> pd.DataFrame:
    """Les points (x, y, z) des levés demandés, avec l'identifiant de chaque point."""
    df = charger_vigie()
    df = df.assign(identifiant=identifiant_leve(df))
    return df.loc[df["identifiant"].isin(identifiants), ["x", "y", "z", "identifiant"]].reset_index(drop=True)
