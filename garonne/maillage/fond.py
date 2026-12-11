"""Fond aux nœuds du maillage : à partir du fond à date (étape 1), complété par le modèle parent.

Le fond à date est un nuage de carrés de 5 m (seuls les carrés sondés existent). Aux nœuds :

1. là où il y a des sondages, on interpole linéairement entre les carrés du fond ;
2. loin de tout sondage (plus de `DISTANCE_PARENT_M`, 60 m par défaut), on prend le fond du modèle
   parent (Gironde XL), qui est moins précis mais couvre les rives et les bancs non sondés ;
3. un nœud hors de l'enveloppe des points reçoit la valeur du point le plus proche.

Toutes les profondeurs sont d'abord en mètres sous le zéro hydrographique local (ZH, positives vers le
bas), puis converties en cote IGN69 pour TELEMAC, avec la table de Gironde XL
(garonne/references/verticales.py).

Pour chaque nœud, on garde aussi la distance au carré sondé le plus proche et l'origine de la valeur :
c'est l'indicateur de fiabilité du fond.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.interpolate import griddata
from scipy.spatial import cKDTree

from garonne.references import verticales

DISTANCE_PARENT_M = 60.0
ORIGINE_LEVE, ORIGINE_INTERPOLE, ORIGINE_PARENT = 1, 2, 3
LIBELLES_ORIGINE = {ORIGINE_LEVE: "levé (carré sondé à moins de 2 tailles de carré)",
                    ORIGINE_INTERPOLE: f"interpolé entre sondages (moins de {DISTANCE_PARENT_M:g} m)",
                    ORIGINE_PARENT: "modèle parent (loin de tout sondage)"}


@dataclass
class FondNoeuds:
    profondeur_zh: np.ndarray      # m sous le ZH, positive vers le bas
    cote_ign69: np.ndarray         # cote du fond pour TELEMAC (BOTTOM)
    distance_sondage: np.ndarray   # m, au centre du carré sondé le plus proche
    origine: np.ndarray            # 1 levé, 2 interpolé, 3 modèle parent

    def parts(self) -> dict:
        n = len(self.origine)
        return {k: float((self.origine == k).sum() / n) for k in LIBELLES_ORIGINE}


def fond_aux_noeuds(x, y, fond_x, fond_y, fond_prof, parent_x=None, parent_y=None, parent_cote_ign69=None,
                    resolution_m: float = 5.0, distance_parent_m: float = DISTANCE_PARENT_M,
                    marge_m: float = 200.0) -> FondNoeuds:
    """Profondeur et cote du fond aux nœuds (x, y)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    xmin, xmax, ymin, ymax = x.min() - marge_m, x.max() + marge_m, y.min() - marge_m, y.max() + marge_m
    garde = (fond_x >= xmin) & (fond_x <= xmax) & (fond_y >= ymin) & (fond_y <= ymax)
    fx, fy, fz = np.asarray(fond_x)[garde], np.asarray(fond_y)[garde], np.asarray(fond_prof)[garde]
    if len(fx) < 3:
        raise ValueError("Le fond choisi ne couvre pas la zone : moins de 3 carrés sondés autour du domaine")
    arbre = cKDTree(np.c_[fx, fy])
    pts, val = [np.c_[fx, fy]], [fz]
    if parent_x is not None:
        px, py, pc = (np.asarray(a, float) for a in (parent_x, parent_y, parent_cote_ign69))
        dans = (px >= xmin) & (px <= xmax) & (py >= ymin) & (py <= ymax)
        px, py, pc = px[dans], py[dans], pc[dans]
        loin = arbre.query(np.c_[px, py])[0] > distance_parent_m
        pts.append(np.c_[px[loin], py[loin]])
        val.append(verticales.cote_ign69_vers_profondeur_zh(pc[loin], py[loin]))
    pts, val = np.vstack(pts), np.concatenate(val)
    prof = griddata(pts, val, (x, y), method="linear")
    trous = np.isnan(prof)
    if trous.any():
        prof[trous] = griddata(pts, val, (x[trous], y[trous]), method="nearest")
    distance = arbre.query(np.c_[x, y])[0]
    origine = np.where(distance <= 2 * resolution_m, ORIGINE_LEVE,
                       np.where(distance <= distance_parent_m, ORIGINE_INTERPOLE,
                                ORIGINE_PARENT if parent_x is not None else ORIGINE_INTERPOLE))
    return FondNoeuds(prof, verticales.profondeur_zh_vers_cote_ign69(prof, y), distance, origine)
