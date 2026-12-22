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


def test_marqueur_et_reperes_autour():
    from garonne.maillage import chaine, domaines
    from garonne.maillage.carte import CarteZone, _latlon, reperes_autour

    geometrie = chaine.geometrie_parent()
    eau = domaines.contour_parent(str(geometrie))
    distance = chaine.distance_a_la_mer(geometrie)
    amont, aval = reperes_autour(eau, 419487.0, 6440170.0, 1500, distance)
    assert abs(((amont[0] - aval[0]) ** 2 + (amont[1] - aval[1]) ** 2) ** .5 - 1500) < 1
    carte = CarteZone(eau, distance_mer=distance)
    assert carte.autour.disabled
    carte._clic(type="click", coordinates=_latlon(419487.0, 6440170.0))      # sur le fleuve : marqueur posé
    assert not carte.autour.disabled
    carte._autour()
    assert carte._reperes_visibles and carte.autour.disabled                 # repères placés, marqueur retiré
    carte._clic(type="click", coordinates=_latlon(430000.0, 6420000.0))      # en ville : pas de marqueur
    assert carte.autour.disabled


def test_carte_apercu():
    from shapely.geometry import box

    from garonne.maillage.carte import CarteApercu

    vus = []
    c = CarteApercu(on_change=lambda centre, cote: vus.append(cote), cote_max=5000)
    c.montrer(box(0, 0, 3000, 2000), (1500, 1000))
    assert c.taille.max == 3000 and c.contenu.layout.display == "flex"     # tout en haut : toute la zone
    c.taille.value = 1000
    assert vus == [1000.0]
    c.cacher()
    assert c.vide.layout.display == "flex"


def test_axe_dans_l_estuaire_large():
    """Au milieu de l'estuaire (plus large que la zone), l'axe vient de la distance à la mer : nord-ouest / sud-est."""
    import numpy as np

    from garonne.maillage import chaine, domaines
    from garonne.maillage.carte import VERS_L93, reperes_autour

    geometrie = chaine.geometrie_parent()
    eau = domaines.contour_parent(str(geometrie))
    x, y = VERS_L93.transform(-0.92, 45.45)
    amont, aval = reperes_autour(eau, x, y, 1500, chaine.distance_a_la_mer(geometrie))
    cap = np.degrees(np.arctan2(amont[0] - aval[0], amont[1] - aval[1])) % 360
    assert 120 < cap < 170                       # l'amont est au sud-est de l'aval
