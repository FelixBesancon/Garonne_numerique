"""Vent et pression d'Open-Meteo (modèle AROME de Météo-France), sur la zone du maillage.

Gironde XL reçoit le vent d'Open-Meteo en un seul point (45,4° N ; 0,8° O) pour tout l'estuaire. Ici, on fait nos
propres appels, au centre de la zone ou sur une grille de points qui couvre le domaine (FINESSES) :

- **un point** : le vent reste uniforme, mais il est pris au centre de la zone ; il va dans `meteo.dat` (fichier
  texte, comme Gironde XL) ;
- **grille** : des points tous les 2,5 km ou 1,5 km, interpolés sur les nœuds du maillage, heure par heure ; ils
  vont dans `meteo.slf` (fichier binaire de TELEMAC : WIND VELOCITY U, WIND VELOCITY V, SURFACE PRESSURE et
  AIR TEMPERATURE à chaque nœud, les noms que TELEMAC cherche dans un « BINARY ATMOSPHERIC DATA FILE »).

Source : AROME France HD (mailles d'environ 1,5 km), disponible dans l'archive des prévisions d'Open-Meteo depuis le
13/11/2022. Une variable absente d'AROME HD est reprise du mélange Météo-France d'Open-Meteo (MODELE_SECOURS).
Le vent d'Open-Meteo est donné en vitesse et direction d'où il vient, par rapport au nord géographique ; il est
remis en composantes selon les axes Lambert-93 (correction de la convergence des méridiens, environ 2,5° à
Bordeaux). Les réponses sont gardées dans <données>/entrees/open_meteo/ : une relance ne retélécharge rien.

Félix Besançon
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
from scipy.spatial import cKDTree

from garonne import config

URL_ARCHIVE = "https://historical-forecast-api.open-meteo.com/v1/forecast"
URL_PREVISION = "https://api.open-meteo.com/v1/forecast"
MODELE = "meteofrance_arome_france_hd"
MODELE_SECOURS = "meteofrance_seamless"
LIBELLE_MODELE = "AROME France HD (Météo-France), environ 1,5 km"
VARIABLES = ("wind_speed_10m", "wind_direction_10m", "pressure_msl", "temperature_2m")
TEMPERATURE_DEFAUT_C = 15.0   # sans température d'Open-Meteo (TELEMAC la lit, mais sans échange de chaleur ne s'en sert pas)
ARCHIVE_DEPUIS = pd.Timestamp("2022-11-13", tz="UTC")
JOURS_ARCHIVE = 3          # au-delà de 3 jours dans le passé, l'archive ; sinon, l'API des prévisions
POINTS_PAR_APPEL = 100     # une liste de points par appel (Open-Meteo en accepte 1000, l'adresse reste courte ainsi)
POINTS_MAX = 2500          # Open-Meteo compte un appel par point (600 par minute, 10 000 par jour) : au-delà, la
                           # grille est élargie (estuaire complet : environ 2 900 points à 2,5 km, 7 200 à 1,5 km)
ESSAIS_429 = 5             # trop d'appels en une minute : on attend une minute, 5 fois au plus

# (libellé, espacement de la grille en m ; None = un seul point, au centre de la zone)
FINESSES = {
    "point": ("Un point au centre de la zone (vent uniforme)", None),
    "grille_2500": ("Grille d'environ 2,5 km", 2500.0),
    "grille_1500": ("Grille d'environ 1,5 km (finesse d'AROME)", 1500.0),
}
FINESSE_DEFAUT = "grille_2500"

_VERS_WGS84 = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)


@dataclass
class Champ:
    """Vent et pression aux points d'Open-Meteo, au pas horaire, en heure UTC."""
    temps: pd.DatetimeIndex
    x: np.ndarray              # points, Lambert-93
    y: np.ndarray
    vent_x: np.ndarray         # (temps, points), m/s, vers où il souffle, axes Lambert-93
    vent_y: np.ndarray
    pression: np.ndarray       # Pa, ramenée au niveau de la mer
    temperature: np.ndarray    # °C, à 2 m
    finesse: str = FINESSE_DEFAUT
    pas_m: float | None = None  # espacement réel de la grille (élargi au-delà de POINTS_MAX points)

    @property
    def grille(self) -> bool:
        return FINESSES[self.finesse][1] is not None

    def au_point(self, x: float, y: float, tau: pd.DatetimeIndex) -> pd.DataFrame:
        """Série vent_x, vent_y, pression au point (x, y) (point d'Open-Meteo le plus proche), aux instants tau
        (interpolée dans le temps ; avant ou après les données, la valeur du bord)."""
        k = int(np.argmin(np.hypot(self.x - x, self.y - y)))
        return _dans_le_temps(self.temps, tau, {"vent_x": self.vent_x[:, k], "vent_y": self.vent_y[:, k],
                                                 "pression": self.pression[:, k]})

    def aux_noeuds(self, xn: np.ndarray, yn: np.ndarray, tau: pd.DatetimeIndex) -> dict:
        """Valeurs aux nœuds (xn, yn) aux instants tau : interpolation linéaire entre les points d'Open-Meteo
        (le plus proche hors de leur enveloppe), puis dans le temps. Renvoie {nom: tableau (len(tau), nœuds)}."""
        pts = np.c_[self.x, self.y]
        sortie = {}
        for nom in ("vent_x", "vent_y", "pression", "temperature"):
            val = getattr(self, nom)
            if len(pts) >= 3:
                lin = LinearNDInterpolator(pts, val.T)
                espace = lin(xn, yn)                              # (nœuds, temps)
                trous = np.isnan(espace[:, 0])
                if trous.any():
                    espace[trous] = NearestNDInterpolator(pts, val.T)(xn[trous], yn[trous])
            else:
                espace = np.repeat(val.mean(axis=1)[None, :], len(xn), axis=0)
            sortie[nom] = _interp_temps(self.temps, tau, espace.T)
        return sortie

    def en_dict(self) -> dict:
        return dict(source="Open-Meteo", modele=LIBELLE_MODELE, finesse=self.finesse,
                    finesse_libelle=FINESSES[self.finesse][0], points=int(len(self.x)),
                    espacement_m=None if self.pas_m is None else round(self.pas_m),
                    debut_utc=self.temps[0].isoformat(), fin_utc=self.temps[-1].isoformat())


def _interp_temps(t: pd.DatetimeIndex, tau: pd.DatetimeIndex, valeurs: np.ndarray) -> np.ndarray:
    xs = (t - t[0]).total_seconds().to_numpy()
    xt = np.clip((tau - t[0]).total_seconds().to_numpy(), xs[0], xs[-1])
    i = np.clip(np.searchsorted(xs, xt, side="right") - 1, 0, len(xs) - 2) if len(xs) > 1 else np.zeros(len(xt), int)
    if len(xs) == 1:
        return np.repeat(valeurs[:1], len(xt), axis=0)
    w = ((xt - xs[i]) / (xs[i + 1] - xs[i]))[:, None]
    return valeurs[i] * (1 - w) + valeurs[i + 1] * w


def _dans_le_temps(t, tau, colonnes: dict) -> pd.DataFrame:
    return pd.DataFrame({k: _interp_temps(t, tau, np.asarray(v)[:, None])[:, 0] for k, v in colonnes.items()},
                        index=tau)


# ---------------------------------------------------------------- les points
def points_de_la_zone(xn: np.ndarray, yn: np.ndarray, centre: tuple[float, float], finesse: str) -> tuple:
    """Points d'appel en Lambert-93 et espacement réel : le centre de la zone, ou une grille régulière sur l'emprise
    du maillage (plus une maille de marge), sans les points à plus d'une maille et demie de tout nœud (terre
    lointaine). Au-delà de POINTS_MAX points (estuaire complet), la grille est élargie de 25 % en 25 %."""
    pas = FINESSES[finesse][1]
    if pas is None:
        return np.array([centre[0]]), np.array([centre[1]]), None
    arbre = cKDTree(np.c_[xn, yn])
    while True:
        gx = np.arange(np.floor(xn.min() / pas) * pas - pas, xn.max() + 2 * pas, pas)
        gy = np.arange(np.floor(yn.min() / pas) * pas - pas, yn.max() + 2 * pas, pas)
        px, py = (a.ravel() for a in np.meshgrid(gx, gy))
        proche = arbre.query(np.c_[px, py])[0] <= 1.5 * pas
        if proche.sum() <= POINTS_MAX:
            return px[proche], py[proche], float(pas)
        pas *= 1.25


def nombre_de_points(xn, yn, centre, finesse) -> tuple[int, float | None]:
    """Nombre de points d'appel et espacement réel de la grille (None pour un seul point)."""
    px, _, pas = points_de_la_zone(np.asarray(xn, float), np.asarray(yn, float), centre, finesse)
    return len(px), pas


def convergence_deg(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Angle (degrés, sens horaire) entre le nord du quadrillage Lambert-93 et le nord géographique : un cap
    géographique θ vaut θ + convergence en cap Lambert. Calculé avec pyproj (pas de formule à retenir)."""
    vers_l93 = Transformer.from_crs("EPSG:4326", "EPSG:2154", always_xy=True)
    x0, y0 = vers_l93.transform(lon, lat)
    x1, y1 = vers_l93.transform(lon, np.asarray(lat) + 0.01)
    return np.degrees(np.arctan2(np.asarray(x1) - x0, np.asarray(y1) - y0))


def composantes(vitesse, direction, convergence) -> tuple[np.ndarray, np.ndarray]:
    """Vitesse et direction d'où vient le vent (nord géographique) → composantes vers où il souffle, axes
    Lambert-93. Un vent du nord (0°) souffle vers le sud : composante y négative."""
    cap = np.radians(np.asarray(direction) + 180.0 + np.asarray(convergence))
    return vitesse * np.sin(cap), vitesse * np.cos(cap)


# ---------------------------------------------------------------- les appels
def _url(debut: pd.Timestamp, fin: pd.Timestamp, maintenant: pd.Timestamp | None = None) -> str:
    maintenant = maintenant or pd.Timestamp.now(tz="UTC")
    return URL_ARCHIVE if fin < maintenant - pd.Timedelta(days=JOURS_ARCHIVE) else URL_PREVISION


def requete_http(url: str, timeout: int = 60):
    """Un appel GET qui renvoie le JSON. Remplaçable dans les tests."""
    return json.load(urllib.request.urlopen(url, timeout=timeout))


def _appel(lats, lons, debut, fin, modele, variables, requete, attente_s: float = 60.0) -> list[dict]:
    params = dict(latitude=",".join(f"{v:.5f}" for v in lats), longitude=",".join(f"{v:.5f}" for v in lons),
                  hourly=",".join(variables), models=modele, wind_speed_unit="ms", timezone="GMT",
                  start_date=f"{debut:%Y-%m-%d}", end_date=f"{fin:%Y-%m-%d}")
    url = _url(debut, fin) + "?" + urllib.parse.urlencode(params, safe=",")
    for essai in range(ESSAIS_429 + 1):
        try:
            rep = requete(url)
            return rep if isinstance(rep, list) else [rep]
        except urllib.error.HTTPError as erreur:
            if erreur.code == 429 and essai < ESSAIS_429:
                print(f"   Open-Meteo : trop d'appels en une minute, nouvel essai dans {attente_s:.0f} s…")
                time.sleep(attente_s)
                continue
            detail = erreur.read().decode("utf-8", "replace")[:300] if hasattr(erreur, "read") else ""
            raise ValueError(f"Open-Meteo a refusé l'appel ({erreur.code}) : {detail}") from erreur
        except (urllib.error.URLError, TimeoutError, OSError) as erreur:
            raise ValueError(f"Open-Meteo injoignable ({erreur}) : vérifier l'accès à internet, ou choisir la "
                             f"source « Gironde XL ».") from erreur
    raise ValueError("Open-Meteo : trop d'appels, réessayer dans quelques minutes.")


def _tableaux(reponses: list[dict], variables) -> tuple[pd.DatetimeIndex, dict]:
    temps = pd.DatetimeIndex(pd.to_datetime(reponses[0]["hourly"]["time"]), tz="UTC")
    return temps, {v: np.array([[np.nan if a is None else a for a in r["hourly"].get(v, [None] * len(temps))]
                                for r in reponses], float).T for v in variables}       # (temps, points)


def telecharger(px, py, debut, fin, requete=None, progression: bool = True) -> tuple[pd.DatetimeIndex, dict]:
    """Vent et pression aux points (Lambert-93), de debut à fin (UTC, jours entiers), par paquets de points.
    Une variable sans valeur dans AROME HD est reprise du mélange Météo-France."""
    requete = requete or requete_http
    lons, lats = _VERS_WGS84.transform(np.asarray(px, float), np.asarray(py, float))
    lons, lats = np.atleast_1d(lons), np.atleast_1d(lats)
    paquets = [slice(i, i + POINTS_PAR_APPEL) for i in range(0, len(lats), POINTS_PAR_APPEL)]
    temps, valeurs = None, {v: [] for v in VARIABLES}
    for k, s in enumerate(paquets):
        if progression and len(paquets) > 1:
            print(f"   Open-Meteo : points {s.start + 1} à {min(s.stop, len(lats))} sur {len(lats)}", flush=True)
        t, vals = _tableaux(_appel(lats[s], lons[s], debut, fin, MODELE, VARIABLES, requete), VARIABLES)
        manquantes = [v for v in VARIABLES if np.isnan(vals[v]).all()]
        if manquantes:
            _, secours = _tableaux(_appel(lats[s], lons[s], debut, fin, MODELE_SECOURS, manquantes, requete), manquantes)
            vals.update(secours)
        temps = t if temps is None else temps
        for v in VARIABLES:
            valeurs[v].append(vals[v])
    return temps, {v: np.concatenate(valeurs[v], axis=1) for v in VARIABLES}


def _combler(temps: pd.DatetimeIndex, a: np.ndarray, nom: str) -> np.ndarray:
    """Trous isolés (fin de prévision, heure manquante) : interpolés dans le temps, ou valeur du bord."""
    df = pd.DataFrame(a, index=temps).interpolate(limit_direction="both")
    if df.isna().any().any():
        raise ValueError(f"Open-Meteo n'a pas donné de « {nom} » sur cette période : choisir la source « Gironde XL ».")
    return df.to_numpy()


def champ(xn, yn, centre, debut, fin, finesse: str = FINESSE_DEFAUT, requete=None, cache: bool = True) -> Champ:
    """Vent et pression d'Open-Meteo sur la zone, de debut à fin (UTC). Gardé dans entrees/open_meteo/."""
    if finesse not in FINESSES:
        raise ValueError(f"Finesse inconnue : {finesse} ({', '.join(FINESSES)})")
    debut, fin = pd.Timestamp(debut).tz_convert("UTC"), pd.Timestamp(fin).tz_convert("UTC")
    if debut < ARCHIVE_DEPUIS:
        raise ValueError(f"AROME HD n'est archivé par Open-Meteo que depuis le {ARCHIVE_DEPUIS:%d/%m/%Y} : choisir la "
                         f"source « Gironde XL ».")
    px, py, pas = points_de_la_zone(np.asarray(xn, float), np.asarray(yn, float), centre, finesse)
    jour0, jour1 = debut.floor("D"), fin.ceil("D")
    cle = hashlib.sha1(np.round(np.r_[px, py]).astype(np.int64).tobytes()).hexdigest()[:10]
    fichier = config.dossier_entree("open_meteo") / f"{finesse}_{cle}_{jour0:%Y%m%d}_{jour1:%Y%m%d}.npz"
    z = np.load(fichier) if cache and fichier.exists() else None
    if z is not None and all(v in z for v in VARIABLES):
        temps = pd.DatetimeIndex(pd.to_datetime(z["temps"]), tz="UTC")
        vals = {v: z[v] for v in VARIABLES}
    else:                                   # pas encore téléchargé (ou cache d'une version sans température)
        temps, vals = telecharger(px, py, jour0, jour1, requete)
        if cache:
            fichier.parent.mkdir(parents=True, exist_ok=True)
            np.savez_compressed(fichier, temps=temps.tz_localize(None).to_numpy().astype("datetime64[s]"),
                                **vals)
    vitesse = _combler(temps, vals["wind_speed_10m"], "vitesse du vent")
    direction = _combler(temps, vals["wind_direction_10m"], "direction du vent")
    pression = _combler(temps, vals["pressure_msl"], "pression") * 100.0           # hPa → Pa
    temperature = (np.full_like(pression, TEMPERATURE_DEFAUT_C) if np.isnan(vals["temperature_2m"]).all()
                   else _combler(temps, vals["temperature_2m"], "température"))
    lons, lats = _VERS_WGS84.transform(px, py)
    vx, vy = composantes(vitesse, direction, convergence_deg(np.atleast_1d(lons), np.atleast_1d(lats))[None, :])
    garde = (temps >= debut - pd.Timedelta(hours=1)) & (temps <= fin + pd.Timedelta(hours=1))
    return Champ(temps[garde], px, py, vx[garde], vy[garde], pression[garde], temperature[garde], finesse, pas)
