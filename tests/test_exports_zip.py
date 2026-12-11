"""Archive .zip des exports et choix du format dans les formulaires."""
import zipfile

import pytest

from garonne import exports


@pytest.fixture
def export(tmp_path, monkeypatch):
    monkeypatch.setenv("GARONNE_DONNEES", str(tmp_path / "data"))
    e = exports.creer("lisos", "essai", reglages={"a": 1})
    (e.dossier / "t3d.cas").write_text("TITLE = 'x'\n")
    (e.dossier / ".lisos.toml").write_text('version = "1.0"\n')
    (e.dossier / "user_fortran").mkdir()
    (e.dossier / "user_fortran" / "f.f").write_text("C\n")
    e.ecrire_manifeste()
    return e


def test_zipper_garde_le_dossier(export):
    archive = exports.zipper(export.dossier)
    assert archive == export.dossier.with_name(export.dossier.name + ".zip") and export.dossier.exists()
    noms = set(zipfile.ZipFile(archive).namelist())
    racine = export.dossier.name
    assert {f"{racine}/t3d.cas", f"{racine}/.lisos.toml", f"{racine}/user_fortran/f.f",
            f"{racine}/{exports.MANIFESTE}"} <= noms
    assert [e.id for e in exports.lister("lisos")] == [export.id]      # le zip n'est pas pris pour un export


def test_zip_seul(export):
    archive = exports.zipper(export.dossier, garder_dossier=False)
    assert archive.exists() and not export.dossier.exists()
    assert exports.lister("lisos") == []


def test_reexport_retire_l_ancienne_archive(export):
    archive = exports.zipper(export.dossier)
    exports.creer("lisos", "essai", reglages={"a": 1})                 # même identifiant : remplacé
    assert not archive.exists()


def test_choix_format_au_moins_une_case(export):
    pytest.importorskip("ipywidgets")
    from garonne.formulaire import ChoixFormat
    f = ChoixFormat()
    assert f.dossier.value and not f.zip.value
    f.dossier.value = False                     # seule case cochée : elle se recoche
    assert f.dossier.value
    f.zip.value = True
    f.dossier.value = False                     # zip seul : permis
    assert not f.dossier.value and f.zip.value
    f.zip.value = False                         # dernière case : se recoche
    assert f.zip.value
    f.imposer_dossier(True)
    assert f.dossier.value and f.dossier.disabled
    assert f.appliquer(export.dossier).exists() and export.dossier.exists()
