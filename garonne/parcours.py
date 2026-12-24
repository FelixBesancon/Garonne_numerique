"""Parcours simplifié (notebook parcours_simplifie.ipynb, à la racine) : les étapes 0 à 5 avec des réglages
fixés d'avance.

Chaque fonction fait une étape avec les réglages de REGLAGES, ou **reprend** l'export qui existe déjà pour les
mêmes entrées et les mêmes réglages : on peut s'arrêter à une étape, la reprendre dans son notebook dédié (mêmes
dossiers, mêmes manifestes), puis revenir ici. Rien n'est propre au parcours : il appelle les mêmes fonctions que
les notebooks 0 à 5.

Félix Besançon
"""
from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass

import pandas as pd

from garonne import config, controles as ctl, echanges, exports
from garonne.fond import catalogue
from garonne.fond import chaine as fond_chaine
from garonne.fond import config as fond_config
from garonne.forcages import chaine as forc_chaine
from garonne.forcages import open_meteo as om
from garonne.forcages import parent as parent_mod
from garonne.maillage import chaine as mail_chaine
from garonne.maillage import domaines
from garonne.maillage import fond as fond_noeuds
from garonne.maillage import tailles
from garonne.modelisation import chaine as mod
from garonne.validation import chaine as validation

# Les réglages du parcours : ceux proposés par défaut dans chaque notebook
REGLAGES = {
    "fond": dict(representation="grille", exclusions=["priorite_carre"], lisser=True, resolution_m=5.0),
    "maillage": dict(prereglage="standard", interpolation=fond_noeuds.INTERPOLATION_DEFAUT, etendre=None),
    "forcages": dict(mode="extrema", methode_chauffe="modele", duree_h=forc_chaine.DUREE_H, vent=forc_chaine.VENT_DEFAUT,
                     finesse_vent=om.FINESSE_DEFAUT),
    "modele": dict(ks_mm=mod.KS_DEFAUT_MM, sortie_min=mod.SORTIE_MIN),
    "validation": dict(validation.SEUILS_DEFAUT),
}
LIBELLES = [
    ("Fond à date (étape 1)", "grille de 5 m, priorité aux carrés des levés récents, transitions lissées"),
    ("Maillage (étape 2)", "préréglage Standard, fond interpolé linéairement, domaine étendu aux levés (tronçon)"),
    ("Forçages (étape 3)", "recalage « pleines et basses mers séparées », chauffe conseillée pour la zone, 48 h "
                           "(ou ce que permet la simulation), vent Open-Meteo en grille de 2,5 km"),
    ("Essai (étape 4)", "frottement ks 7 mm, pas de calcul proposé par le maillage, sorties toutes les 10 min"),
    ("Validation", "RMSE 0,20 m (ou celle des forçages + 0,05 m), pleines et basses mers à 0,20 m et 15 min"),
]
ATTENTE_S = 30
PROFONDEUR_DATES_ANS = 2          # date d'étude : au plus 2 ans en arrière, au plus la veille
LISOS = "https://lisos-fleuve.jumeaux-numeriques.fr/studies/fd3ef491-2797-40ef-aefa-eb716f6118b1"
DEMARRAGE = "DEMARRAGE.md"
OBJECTIFS = {"tension": "Étude de tensions d'amarres", "libre": "Simulation libre"}
SORTIES = {"complet": "Calcul sur le hub", "lisos": "Dépôt Lisos (GitLab)"}


@dataclass
class Etape:
    """Ce que renvoie chaque étape : l'export (fait ou repris) et ce qu'il faut en dire."""
    nom: str
    export: exports.Export | None
    repris: bool = False
    message: str = ""

    def resume_html(self) -> str:
        if self.export is None:
            return f"<p>⛔ <b>{self.nom}</b> : {self.message}</p>"
        m = self.export.manifeste
        voyant = ctl.VOYANTS.get(m.get("bilan_controles", ctl.OK), "")
        etat = "repris (déjà fait)" if self.repris else "fait"
        rapport = self.export.rapport
        lien = exports.lien_html(rapport, "📊 rapport") if rapport is not None and rapport.exists() else ""
        texte = f" ; {self.message}" if self.message else ""
        return (f"<p>{voyant} <b>{self.nom}</b> {etat} : <code>{self.export.dossier.name}</code> {lien}{texte}</p>")


def _bloquants(controles) -> str:
    return "contrôle bloquant : " + ctl.texte([c for c in controles if c.statut == ctl.BLOQUANT])


# ---------------------------------------------------------------- 0. ce qu'il faut avant
def socle() -> ctl.Controle:
    present = fond_config.DOSSIER_SOCLE.exists() and any(fond_config.DOSSIER_SOCLE.glob("*/zone=*"))
    return ctl.Controle("Socle Giros (étape 0)", ctl.OK if present else ctl.BLOQUANT,
                        str(fond_config.DOSSIER_SOCLE) if present
                        else "introuvable ou vide : le construire avec <code>0_socle/0_socle.ipynb</code>")


def fichier_env() -> ctl.Controle:
    ok = config.FICHIER_ENV.exists()
    return ctl.Controle("Fichier .env", ctl.OK if ok else ctl.BLOQUANT,
                        str(config.FICHIER_ENV) if ok else
                        f"absent : recopier <code>.env.exemple</code> en <code>.env</code> à la racine du projet "
                        f"({DEMARRAGE}, section 3)")


def cle_vigie() -> ctl.Controle:
    try:
        return ctl.Controle("Clé Vigie", ctl.OK, str(config.cle_vigie()))
    except FileNotFoundError:
        return ctl.Controle("Clé Vigie", ctl.BLOQUANT, f"introuvable : la ranger ({DEMARRAGE}, section 4), ou "
                                                         f"choisir la source « Socle Giros » seule")


def verifier(sources: str, date) -> tuple[list[ctl.Controle], parent_mod.Simulation | None]:
    """Ce qu'il faut avant de lancer le parcours, selon les choix : le .env, le socle (sources avec Giros), la clé
    Vigie (sources avec Vigie), la simulation de Gironde XL du jour choisi. Renvoie (contrôles, simulation)."""
    liste = [fichier_env()]
    if "socle" in catalogue.CHOIX_SOURCES[sources]:
        liste.append(socle())
    if "vigie" in catalogue.CHOIX_SOURCES[sources]:
        liste.append(cle_vigie())
    sim = simulation_du_jour(date)
    if sim is not None:
        liste.append(ctl.Controle("Simulation de Gironde XL", ctl.OK, sim.libelle()))
    else:
        d = pd.Timestamp(date)
        liste.append(ctl.Controle(
            "Simulation de Gironde XL", ctl.BLOQUANT,
            f"aucune pour le {d:%d/%m/%Y} : sur <a href='{LISOS}' target='_blank'>Lisos (étude Gironde XL 3D)</a>, "
            f"télécharger <code>RESULT-gir2d…_{d:%Y%m%d}_3j.slf</code> et <code>RESULT-gir3d…_{d:%Y%m%d}_3j.slf</code>, "
            f"puis les déposer dans <code>{config.dossier_entree('gironde_xl_simulations')}</code> "
            f"({DEMARRAGE}, section 7)"))
    return liste, sim


# ---------------------------------------------------------------- choix
def zones(objectif: str = "libre") -> dict[str, domaines.Zone]:
    """Les zones de la bibliothèque ; pour Tension d'amarres, les tronçons seulement."""
    return {k: z for k, z in domaines.lire_zones().items() if objectif != "tension" or not z.complet}


def bornes_dates(aujourd_hui: dt.date | None = None) -> tuple[dt.date, dt.date]:
    """Date d'étude possible : de 2 ans en arrière à la veille."""
    aujourd_hui = aujourd_hui or dt.date.today()
    return aujourd_hui.replace(year=aujourd_hui.year - PROFONDEUR_DATES_ANS), aujourd_hui - dt.timedelta(days=1)


def simulations() -> list[parent_mod.Simulation]:
    """Les simulations de Gironde XL complètes (2D et 3D), de la plus récente à la plus ancienne."""
    return sorted([s for s in parent_mod.inventaire() if s.complete], key=lambda s: s.debut, reverse=True)


def simulation_du_jour(date) -> parent_mod.Simulation | None:
    """La simulation complète qui commence le jour choisi (elle couvre ce jour et les deux suivants)."""
    jour = pd.Timestamp(date).date()
    return next((s for s in simulations() if s.debut.date() == jour), None)


# ---------------------------------------------------------------- 1. fond
def fond(date_cible, sources: str = catalogue.SOURCE_DEFAUT) -> Etape:
    date_cible = pd.Timestamp(date_cible).date()
    r = dict(REGLAGES["fond"], sources=sources)
    methode = f"{r['representation']}_{r['exclusions'][0]}"
    for e in exports.lister(fond_chaine.ETAPE):
        reg = e.manifeste.get("reglages", {})
        if reg.get("date_cible") == str(date_cible) and methode in fond_chaine.methodes_exportees(e) \
                and reg.get("sources", "socle") == sources:
            return Etape("Fond à date", e, repris=True, message=f"au {date_cible:%d/%m/%Y}")
    res = fond_chaine.calculer(date_cible, **r)
    if not ctl.exportable(res.controles):
        return Etape("Fond à date", None, message=_bloquants(res.controles))
    res = fond_chaine.exporter(res)
    return Etape("Fond à date", exports.ouvrir(res.dossier), message=f"au {date_cible:%d/%m/%Y}")


# ---------------------------------------------------------------- 2. maillage
def maillage(fond_export: exports.Export, zone: domaines.Zone) -> Etape:
    r = REGLAGES["maillage"]
    etendre = mail_chaine.etendre_par_defaut(zone) if r["etendre"] is None else r["etendre"]
    for e in exports.lister(mail_chaine.ETAPE):
        reg = e.manifeste.get("reglages", {})
        if (e.manifeste.get("entrees", {}).get("fond") == fond_export.id and reg.get("zone", {}).get("id") == zone.id
                and reg.get("prereglage") == r["prereglage"] and reg.get("interpolation_fond") == r["interpolation"]
                and reg.get("etendre_aux_leves") == etendre):
            return Etape("Maillage", e, repris=True, message=_texte_maillage(e))
    ap = mail_chaine.apercu(fond_export, zone, etendre=etendre)
    res = mail_chaine.calculer(ap, tailles.prereglage(r["prereglage"]), r["prereglage"],
                               interpolation=r["interpolation"])
    if not ctl.exportable(res.controles):
        return Etape("Maillage", None, message=_bloquants(res.controles))
    e = exports.ouvrir(mail_chaine.exporter(res).dossier)
    return Etape("Maillage", e, message=_texte_maillage(e))


def _texte_maillage(e: exports.Export) -> str:
    m = e.manifeste
    return f"{m.get('noeuds', '?')} nœuds, {m.get('triangles', '?')} triangles"


# ---------------------------------------------------------------- 3. forçages
def forcages(maillage_export: exports.Export, simulation: parent_mod.Simulation, objectif: str = "libre",
             observations=None) -> Etape:
    """observations : pour les tests (par défaut le SHOM, avec cache)."""
    r = REGLAGES["forcages"]
    obs = dict(observations=observations) if observations is not None else {}
    for e in exports.lister(forc_chaine.ETAPE):
        reg = e.manifeste.get("reglages", {})
        if (e.manifeste.get("entrees", {}).get("maillage") == maillage_export.id
                and reg.get("simulation_parent", {}).get("fichier_2d") == simulation.fichier_2d.name
                and reg.get("objectif") == objectif and reg.get("vent") == r["vent"]
                and reg.get("finesse_vent", om.FINESSE_DEFAUT) == r["finesse_vent"]):
            return Etape("Forçages", e, repris=True, message=_texte_forcages(e))
    zone = maillage_export.manifeste["reglages"]["zone"]
    chauffe = forc_chaine.CHAUFFE_COMPLET_H if zone.get("complet") else forc_chaine.CHAUFFE_H
    try:
        prep = forc_chaine.preparer(maillage_export, simulation, r["mode"], **obs)
    except ValueError as erreur:            # pas d'observation SHOM, simulation incomplète…
        return Etape("Forçages", None, message=f"{erreur} (à faire dans 3_forcages)")
    debut = prep.debut_min(chauffe, r["methode_chauffe"]).ceil("h")
    duree = min(r["duree_h"], float((prep.reel_max - debut).total_seconds() // 3600))
    if duree < 13:
        return Etape("Forçages", None, message=f"simulation trop courte après la chauffe ({duree:.0f} h) : "
                                                "choisir une autre date")
    vent = r["vent"]
    try:
        res = forc_chaine.calculer(maillage_export, simulation, debut, duree, chauffe, r["mode"],
                                   methode_chauffe=r["methode_chauffe"], preparation=prep, objectif=objectif,
                                   vent=vent, finesse_vent=r["finesse_vent"], **obs)
    except ValueError as erreur:
        if vent != "open_meteo":
            raise
        print(f"⚠️ {erreur}\n   Vent repris de Gironde XL.")
        res = forc_chaine.calculer(maillage_export, simulation, debut, duree, chauffe, r["mode"],
                                   methode_chauffe=r["methode_chauffe"], preparation=prep, objectif=objectif,
                                   vent="gironde_xl", **obs)
    if not ctl.exportable(res.controles):
        return Etape("Forçages", None, message=_bloquants(res.controles))
    e = exports.ouvrir(forc_chaine.exporter(res).dossier)
    return Etape("Forçages", e, message=_texte_forcages(e))


def _texte_forcages(e: exports.Export) -> str:
    reg = e.manifeste.get("reglages", {})
    debut = pd.Timestamp(reg.get("debut_interet"))
    return f"du {debut:%d/%m %H:%M} UTC, {reg.get('duree_h', 0):.0f} h, objectif « {reg.get('objectif')} »"


# ---------------------------------------------------------------- 4 et 5. calculs TELEMAC
def _calcul(mode: str, maillage_export, forcages_export, sans_essai: bool = False) -> tuple[mod.Resultat, exports.Export | None]:
    """Le modèle préparé, et le calcul de même empreinte déjà exporté (s'il existe)."""
    r = REGLAGES["modele"]
    res = mod.calculer(maillage_export, forcages_export, mode, ks_mm=r["ks_mm"], sortie_min=r["sortie_min"],
                       sans_essai=sans_essai)
    for e in exports.lister(mod.ETAPE_EXPORT[mode]):
        if e.manifeste.get("empreinte_modele") == res.reglages["empreinte_modele"] and \
                e.manifeste.get("reglages", {}).get("duree_h") == res.reglages.get("duree_h"):
            return res, e
    return res, None


def lancer(mode: str, maillage_export, forcages_export, sans_essai: bool = False) -> Etape:
    """Essai (mode « essai ») ou calcul complet (« complet » sur le hub, « lisos » en dépôt) : exporte et lance,
    ou reprend le calcul de même empreinte déjà exporté (terminé ou en cours)."""
    nom = {"essai": "Essai", "complet": "Calcul complet", "lisos": "Dépôt Lisos"}[mode]
    res, deja = _calcul(mode, maillage_export, forcages_export, sans_essai)
    if deja is not None:
        return Etape(nom, deja, repris=True)
    if not ctl.exportable(res.controles):
        return Etape(nom, None, message=_bloquants(res.controles))
    mod.exporter(res)
    e = exports.ouvrir(res.dossier)
    if mode in mod.SUR_LE_HUB:
        print(mod.lancer_essai(e.dossier))
    elif mode == "lisos":
        exports.zipper(e.dossier)
    return Etape(nom, e, message="lancé sur le hub" if mode in mod.SUR_LE_HUB else "dépôt prêt (et son .zip)")


def termine(export: exports.Export) -> bool:
    """Le calcul lancé sur le hub est-il terminé (ou déjà validé et allégé) ?"""
    return bool(export.manifeste.get("allege")) or mod.suivi(export.dossier)["etat"] == "terminé"


def attendre(export: exports.Export, barre=None) -> dict:
    """Suit un calcul lancé sur le hub jusqu'à sa fin (barre : un IntProgress, mis à jour toutes les 30 s).
    Interrompre la cellule n'arrête pas le calcul : la relancer reprend le suivi."""
    if export.manifeste.get("allege"):
        return dict(etat="terminé", pourcentage=100.0)
    while True:
        s = mod.suivi(export.dossier)
        if barre is not None:
            barre.value = int(s.get("pourcentage", 0))
            barre.description = f"{s['etat']} {s.get('pourcentage', 0):.0f} %"
        if s["etat"] == "terminé":
            return s
        if s["etat"] == "erreur":
            journal = mod.nettoyer_echec(export.dossier)
            raise RuntimeError(f"TELEMAC s'est arrêté sur une erreur. Journal gardé : {journal}\n{s.get('extrait', '')}")
        time.sleep(ATTENTE_S)


def valider(calcul: exports.Export, observations=None) -> Etape:
    """Validation contre le SHOM (étape 4 ou 5), ou celle déjà exportée pour ce calcul."""
    etape = "validations_essais" if calcul.manifeste.get("etape") == "essais" else "validations"
    for e in exports.lister(etape):
        if e.manifeste.get("entrees", {}).get("essai") == calcul.id:
            return Etape("Validation", e, repris=True, message=_texte_verdict(e))
    res = validation.calculer(calcul, REGLAGES["validation"],
                              **(dict(observations=observations) if observations is not None else {}))
    validation.exporter(res, forcer=True)
    e = exports.ouvrir(res.dossier)
    return Etape("Validation", e, message=_texte_verdict(e))


def _texte_verdict(e: exports.Export) -> str:
    verdict = e.manifeste.get("verdict", "")
    voyant = validation.VOYANTS_VERDICT.get(verdict, "")
    sites = "; ".join(f"{n} RMSE {s.get('rmse_m', float('nan')):.2f} m" for n, s in e.manifeste.get("sites", {}).items())
    return f"verdict {voyant} {verdict}" + (f" ({sites})" if sites else "")


def envoyer_tension(calcul: exports.Export, validation_export: exports.Export | None) -> str:
    ok, raison = echanges.peut_envoyer(calcul)
    if not ok:
        return f"pas d'envoi vers Tension d'amarres : {raison}"
    sortie = echanges.envoyer_simulation(calcul, validation_export)
    return f"envoyé vers Tension d'amarres : {sortie['2d'].name}"
