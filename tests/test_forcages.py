"""Tests de l'étape 3 (forçages) : un parent fabriqué (marée M2 sur un fleuve droit) et un SHOM fabriqué
(la même marée, en retard de 90 min aux PM et de 140 min aux BM, marnage réduit).

Lancer depuis la racine du dépôt : `python -m pytest tests -q`
"""
from datetime import datetime

import numpy as np
import pandas as pd
import pytest
import triangle as tr

from garonne import controles as ctl
from garonne import exports
from garonne.forcages import chaine as fch
from garonne.forcages import conditions, parent, recalage
from garonne.maillage import chaine as mch
from garonne.maillage import domaines, tailles
from garonne.references import maregraphes
from garonne.telemac import bord, frontieres as cli, selafin

import test_maillage as tm

PERIODE_H = 12.42
JOUR = pd.Timestamp("2026-09-09", tz="UTC")
SITE = "Le Marquis"
XS, YS = maregraphes.MAREGRAPHES[SITE]["xy"]


def maree_parent(t_h):
    """Surface libre du parent (m IGN69) : M2, amplitude 3 m autour de 1 m."""
    return 1.0 + 3.0 * np.cos(2 * np.pi * (np.asarray(t_h) - 2.0) / PERIODE_H)


def shom_ign69(index: pd.DatetimeIndex) -> pd.Series:
    """Le « SHOM » : chaque PM 90 min et chaque BM 140 min après le parent ; PM 0,5 m plus basse, BM 1 m plus haute."""
    th = (index - JOUR).total_seconds().to_numpy() / 3600
    lag = (115 - 25 * np.cos(2 * np.pi * (th - 115 / 60 - 2.0) / PERIODE_H)) / 60   # phase du parent
    zp = maree_parent(th - lag)
    return pd.Series(-1.0 + 0.75 * (zp + 2.0), index=index)      # parent 4 m -> 3,5 m ; parent -2 m -> -1 m


@pytest.fixture
def donnees(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    return tmp_path


def _ecrire_parent(dossier, decalage_x=0.0):
    """Parent 2D (FREE SURFACE) et 3D (9 plans : Z, U, V) sur un maillage couvrant le fleuve d'essai et le marégraphe."""
    fleuve, _ = tm._fleuve()
    xmin, ymin, xmax, ymax = fleuve.union(domaines.Polygon([(XS - 500, YS - 500), (XS + 500, YS - 500),
                                                           (XS + 500, YS + 500), (XS - 500, YS + 500)])).buffer(200).bounds
    o = np.array([xmin, ymin])
    v = np.array([[xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax]]) - o
    r = tr.triangulate({"vertices": v, "segments": [[0, 1], [1, 2], [2, 3], [3, 0]]}, "pq30a200000")
    xy = r["vertices"] + o
    ikle = r["triangles"]
    temps = [3600.0 * k for k in range(73)]
    th = np.array(temps) / 3600
    zs = maree_parent(th)
    fond = -12.0
    es = tm.ZONE.axe_s
    vitesse = -1.5 * np.sin(2 * np.pi * (th - 2.0) / PERIODE_H)       # flot quand la mer monte (vers l'amont)
    n = len(xy)
    selafin.ecrire(dossier / "RESULT-gir2d_test_20260909_3j.slf", xy[:, 0], xy[:, 1], ikle,
                   [("VELOCITY U", "M/S"), ("FREE SURFACE", "M"), ("BOTTOM", "M")], temps,
                   lambda k: [np.full(n, vitesse[k] * es[0]), np.full(n, zs[k]), np.full(n, fond)],
                   date_origine=datetime(2026, 9, 9))
    npl = 9
    ik3 = np.vstack([np.c_[ikle + j * n, ikle + (j + 1) * n] for j in range(npl - 1)])
    frac = np.linspace(0, 1, npl)

    def valeurs(k):
        Z = np.concatenate([np.full(n, fond + f * (zs[k] - fond)) for f in frac])
        U = np.concatenate([np.full(n, vitesse[k] * es[0] * (0.6 + 0.4 * f)) for f in frac])
        V = np.concatenate([np.full(n, vitesse[k] * es[1] * (0.6 + 0.4 * f)) for f in frac])
        return [Z, U, V]
    selafin.ecrire(dossier / "gir3d_test_20260909_3j.slf", np.tile(xy[:, 0], npl), np.tile(xy[:, 1], npl), ik3,
                   [("ELEVATION Z", "M"), ("VELOCITY U", "M/S"), ("VELOCITY V", "M/S")], temps, valeurs, nplan=npl)


def _maillage_essai(tmp_path, monkeypatch):
    """Maillage exporté sur le fleuve d'essai (fond et parent de test_maillage)."""
    parent_geo = tmp_path / "parent_geo.slf"
    fleuve, _ = tm._fleuve()
    xy = np.asarray(fleuve.exterior.coords)[:-1]
    r = tr.triangulate({"vertices": xy - [tm.X0, tm.Y0], "segments": np.c_[np.arange(4), (np.arange(4) + 1) % 4]}, "pq30a20000")
    v = r["vertices"] + [tm.X0, tm.Y0]
    selafin.ecrire(parent_geo, v[:, 0], v[:, 1], r["triangles"], [("BOTTOM", "M")], [0.0], [[np.full(len(v), -9.0)]])
    monkeypatch.setenv("GARONNE_GEOMETRIE_PARENT", str(parent_geo))
    domaines.contour_parent.cache_clear()
    mch._parent.cache_clear()
    fond = tm._fond_export(tmp_path)
    return exports.ouvrir(mch.lancer(fond, tm.ZONE, "economique").dossier)


# ---------------------------------------------------------------- recalage
def test_extrema_et_recalage():
    t = pd.date_range(JOUR, JOUR + pd.Timedelta(hours=72), freq="1h")
    zp = pd.Series(maree_parent((t - JOUR).total_seconds() / 3600), index=t)
    obs = shom_ign69(pd.date_range(JOUR, JOUR + pd.Timedelta(hours=72), freq="1min"))
    rec = recalage.estimer(zp, obs, "extrema", SITE, JOUR + pd.Timedelta(hours=5))
    assert rec.avance_PM == pytest.approx(90, abs=6) and rec.avance_BM == pytest.approx(140, abs=6)
    assert rec.dz_PM == pytest.approx(0.5, abs=0.05) and rec.dz_BM == pytest.approx(-1.0, abs=0.05)
    tau = pd.date_range(JOUR + pd.Timedelta(hours=10), JOUR + pd.Timedelta(hours=60), freq="10min")
    d = recalage.deformer(zp, rec, tau)
    recale = maree_parent((d.t_parent - JOUR).total_seconds().to_numpy() / 3600) + d.delta
    assert np.sqrt(np.mean((recale - shom_ign69(tau).to_numpy()) ** 2)) < 0.10
    assert (d.dt_parent > 0).all()
    with pytest.raises(ValueError, match="Mode de recalage inconnu"):
        recalage.estimer(zp, obs, "magique", SITE, JOUR)


def test_recalage_aucun_et_global():
    t = pd.date_range(JOUR, JOUR + pd.Timedelta(hours=72), freq="1h")
    zp = pd.Series(maree_parent((t - JOUR).total_seconds() / 3600), index=t)
    tau = pd.date_range(JOUR + pd.Timedelta(hours=10), JOUR + pd.Timedelta(hours=20), freq="10min")
    d = recalage.deformer(zp, recalage.Recalage("aucun", SITE), tau)
    assert (d.t_parent == tau).all() and np.allclose(d.delta, 0)
    obs = shom_ign69(pd.date_range(JOUR, JOUR + pd.Timedelta(hours=72), freq="1min"))
    g = recalage.estimer(zp, obs, "global", SITE, JOUR + pd.Timedelta(hours=5))
    assert g.avance_moyenne == pytest.approx(115, abs=8) and 0.6 < g.a < 1.0


def test_maregraphe_proche():
    assert recalage.maregraphe_proche(419486.83, 6440170.04) == "Le Marquis"


# ---------------------------------------------------------------- parent
def test_inventaire_et_choix(donnees):
    d = parent.dossier_entrees()
    d.mkdir(parents=True)
    _ecrire_parent(d)
    sims = parent.inventaire()
    assert len(sims) == 1 and sims[0].complete
    s = sims[0]
    assert s.debut == JOUR and s.debut_fiable == JOUR + pd.Timedelta(hours=5) and s.fin == JOUR + pd.Timedelta(hours=72)
    assert parent.choisir(sims, JOUR + pd.Timedelta(hours=6), JOUR + pd.Timedelta(hours=50)) is s
    assert parent.choisir(sims, JOUR + pd.Timedelta(hours=2), JOUR + pd.Timedelta(hours=50)) is None
    z = parent.serie_surface(str(s.fichier_2d), s.debut, XS, YS)
    assert np.allclose(z.to_numpy(), maree_parent(np.arange(73)), atol=1e-4)


# ---------------------------------------------------------------- chaîne complète
def test_chaine_forcages(donnees, monkeypatch):
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]
    obs = lambda site, debut, fin: shom_ign69(pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")) \
        + maregraphes.MAREGRAPHES[site]["dzhref"]                                    # le SHOM est en m ZH
    res = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, chauffe_h=1.0, observations=obs)
    assert res.recalage.maregraphe == SITE
    assert res.recalage.avance_PM == pytest.approx(90, abs=6)
    # départ à une étale réelle (pleine ou basse mer), avant (début - chauffe)
    assert res.depart <= JOUR + pd.Timedelta(hours=19)
    niv = res.niveaux_maregraphe()
    debut = niv.parent_recale.iloc[:20]
    etale = debut.idxmax() if res.type_depart == "PM" else debut.idxmin()
    assert abs((res.depart - etale).total_seconds()) <= 600
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    c = res.conditions
    assert c.Z.shape == c.U.shape and c.Z.shape[1] == m.manifeste["couches_verticales"] and c.Z.shape[2] == sum(len(s) for s in c.sections)
    assert c.noms == ["amont", "aval"]
    # surface imposée = surface recalée au marégraphe (parent uniforme : même correction partout)
    assert np.allclose(c.Z[:, -1, :].mean(1), niv.parent_recale.to_numpy(), atol=0.02)
    fch.exporter(res)
    lu = bord.lire_bord(res.dossier / "bord.slf")
    noeuds, types = cli.lire_cli(m.chemin("conditions.cli"))
    liquides = [n for n, t in zip(noeuds, types) if t != "mur"]
    assert list(lu["noeuds"]) == liquides
    assert lu["Z"].shape == c.Z.shape and lu["date_origine"].replace(tzinfo=None) == res.depart.to_pydatetime().replace(tzinfo=None)
    man = exports.ouvrir(res.dossier).manifeste
    assert man["entrees"] == {"maillage": m.id}
    assert man["cote_initiale_ign69"] == pytest.approx(c.cote_initiale, abs=1e-3)
    for nom in ("bord.slf", "maregraphe.csv", "extrema.csv", "debits.csv", "manifeste.json", "rapport.html"):
        assert (res.dossier / nom).exists(), nom


def test_periode_hors_simulation(donnees, monkeypatch):
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]
    with pytest.raises(ValueError, match="hors de ce que permet la simulation"):
        fch.calculer(m, sim, JOUR + pd.Timedelta(hours=40), duree_h=48, mode="aucun", observations=lambda *a: pd.Series(dtype=float))


def test_chauffe_sur_gironde_xl_ou_maree_recopiee(donnees, monkeypatch):
    """Début tôt dans la simulation : sur Gironde XL, refus clair (et la plage le prévoit) ; avec la marée
    recopiée, la chauffe manquante est prise 12 h 25 plus tard, sans saut au raccord."""
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]
    obs = lambda site, debut, fin: shom_ign69(pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")) \
        + maregraphes.MAREGRAPHES[site]["dzhref"]
    prep = fch.preparer(m, sim, "extrema", SITE, observations=obs)
    assert prep.reel_min > sim.debut_fiable                    # le parent est en avance : on lit plus tôt
    assert prep.debut_min(2.0, "recopiee") == prep.reel_min + pd.Timedelta(hours=fch.FONDU_H)
    assert prep.debut_min(2.0, "recopiee") < prep.debut_min(2.0, "modele")
    # pleines et basses mers alternent : l'attente avant le premier départ ne dépasse pas une demi-marée
    e = prep.departs_possibles("modele")
    assert set(e) == {"PM", "BM"} and (e.index[0] - prep.reel_min) <= pd.Timedelta(hours=PERIODE_H / 2 + 0.2)
    debut = prep.debut_min(2.0, "recopiee").ceil("h")
    with pytest.raises(ValueError, match="fondu"):
        fch.calculer(m, sim, prep.reel_min.ceil("h"), duree_h=24, chauffe_h=2.0, preparation=prep,
                     methode_chauffe="recopiee")
    with pytest.raises(ValueError, match="Pas d'étale"):
        fch.calculer(m, sim, debut, duree_h=24, chauffe_h=2.0, preparation=prep)
    res = fch.calculer(m, sim, debut, duree_h=24, chauffe_h=2.0, preparation=prep, methode_chauffe="recopiee")
    assert res.prechauffe_h > 0 and res.depart < prep.reel_min
    assert res.deformation.t_parent.min() >= sim.debut_fiable
    chauffe = next(c for c in res.controles if c.nom == "Chauffe")
    assert chauffe.statut == ctl.OK and "recopiée" in chauffe.detail     # information, pas une alerte
    surface = res.conditions.Z[:, -1, :].mean(1)
    pas_normal = np.abs(np.diff(surface)).max()
    assert pas_normal < 0.5                                     # pas de saut au raccord (fondu)
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    fch.exporter(res)
    man = exports.ouvrir(res.dossier).manifeste
    assert man["methode_chauffe"] == "recopiee" and man["prechauffe_h"] > 0
    # même période, commencée assez tard : la chauffe tient dans Gironde XL
    res2 = fch.calculer(m, sim, prep.debut_min(2.0, "modele").ceil("h"), duree_h=12, chauffe_h=2.0, preparation=prep)
    assert res2.prechauffe_h == 0


def test_recalage_mi_marees(donnees, monkeypatch):
    """Le SHOM a sa montée et sa descente en retard sur Gironde XL, en plus des étales : avec les repères à
    mi-marée, la courbe recalée suit nettement mieux qu'avec les seules pleines et basses mers."""
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]

    def obs(site, debut, fin):          # 35 min de retard en plus à mi-marée, rien aux étales
        idx = pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")
        th = (idx - JOUR).total_seconds().to_numpy() / 3600
        phase = 2 * np.pi * (th - 115 / 60 - 2.0) / PERIODE_H
        retard = pd.to_timedelta(35 * np.sin(phase) ** 2, unit="min")
        return pd.Series(shom_ign69(idx - retard).to_numpy(), index=idx) + maregraphes.MAREGRAPHES[site]["dzhref"]

    res = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, chauffe_h=1.0, observations=obs)
    rec = res.recalage
    assert rec.avance_montee is not None and len(rec.mi_marees) >= 4
    assert rec.avance_montee > rec.avance_PM and rec.avance_descente > rec.avance_PM
    sans = recalage.Recalage(**{**{k: v for k, v in rec.en_dict().items() if k not in ("nb_PM", "nb_BM")},
                                "avance_montee": None, "avance_descente": None})
    sans.paires = rec.paires

    def rmse(r):
        n = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, chauffe_h=1.0, observations=obs,
                         preparation=fch.Preparation(**{**fch.preparer(m, sim, observations=obs).__dict__,
                                                        "recalage": r})).niveaux_maregraphe()
        ok = n.shom.notna() & (n.index >= res.debut_interet)
        return float(np.sqrt(((n.parent_recale - n.shom)[ok] ** 2).mean()))

    avec, sans_mi = rmse(rec), rmse(sans)
    assert avec < 0.6 * sans_mi, (avec, sans_mi)
    assert "mi-marée" in next(c.detail for c in res.controles if c.nom == "Recalage SHOM")


def test_basse_mer_plate_ne_fixe_pas_l_heure():
    """Cas d'Ambès : avance de 141 min à la basse mer, mais 83 min à mi-montée et 93 à mi-descente. Caler l'heure
    de la basse mer comprimerait la montée (débits et vitesses gonflés) : son avance suit alors les mi-marées."""
    t = pd.date_range(JOUR, JOUR + pd.Timedelta(hours=72), freq="1h")
    zp = pd.Series(maree_parent((t - JOUR).total_seconds() / 3600), index=t)
    rec = recalage.Recalage("extrema", SITE, avance_PM=103, avance_BM=141, dz_PM=0.58, dz_BM=-1.04,
                            avance_montee=83, avance_descente=93)
    tau = pd.date_range(JOUR + pd.Timedelta(hours=10), JOUR + pd.Timedelta(hours=60), freq="10min")
    d = recalage.deformer(zp, rec, tau)
    bm = d.extrema_reels[d.extrema_reels.type == "BM"]
    avances_bm = (bm.heure_reelle - bm.heure).dt.total_seconds() / 60
    assert avances_bm.iloc[:-1].between(83, 93).all(), avances_bm.tolist()     # la dernière n'a qu'un voisin
    assert d.dt_parent.max() < fch_deformation_max() and d.dt_parent.min() > 1 / fch_deformation_max()
    # l'horloge des niveaux, elle, garde l'heure observée de la basse mer
    avances_niveau = (bm.heure_niveau - bm.heure).dt.total_seconds() / 60
    assert avances_niveau.round().eq(141).all(), avances_niveau.tolist()
    pm = d.extrema_reels[d.extrema_reels.type == "PM"]
    assert ((pm.heure_reelle - pm.heure).dt.total_seconds() / 60).round().eq(103).all()   # la PM garde son heure


def fch_deformation_max():
    return recalage.DEFORMATION_MAX + 0.05


def test_correction_de_forme(donnees, monkeypatch):
    """SHOM asymétrique (descente longue, remontée brusque : onde M4), Gironde XL symétrique : la correction de
    forme rapproche fortement la cote imposée du SHOM, sans toucher au temps (débits et vitesses inchangés)."""
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]

    def obs(site, debut, fin):
        idx = pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")
        th = (idx - JOUR).total_seconds().to_numpy() / 3600
        phase = 2 * np.pi * (th - 115 / 60 - 2.0) / PERIODE_H
        return pd.Series(shom_ign69(idx).to_numpy() + 0.45 * np.cos(2 * phase + 1.2), index=idx) \
            + maregraphes.MAREGRAPHES[site]["dzhref"]

    rmse, vitesses = {}, {}
    for forme in (False, True):
        res = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, chauffe_h=1.0, observations=obs,
                           corriger_forme=forme)
        n = res.niveaux_maregraphe()
        ok = n.shom.notna() & (n.index >= res.debut_interet)
        rmse[forme] = float(np.sqrt(((n.parent_recale - n.shom)[ok] ** 2).mean()))
        vitesses[forme] = res.conditions.vitesse_max
    assert rmse[True] < 0.3 * rmse[False], rmse
    assert vitesses[True] == pytest.approx(vitesses[False], rel=0.01)       # la hauteur d'eau change à peine
    assert "correction de forme" in next(c.detail for c in res.controles if c.nom == "Recalage SHOM")


def test_basses_mers_justes_avec_deux_horloges(donnees, monkeypatch):
    """Basse mer tardive et pointue (comme au Marquis), descente longue : la cote imposée retrouve la cote et
    l'heure des basses mers du SHOM (règles métier du contrôle « Basses mers »), sans gonfler les vitesses."""
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]

    def obs(site, debut, fin):
        idx = pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")
        th = (idx - JOUR).total_seconds().to_numpy() / 3600
        phase = 2 * np.pi * (th - 115 / 60 - 2.0) / PERIODE_H
        retard = pd.to_timedelta(50 * np.clip(-np.cos(phase), 0, None) ** 4, unit="min")   # basse mer tardive
        th2 = (idx - retard - JOUR).total_seconds().to_numpy() / 3600
        phase2 = 2 * np.pi * (th2 - 115 / 60 - 2.0) / PERIODE_H
        return pd.Series(shom_ign69(idx - retard).to_numpy() + 0.45 * np.cos(2 * phase2 + 1.2), index=idx) \
            + maregraphes.MAREGRAPHES[site]["dzhref"]

    res = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, chauffe_h=1.0, observations=obs)
    bm = next(c for c in res.controles if c.nom == "Basses mers")
    assert bm.statut == ctl.OK, bm.detail
    rec = res.recalage                                   # forme nulle aux pleines et basses mers
    assert rec.forme_montee[0] == rec.forme_montee[-1] == rec.forme_descente[0] == rec.forme_descente[-1] == 0
    # horloge des niveaux : chaque basse mer observée à son heure SHOM
    n = res.niveaux_maregraphe()
    garder = (rec.paires.type == "BM") & rec.paires.heure_SHOM.between(res.debut_interet, res.fin)
    for _, p in rec.paires[garder].iterrows():
        a_l_heure = n.parent_recale.iloc[n.index.get_indexer([p.heure_SHOM], method="nearest")[0]]
        assert abs(a_l_heure - p.niveau_SHOM) < 0.05
    sans = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, chauffe_h=1.0, observations=obs,
                        corriger_forme=False)
    assert res.conditions.vitesse_max == pytest.approx(sans.conditions.vitesse_max, rel=0.02)


def test_avis_chauffe():
    assert fch.avis_chauffe({"type": "troncon"}, 1.0)[0] == ctl.OK
    assert fch.avis_chauffe({"type": "troncon"}, 8.0)[0] == ctl.ATTENTION
    assert fch.avis_chauffe({"type": "complet"}, 1.0)[0] == ctl.ATTENTION


def test_sans_shom_il_faut_saisir(donnees, monkeypatch):
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]
    vide = lambda *a: pd.Series(dtype=float)
    with pytest.raises(ValueError, match="saisir les écarts"):
        fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, observations=vide)
    res = fch.calculer(m, sim, JOUR + pd.Timedelta(hours=20), duree_h=24, observations=vide,
                       ecarts_saisis=dict(avance_PM=90, avance_BM=140, dz_PM=0.5, dz_BM=-1.0))
    assert "saisis" in res.recalage.source and res.recalage.avance_BM == 140


def test_cache_shom(donnees, monkeypatch):
    appels = []

    def faux(site, debut, fin, timeout=60):
        appels.append(1)
        return pd.Series([1.0, 2.0], index=pd.DatetimeIndex([pd.Timestamp(debut), pd.Timestamp(fin)]), name=site)
    monkeypatch.setattr(maregraphes, "observations", faux)
    a = fch.observations_shom(SITE, JOUR, JOUR + pd.Timedelta(hours=3))
    b = fch.observations_shom(SITE, JOUR, JOUR + pd.Timedelta(hours=3))
    assert len(appels) == 1 and np.allclose(a.to_numpy(), b.to_numpy()) and b.index.tz is not None


def test_replanifier():
    plans9 = conditions.positions_plans(9)
    assert plans9[0] == 0 and plans9[-1] == pytest.approx(1) and np.all(np.diff(plans9) > 0)
    zb, zs = -10.0, 4.0
    Z = (zb + plans9 * (zs - zb))[None, :, None].repeat(3, 0).repeat(2, 2)
    U = 0.5 + 0.1 * Z                                    # profil linéaire en z : conservé exactement
    Zn, Un, Vn = conditions.replanifier(Z, U, -U, 7)
    assert Zn.shape == (3, 7, 2)
    assert Zn[:, 0] == pytest.approx(zb) and Zn[:, -1] == pytest.approx(zs)
    assert np.allclose(Zn, zb + conditions.positions_plans(7)[None, :, None] * (zs - zb))
    assert np.allclose(Un, 0.5 + 0.1 * Zn) and np.allclose(Vn, -Un)
    Z9, U9, _ = conditions.replanifier(Z, U, U, 9)
    assert np.allclose(Z9, Z) and np.allclose(U9, U)


def test_domaine_complet_frontieres_telles_quelles(donnees, monkeypatch):
    """Domaine complet : vitesses du parent imposées telles quelles (pas d'ajustement de débit)."""
    m = _maillage_essai(donnees, monkeypatch)
    m.manifeste["reglages"]["zone"]["type"] = "complet"
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    obs = lambda site, debut, fin: shom_ign69(pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")) \
        + maregraphes.MAREGRAPHES[site]["dzhref"]
    res = fch.calculer(m, parent.inventaire()[0], JOUR + pd.Timedelta(hours=20), duree_h=12, mode="aucun", observations=obs)
    assert res.maillage.complet and res.maillage.directions.shape == (2, 2)
    assert all(np.allclose(f, 1.0) for f in res.conditions.facteur_vitesses.values())
    assert "telles quelles" in ctl.texte(res.controles)


def test_objectif_tension(donnees, monkeypatch):
    """Objectif « Tension d'amarres » : début après la première basse mer observée et 24 h au moins, sinon bloqué ;
    les heures des pleines et basses mers de la période vont dans le manifeste (durée de l'essai, étape 4)."""
    m = _maillage_essai(donnees, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    _ecrire_parent(d)
    sim = parent.inventaire()[0]
    obs = lambda site, debut, fin: shom_ign69(pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")) \
        + maregraphes.MAREGRAPHES[site]["dzhref"]
    prep = fch.preparer(m, sim, "extrema", SITE, observations=obs)
    bm = fch.premiere_bm_observee(prep.recalage)
    assert bm is not None
    trop_tot = fch.calculer(m, sim, max(prep.debut_min(1.0, "recopiee"), bm - pd.Timedelta(hours=3)).ceil("h"),
                            duree_h=24, chauffe_h=1.0, preparation=prep, methode_chauffe="recopiee", objectif="tension")
    c = next(x for x in trop_tot.controles if x.nom == "Objectif Tension d'amarres")
    assert c.statut == ctl.BLOQUANT and "basse mer observée" in c.detail
    court = fch.calculer(m, sim, bm.ceil("h"), duree_h=12, chauffe_h=1.0, preparation=prep, objectif="tension",
                         methode_chauffe="recopiee")
    assert not ctl.exportable(court.controles)
    bon = fch.calculer(m, sim, bm.ceil("h"), duree_h=24, chauffe_h=1.0, preparation=prep, objectif="tension",
                       methode_chauffe="recopiee")
    assert next(x for x in bon.controles if x.nom == "Objectif Tension d'amarres").statut == ctl.OK
    fch.exporter(bon)
    man = exports.ouvrir(bon.dossier).manifeste
    assert man["objectif"] == "tension" and {e["type"] for e in man["etales"]} == {"PM", "BM"}


def test_convention_du_vent():
    """Direction d'où vient le vent (convention du fichier texte de Gironde XL et d'Open-Meteo)."""
    import numpy as np
    import pandas as pd
    from garonne.forcages import chaine as ch
    met = pd.DataFrame({"vent_x": [0.0, -4.0, 3.0], "vent_y": [-5.0, 0.0, 0.0]},
                       index=pd.date_range("2026-09-09", periods=3, freq="h", tz="UTC"))
    v, d = ch.vitesse_direction(met)
    assert np.allclose(v, [5, 4, 3])
    assert np.allclose(d, [0, 90, 270])      # vers le sud : du nord ; vers l'ouest : de l'est ; vers l'est : de l'ouest
