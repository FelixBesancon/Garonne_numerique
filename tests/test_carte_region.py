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


def test_punaise_et_reperes_autour():
    from garonne.maillage import chaine, domaines
    from garonne.maillage.carte import CarteZone, _latlon, reperes_autour

    geometrie = chaine.geometrie_parent()
    eau = domaines.contour_parent(str(geometrie))
    distance = chaine.distance_a_la_mer(geometrie)
    amont, aval = reperes_autour(eau, 419487.0, 6440170.0, 1500, distance)
    assert abs(((amont[0] - aval[0]) ** 2 + (amont[1] - aval[1]) ** 2) ** .5 - 1500) < 1
    carte = CarteZone(eau, distance_mer=distance)
    assert carte.autour.disabled
    carte._clic(type="click", coordinates=_latlon(419487.0, 6440170.0))      # sur le fleuve : punaise posée
    assert not carte.autour.disabled
    carte._autour()
    assert carte._reperes_visibles and carte.autour.disabled                 # repères placés, punaise retirée
    carte._clic(type="click", coordinates=_latlon(430000.0, 6420000.0))      # en ville : pas de punaise
    assert carte.autour.disabled
