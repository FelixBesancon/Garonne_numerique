"""Tests de l'étape 4 (modélisation) : maillage et forçages fabriqués comme dans test_forcages.

Lancer depuis la racine du dépôt : `python -m pytest tests -q`
"""
import json

import numpy as np
import pandas as pd
import pytest

from garonne import controles as ctl
from garonne import exports
from garonne.forcages import chaine as fch
from garonne.forcages import parent
from garonne.modelisation import chaine as mod
from garonne.references import maregraphes

import test_forcages as tf


@pytest.fixture
def entrees(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    monkeypatch.setenv("GARONNE_TELEMAC", str(tmp_path / "telemac"))
    m = tf._maillage_essai(tmp_path, monkeypatch)
    d = parent.dossier_entrees()
    d.mkdir(parents=True, exist_ok=True)
    tf._ecrire_parent(d)
    obs = lambda site, debut, fin: tf.shom_ign69(pd.date_range(pd.Timestamp(debut), pd.Timestamp(fin), freq="1min")) \
        + maregraphes.MAREGRAPHES[site]["dzhref"]
    res = fch.calculer(m, parent.inventaire()[0], tf.JOUR + pd.Timedelta(hours=20), duree_h=24, observations=obs)
    fch.exporter(res)
    return m, exports.ouvrir(res.dossier), tmp_path


def _valeur(cas, cle):
    for ligne in cas.splitlines():
        if ligne.split("=")[0].strip() == cle:
            return ligne.split("=", 1)[1].strip()


def test_fichier_de_calcul(entrees):
    m, f, _ = entrees
    assert mod.forcages_du_maillage(m)[0].id == f.id
    res = mod.calculer(m, f, "essai", duree_h=9)
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    assert all(ord(c) < 128 for c in res.cas)
    depart = pd.Timestamp(f.manifeste["depart_utc"])
    assert _valeur(res.cas, "ORIGINAL DATE OF TIME") == f"{depart.year};{depart.month};{depart.day}"
    assert _valeur(res.cas, "ORIGINAL HOUR OF TIME") == f"{depart.hour};{depart.minute};{depart.second}"
    pas = m.manifeste["pas_de_temps_propose_s"]
    assert int(_valeur(res.cas, "NUMBER OF TIME STEPS")) == round(9 * 3600 / pas)
    assert float(_valeur(res.cas, "INITIAL ELEVATION")) == pytest.approx(f.manifeste["cote_initiale_ign69"], abs=1e-3)
    assert _valeur(res.cas, "OPTION FOR LIQUID BOUNDARIES") == "2;2"
    assert _valeur(res.cas, "NUMBER OF HORIZONTAL LEVELS") == str(m.manifeste["couches_verticales"])
    # Plus long que les forçages : ramené à leur durée
    long = mod.calculer(m, f, "essai", duree_h=500)
    assert long.reglages["duree_h"] == pytest.approx(f.manifeste["duree_calcul_h"])


def test_empreinte_commune_essai_lisos(entrees):
    m, f, _ = entrees
    a = mod.calculer(m, f, "essai", duree_h=9)
    b = mod.calculer(m, f, "lisos")
    assert a.reglages["empreinte_modele"] == b.reglages["empreinte_modele"]
    assert mod.calculer(m, f, "lisos", ks_mm=3).reglages["empreinte_modele"] != b.reglages["empreinte_modele"]


def test_exports(entrees):
    m, f, _ = entrees
    essai = mod.exporter(mod.calculer(m, f, "essai", duree_h=9))
    for nom in ("t3d_" + m.manifeste["reglages"]["zone"]["id"] + ".cas", "geometrie.slf", "conditions.cli", "bord.slf",
                "user_fortran/user_mesh_transf.f", "lancer.sh", "manifeste.json", "rapport.html"):
        assert (essai.dossier / nom).exists(), nom
    assert "telemac3d.py --ncsize 4" in (essai.dossier / "lancer.sh").read_text()
    man = exports.ouvrir(essai.dossier).manifeste
    assert man["entrees"] == {"maillage": m.id, "forcages": f.id}
    assert essai.dossier.parent.name == "essais"

    # Étape 5 sans essai validé : bloqué, sauf « modèle déjà éprouvé » (orange, noté)
    assert not ctl.exportable(mod.calculer(m, f, "lisos").controles)
    lisos = mod.exporter(mod.calculer(m, f, "lisos", sans_essai=True))
    assert lisos.reglages["sans_essai"] is True
    assert lisos.dossier.parent.name == "lisos" and lisos.dossier.parent.parent.name == "5_modelisation"
    assert json.loads((lisos.dossier / "lisos.json").read_text())["SIMULATION_TYPE"] == "3D"
    toml = (lisos.dossier / ".lisos.toml").read_text()
    assert lisos.resultats[0] in toml and lisos.resultats[1] in toml
    assert not (lisos.dossier / "lancer.sh").exists()
    assert ctl.bilan(lisos.controles) == ctl.ATTENTION
    complet = mod.exporter(mod.calculer(m, f, "complet", sans_essai=True))
    assert complet.dossier.parent.name == "calculs" and (complet.dossier / "lancer.sh").exists()
    assert complet.reglages["duree_h"] == pytest.approx(f.manifeste["duree_calcul_h"])


def test_forcages_d_un_autre_maillage(entrees):
    m, f, _ = entrees
    f.manifeste["entrees"] = {"maillage": "autre"}
    res = mod.calculer(m, f, "essai")
    assert not ctl.exportable(res.controles)
    with pytest.raises(RuntimeError):
        mod.exporter(res)


def test_dictionnaire(entrees, tmp_path):
    m, f, racine = entrees
    dico = racine / "telemac" / "sources" / "telemac3d" / "telemac3d.dico"
    dico.parent.mkdir(parents=True)
    connus = mod.mots_cles(mod.GABARIT.read_text().replace("$", "") + mod.bloc_atmosphere(None)
                           + mod.bloc_atmosphere({"fichier": "meteo.dat"}))
    dico.write_text("".join(f"NOM = 'FR{k}'\nNOM1 = '{c}'\n" for k, c in enumerate(connus)), encoding="latin-1")
    assert mod.fichier_dictionnaire() == dico
    res = mod.calculer(m, f, "essai", duree_h=9)
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    dico.write_text(dico.read_text(encoding="latin-1").replace("NOM1 = 'TIME STEP'\n", ""), encoding="latin-1")
    res = mod.calculer(m, f, "essai", duree_h=9)
    assert not ctl.exportable(res.controles)
    assert "TIME STEP" in ctl.texte(res.controles)


def test_suivi(entrees):
    m, f, _ = entrees
    essai = mod.exporter(mod.calculer(m, f, "essai", duree_h=9))
    assert mod.suivi(essai.dossier)["etat"] == "pas lancé"
    nb = essai.reglages["nb_pas"]
    (essai.dossier / "calcul.log").write_text(f" ITERATION {nb // 2}    TIME: 1 H\n")
    s = mod.suivi(essai.dossier)
    assert s["etat"] == "en cours" and s["pourcentage"] == pytest.approx(50, abs=1)
    (essai.dossier / "calcul.log").write_text(f" ITERATION {nb}\n CORRECT END OF RUN\n")
    assert mod.suivi(essai.dossier)["etat"] == "terminé"


def test_essai_court_sorties_et_estimation(entrees):
    """Essai = la chauffe puis la période jusqu'après une pleine et une basse mer ; sorties ; avis et estimation."""
    m, f, _ = entrees
    court = mod.duree_essai_court(f)
    assert court <= f.manifeste["duree_calcul_h"]
    # l'essai va jusqu'après la première pleine mer et la première basse mer de la période
    depart = pd.Timestamp(f.manifeste["depart_utc"])
    debut = pd.Timestamp(f.manifeste["debut_interet_utc"])
    etales = [(e["type"], pd.Timestamp(e["heure_utc"])) for e in f.manifeste.get("etales", [])]
    if etales:
        fin = depart + pd.Timedelta(hours=court)
        for typ in ("PM", "BM"):
            assert any(t == typ and debut <= h <= fin for t, h in etales), typ
    assert mod.calculer(m, f, "essai").reglages["duree_h"] == court
    pas = m.manifeste["pas_de_temps_propose_s"]
    res = mod.calculer(m, f, "essai", court, pas_s=pas, sortie_min=5)
    assert int(_valeur(res.cas, "GRAPHIC PRINTOUT PERIOD")) == round(5 * 60 / pas)
    assert res.reglages["sortie_min"] == 5
    resultats = next(c for c in res.controles if c.nom == "Résultats")
    assert "toutes les 5 min" in resultats.detail
    assert mod.avis_pas(m, pas)[0] == ctl.OK
    assert mod.avis_pas(m, 2 * pas)[0] == ctl.ATTENTION
    e5, e10 = mod.estimation(m, court, pas, 5), mod.estimation(m, court, pas, 10)
    assert e5["sorties"] > e10["sorties"] and e5["mo"] > e10["mo"] and e5["minutes"] == e10["minutes"]


def test_titres_slf_sans_accents(entrees, tmp_path):
    """TELEMAC décode en UTF-8 les titres qu'il affiche : un « è » en latin-1 le fait planter. Titres écrits en
    ASCII, et ceux des exports antérieurs corrigés sur place à l'export du modèle."""
    from garonne.telemac import selafin
    assert selafin.ascii_telemac("Ambès, postes 501 à 512") == "Ambes, postes 501 a 512"
    chemin = selafin.ecrire(tmp_path / "t.slf", [0, 1, 0], [0, 0, 1], [[0, 1, 2]], [("FOND", "M")], [0.0],
                            [[np.zeros(3)]], titre="Garonne numérique : Ambès")
    assert selafin.Selafin.ouvrir(chemin).titre.startswith("Garonne numerique : Ambes")
    brut = chemin.read_bytes()                                  # simuler un ancien fichier, titre en latin-1
    ancien = brut[:4] + "Garonne numérique : Ambès".ljust(72).encode("latin-1") + brut[76:]
    chemin.write_bytes(ancien)
    assert selafin.rendre_ascii(chemin) is True
    s = selafin.Selafin.ouvrir(chemin)
    assert s.titre.startswith("Garonne numerique : Ambes") and s.npoin == 3
    assert selafin.rendre_ascii(chemin) is False
    m, f, _ = entrees
    res = mod.calculer(m, f, "essai", 9)
    mod.exporter(res)
    for nom in ("geometrie.slf", "bord.slf"):
        (res.dossier / nom).read_bytes()[4:84].decode("ascii")      # pas d'erreur : ASCII


def test_echec_nettoye(entrees):
    """Après une erreur : processus arrêtés, journal gardé dans echecs/, dossier de l'essai supprimé."""
    import subprocess, time
    m, f, _ = entrees
    res = mod.calculer(m, f, "essai", 9)
    mod.exporter(res)
    d = res.dossier
    (d / "calcul.log").write_text("ITERATION 0\nTraceback (most recent call last):\nUnicodeDecodeError: ...\n")
    p = subprocess.Popen(["setsid", "sleep", "300"])                 # un faux calcul, dans son propre groupe
    (d / "calcul.pid").write_text(str(p.pid))
    assert mod.suivi(d)["etat"] == "erreur"
    garde = mod.nettoyer_echec(d)
    time.sleep(0.3)
    assert p.poll() is not None                                       # processus arrêté
    assert not d.exists() and garde.exists() and garde.parent.name == "echecs"
    assert "UnicodeDecodeError" in garde.read_text()


def test_suivi_sans_fausse_erreur(entrees):
    """Un calcul qui tourne et dont le journal contient « ERROR » (compilation) reste « en cours » ; arrêté sans
    fin normale, il est en erreur ; arrêté avec sa fin normale, il est terminé."""
    import subprocess, time
    m, f, _ = entrees
    res = mod.calculer(m, f, "essai", 9)
    mod.exporter(res)
    d = res.dossier
    (d / "calcul.log").write_text("gfortran -Werror ... 0 ERRORS\n ZSTAR= 0.0 IPLAN= 1\n")
    p = subprocess.Popen(["setsid", "sleep", "300"])
    (d / "calcul.pid").write_text(str(p.pid))
    assert mod.suivi(d)["etat"] == "en cours"
    p.terminate(); p.wait(); time.sleep(0.2)
    assert mod.suivi(d)["etat"] == "erreur"
    (d / "calcul.log").write_text("ITERATION 6480\nCORRECT END OF RUN\n")
    assert mod.suivi(d)["etat"] == "terminé"


def test_vent_dans_le_modele(entrees):
    """Forçages avec meteo.dat : le fichier est copié et le fichier de calcul active vent et pression ; il doit
    couvrir la durée simulée."""
    import json
    m, f, _ = entrees
    duree = float(f.manifeste["duree_calcul_h"])
    lignes = ["# test", "T WINDS WINDD PATM", "s m/s deg mbar"] + [f"{t} 5.0 270.0 1013.0" for t in range(0, int(duree * 3600) + 1, 600)]
    f.chemin("meteo.dat").write_text("\n".join(lignes) + "\n")
    f.manifeste["meteo"] = {"fichier": "meteo.dat", "source": "Gironde XL", "vent_max_ms": 5.0, "pression": True}
    f.ecrire_manifeste()
    res = mod.calculer(m, f, "essai", duree_h=9)
    assert "WIND                        = YES" in res.cas and "ASCII ATMOSPHERIC DATA FILE = 'meteo.dat'" in res.cas
    assert "U,V,H,S,B,X,Y,P" in res.cas
    assert ctl.exportable(res.controles), ctl.texte(res.controles)
    res = mod.exporter(res)
    assert (res.dossier / "meteo.dat").exists()
    # un fichier trop court bloque
    f.chemin("meteo.dat").write_text("\n".join(lignes[:6]) + "\n")
    res = mod.calculer(m, f, "essai", duree_h=9)
    assert not ctl.exportable(res.controles) and "meteo.dat" in ctl.texte(res.controles)
