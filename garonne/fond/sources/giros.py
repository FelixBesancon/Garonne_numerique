"""
giros.py : lecture des fichiers .xyz bruts de Giros, pour preparation/construction_socle.ipynb.

Fonctions sorties du notebook (elles y étaient écrites en ligne) pour pouvoir les tester :
- lire_xyz(chemin)               : les points d'un fichier .xyz
- analyser_contenu(chemin)       : nombre de points, emprise, profondeurs, espacement, empreinte
- ajouter_chemins(decisions, gardes) : reporte le chemin du socle de chaque levé gardé
"""

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

EMPRISE_X, EMPRISE_Y = (330_000, 460_000), (6_390_000, 6_560_000)   # l'estuaire, au large (Lambert 93)


def lire_xyz(chemin: Path) -> np.ndarray:
    """Les points d'un fichier .xyz : un tableau d'au moins 3 colonnes x, y, z."""
    return np.loadtxt(chemin, ndmin=2)


def analyser_contenu(chemin: Path) -> dict:
    """Une ligne de l'inventaire pour un fichier : empreinte, points, emprise, profondeurs, espacement.

    Correction du 10/12/2026 : un fichier à moins de 3 colonnes (x, y sans z) faisait planter tout
    l'inventaire (a[:, 2] hors du tableau). Il est maintenant noté « illisible » avec son motif,
    comme un fichier mal formé, et l'inventaire continue.
    """
    brut = Path(chemin).read_bytes()
    info = {"sha256": hashlib.sha256(brut).hexdigest()}
    try:
        a = lire_xyz(chemin)
    except Exception as erreur:
        return {**info, "erreur_lecture": str(erreur)[:100]}
    if a.size == 0:
        return {**info, "erreur_lecture": "fichier vide", "nb_colonnes": 0, "nb_points": 0}
    if a.shape[1] < 3:
        return {**info, "erreur_lecture": f"{a.shape[1]} colonne(s) au lieu de 3 (x y z)",
                "nb_colonnes": a.shape[1], "nb_points": len(a)}
    voisins = cKDTree(a[:, :2]).query(a[:, :2], k=2)[0][:, 1] if len(a) > 1 else [np.nan]
    return {**info, "erreur_lecture": None, "nb_colonnes": a.shape[1], "nb_points": len(a),
            "x_min": a[:, 0].min(), "x_max": a[:, 0].max(), "y_min": a[:, 1].min(), "y_max": a[:, 1].max(),
            "z_min": a[:, 2].min(), "z_median": float(np.median(a[:, 2])), "z_max": a[:, 2].max(),
            "espacement_m": round(float(np.median(voisins)), 1),
            "hors_estuaire": bool(a[:, 0].min() < EMPRISE_X[0] or a[:, 0].max() > EMPRISE_X[1]
                                  or a[:, 1].min() < EMPRISE_Y[0] or a[:, 1].max() > EMPRISE_Y[1])}


def ajouter_chemins(decisions: pd.DataFrame, gardes: pd.DataFrame) -> pd.DataFrame:
    """Ajoute à `decisions` la colonne chemin_socle (vide pour les fichiers exclus).

    Correction du 10/12/2026 : la cellule refaisait decisions.merge(...) sur un tableau qui avait déjà
    la colonne après une première exécution. Pandas créait alors chemin_socle_x et chemin_socle_y,
    et l'écriture de l'inventaire plantait. On retire l'ancienne colonne avant : la cellule peut être
    relancée autant de fois que voulu.
    """
    return (decisions.drop(columns="chemin_socle", errors="ignore")
            .merge(gardes[["fichier", "chemin_socle"]], on="fichier", how="left"))
