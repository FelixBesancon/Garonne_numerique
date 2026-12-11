"""Compare, carré par carré, le fond de Garonne numérique à celui de NOUVEAU_bathymetrie.

Sert à vérifier qu'il n'y a pas de régression après la reprise du code dans garonne/fond/ :
les deux chaînes sont lancées sur les mêmes levés, avec les mêmes réglages, et leurs grilles
comparées carré par carré. Seuls les bugs corrigés le 10/12/2026 peuvent créer un écart
(par exemple un fichier Vigie déposé sur deux zones, dont les points étaient comptés deux fois).

Depuis la racine du dépôt garonne-numerique, dans un terminal du hub :

    python outils/comparer_fond_ancien.py ~/NOUVEAU_bathymetrie 2026-12-08
    python outils/comparer_fond_ancien.py ~/NOUVEAU_bathymetrie 2026-12-08 --sources socle_vigie --masquer

Rien n'est écrit dans les dossiers habituels : les deux exports vont dans un dossier temporaire.
L'ancien code est lu tel quel, sans être modifié.

Félix Besançon
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))


def _ancien(dossier_ancien: Path):
    """Importe le package bathymetrie de NOUVEAU_bathymetrie (sans le modifier)."""
    dossier_ancien = Path(dossier_ancien).expanduser().resolve()
    if not (dossier_ancien / "bathymetrie" / "chaine.py").exists():
        raise FileNotFoundError(f"Pas de bathymetrie/chaine.py dans {dossier_ancien}")
    if str(dossier_ancien) not in sys.path:
        sys.path.insert(0, str(dossier_ancien))
    return (importlib.import_module("bathymetrie.config"), importlib.import_module("bathymetrie.chaine"))


def comparer_grilles(ancienne: pd.DataFrame, nouvelle: pd.DataFrame, tolerance_m: float = 1e-6) -> dict:
    """Compare deux grilles (x, y, z, priorite) carré par carré."""
    cle = ["x", "y"]
    fusion = ancienne[cle + ["z", "priorite"]].merge(nouvelle[cle + ["z", "priorite"]], on=cle, how="outer",
                                                      suffixes=("_ancien", "_nouveau"), indicator=True)
    communs = fusion[fusion["_merge"] == "both"]
    dz = (communs["z_nouveau"] - communs["z_ancien"]).abs()
    return {
        "carres_ancien": len(ancienne),
        "carres_nouveau": len(nouvelle),
        "seulement_ancien": int((fusion["_merge"] == "left_only").sum()),
        "seulement_nouveau": int((fusion["_merge"] == "right_only").sum()),
        "communs": len(communs),
        "z_differents": int((dz > tolerance_m).sum()),
        "dz_max_m": float(dz.max()) if len(dz) else 0.0,
        "priorite_differente": int((communs["priorite_ancien"] != communs["priorite_nouveau"]).sum()),
        "identiques": bool((fusion["_merge"] == "both").all() and (dz <= tolerance_m).all()
                           and (communs["priorite_ancien"] == communs["priorite_nouveau"]).all()),
        "differences": fusion[(fusion["_merge"] != "both")
                              | ((fusion["z_nouveau"] - fusion["z_ancien"]).abs() > tolerance_m)],
    }


def comparer(dossier_ancien: Path, date_cible: str, dossier_socle: Path | None = None, **reglages) -> dict:
    """Lance les deux chaînes sur les mêmes levés et compare leurs grilles."""
    config_ancien, chaine_ancien = _ancien(dossier_ancien)
    from garonne import exports
    from garonne.fond import chaine, config

    temporaire = Path(tempfile.mkdtemp(prefix="comparaison_fond_"))
    if dossier_socle is not None:
        config.DOSSIER_SOCLE = config_ancien.DOSSIER_SOCLE = Path(dossier_socle)
    config_ancien.DOSSIER_TRAVAIL = temporaire / "ancien"
    os.environ["GARONNE_DONNEES"] = str(temporaire / "nouveau")

    print("──── Ancienne chaîne (NOUVEAU_bathymetrie) ────")
    ancien = chaine_ancien.lancer(date_cible, **reglages)
    print("──── Nouvelle chaîne (Garonne numérique) ────")
    nouveau = chaine.lancer(date_cible, **reglages)

    bilan = comparer_grilles(pd.read_parquet(ancien.dossier / "bathy_globale.parquet"),
                             chaine.lire_methode(exports.ouvrir(nouveau.dossier)))   # grille_priorite_carre par défaut
    sel_a = ancien.selection[["famille", "zone_projet", "statut", "date_mesure"]].astype(str)
    sel_n = nouveau.selection[["famille", "zone_projet", "statut", "date_mesure"]].astype(str)
    bilan["selection_identique"] = sel_a.reset_index(drop=True).equals(sel_n.reset_index(drop=True))
    bilan["dossier_ancien"], bilan["dossier_nouveau"] = ancien.dossier, nouveau.dossier
    return bilan


def main():
    analyse = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    analyse.add_argument("ancien", help="dossier NOUVEAU_bathymetrie (celui qui contient bathymetrie/)")
    analyse.add_argument("date", help="date cible AAAA-MM-JJ")
    analyse.add_argument("--sources", default="socle")
    analyse.add_argument("--mode", default="STRICT_ANTE")
    analyse.add_argument("--resolution", type=float, default=5.0)
    analyse.add_argument("--sans-lissage", action="store_true")
    analyse.add_argument("--masquer", action="store_true")
    analyse.add_argument("--socle", help="dossier du socle, s'il n'est pas à l'emplacement habituel")
    a = analyse.parse_args()
    if a.masquer:
        print("ℹ️ Le masquage a été refait le 11/12/2026 (emprise, indépendant du lissage) : des écarts sont\n"
              "   attendus avec --masquer. Pour vérifier l'absence de régression, comparer sans --masquer.")
    bilan = comparer(Path(a.ancien), a.date, dossier_socle=Path(a.socle).expanduser() if a.socle else None,
                     sources=a.sources, mode=a.mode, resolution_m=a.resolution,
                     lisser=not a.sans_lissage, masquer=a.masquer)
    print("\n════ Comparaison carré par carré ════")
    for cle, valeur in bilan.items():
        if cle != "differences":
            print(f"{cle:<22} {valeur}")
    if not bilan["identiques"]:
        chemin = Path(bilan["dossier_nouveau"]) / "differences_avec_ancien.csv"
        bilan["differences"].to_csv(chemin, index=False)
        print(f"Carrés différents : {chemin}")
    print("✓ Aucune régression : grilles identiques" if bilan["identiques"] else
          "⚠️ Les grilles diffèrent : voir le fichier ci-dessus (attendu seulement là où un bug corrigé agissait)")


if __name__ == "__main__":
    main()
