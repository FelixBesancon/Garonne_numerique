"""Marégraphes SHOM de l'estuaire et accès à leurs observations.

Positions en Lambert-93, écart ZH / IGN69 (`dzhref`) et identifiants SHOM repris du notebook de
validation GPMB. Les observations sont en m ZH, horodatées en UTC, au pas de 1 min (sources=1).
"""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime

import pandas as pd

# De l'embouchure vers l'amont
MAREGRAPHES: dict[str, dict] = {
    "Royan":               dict(xy=(386262.636, 6510342.004), dzhref=2.990, id=308),
    "Port-Bloc":           dict(xy=(383365.0,   6504694.0),   dzhref=2.831, id=297),
    "Richard":             dict(xy=(393492.922, 6491420.236), dzhref=2.859, id=150),
    "Lamena":              dict(xy=(402848.867, 6477829.507), dzhref=2.817, id=191),
    "Pauillac-Trompeloup": dict(xy=(406074.518, 6464609.98),  dzhref=2.539, id=779),
    "Fort-Medoc":          dict(xy=(409157.659, 6453228.723), dzhref=2.26,  id=6117),
    "Le Marquis":          dict(xy=(419611.065, 6440086.281), dzhref=1.878, id=669),
    "Bordeaux":            dict(xy=(419444.0,   6424180.0),   dzhref=1.812, id=196),
}

URL_OBSERVATIONS = "https://services.data.shom.fr/maregraphie/observation/json/{id}/"


def observations(site: str, debut, fin, timeout: int = 60) -> pd.Series:
    """Observations SHOM d'un marégraphe entre deux instants UTC, en m ZH (série vide si aucune)."""
    ident = MAREGRAPHES[site]["id"]
    debut, fin = pd.Timestamp(debut), pd.Timestamp(fin)
    url = (URL_OBSERVATIONS.format(id=ident)
           + f"?sources=1&dtStart={debut:%Y-%m-%dT%H:%M:%SZ}&dtEnd={fin:%Y-%m-%dT%H:%M:%SZ}")
    data = json.load(urllib.request.urlopen(url, timeout=timeout)).get("data", [])
    idx = pd.DatetimeIndex([datetime.strptime(d["timestamp"], "%Y/%m/%d %H:%M:%S") for d in data], tz="UTC")
    return pd.Series([d["value"] for d in data], index=idx, name=site, dtype=float).sort_index()
