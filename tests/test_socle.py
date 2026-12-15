"""Tests du socle commun : configuration, exports, références verticales, fichiers TELEMAC.

Lancer depuis la racine du dépôt : `python -m pytest tests -q`
Les tests sur les fichiers réels du modèle Ambès v3.1 s'activent si la variable GARONNE_TEST_AMBES
désigne le dossier qui contient ambes_geo.slf, ambes.cli et bord_ambes_20260909.slf.
"""
import os
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from garonne import config, exports
from garonne.references import verticales
from garonne.telemac import bord, frontieres, selafin


@pytest.fixture
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    return tmp_path / "data"


# ---------------------------------------------------------------- configuration
def test_env(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# commentaire\nA=1\nB = 'deux'\nligne sans egal\n", encoding="utf-8")
    assert config.lire_env(f) == {"A": "1", "B": "deux"}


def test_dossier_etape(donnees):
    assert config.dossier_etape("essais") == donnees / "exports" / "4_essai" / "essais"
    assert config.dossier_etape("calculs") == donnees / "exports" / "5_modelisation" / "calculs"
    assert config.dossier_entree("shom") == donnees / "entrees" / "shom"
    with pytest.raises(ValueError):
        config.dossier_etape("inconnue")


# ---------------------------------------------------------------- exports
def test_export_identifiant_stable(donnees):
    e1 = exports.creer("maillages", "ambes_standard", {"fond": "abc"}, {"souilles": 5})
    e2 = exports.creer("maillages", "ambes_standard", {"fond": "abc"}, {"souilles": 5})
    e3 = exports.creer("maillages", "ambes_standard", {"fond": "abc"}, {"souilles": 3})
    assert e1.id == e2.id != e3.id
    assert (e1.dossier / exports.MANIFESTE).exists()
    assert exports.ouvrir(e1.dossier).manifeste["reglages"] == {"souilles": 5}


def test_export_utilisateurs(donnees):
    fond = exports.creer("fonds", "f", {}, {"date": "2026-12-08"})
    maillage = exports.creer("maillages", "m", {"fond": fond.id}, {})
    assert [e.id for e in exports.utilisateurs(fond.id)] == [maillage.id]
    assert exports.trouver(maillage.id).dossier == maillage.dossier


# ---------------------------------------------------------------- références verticales
def test_ecarts_stations():
    assert verticales.ecart_zh(6439630.0) == pytest.approx(1.878)      # Le Marquis
    assert verticales.ecart_zh(6600000.0) == pytest.approx(2.871)      # nord du Verdon
    assert verticales.ecart_zh(6400000.0) == pytest.approx(1.812)      # sud de Bordeaux


def test_formule_gironde_xl_ambes():
    # Formule de t3d_corfon entre 6439630 et 6445438, utilisée pour le modèle Ambès v0 à v3.1
    y = np.array([6440000.0, 6442000.0, 6445000.0])
    attendu = 2.002 - (6445438 - y) * (2.002 - 1.878) / (6445438 - 6439630)
    assert np.allclose(verticales.ecart_zh(y), attendu)


def test_aller_retour_profondeur():
    y = np.array([6440170.0, 6465000.0])
    prof = np.array([10.8, 3.2])
    cote = verticales.profondeur_zh_vers_cote_ign69(prof, y)
    assert np.allclose(verticales.cote_ign69_vers_profondeur_zh(cote, y), prof)
    assert cote[0] == pytest.approx(-10.8 - verticales.ecart_zh(6440170.0))


# ---------------------------------------------------------------- Sélafin
def _maillage_carre():
    x = np.array([0.0, 10, 0, 10]) + 419000
    y = np.array([0.0, 0, 10, 10]) + 6440000
    return x, y, np.array([[0, 1, 3], [0, 3, 2]])


@pytest.mark.parametrize("double", [False, True])
def test_selafin_aller_retour(tmp_path, double):
    x, y, ikle = _maillage_carre()
    d0 = datetime(2026, 9, 9, 16, 40, tzinfo=timezone.utc)
    vals = [[np.arange(4.0) + k, -np.arange(4.0)] for k in range(3)]
    f = selafin.ecrire(tmp_path / "t.slf", x, y, ikle, [("FREE SURFACE", "M"), ("BOTTOM", "M")],
                       [0, 600, 1200], vals, date_origine=d0, double=double)
    s = selafin.Selafin.ouvrir(f)
    assert s.variables == ["FREE SURFACE", "BOTTOM"] and s.double == double
    assert np.allclose(s.x, x, atol=1e-3) and np.allclose(s.y, y, atol=1e-3)
    assert (s.ikle == ikle).all() and s.date_origine == d0
    assert list(s.temps) == [0, 600, 1200]
    assert np.allclose(s.lire("FREE SURFACE", 2), np.arange(4.0) + 2)
    assert s.dates[1] == datetime(2026, 9, 9, 16, 50, tzinfo=timezone.utc)


# ---------------------------------------------------------------- conditions aux limites
def test_cli_aller_retour(tmp_path):
    contour = [0, 1, 3, 2]
    types = ["cote_vitesses", "cote_vitesses", "mur", "mur"]
    f = frontieres.ecrire_cli(tmp_path / "t.cli", contour, types)
    assert frontieres.lire_cli(f) == (contour, types)
    assert frontieres.frontieres_liquides(types) == [(0, 1, "cote_vitesses")]


# ---------------------------------------------------------------- fichier binaire de bord
def test_bord_aller_retour(tmp_path):
    sections = [[0, 1], [3, 2]]
    nt, npl, nb = 3, 9, 4
    Z = np.random.default_rng(0).normal(size=(nt, npl, nb))
    U, V = Z * 0.1, Z * -0.2
    d0 = datetime(2026, 9, 9, 16, 40, tzinfo=timezone.utc)
    f = bord.ecrire_bord(tmp_path / "b.slf", sections, np.arange(4.0) + 4e5, np.arange(4.0) + 6.44e6,
                         [0, 600, 1200], Z, U, V, d0)
    s = selafin.Selafin.ouvrir(f)
    assert s.ndp == 4 and s.nplan == npl and s.nelem == 2 * (npl - 1)
    lu = bord.lire_bord(f)
    assert list(lu["noeuds"]) == [0, 1, 3, 2]
    assert np.allclose(lu["Z"], Z, atol=1e-5) and np.allclose(lu["V"], V, atol=1e-5)


# ---------------------------------------------------------------- fichiers réels du modèle Ambès v3.1
AMBES = os.environ.get("GARONNE_TEST_AMBES")


@pytest.mark.skipif(not AMBES, reason="GARONNE_TEST_AMBES non défini")
def test_fichiers_ambes_v31():
    dossier = Path(AMBES)
    geo = selafin.Selafin.ouvrir(dossier / "ambes_geo.slf")
    assert (geo.npoin, geo.nelem) == (25694, 50648)
    contour, types = frontieres.lire_cli(dossier / "ambes.cli")
    assert len(contour) == 738 and types.count("cote_vitesses") == 152
    assert [t for _, _, t in frontieres.frontieres_liquides(types)] == ["cote_vitesses", "cote_vitesses"]
    b = bord.lire_bord(dossier / "bord_ambes_20260909.slf")
    assert b["Z"].shape == (289, 9, 152)
    assert b["date_origine"] == datetime(2026, 9, 9, 16, 40, tzinfo=timezone.utc)
    # les nœuds du fichier de bord sont exactement les nœuds liquides du .cli
    assert set(b["noeuds"]) == {n for n, t in zip(contour, types) if t == "cote_vitesses"}
