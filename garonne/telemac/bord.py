"""Fichier binaire de bord (BINARY BOUNDARY DATA FILE) de TELEMAC-3D.

Format lu par `read_bin_frliq.f` (TELEMAC-3D v8p2), vérifié dans le code source le 09/12/2026 :

- Sélafin 3D dont les points sont les nœuds des frontières liquides, répétés sur chaque plan
  (point = rang du nœud + plan × nombre de nœuds) ;
- éléments quadrangles verticaux entre deux nœuds voisins d'une même frontière et deux plans ;
- IPOBO de chaque point = numéro global (à partir de 1) du nœud 2D correspondant du maillage ;
- variables : `ELEVATION Z` (cote de chaque plan ; le plan du haut donne la surface libre),
  `VELOCITY U`, `VELOCITY V` ;
- TELEMAC interpole lui-même dans le temps et sur la verticale (le nombre de plans peut différer
  de celui du modèle) ;
- lu seulement pour les nœuds codés « 5 6 6 » dans le .cli, et si le fichier de calcul contient
  PRESCRIBED ELEVATIONS et PRESCRIBED VELOCITIES (valeurs ignorées).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np

from garonne.telemac import selafin

VARIABLES = [("ELEVATION Z", "M"), ("VELOCITY U", "M/S"), ("VELOCITY V", "M/S")]


def ecrire_bord(chemin, sections: list[list[int]], x_noeuds, y_noeuds, temps, Z, U, V,
                date_origine: datetime, titre: str = "Bord binaire Garonne numerique") -> Path:
    """Écrit le fichier binaire de bord.

    sections         : pour chaque frontière liquide, ses nœuds (indices globaux à partir de 0)
                       dans l'ordre du contour ; les nœuds sont concaténés dans cet ordre
    x_noeuds, y_noeuds : coordonnées des nœuds concaténés
    temps            : secondes depuis date_origine (début du calcul)
    Z, U, V          : tableaux (pas de temps, plans, nœuds concaténés)
    """
    noeuds = [n for s in sections for n in s]
    nb = len(noeuds)
    nt, npl, nb_z = np.shape(Z)
    if nb_z != nb or np.shape(U) != np.shape(Z) or np.shape(V) != np.shape(Z) or len(temps) != nt:
        raise ValueError("Dimensions incohérentes entre sections, temps, Z, U et V")
    quads, debut = [], 0
    for s in sections:
        idx = np.arange(debut, debut + len(s))
        for j in range(npl - 1):
            for a in range(len(idx) - 1):
                quads.append([j * nb + idx[a], j * nb + idx[a + 1], (j + 1) * nb + idx[a + 1], (j + 1) * nb + idx[a]])
        debut += len(s)
    ipobo = np.tile(np.array(noeuds) + 1, npl)
    xx, yy = np.tile(np.asarray(x_noeuds, float), npl), np.tile(np.asarray(y_noeuds, float), npl)
    Z, U, V = (np.asarray(a, float) for a in (Z, U, V))
    return selafin.ecrire(chemin, xx, yy, np.array(quads), VARIABLES, list(temps),
                          lambda k: [Z[k].reshape(-1), U[k].reshape(-1), V[k].reshape(-1)],
                          titre=titre, date_origine=date_origine, nplan=npl, ipobo=ipobo)


def lire_bord(chemin) -> dict:
    """Relit un fichier de bord : nœuds (indices à partir de 0), plans, temps et valeurs (pas, plans, nœuds)."""
    s = selafin.Selafin.ouvrir(chemin)
    npl, nb = s.nplan, s.npoin // s.nplan
    noeuds = s.ipobo[:nb] - 1
    lire = lambda nom: np.array([s.lire(nom, k).reshape(npl, nb) for k in range(len(s.temps))])
    return dict(noeuds=noeuds, nplan=npl, temps=s.temps, date_origine=s.date_origine,
                Z=lire("ELEVATION Z"), U=lire("VELOCITY U"), V=lire("VELOCITY V"))
