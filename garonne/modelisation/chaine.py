"""
chaine.py : d'un maillage et de forçages à un modèle TELEMAC-3D (étapes 4 et 5).

    maillage (étape 2) + forçages faits pour ce maillage (étape 3) + réglages (frottement, pas, sorties)
        -> fichier de calcul tiré du gabarit gabarits/t3d.cas
        -> contrôles (fichier de bord, dates, mots-clés, caractères ; étape 5 : essai validé)
        -> export, selon le mode :
           - essai (étape 4)    : <données>/exports/4_essai/essais/<zone>_AAAAMMJJ_<id>/ + lancer.sh ;
                                  allégé une fois validé (ne garde que rapport, manifeste, fichier de calcul, journal)
           - complet (étape 5)  : <données>/exports/5_modelisation/calculs/<zone>_AAAAMMJJ_<id>/ + lancer.sh
           - lisos (étape 5)    : <données>/exports/5_modelisation/lisos/<zone>_AAAAMMJJ_<id>/ + lisos.json,
                                  .lisos.toml, README.md (à pousser sur GitLab)

Les exports d'un même modèle (mêmes maillage, forçages, frottement, pas, couches) partagent une « empreinte
du modèle » : c'est elle qui relie un calcul complet ou un dépôt Lisos à l'essai validé (étape 4).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from string import Template

import numpy as np
import pandas as pd
from pyproj import Transformer

from garonne import config, controles as ctl, exports
from garonne.controles import ATTENTION, BLOQUANT, OK, Controle
from garonne.telemac import bord as bord_mod
from garonne.telemac import frontieres as cli
from garonne.telemac import selafin
from garonne.telemac.selafin import Selafin

VERSION_GABARIT = "2"
GABARIT = config.RACINE_PROJET / "gabarits" / "t3d.cas"
USER_FORTRAN = config.RACINE_PROJET / "gabarits" / "user_fortran"
MODES = {"essai": "Essai sur le hub", "complet": "Calcul complet sur le hub", "lisos": "Dépôt Lisos (GitLab)"}
ETAPE_EXPORT = {"essai": "essais", "complet": "calculs", "lisos": "lisos"}
SUR_LE_HUB = ("essai", "complet")  # modes lancés sur le hub (lancer.sh, suivi)
ESSAI_APRES_ETALES_H = 2.0         # essai : jusqu'à 2 h après la première pleine ET la première basse mer de la période
ESSAI_SANS_ETALES_H = 13.0         # forçages anciens (sans heures des étales) : la chauffe + une marée entière
SORTIE_MIN = 10                    # pas des sorties par défaut (min)
SORTIES_POSSIBLES_MIN = (1, 2, 5, 10, 15, 30, 60)
OCTETS_PAR_VALEUR = 4
KS_DEFAUT_MM = 7.0
OMEGA = 7.2921e-5                  # vitesse de rotation de la Terre (rad/s)


# ---------------------------------------------------------------- entrées
def forcages_du_maillage(maillage: exports.Export) -> list[exports.Export]:
    """Les forçages exportés pour ce maillage (les plus récents d'abord)."""
    return [e for e in exports.lister("forcages") if e.manifeste.get("entrees", {}).get("maillage") == maillage.id]


def coriolis(x: float, y: float) -> float:
    """Coefficient de Coriolis 2 Ω sin(latitude) au centre de la zone (Lambert-93)."""
    lat = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True).transform(x, y)[1]
    return 2 * OMEGA * np.sin(np.radians(lat))


def empreinte_modele(maillage_id: str, forcages_id: str, ks_mm: float, pas_s: float, couches: int) -> str:
    texte = json.dumps([maillage_id, forcages_id, round(ks_mm, 3), round(pas_s, 3), int(couches), VERSION_GABARIT])
    return hashlib.sha1(texte.encode()).hexdigest()[:10]


# ---------------------------------------------------------------- calcul
@dataclass
class Resultat:
    mode: str
    maillage: exports.Export
    forcages: exports.Export
    reglages: dict
    cas: str
    nom_cas: str
    resultats: tuple
    controles: list = field(default_factory=list)
    dossier: Path | None = None

    @property
    def exporte(self) -> bool:
        return self.dossier is not None

    @property
    def rapport(self) -> Path | None:
        return self.dossier / exports.RAPPORT if self.dossier else None


def _utc(t) -> pd.Timestamp:
    t = pd.Timestamp(t)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _ascii(texte: str) -> str:
    """Sans accents (Lisos réécrit le fichier de calcul : on reste en ASCII)."""
    import unicodedata
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()


def _nombre(v: float) -> str:
    return f"{v:.6g}" if "." in f"{v:.6g}" or "e" in f"{v:.6g}" else f"{v:.6g}."


def chauffe_des_forcages(forcages: exports.Export) -> float:
    fm = forcages.manifeste
    return (pd.Timestamp(fm["debut_interet_utc"]) - pd.Timestamp(fm["depart_utc"])).total_seconds() / 3600


def duree_essai_court(forcages: exports.Export) -> float:
    """Durée minimale de l'essai : toute la chauffe, puis la période jusqu'à 2 h après sa première pleine mer ET sa
    première basse mer, pour que la validation puisse juger les deux. Heures des étales lues dans le manifeste des
    forçages ; à défaut (forçages anciens), la chauffe et une marée entière."""
    fm = forcages.manifeste
    depart, debut = pd.Timestamp(fm["depart_utc"]), pd.Timestamp(fm["debut_interet_utc"])
    etales = [(e["type"], pd.Timestamp(e["heure_utc"])) for e in fm.get("etales", [])]
    premieres = [min((t for ty, t in etales if ty == typ and t >= debut), default=None) for typ in ("PM", "BM")]
    if all(premieres):
        fin = max(premieres) + pd.Timedelta(hours=ESSAI_APRES_ETALES_H)
        duree = np.ceil((fin - depart).total_seconds() / 3600)
    else:
        duree = np.ceil(chauffe_des_forcages(forcages) + ESSAI_SANS_ETALES_H)
    return float(min(duree, float(fm["duree_calcul_h"])))


def avis_pas(maillage: exports.Export, pas_s: float) -> tuple[str, str]:
    """(voyant, texte) sur le pas de calcul choisi, par rapport à celui que propose le maillage."""
    propose = float(maillage.manifeste.get("pas_de_temps_propose_s", 5.0))
    if pas_s > 1.5 * propose:
        return ATTENTION, (f"plus de 1,5 fois le pas proposé par le maillage ({propose:g} s) : risque d'instabilité. "
                           f"Pour lever l'alerte : {1.5 * propose:g} s au plus")
    if pas_s < 0.5 * propose:
        return ATTENTION, (f"moins de la moitié du pas proposé ({propose:g} s) : calcul plus sûr mais nettement plus "
                           f"long, sans gain de précision notable sur la marée")
    return OK, f"proposé par le maillage : {propose:g} s (environ 1 s par mètre de la plus petite maille)"


ALERTE_RESULTATS_MO = 5000.0


def _duree_lisible(minutes: float) -> str:
    return f"{minutes:.0f} min" if minutes < 90 else f"{minutes / 60:.1f} h".replace(".", ",")


def _taille_lisible(mo: float) -> str:
    return f"{mo:.0f} Mo" if mo < 1000 else f"{mo / 1000:.1f} Go".replace(".", ",")


def estimation(maillage: exports.Export, duree_h: float, pas_s: float, sortie_min: float) -> dict:
    """Temps de calcul (4 cœurs du hub) et volume des résultats, pour une durée simulée."""
    return estimation_manifeste(maillage.manifeste, duree_h, pas_s, sortie_min)


def estimation_manifeste(mm: dict, duree_h: float, pas_s: float, sortie_min: float) -> dict:
    noeuds, couches = int(mm["noeuds"]), int(mm.get("couches_verticales", 9))
    nb_pas = duree_h * 3600 / pas_s
    sorties = int(duree_h * 60 // sortie_min) + 1
    valeurs = noeuds * (5 + 3 * couches)            # 2D : U, V, H, S, B ; 3D : Z, U, V sur chaque plan
    return dict(minutes=20.0 * (noeuds / 25694) * (couches / 9) * (nb_pas / 6480), sorties=sorties,
                mo=sorties * valeurs * OCTETS_PAR_VALEUR / 1e6)


def calculer(maillage: exports.Export, forcages: exports.Export, mode: str = "essai", duree_h: float | None = None,
             ks_mm: float = KS_DEFAUT_MM, pas_s: float | None = None, sortie_min: float = SORTIE_MIN,
             sans_essai: bool = False) -> Resultat:
    """Prépare le fichier de calcul et les contrôles. Rien n'est écrit.

    mode       : essai (étape 4, durée de l'essai par défaut), complet (étape 5, sur le hub) ou lisos (étape 5).
    duree_h    : durée simulée depuis le départ ; par défaut l'essai minimal ou toute la durée des forçages.
    sans_essai : étape 5, « modèle déjà éprouvé » : calcul complet sans essai validé de même empreinte.
    pas_s      : pas de calcul de TELEMAC ; par défaut celui proposé par le maillage.
    sortie_min : pas des résultats écrits (min) ; un multiple du pas de calcul.
    """
    if mode not in MODES:
        raise ValueError(f"Mode inconnu : {mode!r} (attendu : {', '.join(MODES)})")
    mm, fm = maillage.manifeste, forcages.manifeste
    zone = mm["reglages"]["zone"]
    couches = int(mm.get("couches_verticales", 9))
    pas_s = float(pas_s or mm.get("pas_de_temps_propose_s", 5.0))
    depart = pd.Timestamp(fm["depart_utc"])
    duree_max = float(fm["duree_calcul_h"])
    if duree_h is None:
        duree_h = duree_essai_court(forcages) if mode == "essai" else duree_max
    duree_h = float(min(duree_h, duree_max))
    nb_pas = int(round(duree_h * 3600 / pas_s))
    periode = max(1, int(round(sortie_min * 60 / pas_s)))
    jour = f"{depart:%Y%m%d}"
    suffixe = "essai" if mode == "essai" else f"{zone['id']}_{jour}"
    resultats = (f"r2d_{suffixe}.slf", f"r3d_{suffixe}.slf")
    frontieres = fm.get("frontieres", ["amont", "aval"])
    n = len(frontieres)
    valeurs = dict(
        TITRE=_ascii(f"{zone['nom']} - {jour} - {MODES[mode]}"), TITRE_COURT=_ascii(f"{zone['id']} {jour} {mode}")[:72],
        GENERE_LE=f"{datetime.now():%d/%m/%Y %H:%M}", VERSION_GABARIT=VERSION_GABARIT,
        MAILLAGE_ID=maillage.id, FORCAGES_ID=forcages.id, RESULTAT_2D=resultats[0], RESULTAT_3D=resultats[1],
        DEPART=f"{depart:%d/%m/%Y %H:%M}", DUREE_H=f"{duree_h:g}", PAS=_nombre(pas_s), SORTIE_MIN=f"{sortie_min:g}",
        CHAUFFE_H=f"{(pd.Timestamp(fm['debut_interet_utc']) - depart).total_seconds() / 3600:.1f}",
        DATE=f"{depart.year};{depart.month};{depart.day}", HEURE=f"{depart.hour};{depart.minute};{depart.second}",
        NB_PAS=nb_pas, PERIODE_SORTIE=periode, COUCHES=couches, COTE_INITIALE=f"{fm['cote_initiale_ign69']:.3f}",
        FRONTIERES=_ascii(" ; ".join(f"{k + 1} = section {nom}" for k, nom in enumerate(frontieres))),
        ZEROS=";".join(["0."] * n), DEUX=";".join(["2"] * n), KS_MM=f"{ks_mm:g}", KS_M=_nombre(ks_mm / 1000),
        CORIOLIS=f"{coriolis(zone['centre_x'], zone['centre_y']):.8f}",
    )
    meteo = fm.get("meteo")
    valeurs.update(ATMOSPHERE=bloc_atmosphere(meteo), VARIABLES_2D="U,V,H,S,B,X,Y,P" if meteo else "U,V,H,S,B")
    cas = Template(GABARIT.read_text(encoding="utf-8")).substitute(valeurs)
    reglages = dict(mode=mode, duree_h=duree_h, ks_mm=ks_mm, pas_s=pas_s, sortie_min=sortie_min, couches=couches,
                    nb_pas=nb_pas, sans_essai=bool(sans_essai and mode != "essai"),
                    objectif=fm.get("objectif", "libre"),
                    depart_utc=depart.isoformat(), version_gabarit=VERSION_GABARIT,
                    empreinte_modele=empreinte_modele(maillage.id, forcages.id, ks_mm, pas_s, couches))
    res = Resultat(mode, maillage, forcages, reglages, cas, f"t3d_{zone['id']}.cas", resultats)
    res.controles = controler(res)
    return res


def bloc_atmosphere(meteo: dict | None) -> str:
    """Mots-clés du vent et de la pression. Fichier texte (meteo.dat : vent uniforme variable dans le temps, comme
    Gironde XL) ou fichier binaire (meteo.slf : vent et pression à chaque nœud, grille d'Open-Meteo)."""
    if not meteo:
        return ("/ Forcages atmospheriques : aucun (forcages faits sans vent)\n"
                "WIND                        = NO\n"
                "AIR PRESSURE                = NO")
    source = "Open-Meteo" if meteo.get("source") == "Open-Meteo" else "Gironde XL"
    if meteo.get("format") == "binaire":
        fichier = (f"/ Forcages atmospheriques : vent et pression de {source}, variables sur la zone (grille), "
                   "heure par heure\n"
                   f"BINARY ATMOSPHERIC DATA FILE = '{meteo['fichier']}'\n"
                   "BINARY ATMOSPHERIC DATA FILE FORMAT = 'SERAFIN '\n"
                   "WIND                        = YES\n"
                   "OPTION FOR WIND             = 3\n")
    else:
        fichier = (f"/ Forcages atmospheriques : vent et pression de {source}, uniformes, au pas du bord "
                   "(comme Gironde XL)\n"
                   f"ASCII ATMOSPHERIC DATA FILE = '{meteo.get('fichier', 'meteo.dat')}'\n"
                   "WIND                        = YES\n"
                   "OPTION FOR WIND             = 2\n")
    return (fichier +
            "COEFFICIENT OF WIND INFLUENCE = 1.0\n"
            "COEFFICIENT OF WIND INFLUENCE VARYING WITH WIND SPEED = YES\n"
            "THRESHOLD DEPTH FOR WIND    = 1.\n"
            "AIR PRESSURE                = YES\n"
            "VALUE OF ATMOSPHERIC PRESSURE = 101300.")


# ---------------------------------------------------------------- contrôles
def fichier_dictionnaire() -> Path | None:
    """Le dictionnaire des mots-clés de TELEMAC-3D, s'il est installé (GARONNE_TELEMAC)."""
    racine = Path(config.reglage("GARONNE_TELEMAC", "/usr/local/gpmb/telemac_mascaret")).expanduser()
    chemin = racine / "sources" / "telemac3d" / "telemac3d.dico"
    return chemin if chemin.exists() else None


def mots_cles(cas: str) -> list[str]:
    noms = []
    for ligne in cas.splitlines():
        ligne = ligne.split("/")[0] if not ligne.lstrip().startswith("/") else ""
        if "=" in ligne or ":" in ligne:
            noms.append(re.split(r"[=:]", ligne, maxsplit=1)[0].strip().upper())
    return [n for n in noms if n]


def verifier_dictionnaire(cas: str, dico: Path) -> list[str]:
    """Mots-clés du fichier de calcul absents du dictionnaire (anglais NOM1 ou français NOM)."""
    texte = dico.read_text(encoding="latin-1", errors="replace")
    connus = {m.upper().strip() for m in re.findall(r"^NOM1?\s*=\s*'([^']*)'", texte, flags=re.M)}
    norm = lambda s: re.sub(r"\s+", " ", s)
    connus = {norm(c) for c in connus}
    return [m for m in mots_cles(cas) if norm(m) not in connus]


def controler(res: Resultat) -> list[Controle]:
    mm, fm, r = res.maillage.manifeste, res.forcages.manifeste, res.reglages
    liste = []
    # Forçages faits pour ce maillage
    meme = fm.get("entrees", {}).get("maillage") == res.maillage.id
    liste.append(Controle("Forçages faits pour ce maillage", OK if meme else BLOQUANT,
                          f"forçages {res.forcages.id} ← maillage {fm.get('entrees', {}).get('maillage')}"
                          + ("" if meme else f" (attendu : {res.maillage.id})")))
    # Fichier de bord cohérent avec le .cli et couvrant la durée
    try:
        b = bord_mod.lire_bord(res.forcages.chemin("bord.slf"))
        noeuds, types = cli.lire_cli(res.maillage.chemin("conditions.cli"))
        liquides = [n for n, t in zip(noeuds, types) if t != "mur"]
        ok_noeuds = list(b["noeuds"]) == liquides
        duree_bord = float(b["temps"][-1]) / 3600
        depart_bord = _utc(b["date_origine"]) if b["date_origine"] else None
        ok_date = depart_bord is not None and abs((depart_bord - pd.Timestamp(r["depart_utc"])).total_seconds()) < 60
        ok_plans = int(b["nplan"]) == r["couches"]
        statut = OK if (ok_noeuds and ok_date and ok_plans and duree_bord >= r["duree_h"] - 1e-6) else BLOQUANT
        liste.append(Controle("Fichier de bord", statut,
                              f"{len(b['noeuds'])} nœuds ({'identiques à' if ok_noeuds else 'DIFFÉRENTS de'} ceux du .cli), "
                              f"{b['nplan']} plans" + ("" if ok_plans else f" (le maillage en a {r['couches']} : refaire les forçages)")
                              + f", {len(b['temps'])} pas de {(b['temps'][1] - b['temps'][0]) / 60:.0f} min ; "
                              f"couvre {duree_bord:.1f} h pour {r['duree_h']:g} h simulées ; départ "
                              + (f"{depart_bord:%d/%m %H:%M} UTC" if depart_bord is not None else "inconnu")
                              + ("" if ok_date else " (différent du fichier de calcul)")))
    except Exception as erreur:
        liste.append(Controle("Fichier de bord", BLOQUANT, f"illisible : {erreur}"))
    # Pas de temps et durée
    voyant, avis = avis_pas(res.maillage, r["pas_s"])
    sortie_min = float(r.get("sortie_min", SORTIE_MIN))
    est = estimation_manifeste(mm, r["duree_h"], r["pas_s"], sortie_min)
    liste.append(Controle("Pas de calcul et durée", voyant,
                          f"pas de calcul {r['pas_s']:g} s ({avis}), {r['nb_pas']} pas, {r['duree_h']:g} h simulées ; "
                          f"environ {_duree_lisible(est['minutes'])} sur 4 cœurs du hub"))
    liste.append(Controle("Résultats", ATTENTION if est["mo"] > ALERTE_RESULTATS_MO else OK,
                          f"une sortie toutes les {sortie_min:g} min, soit {est['sorties']} sorties et environ "
                          f"{_taille_lisible(est['mo'])} de résultats (2D et 3D)"
                          + (f" ; au-delà de {ALERTE_RESULTATS_MO / 1000:g} Go, espacer les sorties"
                             if est["mo"] > ALERTE_RESULTATS_MO else "")))
    chauffe = (pd.Timestamp(fm["debut_interet_utc"]) - pd.Timestamp(fm["depart_utc"])).total_seconds() / 3600
    liste.append(Controle("Chauffe", ATTENTION if chauffe < 0.5 else OK,
                          f"{chauffe:.1f} h entre le départ ("
                          f"{'basse mer' if fm.get('etale_depart') == 'BM' else 'pleine mer'}) et le début de la "
                          f"période d'intérêt"))
    # Vent et pression : fichier des forçages, qui doit couvrir la durée simulée
    meteo = fm.get("meteo")
    if not meteo:
        liste.append(Controle("Vent et pression", OK, "sans vent (forçages faits sans vent)"))
    else:
        try:
            chemin = res.forcages.chemin(meteo["fichier"])
            detail = ""
            if meteo.get("format") == "binaire":
                g = Selafin.ouvrir(chemin)
                nb_pas, fin_h = len(g.temps), float(g.temps[-1]) / 3600
                manque = {"WIND VELOCITY U", "WIND VELOCITY V", "SURFACE PRESSURE"} - {v.strip() for v in g.variables}
                ok = (fin_h >= r["duree_h"] - 1e-6 and not manque and g.npoin == int(res.maillage.manifeste["noeuds"]))
                detail = (f" ; {g.npoin} nœuds" + (f" (le maillage en a {res.maillage.manifeste['noeuds']})"
                                                     if g.npoin != int(res.maillage.manifeste["noeuds"]) else "")
                          + (f" ; variables manquantes : {', '.join(sorted(manque))}" if manque else ""))
            else:
                lignes = [l.split() for l in chemin.read_text().splitlines() if l and l[0].isdigit()]
                nb_pas, fin_h = len(lignes), float(lignes[-1][0]) / 3600
                ok = fin_h >= r["duree_h"] - 1e-6
            liste.append(Controle("Vent et pression", OK if ok else BLOQUANT,
                                  f"{meteo['fichier']} ({meteo.get('source', 'Gironde XL')}) : {nb_pas} pas, couvre "
                                  f"{fin_h:.1f} h pour {r['duree_h']:g} h simulées ; vent jusqu'à "
                                  f"{meteo.get('vent_max_ms', 0):.1f} m/s" + detail))
        except Exception as erreur:
            liste.append(Controle("Vent et pression", BLOQUANT, f"{meteo.get('fichier')} illisible : {erreur}"))
    # Caractères du fichier de calcul (Lisos réécrit le fichier : on reste en ASCII)
    non_ascii = sorted({c for c in res.cas if ord(c) > 127})
    liste.append(Controle("Caractères du fichier de calcul", ATTENTION if non_ascii else OK,
                          "ASCII uniquement" if not non_ascii else f"caractères non ASCII : {''.join(non_ascii)}"))
    # Dictionnaire TELEMAC
    dico = fichier_dictionnaire()
    if dico is None:
        liste.append(Controle("Mots-clés (dictionnaire TELEMAC)", OK,
                              "dictionnaire introuvable ici : vérification faite sur le hub (GARONNE_TELEMAC)"))
    else:
        inconnus = verifier_dictionnaire(res.cas, dico)
        liste.append(Controle("Mots-clés (dictionnaire TELEMAC)", BLOQUANT if inconnus else OK,
                              f"{len(mots_cles(res.cas))} mots-clés reconnus par {dico.name}" if not inconnus
                              else "inconnus : " + ", ".join(inconnus)))
    # Étape 5 : un essai validé de même empreinte (ou « modèle déjà éprouvé », déclaré)
    if res.mode != "essai":
        liste.append(controle_essai(r["empreinte_modele"], r.get("sans_essai", False)))
    return liste


def validations_du_modele(empreinte: str) -> list[exports.Export]:
    """Validations (essais, étape 4, puis calculs complets, étape 5) d'un modèle de même empreinte."""
    return [v for etape in ("validations_essais", "validations") for v in exports.lister(etape)
            if v.manifeste.get("empreinte_modele") == empreinte]


def essai_valide(empreinte: str) -> str | None:
    """Identifiant d'une validation favorable pour un modèle de même empreinte, s'il y en a une."""
    return next((v.id for v in validations_du_modele(empreinte) if v.manifeste.get("verdict") == "favorable"), None)


def controle_essai(empreinte: str, sans_essai: bool = False) -> Controle:
    """Le calcul complet suit-il un essai validé du même modèle (même maillage, forçages, frottement, pas) ?"""
    vals = validations_du_modele(empreinte)
    fav = [v for v in vals if v.manifeste.get("verdict") == "favorable"]
    if fav:
        return Controle("Essai validé", OK, f"validation favorable {fav[0].id} pour ce modèle (empreinte {empreinte})")
    if vals:
        v = vals[0]
        return Controle("Essai validé", ATTENTION,
                        f"validation {v.id} « {v.manifeste.get('verdict')} » pour ce modèle : relire son rapport avant "
                        f"de lancer le calcul complet")
    if sans_essai:
        return Controle("Essai validé", ATTENTION,
                        "calcul sans essai préalable : modèle déclaré « déjà éprouvé » (noté dans le manifeste)")
    return Controle("Essai validé", BLOQUANT,
                    "aucun essai validé pour ce modèle : faire l'essai dans 4_essai (même maillage, forçages, "
                    "frottement et pas de calcul), ou cocher « Modèle déjà éprouvé »")


# ---------------------------------------------------------------- export
ENV_TELEMAC = """# Environnement TELEMAC du JupyterHub (configuration gfortranHPC)
export HOMETEL=${{HOMETEL:-{hometel}}}
export SYSTELCFG=${{SYSTELCFG:-$(ls $HOMETEL/configs/systel*.cfg 2>/dev/null | head -1)}}
export USETELCFG=${{USETELCFG:-gfortranHPC}}
export PATH=$HOMETEL/scripts/python3:$PATH
export PYTHONPATH=$HOMETEL/scripts/python3:$PYTHONPATH
export LD_LIBRARY_PATH=$HOMETEL/builds/$USETELCFG/lib:$LD_LIBRARY_PATH
"""


def _lancer_sh(res: Resultat) -> str:
    hometel = config.reglage("GARONNE_TELEMAC", "/usr/local/gpmb/telemac_mascaret")
    return ("#!/bin/bash\n# Lance le calcul TELEMAC-3D en arrière-plan sur 4 cœurs (Garonne numérique).\n"
            "# Suivre l'avancement : tail -f calcul.log   (Ctrl+C arrête l'affichage, pas le calcul)\n"
            "cd \"$(dirname \"$0\")\"\n" + ENV_TELEMAC.format(hometel=hometel)
            # setsid : le calcul (et ses processus MPI) forme un groupe à lui, qu'on peut arrêter d'un coup
            + f"setsid nohup telemac3d.py --ncsize 4 {res.nom_cas} > calcul.log 2>&1 < /dev/null &\n"
            "echo $! > calcul.pid\n"
            "echo \"Calcul lancé (processus $(cat calcul.pid)). Suivi : tail -f $(pwd)/calcul.log\"\n")


def _readme_lisos(res: Resultat) -> str:
    z = res.maillage.manifeste["reglages"]["zone"]
    r = res.reglages
    met = res.forcages.manifeste.get("meteo")
    vent = (f" ; `{met['fichier']}` : vent et pression de {met.get('source', 'Gironde XL')}"
            + (" (grille, variable sur la zone)" if met.get("format") == "binaire" else "") if met else " ; sans vent")
    return f"""# {z['nom']} : modèle TELEMAC-3D

Dépôt généré par Garonne numérique (étape 5) le {datetime.now():%d/%m/%Y}, pour la plateforme Lisos.

| Élément | Valeur |
|---|---|
| Fichier de calcul | `{res.nom_cas}` (réglage « Steering File » de l'étude Lisos) |
| Maillage | `geometrie.slf`, `conditions.cli` ({res.maillage.manifeste['noeuds']} nœuds, {r['couches']} plans) |
| Forçages | `bord.slf` : cotes et courants aux sections ouvertes (Gironde XL recalé sur le SHOM){vent} |
| Départ | {pd.Timestamp(r['depart_utc']):%d/%m/%Y %H:%M} UTC, {r['duree_h']:g} h, pas de {r['pas_s']:g} s |
| Frottement | Nikuradse, ks = {r['ks_mm']:g} mm |
| Résultats | `{res.resultats[0]}`, `{res.resultats[1]}` (sorties toutes les {res.reglages.get('sortie_min', SORTIE_MIN):g} min) |
| Empreinte du modèle | `{r['empreinte_modele']}` (la même que l'essai validé sur le hub) |

Exports d'origine : maillage `{res.maillage.id}`, forçages `{res.forcages.id}`.
"""


LISOS_JSON = {"SERVICES_OPEN_DATA": [], "SIMULATION_VIGILANCE": {"Hydraulique": 0, "Qualité_de_l'eau": 0},
              "SIMULATION_TYPE": "3D"}


def exporter(res: Resultat, forcer: bool = False) -> Resultat:
    if not ctl.exportable(res.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(res.controles))
    z = res.maillage.manifeste["reglages"]["zone"]
    etape = ETAPE_EXPORT[res.mode]
    nom = f"{z['id']}_{pd.Timestamp(res.reglages['depart_utc']):%Y%m%d}"
    export = exports.creer(etape, nom, entrees={"maillage": res.maillage.id, "forcages": res.forcages.id},
                           reglages=res.reglages)
    d = export.dossier
    (d / res.nom_cas).write_text(res.cas, encoding="ascii", errors="replace")
    shutil.copy(res.maillage.chemin("geometrie.slf"), d / "geometrie.slf")
    shutil.copy(res.maillage.chemin("conditions.cli"), d / "conditions.cli")
    shutil.copy(res.forcages.chemin("bord.slf"), d / "bord.slf")
    meteo = res.forcages.manifeste.get("meteo")
    if meteo:
        shutil.copy(res.forcages.chemin(meteo["fichier"]), d / meteo["fichier"])
    for slf in ("geometrie.slf", "bord.slf"):              # titres sans accents (exports antérieurs) : voir
        selafin.rendre_ascii(d / slf)                       # selafin.ascii_telemac
    shutil.copytree(USER_FORTRAN, d / "user_fortran", dirs_exist_ok=True)
    fichiers = {"cas": res.nom_cas, "geometrie": "geometrie.slf", "cli": "conditions.cli", "bord": "bord.slf",
                "fortran": "user_fortran/user_mesh_transf.f", "rapport": exports.RAPPORT}
    if meteo:
        fichiers["meteo"] = meteo["fichier"]
    if res.mode in SUR_LE_HUB:
        lanceur = d / "lancer.sh"
        lanceur.write_text(_lancer_sh(res), encoding="utf-8")
        lanceur.chmod(0o755)
        fichiers["lanceur"] = "lancer.sh"
    else:
        (d / "lisos.json").write_text(json.dumps(LISOS_JSON, indent=2, ensure_ascii=False), encoding="utf-8")
        (d / ".lisos.toml").write_text('version = "1.0"\n\n[telemac.results]\ngenerate_visualizations = true\nfiles = [\n'
                                       f'    "{res.resultats[0]}",\n    "{res.resultats[1]}"\n]\n', encoding="utf-8")
        (d / "README.md").write_text(_readme_lisos(res), encoding="utf-8")
        fichiers.update(lisos="lisos.json", lisos_toml=".lisos.toml", readme="README.md")
    export.manifeste.update(
        description=f"{MODES[res.mode]} : {z['nom']}, départ {pd.Timestamp(res.reglages['depart_utc']):%d/%m/%Y %H:%M} UTC",
        mode=res.mode, empreinte_modele=res.reglages["empreinte_modele"], resultats=list(res.resultats),
        fichiers=fichiers, controles=[c.en_dict() for c in res.controles], bilan_controles=ctl.bilan(res.controles))
    export.ecrire_manifeste()
    _rapport(res, export)
    res.dossier = d
    print(f"Export : {d}")
    return res


def _rapport(res: Resultat, export: exports.Export):
    from html import escape
    from garonne.fond.rapports import _STYLE
    r = res.reglages
    liens = " · ".join(f'<a href="{escape(os.path.relpath(e.dossier / exports.RAPPORT, export.dossier))}">{t}</a>'
                       for e, t in ((res.maillage, "maillage"), (res.forcages, "forçages")))
    if res.mode in SUR_LE_HUB:
        quoi = "l'essai" if res.mode == "essai" else "le calcul"
        ou = "plus bas dans 4_essai" if res.mode == "essai" else "plus bas dans 5_modelisation"
        suite = f"""<h2>Lancer {quoi}</h2><p>Depuis le notebook, ou dans un terminal :</p>
<pre>{escape(str(export.dossier))}/lancer.sh
tail -f {escape(str(export.dossier))}/calcul.log</pre>
<p>Ensuite : valider les niveaux simulés contre le SHOM, {ou}.</p>"""
    else:
        suite = f"""<h2>Pousser sur GitLab</h2><p>Dans un terminal, avec le dépôt GitLab de l'étude Lisos déjà cloné
(remplacer <code>CHEMIN_DU_DEPOT</code>) :</p>
<pre>cp -r {escape(str(export.dossier))}/. CHEMIN_DU_DEPOT/
cd CHEMIN_DU_DEPOT
rm -f manifeste.json rapport.html
git add -A
git commit -m "Modèle {escape(res.maillage.manifeste['reglages']['zone']['id'])} du {pd.Timestamp(r['depart_utc']):%d/%m/%Y}"
git push</pre>
<p>Puis, sur Lisos : réglage <b>Steering File</b> = <code>{escape(res.nom_cas)}</code>, et <b>Run Job</b>.</p>"""
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8"><title>Modélisation</title><style>{_STYLE}</style></head>
<body><h1>{escape(MODES[res.mode])} : {escape(res.maillage.manifeste['reglages']['zone']['nom'])}</h1>
<p><b>Export</b> <code>{escape(export.dossier.name)}</code> ; fait à partir du {liens}. Empreinte du modèle
<code>{escape(r['empreinte_modele'])}</code>.</p>
<h2>Contrôles avant export {ctl.VOYANTS[ctl.bilan(res.controles)]}</h2>{ctl.tableau_html(res.controles)}
{suite}
<h2>Fichier de calcul</h2><pre style="font-size:.85em">{escape(res.cas)}</pre>
<footer>Garonne numérique, étape {4 if res.mode == "essai" else 5} ({"essai" if res.mode == "essai" else "modélisation"}), généré le {datetime.now():%d/%m/%Y %H:%M}</footer></body></html>"""
    export.rapport.write_text(page, encoding="utf-8")


# ---------------------------------------------------------------- lancement et suivi (essai)
def lancer_essai(dossier: Path) -> str:
    """Lance lancer.sh en arrière-plan (le calcul continue si le notebook est fermé)."""
    sortie = subprocess.run(["bash", str(Path(dossier) / "lancer.sh")], capture_output=True, text=True, timeout=60)
    return (sortie.stdout + sortie.stderr).strip()


def arreter(dossier: Path) -> None:
    """Arrête un essai en cours : tout le groupe de processus lancé par lancer.sh (telemac3d.py, mpirun et les
    4 processus de calcul), puis, pour les essais lancés avant setsid, ce qui tourne encore sur ce fichier .cas."""
    import signal
    dossier = Path(dossier)
    pid_fichier = dossier / "calcul.pid"
    if pid_fichier.exists():
        try:
            pid = int(pid_fichier.read_text().strip())
            try:
                os.killpg(pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGTERM)
        except (ValueError, ProcessLookupError, PermissionError):
            pass
    cas = next(dossier.glob("t3d_*.cas"), None)
    if cas is not None:
        subprocess.run(["pkill", "-f", str(dossier)], capture_output=True)
        subprocess.run(["pkill", "-f", cas.name], capture_output=True)


def calcul_en_vie(dossier: Path) -> bool | None:
    """True si le calcul lancé par lancer.sh tourne encore, False s'il est arrêté, None si on ne sait pas."""
    pid_fichier = Path(dossier) / "calcul.pid"
    if not pid_fichier.exists():
        return None
    try:
        pid = int(pid_fichier.read_text().strip())
    except ValueError:
        return None
    groupe = subprocess.run(["pgrep", "-g", str(pid)], capture_output=True)       # tout le groupe (setsid)
    if groupe.returncode == 0:
        return True
    try:
        os.kill(pid, 0)                                                            # essais lancés sans setsid
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def nettoyer_echec(dossier: Path) -> Path | None:
    """Après une erreur : arrête le calcul, garde une copie du journal dans un dossier echecs/ voisin,
    puis supprime le dossier de l'essai et ses sous-dossiers. Renvoie le chemin du journal gardé."""
    dossier = Path(dossier)
    arreter(dossier)
    garde = None
    journal = dossier / "calcul.log"
    if journal.exists():
        echecs = dossier.parent.parent / "echecs"
        echecs.mkdir(parents=True, exist_ok=True)
        garde = echecs / f"{dossier.name}_{datetime.now():%Y%m%d_%H%M%S}.log"
        shutil.copy(journal, garde)
    shutil.rmtree(dossier, ignore_errors=True)
    zip_ = dossier.with_suffix(".zip")
    if zip_.exists():
        zip_.unlink()
    return garde


def suivi(dossier: Path) -> dict:
    """Avancement d'un essai, d'après calcul.log : pas atteint, pourcentage, fin, erreur."""
    dossier = Path(dossier)
    journal = dossier / "calcul.log"
    nb_pas = exports.ouvrir(dossier).manifeste.get("reglages", {}).get("nb_pas")
    if not journal.exists():
        return dict(etat="pas lancé", pas=0, nb_pas=nb_pas, pourcentage=0.0, fin=None)
    texte = journal.read_text(errors="replace")
    pas = [int(m) for m in re.findall(r"ITERATION\s+(\d+)", texte)]
    dernier = max(pas) if pas else 0
    fini = "CORRECT END OF RUN" in texte.upper() or "MY WORK IS DONE" in texte.upper()
    # Erreur : le calcul ne tourne plus sans avoir écrit sa fin normale, ou le script Python de TELEMAC a planté
    # (Traceback : le calcul peut rester bloqué). Les mots « ERROR » ou « ARRET » seuls ne suffisent pas : la
    # compilation du Fortran, au début, en écrit sans qu'il y ait d'erreur.
    vivant = calcul_en_vie(dossier)
    erreur = "TRACEBACK" in texte.upper() or (not fini and vivant is False)
    extrait = "\n".join(texte.splitlines()[-15:])
    if "UnicodeDecodeError" in texte:
        erreur = True
        extrait = ("TELEMAC n'a pas pu afficher un texte accentué (titre d'un fichier .slf). Réexporter le modèle "
                   "avec la version à jour de Garonne numérique (titres sans accents).\n" + extrait)
    etat = "terminé" if fini else ("erreur" if erreur else "en cours")
    return dict(etat=etat, pas=dernier, nb_pas=nb_pas, pourcentage=100.0 * dernier / nb_pas if nb_pas else 0.0,
                fin=fini, extrait=extrait)
