"""Tests de l'étape 0 : rangement des téléchargements Giros, analyse et construction du socle."""

import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from garonne.fond import socle_giros as sg

ZIP_REEL = Path("/mnt/user-data/uploads/fb3d0005-F_lix-2022.zip")   # exemple réel (absent ailleurs : test sauté)


def _xyz(n=50, x0=410_000, y0=6_430_000, graine=0) -> bytes:
    r = np.random.default_rng(graine)
    a = np.column_stack([x0 + r.uniform(0, 200, n), y0 + r.uniform(0, 200, n), r.uniform(5, 12, n)])
    return "\n".join(f"{x:.2f} {y:.2f} {z:.2f}" for x, y, z in a).encode()


def _zip(chemin: Path, membres: dict) -> Path:
    with zipfile.ZipFile(chemin, "w") as z:
        for nom, contenu in membres.items():
            z.writestr(nom, contenu)
    return chemin


@pytest.fixture
def dossiers(tmp_path):
    depot, brut = tmp_path / "depot", tmp_path / "giros"
    depot.mkdir()
    return depot, brut


def test_chemin_range():
    assert str(sg.chemin_range(("Félix-2022", "2022", "octobre", "a.xyz"))) == "2022/octobre/a.xyz"
    assert str(sg.chemin_range(("octobre", "a.xyz"), indice="2022")) == "2022/octobre/a.xyz"
    assert str(sg.chemin_range(("Zone Terminal Verdon", "b.xyz"))) == "ZONE TERMINAL VERDON/b.xyz"
    assert sg.chemin_range(("divers", "a.xyz")) is None


def test_ranger_zip_simple_et_relance(dossiers):
    depot, brut = dossiers
    _zip(depot / "user-2023.zip", {"2023/03 mars/HYD100_2023_03_02_Pauillac.xyz": _xyz()})
    b = sg.ranger(depot, brut, annee=2023)
    assert b.ajoutes == ["2023/03 mars/HYD100_2023_03_02_Pauillac.xyz"]
    assert (depot / sg.DEJA_RANGES / "user-2023.zip").exists()
    assert "2022" in b.manquants and "GENERAUX" in b.manquants
    # même téléchargement redéposé : rien d'ajouté, tout identique
    _zip(depot / "user-2023.zip", {"2023/03 mars/HYD100_2023_03_02_Pauillac.xyz": _xyz()})
    b = sg.ranger(depot, brut, annee=2023)
    assert b.ajoutes == [] and len(b.identiques) == 1 and not b.conflits


def test_bilan_rangement_lisible(dossiers):
    depot, brut = dossiers
    _zip(depot / "2022.zip", {"2022/octobre/a.xyz": _xyz(), "2022/octobre/b.xyz": _xyz(graine=1)})
    b = sg.ranger(depot, brut)
    assert sg.rangement_par_dossier(b).to_dict("records") == [{"dossier de Giros": "2022", "ajoutés": 2, "identiques": 0}]
    html = sg.bilan_rangement_html(b)
    assert "① Déposé" in html and "② Rangé" in html and "③ À regarder" in html and "2022.zip" in html


def test_ranger_conflit_jamais_ecrase(dossiers):
    depot, brut = dossiers
    _zip(depot / "a.zip", {"2023/x.xyz": _xyz(graine=1)})
    sg.ranger(depot, brut)
    _zip(depot / "b.zip", {"2023/x.xyz": _xyz(graine=2)})
    b = sg.ranger(depot, brut)
    assert b.conflits == [("2023/x.xyz", "b.zip")]
    assert (brut / "2023/x.xyz").read_bytes() == _xyz(graine=1)          # l'original est intact
    assert (depot / "b.zip").exists()                                   # la source reste à trancher
    assert any(c.nom == "Fichiers en conflit" and c.statut == sg.ATTENTION for c in b.controles)


def test_ranger_dossier_deja_dezippe_et_zip_imbrique(dossiers, tmp_path):
    depot, brut = dossiers
    (depot / "GENERAUX" / "GXF09").mkdir(parents=True)
    (depot / "GENERAUX" / "GXF09" / "GXF09_2023-2024.xyz").write_bytes(_xyz())
    (depot / "GENERAUX" / ".DS_Store").write_bytes(b"x")
    interieur = _zip(tmp_path / "interieur.zip", {"2024/05 mai/HYD1_2024_05_02_Cussac.xyz": _xyz(graine=3)})
    _zip(depot / "user-folder.zip", {"user-folder/2024.zip": interieur.read_bytes()})
    b = sg.ranger(depot, brut)
    assert sorted(b.ajoutes) == ["2024/05 mai/HYD1_2024_05_02_Cussac.xyz", "GENERAUX/GXF09/GXF09_2023-2024.xyz"]
    assert not (brut / "GENERAUX" / ".DS_Store").exists()
    assert sorted(p.name for p in (depot / sg.DEJA_RANGES).iterdir()) == ["GENERAUX", "user-folder.zip"]


def test_ranger_archive_corrompue_et_inconnu(dossiers):
    depot, brut = dossiers
    (depot / "abime.zip").write_bytes(b"pas une archive")
    _zip(depot / "ok.zip", {"2022/a.xyz": _xyz()})
    _zip(depot / "perdu.zip", {"divers/a.xyz": _xyz()})
    b = sg.ranger(depot, brut, supprimer=True)
    assert b.ajoutes == ["2022/a.xyz"]
    assert [s for s, _ in b.erreurs] == ["abime.zip"]
    assert b.hors_rangement == [("perdu.zip", "divers/a.xyz")]
    assert not (depot / "ok.zip").exists() and (depot / "abime.zip").exists() and (depot / "perdu.zip").exists()
    assert sg.ctl.bilan(b.controles) == sg.BLOQUANT


def test_noms_sans_indicateur_utf8():
    """Archive sans le drapeau UTF-8 : zipfile lit le nom en cp437, on le relit en UTF-8."""
    info = zipfile.ZipInfo("2022/février/é.xyz".encode("utf-8").decode("cp437"))
    info.flag_bits = 0
    assert sg._nom_membre(info) == "2022/février/é.xyz"
    info = zipfile.ZipInfo("2022/a.xyz")
    assert sg._nom_membre(info) == "2022/a.xyz"


@pytest.mark.skipif(not ZIP_REEL.exists(), reason="exemple réel de Giros absent")
def test_ranger_zip_reel(dossiers):
    depot, brut = dossiers
    (depot / "Félix-2022.zip").write_bytes(ZIP_REEL.read_bytes())
    b = sg.ranger(depot, brut)
    assert len(b.ajoutes) == 7 and all(r.startswith("2022/octobre/") for r in b.ajoutes)


def test_analyser_et_construire(tmp_path, monkeypatch):
    brut, socle_dir = tmp_path / "giros", tmp_path / "socle"
    for rel, graine in [("2023/03 mars/HYD100_2023_03_02_Pauillac.xyz", 1),
                        ("2023/03 mars/HYD101_2023_03_02_et_03_Pauillac.xyz", 2),     # version complétée
                        ("2023/04 avril/HYD102_2023_04_05_Pauillac.xyz", 1),           # copie exacte de HYD100
                        ("2023/04 avril/HYD103_2023_04_06_Bacalan_2000.xyz", 4),        # zone corrigée à la main
                        ("2023/04 avril/HYD104_2023_04_07_Nulle_Part.xyz", 5)]:         # exclu à la main
        (brut / rel).parent.mkdir(parents=True, exist_ok=True)
        (brut / rel).write_bytes(_xyz(graine=graine))
    corrections = tmp_path / "corrections.csv"
    corrections.write_text(
        "fichier;action;famille;zone_projet;date_debut;date_fin;etiquette;motif\n"
        "2023/04 avril/HYD103_2023_04_06_Bacalan_2000.xyz;corriger;;bacalan;;;;Bacalan_2000 = Bacalan\n"
        "2023/04 avril/HYD104_2023_04_07_Nulle_Part.xyz;exclure;;;;;;levé de test\n"
        "2023/absent.xyz;exclure;;;;;;n'existe plus\n", encoding="utf-8")
    a = sg.analyser(brut, corrections, socle_precedent=socle_dir)
    motifs = a.decisions.set_index("fichier")["motif"]
    assert motifs["2023/04 avril/HYD102_2023_04_05_Pauillac.xyz"].startswith(sg.MOTIF_COPIE)
    assert motifs["2023/03 mars/HYD100_2023_03_02_Pauillac.xyz"].startswith(sg.MOTIF_VERSION)
    assert set(a.gardes["zone_projet"]) == {"pauillac", "bacalan"} and a.a_trancher.empty
    assert list(a.revue["etat"]) == ["appliquée", "appliquée", "fichier absent de Giros (ignorée)"]
    monkeypatch.setattr(sg, "DOSSIER_BRUT", brut)
    res = sg.construire(a, brut, socle_dir)
    assert len(res.catalogue) == 2
    assert (socle_dir / "rapport.html").exists() and (socle_dir / "manifeste.json").exists()
    assert sg.ctl.bilan(res.controles) != sg.BLOQUANT
    assert any(c.nom.startswith("Évolution") and "première" in c.detail for c in res.controles)
    assert "Socle construit" in sg.construction_html(res)
    # relancée après construction : plus aucun fichier nouveau
    assert sg.analyser(brut, corrections, socle_precedent=socle_dir).nouveaux.empty
    # un levé exclu par une nouvelle correction : il « disparaît » (🟠), un nouveau fichier est « ajouté »
    with open(corrections, "a", encoding="utf-8") as f:
        f.write("2023/04 avril/HYD103_2023_04_06_Bacalan_2000.xyz;exclure;;;;;;test\n")
    nouveau = brut / "2023/05 mai/HYD105_2023_05_02_Pauillac.xyz"
    nouveau.parent.mkdir()
    nouveau.write_bytes(_xyz(graine=9))
    res = sg.construire(sg.analyser(brut, corrections, socle_precedent=socle_dir), brut, socle_dir)
    ev = res.evolution.set_index("fichier")["evolution"]
    assert ev.to_dict() == {"2023/05 mai/HYD105_2023_05_02_Pauillac.xyz": "ajouté",
                            "2023/04 avril/HYD103_2023_04_06_Bacalan_2000.xyz": "disparu"}
    assert next(c for c in res.controles if c.nom.startswith("Évolution")).statut == sg.ATTENTION


def test_fichier_a_trancher_bloque(tmp_path):
    brut = tmp_path / "giros"
    (brut / "2023").mkdir(parents=True)
    (brut / "2023" / "releve_sans_date.xyz").write_bytes(_xyz())
    corrections = tmp_path / "c.csv"
    corrections.write_text("fichier;action;famille;zone_projet;date_debut;date_fin;etiquette;motif\n", encoding="utf-8")
    a = sg.analyser(brut, corrections, socle_precedent=tmp_path)
    assert len(a.a_trancher) == 1
    assert sg.ligne_correction(a.a_trancher.iloc[0]).startswith("2023/releve_sans_date.xyz;corriger;")
    with pytest.raises(ValueError):
        sg.construire(a, brut, tmp_path / "socle")


def test_corrections_du_depot_bien_formees():
    c = sg.lire_corrections()
    assert set(c["action"]) <= {"corriger", "exclure"}
    assert (c["motif"].str.len() > 0).all()
    for _, l in c[(c["zone_projet"] != "") & (c["famille"] != "generaux")].iterrows():
        assert sg.zones.identifier_zone(l["zone_projet"])[1] is not None, l["zone_projet"]


def test_contrastes_temporels():
    d = pd.DataFrame([
        dict(fichier="g", decision="garder", famille="generaux", zone_projet="GXF01", x_min=0, x_max=5000, y_min=0,
             y_max=5000, date_fin=pd.Timestamp(2015, 12, 31)),
        dict(fichier="a1", decision="garder", famille="chenal", zone_projet="a", x_min=0, x_max=1000, y_min=0,
             y_max=1000, date_fin=pd.Timestamp(2020, 1, 1)),
        dict(fichier="a2", decision="garder", famille="chenal", zone_projet="a", x_min=0, x_max=1000, y_min=0,
             y_max=1000, date_fin=pd.Timestamp(2021, 1, 1)),                      # le plus récent de « a »
        dict(fichier="b", decision="garder", famille="chenal", zone_projet="b", x_min=900, x_max=2000, y_min=0,
             y_max=1000, date_fin=pd.Timestamp(2026, 1, 1)),                      # touche « a », 5 ans plus tard
        dict(fichier="c", decision="garder", famille="chenal", zone_projet="c", x_min=1900, x_max=3000, y_min=0,
             y_max=1000, date_fin=pd.Timestamp(2025, 6, 1)),                      # touche « b », écart < 2 ans
    ])
    derniers = sg.derniers_leves(d)
    assert set(derniers["fichier"]) == {"g", "a2", "b", "c"}
    c = sg.contrastes_temporels(derniers)
    assert c[["zone_a", "zone_b"]].values.tolist() == [["a", "b"]]            # généraux jamais comparés au chenal
    fig, contrastes = sg.figure_age(d)
    assert len(contrastes) == 1


def test_contrastes_entre_generaux():
    d = pd.DataFrame([
        dict(fichier="g1", decision="garder", famille="generaux", zone_projet="GXF01", x_min=0, x_max=5000, y_min=0,
             y_max=5000, date_fin=pd.Timestamp(2016, 12, 31)),
        dict(fichier="g2", decision="garder", famille="generaux", zone_projet="GXF02", x_min=4000, x_max=9000, y_min=0,
             y_max=5000, date_fin=pd.Timestamp(2024, 12, 31)),
        dict(fichier="c", decision="garder", famille="chenal", zone_projet="c", x_min=3000, x_max=6000, y_min=0,
             y_max=1000, date_fin=pd.Timestamp(2026, 1, 1)),
    ])
    c = sg.contrastes_temporels(sg.derniers_leves(d))
    assert c[["zone_a", "zone_b"]].values.tolist() == [["GXF01", "GXF02"]]
