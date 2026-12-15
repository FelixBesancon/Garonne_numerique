"""
echanges.py : le dossier d'échange avec Tension d'amarres (ajout du 14/12/2026).

    ~/data/echanges/                (GARONNE_ECHANGES ; côté Tension d'amarres : AMARRAGE_ECHANGES)
      simulations/   Garonne numérique -> Tension d'amarres
                     gn2d_<zone>_<AAAAMMJJ>_<calcul>.slf  résultats 2D d'un calcul complet (étape 5)
                     gn3d_<zone>_<AAAAMMJJ>_<calcul>.slf  résultats 3D, s'ils existent
                     gn2d_<zone>_<AAAAMMJJ>_<calcul>.json la fiche : zone, exports d'origine, chauffe,
                                                          verdict de la validation SHOM du calcul
      navires/       Tension d'amarres -> Garonne numérique, étape 6 (à venir) : cas d'un navire à quai

L'envoi se fait depuis le notebook 5_modelisation, après la validation du calcul complet, pour des forçages
faits avec l'objectif « Tension d'amarres » (étape 3) : Tension d'amarres
reçoit toujours un résultat comparé au SHOM, avec son verdict. Les cotes du fichier sont celles de
TELEMAC (IGN69) : Tension d'amarres les convertit au zéro hydrographique à la lecture, comme pour
Gironde XL. La marée est déjà recalée sur le SHOM (étape 3) : pas de décalage à ajouter là-bas.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd

from garonne import config, exports

SOURCE = "Garonne numérique"


def dossier_echanges() -> Path:
    return Path(config.reglage("GARONNE_ECHANGES", "~/data/echanges")).expanduser()


def dossier_simulations() -> Path:
    return dossier_echanges() / "simulations"


def nom_simulation(essai: exports.Export) -> str:
    m = essai.manifeste
    zone = exports.trouver(m["entrees"]["maillage"]).manifeste["reglages"]["zone"]["id"]
    depart = pd.Timestamp(m["reglages"]["depart_utc"])
    return f"gn2d_{zone}_{depart:%Y%m%d}_{essai.id}"


def fiche(essai: exports.Export, validation: exports.Export | None) -> dict:
    m = essai.manifeste
    maillage = exports.trouver(m["entrees"]["maillage"])
    forcages = exports.trouver(m["entrees"]["forcages"])
    zone = maillage.manifeste["reglages"]["zone"]
    fm = forcages.manifeste if forcages else {}
    depart = pd.Timestamp(m["reglages"]["depart_utc"])
    debut = pd.Timestamp(fm.get("debut_interet_utc", depart + pd.Timedelta(hours=1)))
    v = validation.manifeste if validation else {}
    return {
        "source": SOURCE,
        "envoye_le": datetime.now().isoformat(timespec="seconds"),
        "zone": {"id": zone["id"], "nom": zone["nom"], "type": zone.get("type", "troncon")},
        "essai": essai.id, "objectif": m.get("reglages", {}).get("objectif", "libre"), "maillage": maillage.id, "forcages": forcages.id if forcages else None,
        "fond": maillage.manifeste.get("fond", {}).get("id"),
        "methode_fond": maillage.manifeste.get("fond", {}).get("methode"),
        "empreinte_modele": m.get("empreinte_modele"),
        "depart_utc": depart.isoformat(), "debut_interet_utc": debut.isoformat(),
        "chauffe_h": round((debut - depart).total_seconds() / 3600, 3),
        "duree_h": m["reglages"].get("duree_h"),
        "recalage": (fm.get("recalage") or {}).get("mode"),
        "noeuds": maillage.manifeste.get("noeuds"), "couches": m["reglages"].get("couches"),
        "reference_verticale": "cotes TELEMAC en m IGN69 (FREE SURFACE, BOTTOM)",
        "vent": False,
        "validation": ({"id": validation.id, "verdict": v.get("verdict"), "periode_utc": v.get("periode_utc"),
                        "sites": v.get("sites"), "seuils": v.get("reglages", {}).get("seuils")}
                       if validation else None),
    }


def peut_envoyer(calcul: exports.Export) -> tuple[bool, str]:
    """Un calcul s'envoie vers Tension d'amarres s'il est complet (étape 5) et fait avec des forçages à
    l'objectif « Tension d'amarres » (étape 3 : tronçon, recalage avec observations, période d'au moins 24 h)."""
    m = calcul.manifeste
    if m.get("etape") != "calculs":
        return False, "seul un calcul complet (étape 5) s'envoie : un essai ne couvre que quelques heures"
    if m.get("reglages", {}).get("objectif") != "tension":
        return False, ("forçages faits sans l'objectif « Tension d'amarres » (étape 3) : refaire les forçages avec cet "
                       "objectif, puis le calcul complet")
    return True, "calcul complet, forçages faits pour Tension d'amarres"


def envoyer_simulation(essai: exports.Export, validation: exports.Export | None = None) -> dict[str, Path]:
    """Copie les résultats de l'essai et sa fiche dans <échanges>/simulations/. Renvoie les chemins.

    Un nouvel envoi du même essai remplace le précédent (même nom : la fiche suit la dernière validation).
    """
    noms = essai.manifeste.get("resultats") or ["r2d_essai.slf", "r3d_essai.slf"]
    r2d, r3d = essai.dossier / noms[0], essai.dossier / noms[1] if len(noms) > 1 else None
    if not r2d.exists():
        raise FileNotFoundError(f"Pas de résultats 2D dans l'essai ({r2d.name}) : calcul pas terminé ?")
    d = dossier_simulations()
    d.mkdir(parents=True, exist_ok=True)
    base = nom_simulation(essai)
    sortie = {"2d": d / f"{base}.slf", "fiche": d / f"{base}.json"}
    shutil.copy2(r2d, sortie["2d"])
    if r3d is not None and r3d.exists():
        sortie["3d"] = d / f"{base.replace('gn2d', 'gn3d', 1)}.slf"
        shutil.copy2(r3d, sortie["3d"])
    sortie["fiche"].write_text(json.dumps(fiche(essai, validation), indent=2, ensure_ascii=False), encoding="utf-8")
    return sortie


def simulations_envoyees() -> list[dict]:
    """Les fiches déjà envoyées (les plus récentes d'abord)."""
    d = dossier_simulations()
    if not d.is_dir():
        return []
    fiches = [json.loads(f.read_text(encoding="utf-8")) | {"fichier": f.with_suffix(".slf").name}
              for f in d.glob("gn2d_*.json")]
    return sorted(fiches, key=lambda f: f.get("envoye_le", ""), reverse=True)
