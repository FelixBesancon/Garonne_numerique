"""La carte du notebook 2 reste sur la région de l'estuaire."""
import pytest

pytest.importorskip("ipyleaflet")

from garonne.maillage.carte import LIMITES, ZOOM_MIN, _carte  # noqa: E402


def test_carte_ramenee_dans_la_region():
    carte = _carte("300px", 12)
    carte.center = (48.86, 2.35)                       # Paris : hors de la région
    (sud, ouest), (nord, est) = LIMITES
    assert sud <= carte.center[0] <= nord and ouest <= carte.center[1] <= est
    assert carte.min_zoom == ZOOM_MIN
