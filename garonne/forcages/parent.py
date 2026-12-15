"""Résultats du modèle parent (Gironde XL 3D) déposés dans <données>/entrees/gironde_xl/simulations/.

**Pourquoi il en faut.** Le modèle local ne couvre qu'un morceau du fleuve. À ses deux sections ouvertes,
il faut lui imposer à chaque instant le niveau et les courants sur toute la hauteur d'eau : c'est le
modèle parent qui les fournit. Les marégraphes du SHOM ne donnent qu'un niveau, en quelques points, et
aucun courant : ils servent à **corriger** le modèle parent (recalage), pas à le remplacer. Il faut donc
une simulation de Gironde XL qui couvre la période étudiée.

Une simulation de Gironde XL = deux fichiers Sélafin, déposés tels quels :

- `…gir2d…_AAAAMMJJ_3j.slf` : résultats 2D (surface libre, vitesses moyennes, fond…), avec sa date ;
- `…gir3d…_AAAAMMJJ_3j.slf` : résultats 3D (9 plans : cote Z, U, V), **sans date** (1970) : on prend
  celle du 2D jumeau, reconnu par la date AAAAMMJJ du nom. Un extrait 3D autour d'une zone convient.

Chaque simulation couvre J 00 h → J+3 00 h UTC au pas horaire, mais repart d'un état figé : ses
`CHAUFFE_PARENT_H` premières heures ne sont pas fiables et ne sont jamais utilisées.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.tri import LinearTriInterpolator, Triangulation
from scipy.spatial import cKDTree

from garonne import config
from garonne.telemac.selafin import Selafin

CHAUFFE_PARENT_H = 5.0
MOTIF_DATE = re.compile(r"(20\d{2})(\d{2})(\d{2})")


def dossier_entrees() -> Path:
    """Dossier imposé où déposer les simulations de Gironde XL."""
    return config.dossier_entree("gironde_xl_simulations")


@dataclass
class Simulation:
    debut: pd.Timestamp                 # J 00 h UTC
    fichier_2d: Path | None
    fichier_3d: Path | None
    fin: pd.Timestamp | None = None

    @property
    def debut_fiable(self) -> pd.Timestamp:
        return self.debut + pd.Timedelta(hours=CHAUFFE_PARENT_H)

    @property
    def complete(self) -> bool:
        return self.fichier_2d is not None and self.fichier_3d is not None

    def couvre(self, debut, fin) -> bool:
        return self.complete and self.debut_fiable <= pd.Timestamp(debut) and pd.Timestamp(fin) <= self.fin

    def libelle(self) -> str:
        etat = "" if self.complete else (" (2D seul)" if self.fichier_3d is None else " (3D seul)")
        return (f"{self.debut:%d/%m/%Y} : fiable du {self.debut_fiable:%d/%m %H:%M} au "
                f"{self.fin:%d/%m %H:%M} UTC{etat}" if self.fin is not None else f"{self.debut:%d/%m/%Y}{etat}")


def _utc(t) -> pd.Timestamp:
    t = pd.Timestamp(t)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _date_nom(chemin: Path) -> pd.Timestamp | None:
    m = MOTIF_DATE.search(chemin.name)
    return pd.Timestamp(f"{m.group(1)}-{m.group(2)}-{m.group(3)}", tz="UTC") if m else None


def inventaire(dossier: Path | None = None) -> list[Simulation]:
    """Les simulations déposées, de la plus récente à la plus ancienne."""
    dossier = Path(dossier or dossier_entrees())
    if not dossier.exists():
        return []
    par_date: dict[pd.Timestamp, dict] = {}
    for chemin in sorted(dossier.rglob("*.slf")):
        try:
            s = Selafin.ouvrir(chemin)
        except Exception:
            continue
        date = _utc(s.date_origine) if s.date_origine and s.date_origine.year > 1990 else _date_nom(chemin)
        if date is None:
            continue
        cle = _date_nom(chemin) or date.normalize()
        entree = par_date.setdefault(cle, {"debut": None, "2d": None, "3d": None, "fin": None})
        if s.nplan > 1:
            entree["3d"] = chemin
        else:
            entree["2d"] = chemin
            entree["debut"] = date
            entree["fin"] = date + pd.Timedelta(seconds=float(s.temps[-1]))
    sims = []
    for cle, e in par_date.items():
        debut = e["debut"] or cle
        fin = e["fin"]
        if fin is None and e["3d"] is not None:
            s3 = Selafin.ouvrir(e["3d"])
            fin = debut + pd.Timedelta(seconds=float(s3.temps[-1]))
        sims.append(Simulation(debut, e["2d"], e["3d"], fin))
    return sorted(sims, key=lambda s: s.debut, reverse=True)


def choisir(simulations: list[Simulation], debut, fin) -> Simulation | None:
    """La simulation la plus récente dont la partie fiable couvre [debut, fin]."""
    for s in simulations:
        if s.couvre(debut, fin):
            return s
    return None


# ---------------------------------------------------------------- lecture
class _Interpolateur:
    """Interpolation linéaire sur le maillage horizontal du parent ; plus proche nœud hors maillage."""

    def __init__(self, s: Selafin, x, y):
        n2 = s.npoin2
        self.n2 = n2
        tri = Triangulation(s.x[:n2], s.y[:n2], s.triangles_2d())
        self.x, self.y = np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(y, float))
        self.tri = tri
        self.dedans = tri.get_trifinder()(self.x, self.y) >= 0
        self.proche = cKDTree(np.c_[s.x[:n2], s.y[:n2]]).query(np.c_[self.x, self.y])[1]

    def __call__(self, champ_plan: np.ndarray) -> np.ndarray:
        v = np.asarray(LinearTriInterpolator(self.tri, champ_plan)(self.x, self.y).filled(np.nan))
        v[~self.dedans] = champ_plan[self.proche[~self.dedans]]
        return v


def _temps(s: Selafin, debut: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.DatetimeIndex([debut + pd.Timedelta(seconds=float(t)) for t in s.temps])


@lru_cache(maxsize=8)
def serie_surface(fichier_2d: str, debut: pd.Timestamp, x: float, y: float) -> pd.Series:
    """Surface libre du parent (m IGN69) en un point, au pas du fichier (horaire)."""
    s = Selafin.ouvrir(fichier_2d)
    nom = next(v for v in s.variables if v.upper() in ("FREE SURFACE", "SURFACE LIBRE"))
    interp = _Interpolateur(s, [x], [y])
    valeurs = [float(interp(s.lire(nom, k)[:s.npoin2])[0]) for k in range(len(s.temps))]
    return pd.Series(valeurs, index=_temps(s, debut), name="parent")


NOMS_METEO = {"vent_x": ("WIND ALONG X", "VENT X"), "vent_y": ("WIND ALONG Y", "VENT Y"),
              "pression": ("AIR PRESSURE", "PRESSION ATMOSPH")}


@lru_cache(maxsize=8)
def serie_meteo(fichier_2d: str, debut: pd.Timestamp, x: float, y: float) -> pd.DataFrame | None:
    """Vent (composantes x, y en m/s, vers où il souffle) et pression de l'air (Pa) du parent en un point, au pas du
    fichier. None si le fichier n'a pas de vent. Dans Gironde XL, le vent est le même partout (un seul point
    Open-Meteo, fichier texte du modèle) : le point choisi ne change donc rien, sauf pour un autre parent."""
    s = Selafin.ouvrir(fichier_2d)
    trouves = {}
    for cle, noms in NOMS_METEO.items():
        for v in s.variables:
            if v.upper().startswith(noms):
                trouves[cle] = v
                break
    if "vent_x" not in trouves or "vent_y" not in trouves:
        return None
    interp = _Interpolateur(s, [x], [y])
    lignes = {cle: [float(interp(s.lire(nom, k)[:s.npoin2])[0]) for k in range(len(s.temps))]
              for cle, nom in trouves.items()}
    df = pd.DataFrame(lignes, index=_temps(s, debut))
    if "pression" in df and df.pression.median() < 2000:          # en hPa (mbar) : passer en Pa
        df["pression"] *= 100
    return df


def champs_bord(sim: Simulation, x, y) -> dict:
    """Cote des plans, U et V du parent aux points (x, y) : tableaux (pas, plans, points)."""
    s = Selafin.ouvrir(sim.fichier_3d)
    n2, npl = s.npoin2, s.nplan
    interp = _Interpolateur(s, x, y)
    sortie = {}
    for nom, cle in (("ELEVATION Z", "Z"), ("VELOCITY U", "U"), ("VELOCITY V", "V")):
        tab = np.empty((len(s.temps), npl, len(interp.x)))
        for k in range(len(s.temps)):
            champ = s.lire(nom, k)
            for j in range(npl):
                tab[k, j] = interp(champ[j * n2:(j + 1) * n2])
        sortie[cle] = tab
    sortie["temps"] = _temps(s, sim.debut)
    return sortie
