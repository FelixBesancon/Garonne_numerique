"""Illustrations des réglages de l'étape 1 et guide général des réglages."""

import matplotlib

matplotlib.use("Agg")

import numpy as np
import pandas as pd

from garonne.fond import guide, illustrations as il


def _points():
    r = np.random.default_rng(0)
    lignes = []
    for y in np.arange(0, 600, 35):                            # généraux : lignes espacées de 35 m
        x = np.arange(0, 600, 3.0)
        lignes.append(pd.DataFrame(dict(x=x, y=y + r.normal(0, .5, len(x)), z=8.0, famille="generaux", zone_projet="GXF01")))
    for y in np.arange(200, 400, 15):                          # chenal : lignes serrées, au milieu
        x = np.arange(0, 600, 1.5)
        lignes.append(pd.DataFrame(dict(x=x, y=y + r.normal(0, .5, len(x)), z=10.0, famille="chenal", zone_projet="c")))
    return pd.concat(lignes, ignore_index=True)


def test_centre_la_ou_chenal_et_generaux_se_melent():
    cx, cy = il.choisir_centre(_points(), cote_m=200)
    assert 200 <= cy <= 400


def test_figures_et_guide_general(tmp_path):
    p = _points()
    il.figure_quadrillages(p, large_m=600, zoom_m=100)
    il.figure_exclusions(p, cote_m=300)
    chemin = guide.ecrire_guide_general(tmp_path, p)
    html = chemin.read_text(encoding="utf-8")
    assert "Sur une vraie carte : points bruts et grilles" in html and "les exclusions des levés secondaires" in html
    assert html.lower().count("cet assemblage") == 1          # seulement dans le renvoi au guide de chaque export
    sans_points = guide.page_generale(None)
    assert "Sur une vraie carte" not in sans_points


def test_guide_general_versionne():
    """Le guide du dépôt existe, et il est fait sur des sondages fabriqués (dépôt public : aucune donnée du Port)."""
    html = guide.FICHIER_GUIDE_GENERAL.read_text(encoding="utf-8")
    assert "Sur une vraie carte : points bruts et grilles" in html and "sondages d'exemple" in html
    assert set(il.sondages_exemple()["famille"]) == {"generaux", "chenal", "souilles"}
