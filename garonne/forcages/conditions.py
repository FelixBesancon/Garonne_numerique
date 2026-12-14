"""Conditions aux deux sections ouvertes : cote des plans, U et V à chaque nœud, recalés sur le SHOM.

Méthode du modèle Ambès v3.1 (10/12/2026), rendue générique :

1. on lit le parent (cote des plans, U, V) aux nœuds des sections, aux instants du parent qui
   correspondent aux instants réels (déformation du temps, voir recalage.py) ;
2. la surface libre est corrigée (correction du marégraphe, la même sur les deux sections) et les
   plans sont redistribués entre le fond du parent et la nouvelle surface ;
3. sur les bancs, la vitesse est réduite quand il y a moins de 1 m d'eau chez nous ;
4. les vitesses de chaque section sont ajustées pour que son débit soit celui du parent, corrigé du
   rapport de marnage et de la déformation du temps (débit du parent × rapport de marnage × d(temps
   parent)/d(temps réel)). Le débit du parent est calculé avec la profondeur du parent ; le nôtre avec
   notre fond, souvent moins profond (à Ambès, la section du parent est 35 à 55 % plus grande).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator

from garonne.forcages import parent as parent_mod
from garonne.forcages.recalage import Deformation

_trapeze = getattr(np, "trapezoid", None) or np.trapz   # numpy 2 / numpy 1

PROFONDEUR_PLEINE_VITESSE_M = 1.0   # sous 1 m d'eau chez nous, vitesse réduite (bancs découvrants)
FACTEUR_DEBIT_MIN, FACTEUR_DEBIT_MAX = 0.3, 3.0
PART_DEBIT_FIABLE = 0.2             # facteur calculé seulement quand |Q| > 20 % du débit maximal visé


@dataclass
class Conditions:
    tau: pd.DatetimeIndex            # instants réels
    sections: list                   # pour chaque frontière liquide : nœuds (indices à partir de 0)
    noms: list                       # « amont », « aval »
    x: np.ndarray
    y: np.ndarray
    Z: np.ndarray                    # (pas, plans, nœuds) m IGN69
    U: np.ndarray
    V: np.ndarray
    debit_vise: dict                 # nom -> série (m3/s, positif vers l'aval)
    debit_impose: dict
    facteur_vitesses: dict           # nom -> tableau des facteurs

    @property
    def cote_initiale(self) -> float:
        return float(self.Z[0, -1, :].mean())

    @property
    def vitesse_max(self) -> float:
        return float(np.hypot(self.U, self.V).max())


def _moyenne_verticale(champ, Z):
    """Moyenne sur la hauteur d'eau (intégrale sur les plans / hauteur), tableaux (pas, plans, nœuds)."""
    h = np.maximum(Z[:, -1] - Z[:, 0], 1e-3)
    return _trapeze(champ, Z, axis=1) / h


RAISON_PLANS = 1.2


def _largeurs(x, y):
    L = np.r_[0, np.hypot(np.diff(x), np.diff(y))]
    return 0.5 * (np.r_[L[1:], 0] + L)


def construire(sim: parent_mod.Simulation, deform: Deformation, sections: list, noms: list,
               x_noeuds, y_noeuds, fond_noeuds, axe_aval, nplan: int | None = None,
               retouches: bool = True) -> Conditions:
    """Les conditions aux sections, aux instants deform.tau, sur nplan plans (par défaut ceux du parent).

    axe_aval : direction « vers l'aval » des débits, un vecteur pour toutes les sections (tronçon) ou
    une liste, un par section (domaine complet : normale de chaque frontière, orientée vers la mer).
    retouches : réduire la vitesse sur les bancs et ajuster le débit de chaque section sur celui du parent
    (tronçon). Faux pour le domaine complet : ses frontières sont celles de Gironde XL, imposées telles
    quelles (les débits sont seulement calculés pour le rapport)."""
    noeuds = [n for s in sections for n in s]
    xb, yb = np.asarray(x_noeuds)[noeuds], np.asarray(y_noeuds)[noeuds]
    fond = np.asarray(fond_noeuds)[noeuds]
    champs = parent_mod.champs_bord(sim, xb, yb)
    th = (champs["temps"] - champs["temps"][0]).total_seconds().to_numpy() / 3600
    tg = (deform.t_parent - champs["temps"][0]).total_seconds().to_numpy() / 3600
    if tg.min() < th[0] - 1e-6 or tg.max() > th[-1] + 1e-6:
        raise ValueError("La période demandée sort de la simulation du parent")
    Zp, Up, Vp = (PchipInterpolator(th, champs[c], axis=0)(tg) for c in ("Z", "U", "V"))

    # 2. surface corrigée, plans redistribués entre le fond du parent et la nouvelle surface
    zs, zb = Zp[:, -1, :], Zp[:, 0, :]
    zs_new = zs + deform.delta[:, None]
    Z = zb[:, None, :] + (Zp - zb[:, None, :]) * (np.maximum(zs_new - zb, 0) / np.maximum(zs - zb, 1e-3))[:, None, :]
    U, V = Up.copy(), Vp.copy()

    # 3. bancs : vitesse réduite sous 1 m d'eau chez nous
    fac = np.clip((Z[:, -1, :] - fond[None, :]) / PROFONDEUR_PLEINE_VITESSE_M, 0, 1)
    if not retouches:
        fac = np.ones_like(fac)
    U *= fac[:, None, :]
    V *= fac[:, None, :]

    # 4. débit de chaque section ajusté sur celui du parent (corrigé du marnage et du temps)
    directions = np.asarray(axe_aval, float)
    if directions.ndim == 1:
        directions = np.tile(directions, (len(sections), 1))
    debit_vise, debit_impose, facteurs = {}, {}, {}
    debut = 0
    for nom, s, es in zip(noms, sections, directions):
        idx = np.arange(debut, debut + len(s))
        un_parent = _moyenne_verticale(Up * es[0] + Vp * es[1], Zp)        # (pas, nœuds)
        debut += len(s)
        larg = _largeurs(xb[idx], yb[idx])
        q_parent = (un_parent[:, idx] * np.clip(zs[:, idx] - zb[:, idx], 0, None) * larg).sum(1)
        vise = q_parent * deform.ratio * deform.dt_parent
        h_nous = np.clip(Z[:, -1, idx] - fond[idx][None, :], 0, None)
        un_nous = _moyenne_verticale(U[:, :, idx] * es[0] + V[:, :, idx] * es[1], Zp[:, :, idx])
        q_nous = (un_nous * h_nous * larg).sum(1)
        seuil = PART_DEBIT_FIABLE * np.abs(vise).max()
        fiable = (np.abs(q_nous) > seuil) & (np.sign(q_nous) == np.sign(vise))
        fq = np.full(len(vise), np.nan)
        fq[fiable] = vise[fiable] / q_nous[fiable]
        if fiable.any():
            fq = np.interp(np.arange(len(fq)), np.flatnonzero(fiable), fq[fiable])
        else:
            fq = np.ones(len(fq))
        fq = np.clip(fq, FACTEUR_DEBIT_MIN, FACTEUR_DEBIT_MAX) if retouches else np.ones(len(vise))
        U[:, :, idx] *= fq[:, None, None]
        V[:, :, idx] *= fq[:, None, None]
        debit_vise[nom] = pd.Series(vise, index=deform.tau)
        debit_impose[nom] = pd.Series(q_nous * fq, index=deform.tau)
        facteurs[nom] = fq

    # 5. autant de plans que notre maillage (le fichier de bord doit en avoir autant que le calcul)
    if nplan and nplan != Z.shape[1]:
        Z, U, V = replanifier(Z, U, V, nplan)
    return Conditions(deform.tau, sections, noms, xb, yb, Z, U, V, debit_vise, debit_impose, facteurs)


def positions_plans(nplan: int, raison: float = RAISON_PLANS) -> np.ndarray:
    """Position relative des plans entre le fond (0) et la surface (1), comme user_mesh_transf.f (raison 1,2)."""
    k = np.arange(nplan)
    return (1 - raison ** k) / (1 - raison ** (nplan - 1))


def replanifier(Z, U, V, nplan: int):
    """Passe de Z.shape[1] plans à nplan plans (même répartition resserrée près du fond), U et V interpolés
    linéairement selon la position relative dans la colonne d'eau."""
    zb, zs = Z[:, :1, :], Z[:, -1:, :]
    h = np.maximum(zs - zb, 1e-6)
    r_ancien = (Z - zb) / h                                   # (pas, plans, nœuds)
    r_neuf = positions_plans(nplan)
    Zn = zb + r_neuf[None, :, None] * (zs - zb)
    # indice du plan ancien juste en dessous, pour chaque (pas, plan neuf, nœud)
    sup = np.stack([(r_ancien <= r + 1e-12).sum(1) for r in r_neuf], axis=1).clip(1, Z.shape[1] - 1)
    inf = sup - 1
    ra, rb = np.take_along_axis(r_ancien, inf, 1), np.take_along_axis(r_ancien, sup, 1)
    w = np.clip((r_neuf[None, :, None] - ra) / np.maximum(rb - ra, 1e-9), 0, 1)
    Un = (1 - w) * np.take_along_axis(U, inf, 1) + w * np.take_along_axis(U, sup, 1)
    Vn = (1 - w) * np.take_along_axis(V, inf, 1) + w * np.take_along_axis(V, sup, 1)
    return Zn, Un, Vn
