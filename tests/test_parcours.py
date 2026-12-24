"""Parcours simplifié : chaque étape se fait une fois, puis se reprend (mêmes entrées, mêmes réglages)."""
import pandas as pd
import pytest

from garonne import exports, parcours
from garonne.forcages import parent
from garonne.modelisation import chaine as mod

import test_forcages as tf
import test_validation as tv


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    monkeypatch.setenv("GARONNE_TELEMAC", str(tmp_path / "telemac"))
    m = tf._maillage_essai(tmp_path, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    tf._ecrire_parent(d)
    monkeypatch.setitem(parcours.REGLAGES["forcages"], "vent", "gironde_xl")      # pas d'internet dans les tests
    monkeypatch.setattr(mod, "lancer_essai", lambda dossier: "lancé (test)")
    return m


def test_parcours_repris(base):
    sims = parcours.simulations()
    assert sims and sims[0].complete
    f1 = parcours.forcages(base, sims[0], observations=tv._shom_zh)
    assert f1.export is not None and not f1.repris, f1.message
    f2 = parcours.forcages(base, sims[0], observations=tv._shom_zh)
    assert f2.repris and f2.export.id == f1.export.id
    e1 = parcours.lancer("essai", base, f1.export)
    assert e1.export is not None and not e1.repris and "hub" in e1.message
    e2 = parcours.lancer("essai", base, f1.export)
    assert e2.repris and e2.export.id == e1.export.id
    tv._resultats(e1.export)                                          # résultats fabriqués : la marée du « SHOM »
    v1 = parcours.valider(e1.export, observations=tv._shom_zh)
    assert "favorable" in v1.message, v1.message
    assert parcours.valider(exports.ouvrir(e1.export.dossier), observations=tv._shom_zh).repris
    assert parcours.attendre(exports.ouvrir(e1.export.dossier))["etat"] == "terminé"     # essai allégé
    assert "<code>" in v1.resume_html()
    # le calcul complet du même modèle passe : l'essai est validé
    c = parcours.lancer("complet", base, f1.export)
    assert c.export is not None and c.export.manifeste["etape"] == "calculs"


def test_socle_absent(base):
    assert parcours.socle().statut == "bloquant"


def test_verifier_et_dates(base):
    import datetime as dt
    sims = parcours.simulations()
    jour = sims[0].debut.date()
    liste, sim = parcours.verifier("socle", jour)
    noms = [c.nom for c in liste]
    assert sim is not None and "Socle Giros (étape 0)" in noms and "Clé Vigie" not in noms
    liste, sim = parcours.verifier("socle_vigie", jour + dt.timedelta(days=40))
    assert sim is None and "Clé Vigie" in [c.nom for c in liste]
    assert "lisos-fleuve" in [c for c in liste if c.nom == "Simulation de Gironde XL"][0].detail
    debut, fin = parcours.bornes_dates(dt.date(2026, 12, 24))
    assert debut == dt.date(2024, 12, 24) and fin == dt.date(2026, 12, 23)
    assert all(not z.complet for z in parcours.zones("tension").values())
