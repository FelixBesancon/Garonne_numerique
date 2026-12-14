"""Tests de l'étape 5 (validation) : un essai dont les résultats sont fabriqués autour du marégraphe
Le Marquis, comparés au « SHOM » de test_forcages.

Lancer depuis la racine du dépôt : `python -m pytest tests -q`
"""
import numpy as np
import pandas as pd
import pytest
import triangle as tr

from garonne import controles as ctl
from garonne import exports
from garonne.forcages import chaine as fch
from garonne.forcages import parent
from garonne.modelisation import chaine as mod
from garonne.references import maregraphes
from garonne.telemac import selafin
from garonne.validation import chaine as val

import test_forcages as tf


def _shom_zh(site, debut, fin):
    t = pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")
    return tf.shom_ign69(t) + maregraphes.MAREGRAPHES[site]["dzhref"]


@pytest.fixture
def essai(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    monkeypatch.setenv("GARONNE_TELEMAC", str(tmp_path / "telemac"))
    m = tf._maillage_essai(tmp_path, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    tf._ecrire_parent(d)
    f = fch.calculer(m, parent.inventaire()[0], tf.JOUR + pd.Timedelta(hours=20), duree_h=24, observations=_shom_zh)
    fch.exporter(f)
    return exports.ouvrir(mod.exporter(mod.calculer(m, exports.ouvrir(f.dossier), "essai")).dossier)


def _resultats(essai, decalage_m=0.0, retard_min=0.0, sans_maregraphe=False):
    """r2d_essai.slf sur un carré autour du Marquis : la marée « SHOM », décalée si demandé."""
    xs, ys = tf.XS + (5000 if sans_maregraphe else 0), tf.YS
    v = np.array([[-800, -800], [800, -800], [800, 800], [-800, 800]], float)
    r = tr.triangulate({"vertices": v, "segments": [[0, 1], [1, 2], [2, 3], [3, 0]]}, "pq30a40000")
    xy = r["vertices"] + [xs, ys]
    depart = pd.Timestamp(essai.manifeste["reglages"]["depart_utc"])
    temps = np.arange(0, essai.manifeste["reglages"]["duree_h"] * 3600 + 1, 600.0)
    t = depart + pd.to_timedelta(temps - retard_min * 60, unit="s")
    zs = tf.shom_ign69(pd.DatetimeIndex(t)).to_numpy() + decalage_m
    n = len(xy)
    selafin.ecrire(essai.dossier / "r2d_essai.slf", xy[:, 0], xy[:, 1], r["triangles"],
                   [("FREE SURFACE", "M"), ("BOTTOM", "M")], list(temps),
                   lambda k: [np.full(n, zs[k]), np.full(n, -12.0)], date_origine=depart.to_pydatetime())


def test_favorable_puis_lisos_vert(essai):
    _resultats(essai)
    assert [e.id for e in val.essais_termines()] == [essai.id]
    res = val.calculer(essai, observations=_shom_zh)
    assert [x.nom for x in res.sites] == ["Le Marquis"]
    site = res.sites[0]
    assert site.indicateurs["rmse_m"] < 0.02 and abs(site.indicateurs["biais_m"]) < 0.02
    assert {"PM", "BM"} <= set(site.extrema.type)
    assert site.extrema.avance_min.abs().max() < 5
    assert "parent" in site.niveaux and site.indicateurs_parent["rmse_m"] > site.indicateurs["rmse_m"]
    assert res.verdict == val.FAVORABLE
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    val.exporter(res)
    page = res.rapport.read_text(encoding="utf-8")
    assert "data:image/png;base64," in page and "favorable" in page
    man = exports.ouvrir(res.dossier).manifeste
    assert man["verdict"] == val.FAVORABLE and man["empreinte_modele"] == essai.manifeste["empreinte_modele"]
    assert man["entrees"] == {"essai": essai.id}
    assert sorted(p.name for p in res.dossier.iterdir()) == ["manifeste.json", "rapport.html"]
    # Le dépôt Lisos du même modèle passe au vert
    m = exports.trouver(essai.manifeste["entrees"]["maillage"])
    f = exports.trouver(essai.manifeste["entrees"]["forcages"])
    lisos = mod.calculer(m, f, "lisos")
    assert ctl.bilan(lisos.controles) == ctl.OK, ctl.texte(lisos.controles)


def test_a_revoir(essai):
    _resultats(essai, decalage_m=0.3)
    res = val.calculer(essai, observations=_shom_zh)
    assert res.verdict == val.A_REVOIR
    assert res.sites[0].indicateurs["biais_m"] == pytest.approx(0.3, abs=0.02)
    assert any("RMSE" in r for r in res.sites[0].raisons)
    _resultats(essai, retard_min=30)
    res = val.calculer(essai, observations=_shom_zh)
    assert res.verdict == val.A_REVOIR and any("heure" in r for r in res.sites[0].raisons)
    assert res.sites[0].extrema.avance_min.mean() == pytest.approx(-30, abs=4)     # l'essai est en retard
    # Seuils plus larges : favorable
    res = val.calculer(essai, observations=_shom_zh, seuils=dict(rmse_m=1.0, ecart_niveau_m=1.0, ecart_heure_min=40))
    assert res.verdict == val.FAVORABLE


def test_sans_observations(essai):
    _resultats(essai)
    res = val.calculer(essai, observations=lambda site, debut, fin: pd.Series(dtype=float))
    assert res.verdict == val.NON_EVALUABLE
    assert ctl.bilan(res.controles) == ctl.ATTENTION


def test_aucun_maregraphe(essai):
    _resultats(essai, sans_maregraphe=True)
    res = val.calculer(essai, observations=_shom_zh)
    assert res.sites == [] and not ctl.exportable(res.controles)


def test_envoi_vers_tension(essai, tmp_path, monkeypatch):
    """Essai validé envoyé dans le dossier d'échange : résultats et fiche (verdict, chauffe, zone)."""
    import json
    from garonne import echanges
    monkeypatch.setenv("GARONNE_ECHANGES", str(tmp_path / "echanges"))
    _resultats(essai)
    res = val.exporter(val.calculer(essai, observations=_shom_zh))
    sortie = echanges.envoyer_simulation(essai, exports.ouvrir(res.dossier))
    assert sortie["2d"].name.startswith("gn2d_") and sortie["2d"].exists()
    assert sortie["2d"].parent == tmp_path / "echanges" / "simulations"
    f = json.loads(sortie["fiche"].read_text(encoding="utf-8"))
    assert f["source"] == "Garonne numérique" and f["essai"] == essai.id
    assert f["validation"]["verdict"] == val.FAVORABLE and f["chauffe_h"] > 0
    assert f["empreinte_modele"] == essai.manifeste["empreinte_modele"]
    assert [x["essai"] for x in echanges.simulations_envoyees()] == [essai.id]
    # un nouvel envoi du même essai remplace le précédent
    echanges.envoyer_simulation(essai)
    assert len(list((tmp_path / "echanges" / "simulations").glob("gn2d_*.json"))) == 1
