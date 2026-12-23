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
    selafin.ecrire(val.fichier_resultat(essai), xy[:, 0], xy[:, 1], r["triangles"],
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
    assert res.dossier.parent.name == "validations" and res.dossier.parent.parent.name == "4_essai"
    # L'essai validé est allégé : rapport, manifeste, fichier de calcul et journal seulement
    restants = {p.name for p in essai.dossier.iterdir()}
    assert restants <= {"manifeste.json", "rapport.html", "calcul.log"} | {p for p in restants if p.endswith(".cas")}
    assert exports.ouvrir(essai.dossier).manifeste["allege"]["supprimes"]
    # Le calcul complet et le dépôt Lisos du même modèle passent au vert
    m = exports.trouver(essai.manifeste["entrees"]["maillage"])
    f = exports.trouver(essai.manifeste["entrees"]["forcages"])
    for mode in ("complet", "lisos"):
        r = mod.calculer(m, f, mode)
        assert ctl.bilan(r.controles) == ctl.OK, ctl.texte(r.controles)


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
    """Seul un calcul complet fait avec des forçages « Tension d'amarres » s'envoie : résultats et fiche."""
    import json
    from garonne import echanges
    monkeypatch.setenv("GARONNE_ECHANGES", str(tmp_path / "echanges"))
    assert not echanges.peut_envoyer(essai)[0]                         # un essai ne s'envoie pas
    m = exports.trouver(essai.manifeste["entrees"]["maillage"])
    f = exports.trouver(essai.manifeste["entrees"]["forcages"])
    libre = mod.exporter(mod.calculer(m, f, "complet", sans_essai=True))
    assert not echanges.peut_envoyer(exports.ouvrir(libre.dossier))[0]  # forçages sans l'objectif Tension
    f.manifeste["objectif"] = "tension"
    calcul = exports.ouvrir(mod.exporter(mod.calculer(m, f, "complet", sans_essai=True)).dossier)
    assert calcul.dossier.parent.name == "calculs" and (calcul.dossier / "lancer.sh").exists()
    assert echanges.peut_envoyer(calcul)[0]
    _resultats(calcul)
    res = val.exporter(val.calculer(calcul, observations=_shom_zh))
    assert res.dossier.parent.parent.name == "5_modelisation"
    assert val.fichier_resultat(calcul).exists()                       # un calcul complet n'est pas allégé
    sortie = echanges.envoyer_simulation(calcul, exports.ouvrir(res.dossier))
    assert sortie["2d"].name.startswith("gn2d_") and sortie["2d"].exists()
    assert sortie["2d"].parent == tmp_path / "echanges" / "simulations"
    fiche = json.loads(sortie["fiche"].read_text(encoding="utf-8"))
    assert fiche["source"] == "Garonne numérique" and fiche["essai"] == calcul.id and fiche["objectif"] == "tension"
    assert fiche["validation"]["verdict"] == val.FAVORABLE and fiche["chauffe_h"] > 0
    assert [x["essai"] for x in echanges.simulations_envoyees()] == [calcul.id]
    echanges.envoyer_simulation(calcul)                                  # un nouvel envoi remplace le précédent
    assert len(list((tmp_path / "echanges" / "simulations").glob("gn2d_*.json"))) == 1

def test_pistes_retard_du_flot():
    """Écart concentré juste après les basses mers, calcul en retard : la piste parle du début du flot et d'un
    frottement plus faible ; une RMSE proche du seuil autorise le calcul complet."""
    import numpy as np
    import pandas as pd
    from garonne.validation import chaine as val
    t = pd.date_range("2026-09-09 12:00", "2026-09-10 03:00", freq="10min", tz="UTC")
    h = (t - t[0]).total_seconds() / 3600
    shom = np.asarray(2.6 - 2.4 * np.cos(2 * np.pi * h / 12.42))
    modele = shom.copy()
    bm = [t[0], t[0] + pd.Timedelta(hours=12.42)]
    for b in bm:
        dedans = (t >= b) & (t <= b + pd.Timedelta(hours=2))
        modele[dedans] -= 0.35
    niveaux = pd.DataFrame({"modele": modele, "shom": shom}, index=t)
    ext = pd.DataFrame(dict(type=["BM", "PM", "BM"], heure_SHOM=[bm[0], t[0] + pd.Timedelta(hours=6.2), bm[1]],
                            avance_min=[-3, 1, -4], ecart_niveau_m=[0.03, -0.04, 0.07]))
    ind = val.indicateurs(niveaux.modele, niveaux.shom)
    p = val.pistes(niveaux, ext, ind, val.SEUILS_DEFAUT, t[0], t[-1])
    assert any("début du flot" in x and "ks 3 mm" in x for x in p), p
    assert not any("trop haut" in x or "trop bas" in x for x in p)


def test_seuil_relatif_aux_forcages():
    """L'essai ne peut pas faire mieux que la marée imposée : le seuil de RMSE suit les forçages plus une marge."""
    S = val.SEUILS_DEFAUT
    assert S["rmse_m"] == 0.20
    assert val.seuil_rmse(S, None) == 0.20 and val.seuil_rmse(S, 0.10) == 0.20
    assert val.seuil_rmse(S, 0.22) == pytest.approx(0.27)
    ext = pd.DataFrame({"type": ["PM", "BM"], "ecart_niveau_m": [0.05, -0.07], "avance_min": [3, -4]})
    ind = dict(rmse_m=0.24, biais_m=-0.05)
    assert val.juger(ind, ext, S)[0] == val.A_REVOIR
    assert val.juger(ind, ext, S, rmse_forcages=0.22)[0] == val.FAVORABLE
    verdict, raisons = val.juger(dict(rmse_m=0.30, biais_m=0.0), ext, S, rmse_forcages=0.22)
    assert verdict == val.A_REVOIR and "forçages 0.22" in raisons[0]
