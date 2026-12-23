"""Tests de l'étape 2 (maillage) sur un fleuve fabriqué : un chenal droit avec une île, une souille.

Le test de non-régression avec le modèle Ambès v3.1 s'active si GARONNE_TEST_AMBES (dossier qui contient
ambes_geo.slf) et GARONNE_GEOMETRIE_PARENT (géométrie de Gironde XL) sont définis.

Lancer depuis la racine du dépôt : `python -m pytest tests -q`
"""
import json
import os
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import triangle as tr
from shapely.geometry import Point, Polygon

from garonne import controles as ctl
from garonne import exports
from garonne.maillage import chaine, domaines, tailles, triangulation
from garonne.maillage import fond as fond_mod
from garonne.references import verticales
from garonne.telemac import frontieres as cli
from garonne.telemac import selafin

X0, Y0 = 419_000.0, 6_440_000.0          # près d'Ambès, pour une conversion ZH / IGN69 réaliste
LONGUEUR, LARGEUR = 6000.0, 800.0        # fleuve droit, orienté vers le nord-ouest (cap 315°)
CAP = 315.0
ZONE = domaines.Zone("essai", "Zone d'essai", X0, Y0, CAP, -500.0, 500.0, 500.0, "test")


def _fleuve() -> tuple[Polygon, Polygon]:
    """Le fleuve (rectangle le long de l'axe) et une île au milieu, en Lambert-93."""
    x, y = ZONE.vers_xy([-LONGUEUR / 2, LONGUEUR / 2, LONGUEUR / 2, -LONGUEUR / 2],
                        [-LARGEUR / 2, -LARGEUR / 2, LARGEUR / 2, LARGEUR / 2])
    xi, yi = ZONE.vers_xy([-200, 200, 200, -200], [150, 150, 300, 300])
    return Polygon(np.c_[x, y]), Polygon(np.c_[xi, yi])


@pytest.fixture
def parent(tmp_path, monkeypatch):
    """Géométrie du « modèle parent » : maillage grossier du fleuve (sans l'île), fond plat à -9 m IGN69."""
    fleuve, _ = _fleuve()
    xy = np.asarray(fleuve.exterior.coords)[:-1]
    r = tr.triangulate({"vertices": xy - [X0, Y0], "segments": np.c_[np.arange(4), (np.arange(4) + 1) % 4]}, "pq30a20000")
    v = r["vertices"] + [X0, Y0]
    chemin = tmp_path / "parent.slf"
    selafin.ecrire(chemin, v[:, 0], v[:, 1], r["triangles"], [("BOTTOM", "M")], [0.0], [[np.full(len(v), -9.0)]])
    monkeypatch.setenv("GARONNE_GEOMETRIE_PARENT", str(chemin))
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    domaines.contour_parent.cache_clear()
    chaine._parent.cache_clear()
    return chemin


def _fond_export(tmp_path) -> exports.Export:
    """Un fond exporté : chenal sondé au milieu (z = 10 m ZH), une souille le long de la rive (z = 12 m)."""
    s, d = np.meshgrid(np.arange(-2500, 2500, 5.0) + 2.5, np.arange(-300, 300, 5.0) + 2.5)
    s, d = s.ravel(), d.ravel()
    garde = (np.abs(d) < 150) | ((d > -380) & (d < -330))
    s, d = s[garde], d[garde]
    souille = (d < -300) & (np.abs(s) < 300)
    x, y = ZONE.vers_xy(s, d)
    grille = pd.DataFrame({"x": x, "y": y, "z": np.where(souille, 12.0, 10.0), "priorite": np.where(souille, 0, 1)})
    # quelques carrés de souille contre la rive (d entre -380 et -330)
    ss, dd = np.meshgrid(np.arange(-300, 300, 5.0) + 2.5, np.arange(-380, -330, 5.0) + 2.5)
    xs, ys = ZONE.vers_xy(ss.ravel(), dd.ravel())
    grille = pd.concat([grille, pd.DataFrame({"x": xs, "y": ys, "z": 12.0, "priorite": 0})], ignore_index=True)
    grille = grille.drop_duplicates(["x", "y"])
    e = exports.creer("fonds", "essai", {}, {"date_cible": "2026-12-01", "resolution_m": 5.0})
    grille.to_parquet(e.dossier / "bathy_globale.parquet", index=False)
    (e.dossier / exports.RAPPORT).write_text("<html></html>")
    e.manifeste["bilan_controles"] = "ok"
    e.ecrire_manifeste()
    return e


# ---------------------------------------------------------------- repère et découpe
def test_repere_aller_retour():
    s, d = np.array([-120.0, 40.0]), np.array([10.0, -250.0])
    x, y = ZONE.vers_xy(s, d)
    s2, d2 = ZONE.vers_sd(x, y)
    assert np.allclose(s, s2) and np.allclose(d, d2)
    # cap 315° : l'aval est au nord-ouest
    xa, ya = ZONE.vers_xy([100.0], [0.0])
    assert xa[0] < X0 and ya[0] > Y0


def test_decoupe_avec_ile():
    fleuve, ile = _fleuve()
    eau = fleuve.difference(ile)
    d = domaines.decouper(ZONE, eau)
    assert d.nb_iles == 1
    assert d.section_amont.length == pytest.approx(LARGEUR, rel=1e-6)
    assert d.section_aval.length == pytest.approx(LARGEUR, rel=1e-6)
    assert d.polygone.area == pytest.approx(LARGEUR * 2000 - ile.area, rel=1e-6)


def test_contour_eau_depuis_maillage():
    fleuve, ile = _fleuve()
    poly = fleuve.difference(ile)
    ext = np.asarray(poly.exterior.coords)[:-1] - [X0, Y0]
    trou = np.asarray(poly.interiors[0].coords)[:-1] - [X0, Y0]
    v = np.vstack([ext, trou])
    seg = np.r_[np.c_[np.arange(4), (np.arange(4) + 1) % 4], np.c_[np.arange(4) + 4, (np.arange(4) + 1) % 4 + 4]]
    r = tr.triangulate({"vertices": v, "segments": seg, "holes": [np.asarray(ile.centroid.coords[0]) - [X0, Y0]]}, "pq30a50000")
    eau = domaines.contour_eau(r["vertices"][:, 0] + X0, r["vertices"][:, 1] + Y0, r["triangles"])
    assert len(eau.interiors) == 1 and eau.area == pytest.approx(poly.area, rel=1e-6)


# ---------------------------------------------------------------- tailles
def test_champ_taille_progressif():
    xy = np.array([[0.0, 0.0]])
    f = tailles.Finesse(5, 15, 30, 50, 1.2, 9)
    champ = tailles.ChampTaille(xy, np.array(["souilles"]), f)
    h = champ(np.array([0.0, 50.0, 1000.0]), np.zeros(3))
    assert h[0] == pytest.approx(5) and h[1] == pytest.approx(15) and h[2] == pytest.approx(50)


def test_prereglages_et_pas_de_temps():
    assert tailles.prereglage("standard") == tailles.Finesse()
    assert tailles.pas_de_temps(tailles.prereglage("standard")) == 5
    assert tailles.pas_de_temps(tailles.prereglage("economique")) == 10
    with pytest.raises(ValueError):
        tailles.prereglage("ultra")
    # coût de référence : l'essai Ambès (25 694 nœuds, 9 couches, 6 480 pas) dure 20 min
    assert tailles.minutes_calcul(25_694, 9, 6_480) == pytest.approx(20.0)


# ---------------------------------------------------------------- triangulation
def test_triangulation_bords_et_ile():
    fleuve, ile = _fleuve()
    d = domaines.decouper(ZONE, fleuve.difference(ile))
    m = triangulation.mailler(d.polygone, d.section_amont, d.section_aval, lambda x, y: np.full(np.size(x), 40.0))
    assert m.angles_min().min() > 20
    assert (m.aires() > 0).all()
    contours = triangulation.contour_ordonne(m)
    assert len(contours) == 2                                   # extérieur + île
    ext, ile_c = contours
    aire = lambda b: 0.5 * np.sum(m.x[b] * np.roll(m.y[b], -1) - np.roll(m.x[b], -1) * m.y[b])
    assert aire(ext) > 0 > aire(ile_c)                          # extérieur trigonométrique, île horaire
    assert m.marque[ext[0]] == triangulation.AMONT              # le contour commence par la section amont
    types = ["cote_vitesses" if q in (2, 3) else "mur" for q in m.marque[np.concatenate(contours)]]
    liquides = cli.frontieres_liquides(types)
    assert len(liquides) == 2
    # tous les nœuds de section sont sur leur droite
    s, _ = ZONE.vers_sd(m.x, m.y)
    assert np.allclose(s[m.marque == triangulation.AMONT], ZONE.s_amont, atol=1e-3)
    assert np.allclose(s[m.marque == triangulation.AVAL], ZONE.s_aval, atol=1e-3)
    assert (m.marque[contours[1]] == triangulation.RIVE).all()


# ---------------------------------------------------------------- fond aux nœuds
def test_fond_aux_noeuds_plan_et_parent():
    gx, gy = np.meshgrid(np.arange(0, 200, 5.0), np.arange(0, 200, 5.0))
    fx, fy = gx.ravel() + X0, gy.ravel() + Y0
    fz = 5 + 0.01 * (fx - X0)                                   # plan incliné
    px, py = np.array([X0 + 1000.0, X0 - 1000.0]), np.array([Y0, Y0])
    pc = np.array([-9.0, -9.0])
    x = np.array([X0 + 100, X0 + 150, X0 + 900])
    y = np.array([Y0 + 100, Y0 + 50, Y0 + 100])
    f = fond_mod.fond_aux_noeuds(x, y, fx, fy, fz, px, py, pc, marge_m=2000)
    assert f.profondeur_zh[0] == pytest.approx(6.0) and f.profondeur_zh[1] == pytest.approx(6.5)
    assert list(f.origine) == [fond_mod.ORIGINE_LEVE, fond_mod.ORIGINE_LEVE, fond_mod.ORIGINE_PARENT]
    assert np.allclose(f.cote_ign69, verticales.profondeur_zh_vers_cote_ign69(f.profondeur_zh, y))


# ---------------------------------------------------------------- chaîne complète
def test_chaine_complete(parent, tmp_path):
    fond = _fond_export(tmp_path)
    ap = chaine.apercu(fond, ZONE)
    assert ap.domaine.aire_km2 == pytest.approx(LARGEUR * 2000 / 1e6, rel=1e-6)
    assert ap.surfaces_m2["souilles"] > 0 and 0 < ap.couverture < 1
    est = ap.estimation(tailles.prereglage("standard"))
    res = chaine.calculer(ap, tailles.prereglage("standard"))
    assert 0.6 < est.noeuds / res.maillage.noeuds < 1.5          # l'estimation tient la route
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    assert [fr["nom"] for fr in res.frontieres] == ["amont", "aval"]
    # mailles fines sur la souille, larges loin de tout sondage
    s, d = ZONE.vers_sd(res.maillage.x, res.maillage.y)
    assert np.median(res.taille_cible[(np.abs(s) < 200) & (d < -340)]) == pytest.approx(5.0, abs=1.5)
    assert res.taille_cible.max() == pytest.approx(50.0)
    # fond : 12 m ZH sur la souille, sondages au milieu, modèle parent (-9 m IGN69) loin des sondages
    sur_souille = (np.abs(s) < 200) & (d < -340) & (d > -370)
    assert np.allclose(res.fond.profondeur_zh[sur_souille], 12.0, atol=0.01)
    loin = res.fond.origine == fond_mod.ORIGINE_PARENT
    tres_loin = res.fond.distance_sondage > 250
    assert loin.any() and np.allclose(res.fond.cote_ign69[tres_loin], -9.0, atol=0.05)

    chaine.exporter(res)
    d = res.dossier
    for nom in ("geometrie.slf", "conditions.cli", "controle_fond.slf", "domaine.geojson", "manifeste.json", "rapport.html"):
        assert (d / nom).exists(), nom
    relu = chaine.ouvrir(d)
    g, (noeuds, types) = relu["geometrie"], relu["cli"]
    assert g.npoin == res.maillage.noeuds and g.variables == ["BOTTOM"]
    assert np.allclose(g.lire("BOTTOM", 0), res.fond.cote_ign69, atol=1e-3)
    assert (g.ipobo[np.array(noeuds)] == np.arange(1, len(noeuds) + 1)).all()
    assert len(cli.frontieres_liquides(types)) == 2
    m = relu["manifeste"]
    assert m["entrees"] == {"fond": fond.id} and m["couches_verticales"] == 9
    assert [fr["nom"] for fr in m["frontieres_liquides"]] == ["amont", "aval"]
    assert exports.utilisateurs(fond.id)[0].id == m["id"]
    geo = json.loads((d / "domaine.geojson").read_text(encoding="utf-8"))
    assert [f["properties"]["nom"] for f in geo["features"]][:3] == ["domaine", "section amont", "section aval"]
    # même entrée, mêmes réglages : même identifiant ; autre préréglage : autre export
    assert chaine.exporter(chaine.calculer(ap, tailles.prereglage("standard"))).dossier == d
    assert chaine.lancer(fond, ZONE, "economique").dossier != d


def test_fond_a_plusieurs_methodes(parent, tmp_path):
    """Fond exporté avec plusieurs méthodes (11/12/2026) : le maillage choisit la sienne, et la note."""
    ancien = _fond_export(tmp_path)
    grille = pd.read_parquet(ancien.chemin("bathy_globale.parquet"))
    e = exports.creer("fonds", "methodes", {}, {"date_cible": "2026-12-02", "resolution_m": 5.0})
    (e.dossier / "grille_emprise").mkdir()
    grille.to_parquet(e.dossier / "grille_emprise" / "grille_emprise.parquet", index=False)
    # points bruts : quatre sondages par carré, autour du centre
    decal = np.array([[-1, -1], [1, -1], [-1, 1], [1, 1]], float)
    cx, cy = np.floor(grille.x / 5) * 5 + 2.5, np.floor(grille.y / 5) * 5 + 2.5     # dans le même carré
    bruts = pd.concat([grille.assign(x=cx + dx, y=cy + dy) for dx, dy in decal], ignore_index=True)
    bruts["famille"] = bruts["priorite"].map(tailles.PRIORITE_FAMILLE)
    (e.dossier / "bruts_emprise").mkdir()
    bruts.drop(columns="priorite").to_parquet(e.dossier / "bruts_emprise" / "bruts_emprise.parquet", index=False)
    (e.dossier / exports.RAPPORT).write_text("<html></html>")
    e.manifeste.update(bilan_controles="ok", methode_maillage="grille_emprise", methodes={
        n: {"fichiers": {"parquet": f"{n}/{n}.parquet"}} for n in ("bruts_emprise", "grille_emprise")})
    e.ecrire_manifeste()
    ap_g = chaine.apercu(e, ZONE)
    ap_b = chaine.apercu(e, ZONE, methode="bruts_emprise")
    assert ap_g.fond.attrs["methode"] == "grille_emprise" and ap_b.fond.attrs["methode"] == "bruts_emprise"
    assert len(ap_b.fond) == 4 * len(ap_g.fond)
    assert ap_b.surfaces_m2 == pytest.approx(ap_g.surfaces_m2, rel=0.01)    # surfaces comptées par carré (au bord du domaine près)
    rg = chaine.exporter(chaine.calculer(ap_g, tailles.prereglage("economique"), "economique"))
    rb = chaine.exporter(chaine.calculer(ap_b, tailles.prereglage("economique"), "economique"))
    assert rg.dossier != rb.dossier
    mb = exports.ouvrir(rb.dossier).manifeste
    assert mb["reglages"]["methode_fond"] == "bruts_emprise" and mb["fond"]["methode"] == "bruts_emprise"
    assert ctl.exportable(rb.controles), ctl.texte(rb.controles)
    with pytest.raises(ValueError):
        chaine.apercu(e, ZONE, methode="grille_aucune")
    # un fond d'avant le 11/12/2026 se lit toujours (bathy_globale), sans méthode notée
    assert chaine.apercu(ancien, ZONE).fond.attrs["methode"] is None


def test_apercu_local(parent, tmp_path):
    """Le vrai maillage sur un carré : plus fin en Fin qu'en Économique, et rapide."""
    ap = chaine.apercu(_fond_export(tmp_path), ZONE)
    eco, carre, _ = chaine.apercu_local(ap, tailles.prereglage("economique"), 400, 0.0)
    fin, _, _ = chaine.apercu_local(ap, tailles.prereglage("fin"), 400, 0.0)
    assert 0 < eco.noeuds < fin.noeuds
    xmin, ymin, xmax, ymax = carre.bounds
    assert xmax - xmin == pytest.approx(400) and (fin.x >= xmin - 1e-6).all() and (fin.x <= xmax + 1e-6).all()
    assert tailles.prereglage("fin").couches == 12


def test_zone_hors_fleuve(parent, tmp_path):
    fond = _fond_export(tmp_path)
    loin = domaines.Zone("loin", "Loin", X0 + 50_000, Y0 + 50_000, CAP, -500, 500, 500)
    with pytest.raises(ValueError, match="ne recoupe pas le fleuve"):
        chaine.apercu(fond, loin)


def test_geometrie_parent_absente(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_GEOMETRIE_PARENT", str(tmp_path / "absente.slf"))
    with pytest.raises(FileNotFoundError, match="GARONNE_GEOMETRIE_PARENT"):
        chaine.geometrie_parent()


# ---------------------------------------------------------------- non-régression Ambès v3.1
AMBES = os.environ.get("GARONNE_TEST_AMBES")
PARENT = os.environ.get("GARONNE_GEOMETRIE_PARENT")


@pytest.mark.skipif(not (AMBES and PARENT), reason="GARONNE_TEST_AMBES ou GARONNE_GEOMETRIE_PARENT non défini")
def test_domaine_ambes_identique_v31():
    """La zone « ambes_501_512 » redonne le domaine du modèle Ambès v3.1 (même contour, mêmes sections)."""
    v31 = selafin.Selafin.ouvrir(Path(AMBES) / "ambes_geo.slf")
    contour_v31 = domaines.contour_eau(v31.x, v31.y, v31.ikle)
    zone = domaines.lire_zones()["ambes_501_512"]
    d = domaines.decouper(zone, domaines.contour_parent(PARENT))
    assert d.polygone.area == pytest.approx(contour_v31.area, rel=1e-3)
    assert d.polygone.symmetric_difference(contour_v31).area / contour_v31.area < 0.002
    noeuds, types = cli.lire_cli(Path(AMBES) / "ambes.cli")
    liquides = np.array([n for n, t in zip(noeuds, types) if t != "mur"])
    s, _ = zone.vers_sd(v31.x[liquides], v31.y[liquides])
    assert set(np.round(s).astype(int)) <= {int(round(zone.s_amont)), int(round(zone.s_aval))}


def test_domaine_complet_gironde_xl(monkeypatch, tmp_path):
    """Zone « Estuaire complet » sur la vraie géométrie de Gironde XL (et son girgc93.cli) : trois frontières."""
    import os
    geo = os.environ.get("GARONNE_GEOMETRIE_PARENT")
    if not geo or not domaines.chemin_cli_parent(geo).exists():
        pytest.skip("géométrie de Gironde XL et girgc93.cli non disponibles")
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    zone = domaines.lire_zones()["estuaire_complet"]
    assert zone.complet
    noms = [n for n, _ in domaines.frontieres_parent(geo)]
    assert sorted(noms) == ["Dordogne", "Garonne", "mer"]
    fond = _fond_export(tmp_path)
    ap = chaine.apercu(fond, zone, geo)
    assert [n for n, _ in ap.domaine.ouvertes] == ["mer", "Garonne", "Dordogne"]
    res = chaine.calculer(ap, tailles.prereglage("economique"), "economique", geo)
    assert [f["nom"] for f in res.frontieres][0] == "mer" and len(res.frontieres) == 3
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    # loin des sondages, les mailles suivent Gironde XL (bien plus grandes au large)
    assert res.maillage.longueur_aretes().max() > 1000


def test_carte_reperes_et_rectangle():
    """Carte : zone entre deux repères, et repères tirés d'un rectangle (aval côté embouchure)."""
    from shapely.geometry import box as boite
    from garonne.maillage import carte
    z = carte.zone_entre((1000.0, 0.0), (0.0, 1000.0))          # vers le nord-ouest
    assert z["cap_aval_deg"] == pytest.approx(315) and z["s_max"] == -z["s_min"] == pytest.approx(707, abs=1)
    assert (z["centre_x"], z["centre_y"]) == (500.0, 500.0)
    # un fleuve droit de 300 m de large, orienté au cap 313 (Ambès), autour du centre de la zone d'Ambès
    zone = ZONE
    xs, ys = zone.vers_xy(np.array([-5000, 5000, 5000, -5000]), np.array([-150, -150, 150, 150]))
    eau = Polygon(np.c_[xs, ys])
    cx, cy = zone.centre_x, zone.centre_y
    amont, aval = carte.reperes_du_rectangle(eau, boite(cx - 800, cy - 800, cx + 800, cy + 800))
    z = carte.zone_entre(amont, aval)
    assert z["cap_aval_deg"] == pytest.approx(313, abs=3)       # l'aval vers l'embouchure (nord-ouest)
    assert abs(z["centre_x"] - cx) < 50 and abs(z["centre_y"] - cy) < 50
    with pytest.raises(ValueError):
        carte.reperes_du_rectangle(eau, boite(cx + 20000, cy, cx + 21000, cy + 1000))


def test_aval_toujours_vers_la_mer():
    """Les repères s'ordonnent : l'aval est le plus près de la mer en suivant le fleuve."""
    import os
    from garonne.maillage import carte
    loin = lambda x, y: np.array([float(x)])                    # distance fictive : x croissant vers l'amont
    assert carte.ordonner((10.0, 0.0), (20.0, 0.0), loin) == ((20.0, 0.0), (10.0, 0.0))
    assert carte.ordonner((20.0, 0.0), (10.0, 0.0), loin) == ((20.0, 0.0), (10.0, 0.0))
    geo = os.environ.get("GARONNE_GEOMETRIE_PARENT")
    if not geo or not domaines.chemin_cli_parent(geo).exists():
        pytest.skip("géométrie de Gironde XL et girgc93.cli non disponibles")
    d = chaine.distance_a_la_mer(geo)
    vers = lambda lon, lat: carte.VERS_L93.transform(lon, lat)
    pauillac, ambes, bacalan, pont_de_pierre = (vers(-0.74, 45.20), vers(-0.5613, 45.0038),
                                                vers(-0.553, 44.865), vers(-0.565, 44.838))
    km = [float(d(*p)[0]) for p in (pauillac, ambes, bacalan, pont_de_pierre)]
    assert km == sorted(km)                                      # de l'aval vers l'amont, méandre de Bordeaux compris
    assert carte.ordonner(pont_de_pierre, bacalan, d) == (pont_de_pierre, bacalan)
    assert carte.ordonner(bacalan, pont_de_pierre, d) == (pont_de_pierre, bacalan)


def test_extension_aux_leves():
    """Les carrés sondés qui débordent des rives sont ajoutés au fleuve ; un bassin loin des rives est écarté."""
    from shapely.geometry import box
    eau = box(0, 0, 1000, 200)                                    # le fleuve
    g = np.arange(2.5, 40, 5.0)
    souille = np.array([(400 + a, 200 + b) for a in g * 4 for b in g])          # déborde de 40 m au nord
    bassin = np.array([(800 + a, 230 + b) for a in g for b in np.arange(2.5, 400, 5.0)])   # 400 m vers le nord
    isole = np.array([(100 + a, 600 + b) for a in g for b in g])                # loin du fleuve
    pts = np.r_[souille, bassin, isole]
    etendue, ext = domaines.etendre_aux_leves(eau, pts[:, 0], pts[:, 1], 5.0)
    assert ext.nb_ajouts == 1 and ext.nb_ecartes == 2
    assert etendue.contains(domaines.Point(420, 230)) and not etendue.contains(domaines.Point(820, 500))
    assert etendue.area > eau.area and "écarté" in ext.texte()
    # rien ne déborde : rien ne change
    dedans = np.array([(500.0, 100.0), (505.0, 100.0)])
    e2, ext2 = domaines.etendre_aux_leves(eau, dedans[:, 0], dedans[:, 1])
    assert e2 is eau and ext2.nb_ajouts == 0
