"""Tests de l'étape 1 (fond à date) : un test par bug corrigé le 10/12/2026, puis la chaîne complète.

Les levés sont fabriqués (socle de test dans un dossier temporaire) : aucun accès réseau ni à Vigie.
La comparaison avec l'ancien code (NOUVEAU_bathymetrie) s'active si GARONNE_TEST_ANCIEN_BATHY
désigne le dossier qui contient le package bathymetrie/.

Lancer depuis la racine du dépôt : `python -m pytest tests -q`
"""
import json
import os
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from garonne import controles as ctl
from garonne import exports
from garonne.fond import assemblage, catalogue, chaine, config, rapports, selection, zones
from garonne.fond.sources import giros, vigie

X0, Y0 = 419_000.0, 6_440_000.0


# ---------------------------------------------------------------- socle de test
def _ecrire_leve(racine: Path, famille: str, zone: str, jour: date, x, y, z, source: str):
    dossier = racine / famille / f"zone={zone}" / f"year={jour:%Y}"
    if famille != "generaux":
        dossier = dossier / f"month={jour:%m}"
    dossier.mkdir(parents=True, exist_ok=True)
    table = pa.table({"x": x, "y": y, "z": z}).replace_schema_metadata(
        {"debut_mesures": f"{jour:%Y-%m-%d}", "fin_mesures": f"{jour:%Y-%m-%d}", "source": source})
    pq.write_table(table, dossier / f"{jour:%Y-%m-%d}.parquet")


def fabriquer_socle(racine: Path) -> Path:
    """Généraux sur 500 m × 500 m, une passe du chenal (deux levés + un levé futur), une souille."""
    rng = np.random.default_rng(1)

    def nuage(xmin, xmax, ymin, ymax, pas=2.0, lignes_m=None):
        """Sondages sur une grille irrégulière ; avec lignes_m, seulement des lignes de 4 m de large."""
        gx, gy = np.meshgrid(np.arange(xmin, xmax, pas), np.arange(ymin, ymax, pas))
        if lignes_m:
            garde = (gy % lignes_m) < 4
            gx, gy = gx[garde], gy[garde]
        x = X0 + gx.ravel() + rng.uniform(0, pas, gx.size)
        y = Y0 + gy.ravel() + rng.uniform(0, pas, gy.size)
        return x, y

    x, y = nuage(0, 500, 0, 500, 4.0)
    _ecrire_leve(racine, "generaux", "GXF01", date(2023, 1, 1), x, y, 6 + 0.002 * (x - X0), "GXF01_2023.xyz")
    x, y = nuage(150, 350, 0, 500, lignes_m=20)       # le chenal en lignes, tous les 20 m
    _ecrire_leve(racine, "chenal", "bacalan", date(2025, 5, 28), x, y, 6.3 + 0.002 * (x - X0), "bacalan_2025.xyz")
    _ecrire_leve(racine, "chenal", "bacalan", date(2026, 5, 1), x, y, 6.4 + 0.002 * (x - X0), "bacalan_2026.xyz")
    _ecrire_leve(racine, "chenal", "bacalan", date(2027, 1, 15), x, y, 7.0 + 0.002 * (x - X0), "bacalan_2027.xyz")
    x, y = nuage(240, 270, 200, 300)
    _ecrire_leve(racine, "souilles", "P511", date(2025, 6, 1), x, y, 11 + 0 * x, "p511_2025.xyz")
    return racine


@pytest.fixture
def socle(tmp_path, monkeypatch):
    """Socle de test, exports dans un dossier temporaire, clé Vigie absente."""
    racine = fabriquer_socle(tmp_path / "socle")
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    monkeypatch.setenv("GARONNE_CLE_VIGIE", str(tmp_path / "pas_de_cle.json"))
    monkeypatch.setattr(config, "DOSSIER_SOCLE", racine)
    monkeypatch.setattr(config, "FICHIER_EMPRISES", tmp_path / "cache" / "emprises.parquet")
    vigie.rafraichir()
    return racine


# ---------------------------------------------------------------- bug 1 : emprises
def test_bug1_ajouter_emprises(socle):
    cat = catalogue.construire_catalogue("socle")
    avec = catalogue.ajouter_emprises(cat)
    assert avec[catalogue.COLONNES_EMPRISE].notna().all().all()
    assert config.FICHIER_EMPRISES.exists()
    souille = avec[avec["zone_projet"] == "p511"].iloc[0]
    assert X0 + 240 <= souille["x_min"] < souille["x_max"] <= X0 + 272
    # Deuxième appel : tout vient du cache, même résultat
    assert catalogue.ajouter_emprises(cat)[catalogue.COLONNES_EMPRISE].equals(avec[catalogue.COLONNES_EMPRISE])


# ---------------------------------------------------------------- bug 2 : fichier Vigie sur deux zones
def test_bug2_vigie_fichier_sur_deux_zones(monkeypatch):
    consolide = pd.DataFrame({
        "x": [1.0, 2.0, 3.0, 10.0, 11.0], "y": [0.0] * 5, "z": [5.0, 5.0, 5.0, 9.0, 9.0],
        "zone": ["Bacalan"] * 3 + ["P511"] * 2, "famille": ["chenal"] * 3 + ["souilles"] * 2,
        "zone_projet": ["bacalan"] * 3 + ["p511"] * 2,
        "date_mesure": [date(2026, 9, 30)] * 5, "source": ["HYD359_deux_zones.json"] * 5})
    monkeypatch.setattr(vigie, "_consolide", lambda: consolide)
    leves = vigie.lister_leves()
    assert len(leves) == 2 and leves["identifiant"].is_unique
    for _, leve in leves.iterrows():
        points = vigie.charger_points([leve["identifiant"]])
        assert len(points) == leve["nb_points"]          # avant : 5 points pour chacun des deux levés
    tous = catalogue.charger_points(leves)
    assert len(tous) == 5
    assert set(tous.loc[tous["z"] == 9.0, "zone_projet"]) == {"p511"}


# ---------------------------------------------------------------- bug 3 : index de la grille
def test_bug3_lissage_independant_de_l_index(socle):
    cat = catalogue.construire_catalogue("socle")
    sel = selection.selectionner(cat, "2026-06-01")
    grille = assemblage.assembler(catalogue.charger_points(sel[sel["statut"] != selection.ABSENT]))
    reference, bilan_ref = assemblage.lisser_transitions(grille)
    # Même ordre des carrés, mais étiquettes d'index sans rapport avec les positions (ex. après un filtre)
    renumerotee = grille.copy()
    renumerotee.index = np.arange(len(grille)) * 7 + 1000
    resultat, bilan = assemblage.lisser_transitions(renumerotee)
    assert len(resultat) == len(reference)
    assert np.allclose(resultat["z"], reference["z"]) and (resultat["lisse"] == reference["lisse"]).all()
    assert reference["lisse"].sum() > 0                    # le cas teste vraiment un lissage


# ---------------------------------------------------------------- bug 4 : sources inconnues
def test_bug4_sources_inconnues():
    with pytest.raises(ValueError, match="Sources inconnues"):
        chaine.calculer("2026-06-01", sources="socle_vigi")
    with pytest.raises(ValueError, match="Sources inconnues"):
        catalogue.construire_catalogue("rien")


# ---------------------------------------------------------------- bug 5 : fichier .xyz à 2 colonnes
def test_bug5_xyz_deux_colonnes(tmp_path):
    deux = tmp_path / "deux.xyz"
    deux.write_text("419000 6440000\n419001 6440001\n")
    info = giros.analyser_contenu(deux)
    assert "colonne" in info["erreur_lecture"] and info["nb_points"] == 2
    trois = tmp_path / "trois.xyz"
    trois.write_text("419000 6440000 5.0\n419003 6440004 6.0\n")
    info = giros.analyser_contenu(trois)
    assert info["erreur_lecture"] is None and info["z_max"] == 6.0 and info["espacement_m"] == 5.0
    vide = tmp_path / "vide.xyz"
    vide.write_text("")
    assert giros.analyser_contenu(vide)["erreur_lecture"]


# ---------------------------------------------------------------- bug 6 : cellule d'écriture relançable
def test_bug6_ajouter_chemins_relancable():
    decisions = pd.DataFrame({"fichier": ["a.xyz", "b.xyz"], "decision": ["garder", "exclure"]})
    gardes = pd.DataFrame({"fichier": ["a.xyz"], "chemin_socle": ["/socle/a.parquet"]})
    une = giros.ajouter_chemins(decisions, gardes)
    deux = giros.ajouter_chemins(une, gardes)
    assert list(deux.columns) == ["fichier", "decision", "chemin_socle"]
    assert deux.equals(une)


# ---------------------------------------------------------------- bug 7 : source indisponible
def test_bug7_source_indisponible_tracee(socle):
    resultat = chaine.calculer("2026-06-01", sources="socle_vigie")
    p = resultat.parametres
    assert p["sources_utilisees"] == ["socle"]
    assert "vigie" in p["sources_indisponibles"]
    controle = next(c for c in resultat.controles if c.nom == "Sources des levés")
    assert controle.statut == ctl.ATTENTION
    # Le même fond demandé sur le socle seul ne signale rien
    seul = chaine.calculer("2026-06-01", sources="socle")
    assert seul.parametres["sources_indisponibles"] == {}


# ---------------------------------------------------------------- bug 8 : numérotation du rapport
def test_bug8_numerotation_sans_lissage(socle):
    # sections : 1 cotes, 2 répartition, 3 masquage, 4 lissage, (5 alertes, 6 frontières), recouvrements
    resultat = chaine.calculer("2026-06-01", lisser=False)
    html = rapports.rapport_assemblage(resultat.grille, resultat.frontieres, resultat.recouvrements,
                                       resultat.parametres)
    assert "<h2>5. Recouvrements entre levés</h2>" in html and "<h2>6." not in html and "<h2>7." not in html
    avec = chaine.calculer("2026-06-01", lisser=True)
    html = rapports.rapport_assemblage(avec.grille, avec.frontieres, avec.recouvrements, avec.parametres)
    assert "<h2>7. Recouvrements entre levés</h2>" in html


# ---------------------------------------------------------------- bug 9 : « quai P501 »
@pytest.mark.parametrize("texte, attendu", [
    ("quai P501", ("souilles", "p501", "regle")),
    ("Quai-P511", ("souilles", "p511", "regle")),
    ("P999", ("souilles", "p999", "regle")),
    ("souille P998 aval", ("souilles", "souille_p998_aval", "regle")),
    ("P501", ("souilles", "p501", "referentiel")),
    ("Bacalan", ("chenal", "bacalan", "referentiel")),
    ("PK5011", (None, None, None)),
    ("n'importe quoi", (None, None, None)),
])
def test_bug9_zone_souille(texte, attendu):
    assert zones.identifier_zone(texte) == attendu


# ---------------------------------------------------------------- chaîne complète
def test_selection_par_mode(socle):
    cat = catalogue.construire_catalogue("socle")
    bacalan = lambda sel: sel[sel["zone_projet"] == "bacalan"].iloc[0]
    assert str(bacalan(selection.selectionner(cat, "2026-12-01"))["date_mesure"]) == "2026-05-01"
    proche = bacalan(selection.selectionner(cat, "2026-12-20", mode="PROCHE"))
    assert str(proche["date_mesure"]) == "2027-01-15" and proche["statut"] == selection.ALERTE


def test_calculer_puis_exporter(socle):
    resultat = chaine.calculer("2026-06-01", masquer=True)
    fonds = exports.config.dossier_etape("fonds")
    assert not resultat.exporte and not (fonds.exists() and any(fonds.iterdir()))  # rien d'écrit avant l'export
    assert ctl.exportable(resultat.controles)
    chaine.exporter(resultat)
    d = resultat.dossier
    assert d.parent == exports.config.dossier_etape("fonds")
    assert d.name.startswith("20260601_socle_")
    for nom in ("grille_emprise/grille_emprise.parquet", "grille_emprise/grille_emprise.xyz",
                "grille_emprise/masquage.csv", "grille_emprise/frontieres.csv", "manifeste.json", "rapport.html",
                "guide_parametres.html", "carte_emprises.html", "rapport_selection.html",
                "rapport_assemblage.html", "selection.csv", "recouvrements.csv", "parametres.json"):
        assert (d / nom).exists(), nom
    manifeste = json.loads((d / "manifeste.json").read_text(encoding="utf-8"))
    assert manifeste["etape"] == "fonds" and manifeste["controles"] and manifeste["emprise"]["x_min"] > X0
    assert list(manifeste["methodes"]) == ["grille_emprise"] and manifeste["methode_maillage"] == "grille_emprise"
    assert "Contrôles avant export" in (d / "rapport.html").read_text(encoding="utf-8")
    xyz = np.loadtxt(d / "grille_emprise/grille_emprise.xyz")
    assert xyz.shape == (len(resultat.grille), 3)
    assert len(chaine.ouvrir(d)["grille"]) == len(resultat.grille)
    # Même date et mêmes réglages : même identifiant (export remplacé) ; autre réglage : autre export
    assert chaine.lancer("2026-06-01", masquer=True).dossier == d
    autre = chaine.lancer("2026-06-01", masquer=False).dossier
    assert autre != d and len(exports.lister("fonds")) == 2
    assert chaine.dernier_export("2026-06-01").dossier == autre
    assert len(chaine.ouvrir(d)["grille"]) == len(resultat.grille)


def test_export_sondages_bruts(socle):
    """sondages=True (11/12/2026 au matin) est remplacé par la représentation « bruts »."""
    resultat = chaine.calculer("2026-06-01")
    with pytest.raises(ValueError):
        chaine.exporter(resultat, sondages=True)
    resultat = chaine.calculer("2026-06-01", representation="bruts", exclusions=["aucune"])
    d = chaine.exporter(resultat).dossier
    bruts = pd.read_parquet(d / "bruts_aucune/bruts_aucune.parquet")
    assert len(bruts) == len(resultat.points)                # un point par sondage, pas par carré
    assert list(bruts.columns) == list(assemblage.COLONNES_SONDAGES)


def test_une_seule_representation(socle):
    from garonne.fond import methodes as meth
    with pytest.raises(ValueError):
        chaine.calculer("2026-06-01", methodes=["bruts_emprise", "grille_emprise"])
    assert meth.construire("bruts", ["emprise", "aucune"]) == ["bruts_aucune", "bruts_emprise"]
    with pytest.raises(ValueError):
        meth.construire("raster", ["aucune"])


def test_methodes_grille(socle):
    """Grille avec trois exclusions en une exécution : un sous-dossier chacune, sélection et contrôles communs."""
    res = chaine.calculer("2026-06-01", representation="grille", exclusions=["emprise", "aucune", "priorite_carre"])
    noms = ["grille_aucune", "grille_priorite_carre", "grille_emprise"]
    assert list(res.methodes) == noms                                   # ordre canonique
    ga, gp, ge = (res.methodes[k].donnees for k in noms)
    assert len(ga) == len(gp) >= len(ge)
    assert (ga.nb_familles > 1).any()                                   # des carrés mixtes, moyennés
    assert len(ge) + res.methodes["grille_emprise"].retires == len(gp)
    assert res.parametres["methode_reference"] == "grille_aucune" and len(res.grille) == len(ga)
    d = chaine.exporter(res).dossier
    for nom in noms:
        assert (d / nom / f"{nom}.parquet").exists() and (d / nom / f"{nom}.xyz").exists(), nom
        assert ((d / nom / "masquage.csv").exists()) == nom.endswith("_emprise"), nom
        assert (d / nom / "frontieres.csv").exists(), nom
    man = json.loads((d / "manifeste.json").read_text(encoding="utf-8"))
    assert list(man["methodes"]) == noms and man["parametres"]["methodes"] == noms
    assert json.loads((d / "parametres.json").read_text(encoding="utf-8"))["methodes"] == noms
    # Le rapport d'assemblage décrit chaque méthode en entier
    page = (d / "rapport_assemblage.html").read_text(encoding="utf-8")
    for nom in noms:
        assert f'id="{nom}"' in page, nom
    assert page.count("Répartition par famille") == 3 and "plusieurs familles sont moyennées" in page
    # Guide des paramètres : chiffres par méthode livrée
    guide_html = (d / "guide_parametres.html").read_text(encoding="utf-8")
    for nom in noms:
        lisses = f'{int(res.methodes[nom].donnees["lisse"].sum()):,}'.replace(",", " ")
        assert f'<b class="val">{lisses}</b> carrés lissés pour <code>{nom}</code>' in guide_html, nom
    p = res.parametres
    assert p["carres_masques_par_methode"] == {"grille_emprise": res.methodes["grille_emprise"].retires}
    assert p["grille_controle"] == {**p["grille_controle"], "methode": "grille_aucune", "livree": True}
    # Les méthodes entrent dans l'identifiant : une autre liste, un autre dossier
    assert chaine.lancer("2026-06-01").dossier != d


def test_methodes_bruts(socle):
    """Points bruts : jamais modifiés, seulement filtrés ; la grille de contrôle n'est pas exportée."""
    with pytest.raises(ValueError):          # « par carré » n'a pas de sens pour des points bruts
        chaine.calculer("2026-06-01", representation="bruts", exclusions=["priorite_carre"])
    res = chaine.calculer("2026-06-01", representation="bruts", exclusions=["aucune", "emprise"])
    m, n = res.methodes, len(res.points)
    assert list(m) == ["bruts_aucune", "bruts_emprise"]
    assert res.parametres["methode_reference"] == "grille_priorite_carre"
    assert len(m["bruts_aucune"].donnees) == n
    assert len(m["bruts_emprise"].donnees) + m["bruts_emprise"].retires == n
    assert 0 < len(m["bruts_emprise"].donnees) < n
    gardes = m["bruts_emprise"].donnees.merge(res.points, on=["x", "y", "z", "identifiant"])
    assert len(gardes) == len(m["bruts_emprise"].donnees)                # z inchangés
    assert not {"lisse", "dz"} & set(m["bruts_emprise"].donnees.columns)
    # Les souilles (rang 1) ne sont jamais retirées ; des généraux le sont, sous le chenal
    assert (m["bruts_emprise"].donnees.famille == "souilles").sum() == (res.points.famille == "souilles").sum()
    assert set(m["bruts_emprise"].masquage.famille) <= {"chenal", "generaux"}
    # Documentation : aucun chiffre de lissage, lisser faux, grille de contrôle dite non livrée
    p = res.parametres
    assert p["lisser"] is False and p["representation"] == "bruts"
    assert p["points_masques_par_methode"] == {"bruts_emprise": m["bruts_emprise"].retires}
    assert p["carres_masques_par_methode"] == {}
    assert p["grille_controle"]["livree"] is False and "non livrée" in p["grille_controle"]["role"]
    assert "non livrée" in ctl.texte(res.controles) and "sans objet" in ctl.texte(res.controles)
    d = chaine.exporter(res).dossier
    man = json.loads((d / "manifeste.json").read_text(encoding="utf-8"))
    assert man["reglages"]["lisser"] is False and man["parametres"]["lisser"] is False
    guide_html = (d / "guide_parametres.html").read_text(encoding="utf-8")
    assert "carrés lissés" not in guide_html and guide_html.count("sans objet (points bruts, jamais lissés)") == 3
    assert "grille de contrôle interne, non livrée" in guide_html
    assert not (d / "grille_priorite_carre").exists()
    man = json.loads((d / "manifeste.json").read_text(encoding="utf-8"))
    assert man["methode_maillage"] == "bruts_aucune"
    assert len(chaine.lire_methode(exports.ouvrir(d), "bruts_emprise")) == len(m["bruts_emprise"].donnees)
    page = (d / "rapport_assemblage.html").read_text(encoding="utf-8")
    assert page.count("Points bruts : jamais lissés") == 2
    with pytest.raises(ValueError):
        chaine.calculer("2026-06-01", methodes=["grille_inconnue"])
    with pytest.raises(ValueError):
        chaine.calculer("2026-06-01", methodes=[])


def test_souille_jamais_lissee(socle):
    resultat = chaine.calculer("2026-06-01")
    souille = resultat.grille[resultat.grille["famille"] == "souilles"]
    assert len(souille) and (souille["z"] == 11).all() and not souille["lisse"].any()


def test_export_bloque_sans_carre(socle):
    resultat = chaine.calculer("2026-06-01")
    resultat.grille = resultat.grille.iloc[0:0]
    from garonne.fond.controles import controler
    resultat.controles = controler(resultat)
    assert ctl.bilan(resultat.controles) == ctl.BLOQUANT
    with pytest.raises(RuntimeError, match="bloquant"):
        chaine.exporter(resultat)


# ---------------------------------------------------------------- non-régression avec l'ancien code
ANCIEN = os.environ.get("GARONNE_TEST_ANCIEN_BATHY")


@pytest.mark.skipif(not ANCIEN, reason="GARONNE_TEST_ANCIEN_BATHY non défini")
@pytest.mark.parametrize("reglages", [
    {}, {"lisser": False}, {"resolution_m": 2.5}, {"mode": "PROCHE"},
    # Le masquage a été refait le 11/12/2026 (emprise, indépendant du lissage) : écarts voulus, pas testé ici
])
def test_non_regression_ancien_code(socle, tmp_path, reglages):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "outils"))
    import comparer_fond_ancien
    bilan = comparer_fond_ancien.comparer(Path(ANCIEN), "2026-12-01", dossier_socle=socle, **reglages)
    assert bilan["identiques"], bilan
    assert bilan["selection_identique"]


# ---------------------------------------------------------------- masquage par emprise (11/12/2026)
def _grille_lignes(ecart_lignes: float, avec_souille: bool = False) -> pd.DataFrame:
    """Généraux partout (carrés de 5 m sur 400 m × 400 m), chenal en lignes espacées de ecart_lignes."""
    lignes = []
    centres = np.arange(0, 400, 5.0) + 2.5
    y_chenal = set(np.arange(2.5, 400, ecart_lignes).round(1))
    for x in centres:
        for y in centres:
            if 100 < x < 300 and round(y, 1) in y_chenal:
                lignes.append((x, y, 10.0, 1, "chenal", "bacalan"))
            elif avec_souille and 150 < x < 200 and 150 < y < 200:
                lignes.append((x, y, 12.0, 0, "souilles", "p511"))
            else:
                lignes.append((x, y, 8.0, 2, "generaux", "GXF01"))
    return pd.DataFrame(lignes, columns=["x", "y", "z", "priorite", "famille", "zone_projet"])


def test_masquage_emprise_comble_les_lignes():
    g = _grille_lignes(40.0)                         # lignes du chenal tous les 40 m : trous de 35 m
    r, bilan = assemblage.masquer_emprises(g, comblement_m=25.0)
    gen = r[r["famille"] == "generaux"]
    dans_emprise = (gen.x > 110) & (gen.x < 290) & (gen.y > 10) & (gen.y < 355)
    assert not dans_emprise.any()                    # plus aucun carré de généraux entre les lignes
    assert (gen.x < 95).sum() == (g[(g.famille == "generaux")].x < 95).sum()   # rien retiré à l'extérieur
    assert list(bilan.columns) == ["famille", "zone_projet", "famille_prioritaire", "zone_prioritaire", "carres_masques"]
    assert bilan.iloc[0]["zone_prioritaire"] == "bacalan" and bilan["carres_masques"].sum() == len(g) - len(r)
    # comblement trop court pour des lignes espacées de 40 m : les trous restent
    r2, _ = assemblage.masquer_emprises(g, comblement_m=10.0)
    assert len(r2) > len(r) and (r2["famille"] == "generaux").sum() > (gen.shape[0] + 1000)


def test_masquage_souille_reference():
    g = _grille_lignes(40.0, avec_souille=True)
    r, bilan = assemblage.masquer_emprises(g)
    assert set(bilan["famille_prioritaire"]) == {"chenal", "souilles"}
    # le chenal posé sur la souille est retiré, la souille reste entière (aux extrémités d'une ligne qui
    # traverse la souille de part en part, la fermeture laisse un carré : on regarde l'intérieur)
    sous_souille = r[(r.x > 155) & (r.x < 195) & (r.y > 150) & (r.y < 200)]
    assert (sous_souille["famille"] == "souilles").all()
    assert (r["famille"] == "souilles").sum() == (g["famille"] == "souilles").sum()


def test_masquage_independant_du_lissage(socle):
    sans = chaine.calculer("2026-06-01", lisser=False, masquer=False)
    avec = chaine.calculer("2026-06-01", lisser=False, masquer=True)
    retires = avec.parametres["carres_masques_par_methode"]["grille_emprise"]
    assert retires > 0 and "carres_masques" not in avec.parametres          # plus de compteur global
    assert len(avec.grille) == len(sans.grille) - retires
    assert not avec.masquage.empty and set(avec.masquage["famille"]) == {"generaux"}
    html = rapports.rapport_assemblage(avec.grille, avec.frontieres, avec.recouvrements, avec.parametres, avec.masquage)
    assert "3. Masquage des levés secondaires" in html and "Levé prioritaire" in html
