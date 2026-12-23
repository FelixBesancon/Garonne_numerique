"""Fond aux nœuds du maillage : à partir du fond à date (étape 1), complété par le modèle parent.

Le fond à date est un nuage de carrés de 5 m (seuls les carrés sondés existent). Aux nœuds :

1. là où il y a des sondages, on interpole entre les carrés du fond, selon la méthode choisie (INTERPOLATIONS) :
   linéaire (par défaut), moyenne locale (moyenne des carrés dans la maille du nœud) ou cubique ;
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


# Méthodes d'interpolation du fond aux nœuds : (abréviation pour le nom de l'export, libellé, explication)
INTERPOLATIONS = {
    "lineaire": ("lin", "Linéaire", "interpole entre les carrés voisins du nœud ; le cas général"),
    "moyenne": ("moy", "Moyenne locale", "moyenne des carrés compris dans la maille du nœud (rayon = la moitié de la "
                "taille de maille) ; utile quand les mailles sont bien plus grandes que les carrés de 5 m : le "
                "nœud représente toute sa maille, pas un seul carré qui peut tomber sur un creux ou une bosse"),
    "cubique": ("cub", "Cubique", "surface plus lisse ; peut créer des creux ou des bosses qui n'existent pas entre "
                "des lignes de sondage espacées : surtout pour comparer"),
}
INTERPOLATION_DEFAUT = "lineaire"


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
                    marge_m: float = 200.0, interpolation: str = INTERPOLATION_DEFAUT,
                    tailles_noeuds=None) -> FondNoeuds:
    """Profondeur et cote du fond aux nœuds (x, y).

    interpolation : « lineaire », « moyenne » (tailles_noeuds = taille de maille visée à chaque nœud, en m) ou
    « cubique ». Loin des sondages, le modèle parent ; hors de tout, le point le plus proche."""
    if interpolation not in INTERPOLATIONS:
        raise ValueError(f"Interpolation inconnue : {interpolation} ({', '.join(INTERPOLATIONS)})")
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
    if interpolation == "cubique":
        cubique = griddata(pts, val, (x, y), method="cubic")
        prof = np.where(np.isnan(cubique), prof, cubique)
    trous = np.isnan(prof)
    if trous.any():
        prof[trous] = griddata(pts, val, (x[trous], y[trous]), method="nearest")
    distance = arbre.query(np.c_[x, y])[0]
    if interpolation == "moyenne":
        tailles = np.full(len(x), 2 * resolution_m) if tailles_noeuds is None else np.asarray(tailles_noeuds, float)
        rayons = np.maximum(tailles / 2, resolution_m)
        pres = np.flatnonzero(distance <= rayons)          # nœuds qui ont au moins un carré dans leur maille
        for i, voisins in zip(pres, arbre.query_ball_point(np.c_[x[pres], y[pres]], r=rayons[pres])):
            if voisins:
                prof[i] = float(np.mean(fz[voisins]))
    origine = np.where(distance <= 2 * resolution_m, ORIGINE_LEVE,
                       np.where(distance <= distance_parent_m, ORIGINE_INTERPOLE,
                                ORIGINE_PARENT if parent_x is not None else ORIGINE_INTERPOLE))
    return FondNoeuds(prof, verticales.profondeur_zh_vers_cote_ign69(prof, y), distance, origine)
