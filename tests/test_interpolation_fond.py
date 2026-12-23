"""Fond aux nœuds du maillage : les trois méthodes d'interpolation."""
import numpy as np
import pytest

from garonne.maillage import fond as fond_mod


def _fond():
    """Carrés de 5 m sur 200 m × 200 m : une pente douce, et un creux d'un seul carré au milieu."""
    g = np.arange(0, 200, 5.0) + 2.5
    fx, fy = (a.ravel() for a in np.meshgrid(g, g))
    fz = 8 + fx / 100
    creux = (np.abs(fx - 102.5) < 1) & (np.abs(fy - 102.5) < 1)
    fz = np.where(creux, fz + 5, fz)
    return fx, fy, fz


@pytest.mark.parametrize("methode", list(fond_mod.INTERPOLATIONS))
def test_methodes_sur_une_pente(methode):
    fx, fy, fz = _fond()
    x, y = np.array([50.0, 150.0]), np.array([50.0, 150.0])
    f = fond_mod.fond_aux_noeuds(x, y, fx, fy, fz, interpolation=methode, tailles_noeuds=np.full(2, 20.0))
    assert np.allclose(f.profondeur_zh, 8 + x / 100, atol=0.05)        # sur la pente, les trois s'accordent


def test_moyenne_locale_lisse_un_carre_isole():
    """Un nœud de maille 30 m posé sur un creux d'un seul carré : la linéaire prend le creux, la moyenne le dilue."""
    fx, fy, fz = _fond()
    x, y = np.array([102.5]), np.array([102.5])
    lin = fond_mod.fond_aux_noeuds(x, y, fx, fy, fz, interpolation="lineaire").profondeur_zh[0]
    moy = fond_mod.fond_aux_noeuds(x, y, fx, fy, fz, interpolation="moyenne",
                                   tailles_noeuds=np.array([30.0])).profondeur_zh[0]
    assert lin > 13 and moy < lin - 3


def test_methode_inconnue():
    fx, fy, fz = _fond()
    with pytest.raises(ValueError):
        fond_mod.fond_aux_noeuds(np.array([1.0]), np.array([1.0]), fx, fy, fz, interpolation="spline")
