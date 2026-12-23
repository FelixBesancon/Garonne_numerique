"""Vent et pression d'Open-Meteo (étape 3) : appels simulés, sans internet."""
import urllib.error
import urllib.parse

import numpy as np
import pandas as pd
import pytest

from garonne import controles as ctl
from garonne import exports
from garonne.forcages import chaine as fch
from garonne.forcages import open_meteo as om
from garonne.forcages import parent
from garonne.modelisation import chaine as mod
from garonne.references import maregraphes
from garonne.telemac.selafin import Selafin

import test_forcages as tf


class FauxOpenMeteo:
    """Répond comme Open-Meteo : vent d'ouest (270°) qui forcit vers l'est, sans pression dans AROME HD (reprise du
    modèle de secours). Compte les appels."""

    def __init__(self):
        self.appels = []

    def __call__(self, url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.appels.append(q)
        lons = [float(v) for v in q["longitude"][0].split(",")]
        temps = pd.date_range(q["start_date"][0], pd.Timestamp(q["end_date"][0]) + pd.Timedelta(hours=23), freq="h")
        variables = q["hourly"][0].split(",")
        hd = q["models"][0] == om.MODELE
        rep = []
        for lon in lons:
            h = {"time": [f"{t:%Y-%m-%dT%H:%M}" for t in temps]}
            for v in variables:
                if v == "wind_speed_10m":
                    h[v] = [8.0 + 100 * (lon + 0.6)] * len(temps)
                elif v == "wind_direction_10m":
                    h[v] = [270.0] * len(temps)
                elif v == "pressure_msl":
                    h[v] = [None] * len(temps) if hd else [1012.0] * len(temps)
            rep.append({"hourly": h})
        return rep


def _obs(site, debut, fin):
    return tf.shom_ign69(pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")) \
        + maregraphes.MAREGRAPHES[site]["dzhref"]


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    monkeypatch.setenv("GARONNE_TELEMAC", str(tmp_path / "telemac"))
    m = tf._maillage_essai(tmp_path, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    tf._ecrire_parent(d)
    return m, parent.inventaire()[0]


def test_composantes_et_convergence():
    lon, lat = np.array([-0.6]), np.array([45.0])
    conv = om.convergence_deg(lon, lat)
    assert 2.0 < conv[0] < 3.2                       # le nord géographique penche vers l'est du quadrillage
    vx, vy = om.composantes(np.array([10.0]), np.array([270.0]), conv)    # vent d'ouest : souffle vers l'est
    assert vx[0] > 9.8 and abs(vy[0]) < 1.0 and vy[0] < 0                # cap 90° + convergence


def test_un_point(base):
    m, sim = base
    faux = FauxOpenMeteo()
    res = fch.calculer(m, sim, tf.JOUR + pd.Timedelta(hours=20), duree_h=12, observations=_obs,
                       vent="open_meteo", finesse_vent="point", requete_meteo=faux)
    assert len(faux.appels) == 2                                         # AROME HD, puis la pression de secours
    assert np.allclose(res.meteo.pression, 101200.0)
    assert "Open-Meteo, au centre" in ctl.texte(res.controles)
    fch.exporter(res)
    texte = (res.dossier / "meteo.dat").read_text()
    assert "Open-Meteo" in texte and not (res.dossier / "meteo.slf").exists()
    man = exports.ouvrir(res.dossier).manifeste
    assert man["meteo"]["source"] == "Open-Meteo" and man["meteo"]["format"] == "texte"
    assert man["reglages"]["finesse_vent"] == "point"
    # relance : le cache sert, aucun appel
    def injoignable(url):
        raise urllib.error.URLError("pas de réseau")
    fch.calculer(m, sim, tf.JOUR + pd.Timedelta(hours=20), duree_h=12, observations=_obs, vent="open_meteo",
                 finesse_vent="point", requete_meteo=injoignable)


def test_injoignable(base):
    m, sim = base
    def injoignable(url):
        raise urllib.error.URLError("pas de réseau")
    with pytest.raises(ValueError, match="Gironde XL"):
        fch.calculer(m, sim, tf.JOUR + pd.Timedelta(hours=20), duree_h=12, observations=_obs, vent="open_meteo",
                     finesse_vent="grille_2500", requete_meteo=injoignable)


def test_grille_vers_meteo_slf_et_modele(base):
    m, sim = base
    res = fch.calculer(m, sim, tf.JOUR + pd.Timedelta(hours=20), duree_h=24, observations=_obs,
                       vent="open_meteo", finesse_vent="grille_1500", requete_meteo=FauxOpenMeteo())
    assert res.meteo_grille and len(res.champ_meteo.x) > 1
    assert fch.figure_vent(res) is not None
    fch.figure_carte_vent(res).savefig(base[0].dossier.parent / "carte_vent.png", dpi=70)
    fch.exporter(res)
    g = Selafin.ouvrir(res.dossier / "meteo.slf")
    assert [v.strip() for v in g.variables] == ["WIND VELOCITY U", "WIND VELOCITY V", "SURFACE PRESSURE",
                                                "AIR TEMPERATURE"]
    assert g.npoin == len(res.maillage.x) and g.temps[0] == 0
    assert g.temps[-1] / 3600 >= (res.fin - res.depart).total_seconds() / 3600
    vx = g.lire("WIND VELOCITY U", 0)
    assert vx.max() - vx.min() > 0.1 and (vx > 0).all()                 # le vent varie d'ouest en est
    assert np.allclose(g.lire("SURFACE PRESSURE", 0), 101200.0)
    assert np.allclose(g.lire("AIR TEMPERATURE", 0), om.TEMPERATURE_DEFAUT_C)
    f = exports.ouvrir(res.dossier)
    assert f.manifeste["meteo"]["format"] == "binaire"
    modele = mod.calculer(m, f, "essai", duree_h=9)
    assert "BINARY ATMOSPHERIC DATA FILE = 'meteo.slf'" in modele.cas and "OPTION FOR WIND             = 3" in modele.cas
    assert ctl.exportable(modele.controles), ctl.texte(modele.controles)
    assert (mod.exporter(modele).dossier / "meteo.slf").exists()


def test_points_de_la_grille():
    x = np.array([0.0, 10000.0, 10000.0, 0.0]) + 420000
    y = np.array([0.0, 0.0, 3000.0, 3000.0]) + 6440000
    n25, pas25 = om.nombre_de_points(x, y, (425000, 6441500), "grille_2500")
    n15, _ = om.nombre_de_points(x, y, (425000, 6441500), "grille_1500")
    assert om.nombre_de_points(x, y, (425000, 6441500), "point") == (1, None) and 1 < n25 < n15 and pas25 == 2500


def test_grille_elargie(monkeypatch):
    """Trop de points pour Open-Meteo : la grille s'élargit jusqu'à passer sous POINTS_MAX."""
    monkeypatch.setattr(om, "POINTS_MAX", 20)
    g = np.arange(0, 30000, 500.0)
    x, y = (a.ravel() + b for a, b in zip(np.meshgrid(g, g), (420000, 6440000)))
    n, pas = om.nombre_de_points(x, y, (435000, 6455000), "grille_1500")
    assert n <= 20 and pas > 1500
