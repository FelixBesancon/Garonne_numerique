"""La géométrie de Gironde XL et ses frontières ouvertes sont dans le dépôt : l'estuaire complet se découpe sans rien
déposer à la main."""
from garonne import config
from garonne.maillage import chaine, domaines


def test_geometrie_du_depot_et_estuaire_complet(monkeypatch):
    monkeypatch.setattr(config, "reglage", lambda cle, defaut=None: defaut)        # pas de .env
    geometrie = chaine.geometrie_parent()
    assert geometrie == config.DOSSIER_GIRONDE_XL_DEPOT / config.FICHIER_GEOMETRIE_PARENT
    assert domaines.chemin_cli_parent(geometrie).exists()
    complet = next(z for z in domaines.lire_zones().values() if z.complet)
    domaine = domaines.domaine_complet(complet, domaines.contour_parent(str(geometrie)), str(geometrie))
    assert sorted(nom for nom, *_ in domaine.ouvertes) == ["Dordogne", "Garonne", "mer"]
