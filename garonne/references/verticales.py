"""Références verticales : zéro hydrographique local (ZH) et IGN69.

Les levés bathymétriques et les marégraphes du SHOM sont rapportés au **zéro hydrographique local**
(appelé aussi zéro d'étiage), qui varie le long de l'estuaire. Les modèles TELEMAC (Gironde XL et
les modèles de Garonne numérique) travaillent en **IGN69**.

    cote IGN69 = cote ZH - écart(y)          écart(y) > 0 : le ZH est sous l'IGN69
    profondeur ZH (positive vers le bas) = - cote ZH

La table `ECARTS_ZH_IGN69` reprend exactement celle de la routine de Gironde XL qui intègre de
nouveaux levés (`t3d_corfon_maj-bathy_EGIS.f`) : un écart par station, interpolé linéairement selon
l'ordonnée Lambert-93 entre deux stations, constant au-delà des stations extrêmes. Garder la même
table garantit que nos fonds et les fonds de Gironde XL sont convertis de la même façon.

Écarts du notebook de validation GPMB, pour comparaison : Royan 2,990 ; Fort-Médoc 2,26 (2,296 ici) ;
les autres sont identiques.
"""
from __future__ import annotations

import numpy as np

# (ordonnée Lambert-93 en m, écart ZH sous IGN69 en m), du nord (embouchure) au sud (Bordeaux)
ECARTS_ZH_IGN69: list[tuple[float, float]] = [
    (6501999.0, 2.871),   # Le Verdon (et tout le nord)
    (6490286.0, 2.859),   # Richard
    (6478169.0, 2.817),   # Lamena
    (6464559.0, 2.539),   # Pauillac
    (6452805.0, 2.296),   # Fort-Médoc
    (6450445.0, 2.218),
    (6445438.0, 2.002),
    (6439630.0, 1.878),   # Le Marquis (Ambès)
    (6428749.0, 1.824),
    (6423089.0, 1.812),   # Bordeaux (et tout le sud)
]

_Y = np.array([y for y, _ in ECARTS_ZH_IGN69][::-1])        # croissant pour np.interp
_ECART = np.array([e for _, e in ECARTS_ZH_IGN69][::-1])


def ecart_zh(y) -> np.ndarray:
    """Écart (m) entre le ZH local et l'IGN69 à l'ordonnée Lambert-93 y (ZH = IGN69 - écart)."""
    return np.interp(np.asarray(y, dtype=float), _Y, _ECART)


def zh_vers_ign69(cote_zh, y):
    """Cote rapportée au ZH local -> cote IGN69."""
    return np.asarray(cote_zh, dtype=float) - ecart_zh(y)


def ign69_vers_zh(cote_ign69, y):
    """Cote IGN69 -> cote rapportée au ZH local."""
    return np.asarray(cote_ign69, dtype=float) + ecart_zh(y)


def profondeur_zh_vers_cote_ign69(profondeur_zh, y):
    """Profondeur des levés (m sous le ZH, positive vers le bas) -> cote du fond en IGN69."""
    return zh_vers_ign69(-np.asarray(profondeur_zh, dtype=float), y)


def cote_ign69_vers_profondeur_zh(cote_ign69, y):
    """Cote du fond en IGN69 -> profondeur sous le ZH local (positive vers le bas)."""
    return -ign69_vers_zh(cote_ign69, y)
