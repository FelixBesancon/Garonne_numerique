"""
chaine.py : d'un maillage exporté et d'une période aux forçages du modèle (étape 3).

    maillage (étape 2) + période + simulation du parent (Gironde XL) + marégraphe SHOM
        -> recalage : écarts parent - SHOM aux pleines et basses mers           (recalage.py)
        -> heure de départ : l'étale (pleine ou basse mer) qui précède le début, moins la chauffe
        -> conditions aux deux sections ouvertes, au pas de 10 min                (conditions.py)
        -> contrôles, puis export

Un export est rangé dans <données>/exports/3_forcages/<zone>_AAAAMMJJ_<id>/ :
    bord.slf                 fichier binaire de bord de TELEMAC-3D (cote des plans, U, V aux sections)
    maregraphe.csv           niveaux au marégraphe : parent brut, parent recalé, SHOM
    extrema.csv              pleines et basses mers appariées (parent / SHOM) qui ont servi au recalage
    debits.csv               débits visés et imposés à chaque section
    manifeste.json           maillage utilisé, simulation du parent, recalage, départ, durée, cote initiale
    rapport.html             figures, chiffres, contrôles
"""
from __future__ import annotations

import base64
import io
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from garonne import config, controles as ctl, exports
from garonne.controles import ATTENTION, BLOQUANT, OK, Controle
from garonne.forcages import conditions as cond_mod
from garonne.forcages import open_meteo as om
from garonne.forcages import parent as parent_mod
from garonne.forcages import recalage as rec_mod
from garonne.references import maregraphes
from garonne.telemac import bord as bord_mod
from garonne.telemac import frontieres as cli
from garonne.telemac import selafin as slf_mod
from garonne.telemac.selafin import Selafin

ETAPE = "forcages"
PAS_BORD_MIN = 10
CHAUFFE_H = 1.0           # tronçon de quelques km : la marée s'établit en quelques minutes
CHAUFFE_COMPLET_H = 6.0   # estuaire complet (plus de 150 km) : il faut plusieurs heures
CHAUFFE_CONSEILLEE_H = {"troncon": (0.5, 3.0), "complet": (6.0, 12.0)}   # au-delà : alerte (sans blocage)
# Méthodes de chauffe : sur les seules heures lisibles de Gironde XL, ou en complétant ce qui manque avant
# par la marée recopiée une (ou plusieurs) période(s) de marée plus tôt.
METHODES_CHAUFFE = {"modele": "Sur Gironde XL", "recopiee": "Marée recopiée"}
PERIODE_MAREE_H = 12.4206  # onde M2 : la marée revient presque identique 12 h 25 plus tard
FONDU_H = 1.0              # après le raccord, passage progressif de la marée recopiée à la vraie
DUREE_H = 48.0
SEUIL_RMSE_M = 0.30
VITESSE_ALERTE = 4.0


# ---------------------------------------------------------------- maillage
@dataclass
class Maillage:
    export: exports.Export
    zone: dict
    x: np.ndarray
    y: np.ndarray
    fond: np.ndarray
    sections: list
    noms: list
    ikle: np.ndarray | None = None      # triangles du maillage (pour meteo.slf)
    ipobo: np.ndarray | None = None

    @property
    def axe_aval(self) -> np.ndarray:
        c = np.radians(self.zone["cap_aval_deg"])
        return np.array([np.sin(c), np.cos(c)])

    @property
    def complet(self) -> bool:
        return self.zone.get("type") == "complet"

    @property
    def directions(self):
        """Direction « vers l'aval » des débits : l'axe de la zone pour un tronçon ; pour le domaine complet,
        la normale de chaque frontière, sortante en mer et entrante pour les fleuves (positif vers la mer)."""
        if not self.complet:
            return self.axe_aval
        centre = np.array([self.x.mean(), self.y.mean()])
        sortie = []
        for nom, s in zip(self.noms, self.sections):
            a, b = np.array([self.x[s[0]], self.y[s[0]]]), np.array([self.x[s[-1]], self.y[s[-1]]])
            t = (b - a) / max(np.linalg.norm(b - a), 1e-9)
            n = np.array([t[1], -t[0]])
            vers_exterieur = n @ ((a + b) / 2 - centre) > 0
            if vers_exterieur != (nom == "mer"):
                n = -n
            sortie.append(n)
        return np.array(sortie)

    @property
    def centre(self) -> tuple[float, float]:
        return self.zone["centre_x"], self.zone["centre_y"]


def lire_maillage(export: exports.Export) -> Maillage:
    g = Selafin.ouvrir(export.chemin("geometrie.slf"))
    noeuds, types = cli.lire_cli(export.chemin("conditions.cli"))
    sections, noms = [], []
    infos = export.manifeste.get("frontieres_liquides", [])
    for k, (debut, fin, _) in enumerate(cli.frontieres_liquides(types)):
        sections.append([int(n) for n in noeuds[debut:fin + 1]])
        noms.append(infos[k]["nom"] if k < len(infos) else f"frontière {k + 1}")
    return Maillage(export, export.manifeste["reglages"]["zone"], g.x, g.y, g.lire("BOTTOM", 0), sections, noms,
                    ikle=g.ikle, ipobo=g.ipobo)


# ---------------------------------------------------------------- SHOM (avec cache)
def observations_shom(site: str, debut, fin) -> pd.Series:
    """Observations SHOM en m ZH, gardées dans <données>/entrees/shom/ pour les relances."""
    debut, fin = pd.Timestamp(debut).floor("h"), pd.Timestamp(fin).ceil("h")
    cache = config.dossier_entree("shom") / f"{maregraphes.MAREGRAPHES[site]['id']}_{debut:%Y%m%d%H}_{fin:%Y%m%d%H}.csv"
    if cache.exists():
        s = pd.read_csv(cache, index_col=0, parse_dates=True).iloc[:, 0]
        s.index = pd.DatetimeIndex(s.index).tz_convert("UTC") if s.index.tz else pd.DatetimeIndex(s.index).tz_localize("UTC")
        return s
    s = maregraphes.observations(site, debut, fin)
    if len(s):
        cache.parent.mkdir(parents=True, exist_ok=True)
        s.to_csv(cache)
    return s


# ---------------------------------------------------------------- calcul
@dataclass
class Resultat:
    maillage: Maillage
    simulation: parent_mod.Simulation
    recalage: rec_mod.Recalage
    deformation: rec_mod.Deformation
    conditions: cond_mod.Conditions
    debut_interet: pd.Timestamp
    fin: pd.Timestamp
    chauffe_h: float
    z_parent: pd.Series                       # parent brut au marégraphe (m IGN69)
    z_shom: pd.Series | None                  # SHOM au marégraphe (m IGN69)
    controles: list = field(default_factory=list)
    dossier: Path | None = None
    methode_chauffe: str = "modele"
    recopie: np.ndarray | None = None         # par instant : nombre de périodes de marée recopiées (0 = lu tel quel)
    poids_recopie: np.ndarray | None = None   # part de la marée recopiée (1 avant le raccord, fondu, puis 0)
    deformation_recopiee: rec_mod.Deformation | None = None   # la même, recopiée jusqu'à la fin du fondu
    plage: tuple | None = None                # plage lisible de Gironde XL, en heure réelle (après recalage)
    type_depart: str = "PM"                   # départ à une pleine mer (PM) ou à une basse mer (BM)
    objectif: str = "libre"                   # « tension » : forçages pour Tension d'amarres (verrous, OBJECTIFS)
    vent: str = "gironde_xl"                  # « open_meteo », « gironde_xl » ou « aucun » (VENTS)
    meteo: pd.DataFrame | None = None         # vent et pression au centre de la zone, aux instants du bord, heure réelle
    finesse_vent: str = om.FINESSE_DEFAUT     # Open-Meteo : un point ou une grille (open_meteo.FINESSES)
    champ_meteo: om.Champ | None = None       # Open-Meteo : les points téléchargés (grille : meteo.slf)

    @property
    def meteo_grille(self) -> bool:
        return self.champ_meteo is not None and self.champ_meteo.grille

    @property
    def etale_depart(self) -> str:
        return "pleine mer" if self.type_depart == "PM" else "basse mer"

    @property
    def prechauffe_h(self) -> float:
        """Heures de chauffe faites sur la marée recopiée (0 si tout vient de Gironde XL)."""
        if self.recopie is None or not self.recopie.any():
            return 0.0
        tau = self.deformation.tau
        return float((tau[int(np.argmax(self.recopie == 0))] - tau[0]).total_seconds() / 3600)

    @property
    def chauffe_reelle_h(self) -> float:
        """Durée réelle de la chauffe : du départ (pleine ou basse mer) au début de la période d'intérêt."""
        return (self.debut_interet - self.depart).total_seconds() / 3600

    @property
    def depart(self) -> pd.Timestamp:
        return self.deformation.tau[0]

    @property
    def exporte(self) -> bool:
        return self.dossier is not None

    @property
    def rapport(self) -> Path | None:
        return self.dossier / exports.RAPPORT if self.dossier else None

    def niveaux_maregraphe(self) -> pd.DataFrame:
        d = self.deformation
        tp = (d.t_parent - self.z_parent.index[0]).total_seconds().to_numpy()
        tz = (self.z_parent.index - self.z_parent.index[0]).total_seconds().to_numpy()
        from scipy.interpolate import PchipInterpolator
        recale = PchipInterpolator(tz, self.z_parent.to_numpy())(tp) + d.delta
        if self.poids_recopie is not None and self.deformation_recopiee is not None:
            db = self.deformation_recopiee
            tb = (db.t_parent - self.z_parent.index[0]).total_seconds().to_numpy()
            recale_b = PchipInterpolator(tz, self.z_parent.to_numpy())(tb) + db.delta
            recale = self.poids_recopie * recale_b + (1 - self.poids_recopie) * recale
        brut = np.interp((d.tau - self.z_parent.index[0]).total_seconds().to_numpy(), tz, self.z_parent.to_numpy())
        if self.recopie is not None:
            brut = np.where(self.recopie > 0, np.nan, brut)      # pré-chauffe : pas de « brut » à cette heure
        df = pd.DataFrame({"parent_brut": brut, "parent_recale": recale}, index=d.tau)
        if self.z_shom is not None and len(self.z_shom):
            df["shom"] = self.z_shom.reindex(d.tau, method="nearest", tolerance=pd.Timedelta("5min")).to_numpy()
        return df


@dataclass
class Preparation:
    """Ce qui ne dépend pas de la période : maillage, série du parent au marégraphe, recalage, et la plage
    que Gironde XL permet de produire en heure réelle (une fois la marée décalée par le recalage)."""
    maillage: Maillage
    simulation: parent_mod.Simulation
    maregraphe: str
    z_parent: pd.Series
    z_shom: pd.Series | None
    recalage: rec_mod.Recalage
    reel_min: pd.Timestamp                    # premier instant réel dont l'instant du parent est lisible
    reel_max: pd.Timestamp                    # dernier
    etales: pd.Series                         # pleines et basses mers réelles (recalées) dans la plage : heure -> PM/BM

    def departs_possibles(self, methode: str, pas_min: int = PAS_BORD_MIN) -> pd.Series:
        """Les départs possibles : les étales (pleines et basses mers, au pas de la grille), heure -> « PM » ou
        « BM ». Avec la marée recopiée, on ajoute celles du premier cycle, recopiées une à trois périodes plus tôt."""
        e = self.etales[self.etales.index.floor(f"{pas_min}min") >= self.reel_min]
        if methode == "recopiee" and len(e):
            cycle = e[e.index < e.index[0] + pd.Timedelta(hours=PERIODE_MAREE_H)]
            copies = [pd.Series(cycle.to_numpy(), index=cycle.index - pd.Timedelta(hours=k * PERIODE_MAREE_H))
                      for k in (3, 2, 1)]
            e = pd.concat([*copies, e])
        e.index = e.index.floor(f"{pas_min}min")
        return e.sort_index()

    def debut_min(self, chauffe_h: float, methode: str) -> pd.Timestamp:
        """Premier début de période d'intérêt possible. Sur Gironde XL : la première étale lisible plus
        la chauffe. Avec la marée recopiée : le premier instant lisible plus le fondu (la chauffe se fait avant,
        recopiée, et le fondu reste dans la chauffe)."""
        if methode == "recopiee":                  # le fondu d'après le raccord reste dans la chauffe
            return self.reel_min + pd.Timedelta(hours=FONDU_H)
        e = self.departs_possibles("modele")
        return (e.index[0] if len(e) else self.reel_min) + pd.Timedelta(hours=chauffe_h)

    def texte_plage(self) -> str:
        return (f"Gironde XL lisible du {self.reel_min:%d/%m %H:%M} au {self.reel_max:%d/%m %H:%M} UTC "
                f"(heure réelle, recalage compris)")


def preparer(maillage_export: exports.Export, simulation: parent_mod.Simulation, mode: str = "extrema",
             maregraphe: str | None = None, ecarts_saisis: dict | None = None,
             observations=observations_shom, corriger_forme: bool = True) -> Preparation:
    """Lit le parent au marégraphe, estime le recalage et calcule la plage lisible. Rien n'est écrit (sauf le
    cache SHOM). Sert au formulaire pour borner la période avant tout calcul."""
    m = lire_maillage(maillage_export)
    maregraphe = maregraphe or rec_mod.maregraphe_proche(*m.centre)
    if not simulation.complete:
        raise ValueError(f"Simulation du parent incomplète : {simulation.libelle()}")
    xy = maregraphes.MAREGRAPHES[maregraphe]["xy"]
    z_parent = parent_mod.serie_surface(str(simulation.fichier_2d), simulation.debut, *xy)

    # Observations SHOM sur les heures fiables du parent (déjà passées)
    z_shom = None
    if mode != "aucun" or ecarts_saisis is None:
        maintenant = pd.Timestamp.now(tz="UTC")
        fin_obs = min(simulation.fin, maintenant)
        if fin_obs > simulation.debut_fiable:
            try:
                brut = observations(maregraphe, simulation.debut_fiable - pd.Timedelta(hours=3), fin_obs)
                z_shom = rec_mod.zh_vers_ign69(brut, maregraphe) if len(brut) else None
            except Exception as erreur:      # réseau indisponible : on le dira dans les contrôles
                print(f"⚠️ Observations SHOM indisponibles ({erreur})")

    if mode == "aucun":
        rec = rec_mod.Recalage("aucun", maregraphe, source="aucun recalage")
    elif ecarts_saisis:
        rec = rec_mod.Recalage(mode, maregraphe, **{k: float(v) for k, v in ecarts_saisis.items() if k != "source"},
                               source=ecarts_saisis.get("source", "écarts saisis dans le formulaire"))
        if mode == "global":
            rec.a, rec.b = 1.0, -0.5 * (rec.dz_PM + rec.dz_BM)
    else:
        if z_shom is None:
            raise ValueError(f"Pas d'observation SHOM à {maregraphe} pendant la simulation du parent : saisir les "
                             "écarts à la main (case « Saisir les écarts »), ou choisir un autre marégraphe.")
        rec = rec_mod.estimer(z_parent, z_shom, mode, maregraphe, simulation.debut_fiable, forme=corriger_forme)

    # Plage lisible en heure réelle : les instants réels dont l'instant du parent tombe dans ses heures fiables
    marge = pd.Timedelta(hours=6)
    grille = pd.date_range((simulation.debut_fiable - marge).floor(f"{PAS_BORD_MIN}min"),
                           (simulation.fin + marge).ceil(f"{PAS_BORD_MIN}min"), freq=f"{PAS_BORD_MIN}min")
    d = rec_mod.deformer(z_parent, rec, grille)
    ok = (d.t_parent >= simulation.debut_fiable) & (d.t_parent <= simulation.fin)
    if not ok.any():
        raise ValueError(f"Aucune heure lisible dans la simulation du parent ({simulation.libelle()}).")
    reel_min, reel_max = grille[ok][0], grille[ok][-1]
    ext = d.extrema_reels
    ext = ext[(ext.heure_reelle >= reel_min) & (ext.heure_reelle <= reel_max)]
    etales = pd.Series(ext.type.to_numpy(), index=pd.DatetimeIndex(ext.heure_reelle))
    return Preparation(m, simulation, maregraphe, z_parent, z_shom, rec, reel_min, reel_max, etales)


def _deformer_par_morceaux(z_parent, rec, tau, recopie) -> rec_mod.Deformation:
    """Déformation aux instants tau ; là où recopie = k > 0, on lit la marée k périodes plus tard
    (calcul séparé par morceau, pour que la dérivée du temps reste juste de part et d'autre du raccord)."""
    morceaux = []
    for k in sorted(set(recopie.tolist()), reverse=True):
        sel = recopie == k
        t = tau[sel] + pd.Timedelta(hours=k * PERIODE_MAREE_H)
        morceaux.append(rec_mod.deformer(z_parent, rec, t))
    d = morceaux[-1] if len(morceaux) == 1 else None
    if d is not None:
        return rec_mod.Deformation(tau, d.t_parent, d.delta, d.ratio, d.dt_parent, d.extrema_reels)
    return rec_mod.Deformation(tau, morceaux[0].t_parent.append([x.t_parent for x in morceaux[1:]]),
                               np.concatenate([x.delta for x in morceaux]), np.concatenate([x.ratio for x in morceaux]),
                               np.concatenate([x.dt_parent for x in morceaux]), morceaux[-1].extrema_reels)


def _fondre(c: cond_mod.Conditions, c_b: cond_mod.Conditions, poids: np.ndarray) -> cond_mod.Conditions:
    """Mélange instant par instant : poids × c_b (marée recopiée) + (1 - poids) × c (vraie marée)."""
    w = poids[:, None, None]
    melange = lambda a, b: w * b + (1 - w) * a
    serie = lambda a, b: a * (1 - poids) + b * poids
    return cond_mod.Conditions(c.tau, c.sections, c.noms, c.x, c.y, melange(c.Z, c_b.Z), melange(c.U, c_b.U),
                               melange(c.V, c_b.V),
                               {k: serie(v, c_b.debit_vise[k]) for k, v in c.debit_vise.items()},
                               {k: serie(v, c_b.debit_impose[k]) for k, v in c.debit_impose.items()},
                               {k: (1 - poids) * np.asarray(v) + poids * np.asarray(c_b.facteur_vitesses[k])
                                for k, v in c.facteur_vitesses.items()})


def calculer(maillage_export: exports.Export, simulation: parent_mod.Simulation, debut_interet, duree_h: float = DUREE_H,
             chauffe_h: float = CHAUFFE_H, mode: str = "extrema", maregraphe: str | None = None,
             ecarts_saisis: dict | None = None, observations=observations_shom, pas_min: int = PAS_BORD_MIN,
             methode_chauffe: str = "modele", preparation: Preparation | None = None,
             corriger_forme: bool = True, objectif: str = "libre", vent: str = "gironde_xl",
             finesse_vent: str = om.FINESSE_DEFAUT, requete_meteo=None) -> Resultat:
    """Recalage, départ, conditions aux sections. Rien n'est écrit (sauf le cache SHOM).

    methode_chauffe : « modele » (chauffe sur les heures lisibles de Gironde XL) ou « recopiee » (ce qui manque
    avant le début du fichier est pris sur la marée recopiée 12 h 25 plus tôt). preparation : celle du formulaire,
    pour ne pas relire le parent ni le SHOM. vent : « open_meteo » (nos appels, au centre de la zone ou sur une grille,
    finesse_vent), « gironde_xl » (le vent de la simulation, un point pour tout l'estuaire) ou « aucun »."""
    if vent not in VENTS:
        raise ValueError(f"Source du vent inconnue : {vent} ({', '.join(VENTS)})")
    if methode_chauffe not in METHODES_CHAUFFE:
        raise ValueError(f"Méthode de chauffe inconnue : {methode_chauffe} ({', '.join(METHODES_CHAUFFE)})")
    p = preparation or preparer(maillage_export, simulation, mode, maregraphe, ecarts_saisis, observations,
                                corriger_forme)
    m, rec, z_parent = p.maillage, p.recalage, p.z_parent
    debut_interet = pd.Timestamp(debut_interet)
    debut_interet = debut_interet.tz_localize("UTC") if debut_interet.tzinfo is None else debut_interet.tz_convert("UTC")
    fin = debut_interet + pd.Timedelta(hours=duree_h)
    plage = f"{p.texte_plage()}."
    if debut_interet < p.reel_min or fin > p.reel_max:
        raise ValueError(f"Période du {debut_interet:%d/%m %H:%M} au {fin:%d/%m %H:%M} UTC hors de ce que permet la "
                         f"simulation : {plage}")

    # Départ : l'étale réelle (ou recopiée), pleine ou basse mer, qui précède (début - chauffe), au pas de la grille
    departs = p.departs_possibles(methode_chauffe, pas_min)
    avant = departs[departs.index <= debut_interet - pd.Timedelta(hours=chauffe_h)]
    if not len(avant):
        mini = p.debut_min(chauffe_h, methode_chauffe)
        raise ValueError(f"Pas d'étale (pleine ou basse mer) lisible {chauffe_h:g} h avant le début : avec la chauffe « "
                         f"{METHODES_CHAUFFE[methode_chauffe]} », commencer au plus tôt le {mini:%d/%m %H:%M} UTC, "
                         f"raccourcir la chauffe, ou choisir « {METHODES_CHAUFFE['recopiee']} ». {plage}")
    depart, type_depart = avant.index[-1], avant.iloc[-1]
    tau = pd.date_range(depart, fin, freq=f"{pas_min}min")
    retard = ((p.reel_min - tau).total_seconds() / 3600).to_numpy()
    recopie = np.where(retard > 0, np.ceil(retard / PERIODE_MAREE_H - 1e-9), 0).astype(int)
    if recopie.any() and debut_interet < p.reel_min + pd.Timedelta(hours=FONDU_H):
        raise ValueError(f"Avec la marée recopiée, le fondu de {FONDU_H:g} h après le raccord doit rester dans la "
                         f"chauffe : commencer au plus tôt le {p.reel_min + pd.Timedelta(hours=FONDU_H):%d/%m %H:%M} UTC. "
                         f"{plage}")
    deform = _deformer_par_morceaux(z_parent, rec, tau, recopie)
    if deform.t_parent.min() < simulation.debut_fiable or deform.t_parent.max() > simulation.fin:
        raise ValueError(f"Instants de Gironde XL hors de ses heures fiables ({deform.t_parent.min():%d/%m %H:%M} à "
                         f"{deform.t_parent.max():%d/%m %H:%M} UTC, temps du parent). {plage}")
    construire = lambda d: cond_mod.construire(simulation, d, m.sections, m.noms, m.x, m.y, m.fond, m.directions,
                                               retouches=not m.complet,
                                               nplan=int(m.export.manifeste.get("couches_verticales", 0)) or None)
    c = construire(deform)
    poids, deform_b = None, None
    if recopie.any():
        # Deux marées successives ne sont pas identiques : au raccord, on passe en FONDU_H de la marée
        # recopiée à la vraie (les deux sont lisibles dans cette fenêtre), pour éviter un saut de niveau.
        raccord = tau[int(np.argmax(recopie == 0))]
        heures = ((tau - raccord).total_seconds() / 3600).to_numpy()
        fen = (heures >= 0) & (heures < FONDU_H)
        recopie_b = np.where(fen, 1, recopie)
        deform_b = _deformer_par_morceaux(z_parent, rec, tau, recopie_b)
        poids = np.where(recopie > 0, 1.0, np.where(fen, 1 - heures / FONDU_H, 0.0))
        c = _fondre(c, construire(deform_b), poids)
    res = Resultat(m, simulation, rec, deform, c, debut_interet, fin, chauffe_h, z_parent, p.z_shom,
                   methode_chauffe=methode_chauffe, recopie=recopie, plage=(p.reel_min, p.reel_max),
                   poids_recopie=poids, deformation_recopiee=deform_b, type_depart=type_depart,
                   objectif=objectif, vent=vent, finesse_vent=finesse_vent)
    if vent == "gironde_xl":
        res.meteo = meteo_au_depart(simulation, m, tau)
    elif vent == "open_meteo":
        res.champ_meteo = om.champ(m.x, m.y, m.centre, tau[0], tau[-1], finesse_vent, requete=requete_meteo)
        res.meteo = res.champ_meteo.au_point(*m.centre, tau)
    res.controles = controler(res)
    return res


VENTS = {"open_meteo": "Open-Meteo (nos appels, AROME)", "gironde_xl": "Gironde XL (un point pour tout l'estuaire)",
         "aucun": "Sans vent"}
VENT_DEFAUT = "open_meteo"
VENT_ALERTE_MS = 20.0     # au-delà, tempête : vérifier le fichier de Gironde XL


def meteo_au_depart(simulation: parent_mod.Simulation, m: Maillage, tau: pd.DatetimeIndex) -> pd.DataFrame | None:
    """Vent et pression de Gironde XL au centre de la zone, aux instants du bord. Le vent n'est pas recalé : la
    marée de Gironde XL est décalée pour coller au SHOM, mais le vent est pris à l'heure réelle. Avant le début du
    fichier (chauffe sur la marée recopiée), la première valeur est gardée."""
    serie = parent_mod.serie_meteo(str(simulation.fichier_2d), simulation.debut, *m.centre)
    if serie is None:
        return None
    t0 = serie.index[0]
    xs = (serie.index - t0).total_seconds().to_numpy()
    xt = (tau - t0).total_seconds().to_numpy()
    return pd.DataFrame({c: np.interp(xt, xs, serie[c].to_numpy()) for c in serie.columns}, index=tau)


def vitesse_direction(meteo: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Vitesse (m/s) et direction d'où vient le vent (degrés, 0 = du nord, sens horaire), convention du fichier
    texte de Gironde XL et d'Open-Meteo : un vent qui souffle vers le sud (v < 0) vient du nord."""
    u, v = meteo.vent_x.to_numpy(), meteo.vent_y.to_numpy()
    return np.hypot(u, v), np.degrees(np.arctan2(-u, -v)) % 360


def texte_meteo(res: "Resultat") -> str:
    """Fichier texte atmosphérique de TELEMAC (« ASCII ATMOSPHERIC DATA FILE »), même format que Gironde XL :
    temps en s depuis le départ, vitesse et direction du vent, pression en mbar. Pas de température de l'air
    (sans échange de chaleur, TELEMAC n'en a pas besoin)."""
    met = res.meteo
    vitesse, direction = vitesse_direction(met)
    pression = met.pression.to_numpy() / 100 if "pression" in met else np.full(len(met), 1013.0)
    temps = (met.index - met.index[0]).total_seconds().to_numpy()
    x, y = res.maillage.centre
    source = (f"Open-Meteo ({om.LIBELLE_MODELE})" if res.vent == "open_meteo"
              else f"Gironde XL ({res.simulation.fichier_2d.name})")
    lignes = [f"# Vent et pression {slf_mod.ascii_telemac(source)} au centre de la zone "
              f"(x {x:.0f}, y {y:.0f}, Lambert-93), depart {met.index[0]:%d/%m/%Y %H:%M} UTC",
              "T WINDS WINDD PATM", "s m/s deg mbar"]
    lignes += [f"{t:.0f} {s:.3f} {d:.1f} {p:.2f}" for t, s, d, p in zip(temps, vitesse, direction, pression)]
    return "\n".join(lignes) + "\n"


# Noms que TELEMAC cherche dans un « BINARY ATMOSPHERIC DATA FILE » (pas ceux de ses résultats, WIND ALONG X…)
VARIABLES_METEO_SLF = [("WIND VELOCITY U", "M/S"), ("WIND VELOCITY V", "M/S"), ("SURFACE PRESSURE", "PASCAL"),
                       ("AIR TEMPERATURE", "DEGREES C")]


def instants_meteo_slf(res: "Resultat") -> pd.DatetimeIndex:
    """Instants de meteo.slf : le départ, puis chaque heure ronde jusqu'à la fin (au moins une heure après)."""
    heures = pd.date_range(res.depart.ceil("h"), res.fin.ceil("h") + pd.Timedelta(hours=1), freq="h")
    return pd.DatetimeIndex([res.depart]).append(heures[heures > res.depart])


def ecrire_meteo_slf(res: "Resultat", chemin: Path) -> Path:
    """Fichier atmosphérique binaire de TELEMAC (« BINARY ATMOSPHERIC DATA FILE ») sur le maillage : vent selon X
    et Y (axes Lambert-93, m/s), pression de l'air (Pa) et température (°C) à chaque nœud, heure par heure, temps
    comptés depuis le départ du calcul (VARIABLES_METEO_SLF)."""
    m = res.maillage
    tau = instants_meteo_slf(res)
    vals = res.champ_meteo.aux_noeuds(m.x, m.y, tau)
    return slf_mod.ecrire(chemin, m.x, m.y, m.ikle, VARIABLES_METEO_SLF,
                          (tau - tau[0]).total_seconds().to_numpy(),
                          lambda k: [vals["vent_x"][k], vals["vent_y"][k], vals["pression"][k], vals["temperature"][k]],
                          titre=f"Vent et pression Open-Meteo {m.zone['id']}"[:72], ipobo=m.ipobo,
                          date_origine=tau[0].to_pydatetime().replace(tzinfo=None))


def controle_vent(res: "Resultat") -> Controle:
    if res.vent == "aucun":
        return Controle("Vent et pression", OK, "sans vent (choix du formulaire)")
    if res.vent == "open_meteo":
        vitesse, _ = vitesse_direction(res.meteo)
        ch = res.champ_meteo
        if ch.grille:
            v = np.hypot(ch.vent_x, ch.vent_y)
            elargie = ch.pas_m and ch.pas_m > om.FINESSES[ch.finesse][1] + 1
            texte = (f"Open-Meteo, grille de {f'{ch.pas_m / 1000:.1f}'.replace('.', ',')} km"
                     + (" (élargie : trop de points pour Open-Meteo)" if elargie else "")
                     + f" ({len(ch.x)} points, fichier meteo.slf) : "
                     f"jusqu'à {v.max():.1f} m/s sur la zone, {vitesse.max():.1f} m/s au centre ; pression de "
                     f"{ch.pression.min() / 100:.0f} à {ch.pression.max() / 100:.0f} hPa")
            vmax = v.max()
        else:
            texte = (f"Open-Meteo, au centre de la zone : jusqu'à {vitesse.max():.1f} m/s, pression de "
                     f"{res.meteo.pression.min() / 100:.0f} à {res.meteo.pression.max() / 100:.0f} hPa")
            vmax = vitesse.max()
        return Controle("Vent et pression", ATTENTION if vmax > VENT_ALERTE_MS else OK, texte)
    if res.meteo is None:
        return Controle("Vent et pression", ATTENTION, "pas de vent dans le fichier 2D de Gironde XL : calcul sans vent")
    vitesse, _ = vitesse_direction(res.meteo)
    avant = res.meteo.index < res.simulation.debut
    texte = (f"de Gironde XL, au centre de la zone : jusqu'à {vitesse.max():.1f} m/s, pression de "
             f"{res.meteo.pression.min() / 100:.0f} à {res.meteo.pression.max() / 100:.0f} hPa"
             if "pression" in res.meteo else f"de Gironde XL : jusqu'à {vitesse.max():.1f} m/s (sans pression)")
    if avant.any():
        texte += f" ; première valeur gardée sur les {avant.sum() * (res.meteo.index[1] - res.meteo.index[0]).total_seconds() / 3600:.1f} h avant le fichier"
    return Controle("Vent et pression", ATTENTION if vitesse.max() > VENT_ALERTE_MS else OK, texte)


BM_COTE_MAX_M = 0.10      # règle métier (souilles) : cote de basse mer imposée à 10 cm au plus du SHOM
BM_HEURE_MAX_MIN = 20     # et à moins de 20 min (l'heure d'une basse mer plate est floue, au SHOM aussi)


def controle_basses_mers(res: "Resultat", n: pd.DataFrame) -> Controle:
    """Basses mers de la période observées par le SHOM : la cote imposée (minimum à ± 2 h) face au SHOM.
    Pour une souille, c'est le moment où le clair sous quille est le plus faible."""
    paires = res.recalage.paires
    lignes = []
    if paires is not None and len(paires):
        for _, p in paires[paires.type == "BM"].iterrows():
            if p.heure_SHOM < res.debut_interet or p.heure_SHOM > res.fin:
                continue
            fenetre = n.parent_recale[(n.index > p.heure_SHOM - pd.Timedelta(hours=2))
                                      & (n.index < p.heure_SHOM + pd.Timedelta(hours=2))]
            if len(fenetre):
                lignes.append((fenetre.min() - p.niveau_SHOM,
                               (fenetre.idxmin() - p.heure_SHOM).total_seconds() / 60))
    if not lignes:
        return Controle("Basses mers", OK, "aucune basse mer observée par le SHOM pendant la période")
    pire = max((c for c, _ in lignes), key=abs)
    heure = max(abs(m) for _, m in lignes)
    ok = abs(pire) <= BM_COTE_MAX_M and heure <= BM_HEURE_MAX_MIN
    sens = "au-dessus du SHOM (clair sous quille surestimé)" if pire > 0 else "sous le SHOM (prudent pour le clair sous quille)"
    texte = (f"{len(lignes)} basse(s) mer(s) observée(s) : cote imposée à {abs(pire) * 100:.0f} cm au plus, {sens} "
             f"(règle : {BM_COTE_MAX_M * 100:.0f} cm) ; heure à {heure:.0f} min au plus (règle : {BM_HEURE_MAX_MIN} min)")
    if not ok:
        texte += ". Pour une souille, vérifier le recalage (mode « Pleines et basses mers séparées », forme corrigée)"
    return Controle("Basses mers", OK if ok else ATTENTION, texte)


OBJECTIFS = {"libre": "Étude libre", "tension": "Tension d'amarres"}
DUREE_MIN_TENSION_H = 24.0   # Tension d'amarres étudie une journée au poste : deux basses mers au moins


def premiere_bm_observee(recalage: rec_mod.Recalage) -> pd.Timestamp | None:
    """Heure de la première basse mer observée par le SHOM et appariée (avant elle, le recalage n'a que des moyennes)."""
    p = recalage.paires
    if p is None or not len(p) or "type" not in p:
        return None
    bm = p[p.type == "BM"]
    return pd.Timestamp(bm.heure_SHOM.min()) if len(bm) else None


def verrous_tension(zone: dict, recalage: rec_mod.Recalage, debut, duree_h: float, saisie: bool) -> list[str]:
    """Ce qui empêche des forçages de servir à Tension d'amarres (liste vide : rien). Utilisé par le formulaire
    (avant le calcul) et par le contrôle « Objectif Tension d'amarres »."""
    raisons = []
    if zone.get("type") == "complet":
        raisons.append("maillage de l'estuaire complet : choisir un tronçon autour du poste")
    if recalage.mode != "extrema" or saisie or not len(recalage.paires):
        raisons.append("recalage « Pleines et basses mers séparées » sur des observations SHOM obligatoire")
    elif recalage.forme_montee is None:
        raisons.append("correction de forme de la marée à garder cochée")
    bm = premiere_bm_observee(recalage)
    if bm is not None and pd.Timestamp(debut) < bm:
        raisons.append(f"début avant la première basse mer observée ({bm:%d/%m %H:%M} UTC) : la cote y repose sur des "
                       f"moyennes")
    if duree_h < DUREE_MIN_TENSION_H:
        raisons.append(f"période de {duree_h:g} h : au moins {DUREE_MIN_TENSION_H:g} h (deux basses mers)")
    return raisons


def controle_objectif_tension(res: "Resultat") -> Controle:
    duree = (res.fin - res.debut_interet).total_seconds() / 3600
    saisie = "saisi" in (res.recalage.source or "")
    raisons = verrous_tension(res.maillage.zone, res.recalage, res.debut_interet, duree, saisie)
    if raisons:
        return Controle("Objectif Tension d'amarres", BLOQUANT, " ; ".join(raisons))
    return Controle("Objectif Tension d'amarres", OK, "tronçon, recalage sur observations avec forme, début après la "
                    f"première basse mer observée, {duree:g} h de période")


def etales_de_la_periode(res: "Resultat") -> list[dict]:
    """Pleines et basses mers de la période étudiée, à l'heure de la cote imposée (horloge des niveaux) : l'étape 4
    s'en sert pour que l'essai contienne une pleine et une basse mer."""
    e = res.deformation.extrema_reels
    col = "heure_niveau" if "heure_niveau" in e else "heure_reelle"
    e = e[(e[col] >= res.debut_interet) & (e[col] <= res.fin)]
    return [{"type": t, "heure_utc": pd.Timestamp(h).isoformat()} for t, h in zip(e.type, e[col])]


def chauffe_conseillee(zone: dict) -> tuple[float, float]:
    return CHAUFFE_CONSEILLEE_H["complet" if zone.get("type") == "complet" else "troncon"]


def _h(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def avis_chauffe(zone: dict, chauffe_h: float) -> tuple[str, str]:
    """(voyant, texte) sur la durée de chauffe choisie, selon le type de zone."""
    lo, hi = chauffe_conseillee(zone)
    h = _h
    quoi = "l'estuaire complet" if zone.get("type") == "complet" else "un tronçon"
    if chauffe_h < lo:
        return ATTENTION, f"courte pour {quoi} (conseillé : {h(lo)} à {h(hi)} h) : début de période encore agité"
    if chauffe_h > hi:
        return ATTENTION, f"longue pour {quoi} (conseillé : {h(lo)} à {h(hi)} h) : sans gain, et plus de calcul"
    return OK, f"adaptée à {quoi} (conseillé : {h(lo)} à {h(hi)} h)"


# ---------------------------------------------------------------- contrôles
def controler(res: Resultat) -> list[Controle]:
    c, rec = res.conditions, res.recalage
    liste = [Controle("Simulation du parent", OK, f"{res.simulation.libelle()} ; départ {res.depart:%d/%m %H:%M}, "
                      f"fin {res.fin:%d/%m %H:%M} UTC ({(res.fin - res.depart).total_seconds() / 3600:.1f} h)")]
    # Orange seulement si la durée demandée sort du conseil (avec la façon de régler) ; la marée recopiée est une
    # information : elle ne touche que la chauffe, jamais la période étudiée.
    voyant, avis = avis_chauffe(res.maillage.zone, res.chauffe_h)
    texte = (f"{res.chauffe_reelle_h:.1f} h du départ ({res.etale_depart}) au début ; demandée {res.chauffe_h:g} h, {avis}")
    if voyant != OK:
        lo, hi = chauffe_conseillee(res.maillage.zone)
        texte += f". Pour lever l'alerte : régler la durée de chauffe entre {_h(lo)} et {_h(hi)} h"
    if res.prechauffe_h > 0:
        texte += (f". Dont {res.prechauffe_h:.1f} h sur la marée recopiée, sans effet sur la période étudiée "
                  f"(raccord le {res.depart + pd.Timedelta(hours=res.prechauffe_h):%d/%m %H:%M}, fondu sur {FONDU_H:g} h)")
    liste.append(Controle("Chauffe", voyant, texte))
    complet = res.maillage.complet
    if complet and rec.mode != "aucun":
        liste.append(Controle("Recalage SHOM", ATTENTION,
                              "domaine complet : les frontières sont celles de Gironde XL (marée en mer, débits des "
                              "fleuves) ; recaler sur un seul marégraphe déformerait la marée imposée en mer. "
                              "Mode « aucun » conseillé ; la validation (étapes 4 et 5) compare ensuite à tous les marégraphes"))
    elif rec.mode == "aucun":
        liste.append(Controle("Recalage SHOM", OK if complet else ATTENTION,
                              "aucun : frontières de Gironde XL, imposées telles quelles" if complet else
                              "aucun : Gironde XL est en avance sur la marée et son marnage est trop grand en amont "
                              "de Pauillac"))
    else:
        mi = (f" ; à mi-marée : montée {rec.avance_montee:.0f} min, descente {rec.avance_descente:.0f} min"
              if rec.mode == "extrema" and rec.avance_montee is not None and rec.avance_descente is not None else "")
        if rec.forme_montee is not None and rec.forme_descente is not None:
            pointe = max(np.abs(rec.forme_montee).max(), np.abs(rec.forme_descente).max())
            mi += f" ; correction de forme de la cote (jusqu'à {pointe:.0%} du marnage)"
        liste.append(Controle("Recalage SHOM", OK if len(rec.paires) else ATTENTION,
                              f"{rec_mod.MODES[rec.mode]} ; {rec.source} ; avance PM {rec.avance_PM:.0f} min, "
                              f"BM {rec.avance_BM:.0f} min{mi} ; écart de niveau PM {rec.dz_PM:+.2f} m, "
                              f"BM {rec.dz_BM:+.2f} m"))
    n = res.niveaux_maregraphe()
    ok = n["shom"].notna() & (n.index >= res.debut_interet) if "shom" in n else None
    if ok is not None and ok.sum() > 30:                 # sur la période étudiée seulement (chauffe écartée)
        rmse = float(np.sqrt(((n.parent_recale - n.shom)[ok] ** 2).mean()))
        brut = float(np.sqrt(((n.parent_brut - n.shom)[ok] ** 2).mean()))
        texte = (f"écart quadratique au marégraphe {rec.maregraphe} : {rmse:.2f} m recalé, {brut:.2f} m brut "
                 f"({ok.sum()} instants, chauffe écartée ; seuil {SEUIL_RMSE_M:.2f} m)")
        if rmse > SEUIL_RMSE_M:
            texte += (". Voir la courbe des écarts sous les niveaux ; " + (
                "essayer le recalage « Pleines et basses mers séparées »" if rec.mode != "extrema" else
                "vérifier que le marégraphe est proche de la zone et dans le même bras du fleuve"))
        liste.append(Controle("Écart au SHOM sur la période", ATTENTION if rmse > SEUIL_RMSE_M else OK, texte))
        liste.append(controle_basses_mers(res, n))
    else:
        liste.append(Controle("Écart au SHOM sur la période", OK, "pas d'observation SHOM sur la période (prévision) : "
                                                                  "vérification à faire après coup, à la validation de l'essai (4_essai)"))
    vmax = c.vitesse_max
    liste.append(Controle("Vitesses imposées", ATTENTION if vmax > VITESSE_ALERTE else OK, f"jusqu'à {vmax:.2f} m/s"))
    for nom in c.noms:
        fq = c.facteur_vitesses[nom]
        if complet:
            liste.append(Controle(f"Débit section {nom}", OK,
                                  "sans objet en mer (marée de Gironde XL imposée telle quelle)" if nom == "mer" else
                                  f"jusqu'à {c.debit_impose[nom].abs().max():.0f} m3/s (vitesses de Gironde XL imposées "
                                  f"telles quelles, frontière du parent)"))
            continue
        bute = float(((fq <= cond_mod.FACTEUR_DEBIT_MIN + 1e-9) | (fq >= cond_mod.FACTEUR_DEBIT_MAX - 1e-9)).mean())
        liste.append(Controle(f"Débit section {nom}", ATTENTION if bute > 0.1 else OK,
                              f"visé jusqu'à {c.debit_vise[nom].abs().max():.0f} m3/s ; facteur sur les vitesses médian "
                              f"{np.median(fq):.2f} ({fq.min():.2f} à {fq.max():.2f})"
                              + (f" ; {bute:.0%} du temps en butée" if bute > 0.1 else "")))
    liste.append(Controle("Cote initiale", OK, f"{c.cote_initiale:.3f} m IGN69 (moyenne de la surface aux sections au départ, "
                                                f"{res.etale_depart} : courant faible, démarrage calme)"))
    liste.append(controle_vent(res))
    if res.objectif == "tension":
        liste.append(controle_objectif_tension(res))
    return liste


# ---------------------------------------------------------------- export
def _png(fig) -> str:
    b = io.BytesIO()
    fig.savefig(b, format="png", dpi=110)
    plt.close(fig)
    return base64.b64encode(b.getvalue()).decode()


def figure_niveaux(res: Resultat):
    """Niveaux au marégraphe (brut, recalé, SHOM) et, dessous, l'écart recalé - SHOM sur la période étudiée."""
    n = res.niveaux_maregraphe()
    avec_shom = "shom" in n and n["shom"].notna().any()
    if avec_shom:
        fig, (ax, ax2) = plt.subplots(2, 1, figsize=(12, 6.5), sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    else:
        fig, ax = plt.subplots(figsize=(12, 4.5))
    ax.plot(n.index, n.parent_brut, color="#999", lw=1, label="Gironde XL brut")
    ax.plot(n.index, n.parent_recale, color="#1f6fb2", lw=2, label="Gironde XL recalé (imposé)")
    if avec_shom:
        ax.plot(n.index, n.shom, color="k", lw=1, ls="--", label="SHOM observé")
    for a in ([ax, ax2] if avec_shom else [ax]):
        a.axvspan(res.depart, res.debut_interet, color="#f6d7a7", alpha=.5, label="chauffe" if a is ax else None)
        if res.prechauffe_h > 0:
            a.axvspan(res.depart, res.depart + pd.Timedelta(hours=res.prechauffe_h), facecolor="none", hatch="//",
                      edgecolor="#b07020", lw=0, label="dont marée recopiée" if a is ax else None)
        a.grid(alpha=.3)
    ax.set_ylabel("niveau (m IGN69)")
    ax.set_title(f"Niveaux au marégraphe {res.recalage.maregraphe}")
    ax.legend(fontsize=8, loc="upper right")
    if avec_shom:
        periode = n.index >= res.debut_interet
        e = (n.parent_recale - n.shom).where(periode)
        ax2.plot(n.index, e, color="#c0392b", lw=1.6, label="recalé - SHOM")
        ax2.axhline(0, color="#555", lw=.8)
        for signe in (-1, 1):
            ax2.axhline(signe * SEUIL_RMSE_M, color="#c0392b", lw=.6, ls=":")
        bas, haut = np.nanmin(e), np.nanmax(e)
        ax2.set_ylim(min(bas, -SEUIL_RMSE_M) - 0.2, max(haut, SEUIL_RMSE_M) + 0.2)
        ax2.set_ylabel("écart (m)")
        ax2.set_title(f"Écart au SHOM sur la période étudiée (pointillés : ± {SEUIL_RMSE_M:.2f} m)", fontsize=10)
        ax2.legend(fontsize=8, loc="upper right")
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


def figure_debits(res: Resultat):
    c = res.conditions
    fig, ax = plt.subplots(figsize=(12, 4))
    for nom, couleur in zip(c.noms, ("#c0392b", "#1f6fb2", "#2e8b57")):
        if res.maillage.complet and nom == "mer":       # sans objet : la marée de Gironde XL, en mer
            continue
        ax.plot(c.debit_vise[nom].index, c.debit_vise[nom], color=couleur, lw=1, ls="--", label=f"{nom} : visé")
        ax.plot(c.debit_impose[nom].index, c.debit_impose[nom], color=couleur, lw=2, label=f"{nom} : imposé")
    ax.axhline(0, color="#999", lw=.8)
    ax.set_ylabel("débit (m³/s, positif vers l'aval)")
    ax.set_title("Débits aux sections ouvertes")
    ax.legend(fontsize=8)
    ax.grid(alpha=.3)
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


def figure_vent(res: Resultat):
    """Vitesse du vent au centre de la zone pendant le calcul ; avec Open-Meteo, celle de Gironde XL en comparaison
    (un seul point pour tout l'estuaire). None sans vent."""
    if res.meteo is None:
        return None
    fig, ax = plt.subplots(figsize=(12, 3.6))
    vitesse, _ = vitesse_direction(res.meteo)
    libelle = ("Open-Meteo, centre de la zone (imposé)" if res.vent == "open_meteo" else "Gironde XL (imposé)")
    ax.plot(res.meteo.index, vitesse, color="#1f6fb2", lw=2, label=libelle)
    if res.vent == "open_meteo":
        try:
            gxl = meteo_au_depart(res.simulation, res.maillage, res.meteo.index)
        except Exception:
            gxl = None
        if gxl is not None:
            ax.plot(gxl.index, vitesse_direction(gxl)[0], color="#999", lw=1, ls="--",
                    label="Gironde XL (un point pour tout l'estuaire), pour comparer")
    if res.meteo_grille:
        v = np.hypot(res.champ_meteo.vent_x, res.champ_meteo.vent_y)
        ax.fill_between(res.champ_meteo.temps, v.min(axis=1), v.max(axis=1), color="#1f6fb2", alpha=.15,
                        label="Open-Meteo, du plus faible au plus fort sur la zone")
        ax.set_xlim(res.meteo.index[0], res.meteo.index[-1])
    ax.axvspan(res.depart, res.debut_interet, color="#f6d7a7", alpha=.5, label="chauffe")
    ax.set_ylabel("vent (m/s)")
    ax.set_ylim(bottom=0)
    ax.set_title("Vent pendant le calcul")
    ax.grid(alpha=.3)
    ax.legend(loc="upper left", fontsize=8)
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


def figure_carte_vent(res: Resultat):
    """Grille d'Open-Meteo : les flèches du vent sur la zone, à l'heure du vent le plus fort au centre. None sinon."""
    if not res.meteo_grille:
        return None
    ch, m = res.champ_meteo, res.maillage
    dans = (ch.temps >= res.depart) & (ch.temps <= res.fin)
    k = int(np.flatnonzero(dans)[np.argmax(np.hypot(ch.vent_x, ch.vent_y)[dans].mean(axis=1))]) if dans.any() else 0
    from matplotlib.colors import Normalize
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    fig, ax = plt.subplots(figsize=(7.5, 6.5))
    ax.scatter(m.x, m.y, s=.3, color="#9cc3e0")
    # le vent réellement imposé : un échantillon de nœuds, assez espacés pour que les flèches ne se chevauchent pas
    v = np.hypot(ch.vent_x[k], ch.vent_y[k])
    etendue_zone = max(np.ptp(m.x), np.ptp(m.y)) or 1.0
    longueur = min(0.45 * (ch.pas_m or 2500.0), etendue_zone / 4)      # flèche du vent le plus fort, en m
    echelle = max(float(v.max()), 0.1) / longueur
    pas = 1.1 * longueur
    while True:
        _, choix = np.unique(np.c_[np.floor(m.x / pas), np.floor(m.y / pas)], axis=0, return_index=True)
        if len(choix) <= 400:
            break
        pas *= 1.3
    noeuds = ch.aux_noeuds(m.x[choix], m.y[choix], ch.temps[k:k + 1])
    vn = np.hypot(noeuds["vent_x"][0], noeuds["vent_y"][0])
    norme = Normalize(vmin=float(min(v.min(), vn.min())), vmax=float(max(v.max(), vn.max())) + 1e-6)
    commun = dict(cmap="viridis", norm=norme, angles="xy", scale_units="xy", scale=echelle, width=.005,
                  linewidth=.9)
    q = ax.quiver(ch.x, ch.y, ch.vent_x[k], ch.vent_y[k], v, edgecolor="k", **commun)
    ax.scatter(ch.x, ch.y, s=14, color="k", zorder=3)
    ax.quiver(m.x[choix], m.y[choix], noeuds["vent_x"][0], noeuds["vent_y"][0], vn, edgecolor="#d62728", **commun)
    fig.colorbar(q, ax=ax, shrink=.8, label="vent (m/s)")
    ax.legend(handles=[Line2D([], [], marker="o", ls="", color="#9cc3e0", label="nœuds du maillage"),
                       Line2D([], [], marker="o", ls="", color="k", label="points d'Open-Meteo"),
                       Patch(facecolor="white", edgecolor="k", label="vent d'Open-Meteo (contour noir)"),
                       Patch(facecolor="white", edgecolor="#d62728",
                             label="vent imposé aux nœuds, échantillon (contour rouge)")],
              loc="lower right", fontsize=8)
    ax.set_aspect("equal")
    ax.set_title(f"Vent d'Open-Meteo sur la zone, {ch.temps[k]:%d/%m/%Y %H:%M} UTC\n"
                 f"({len(ch.x)} points, grille de {f'{ch.pas_m / 1000:.1f}'.replace('.', ',')} km)", fontsize=10)
    ax.set_xlabel("x (m, Lambert-93)")
    ax.set_ylabel("y (m, Lambert-93)")
    fig.tight_layout()
    return fig


def nom_export(res: Resultat) -> str:
    return f"{res.maillage.zone['id']}_{res.debut_interet:%Y%m%d}"


def exporter(res: Resultat, forcer: bool = False) -> Resultat:
    if not ctl.exportable(res.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(res.controles))
    rec, c = res.recalage, res.conditions
    reglages = {"objectif": res.objectif, "vent": res.vent,
                **({"finesse_vent": res.finesse_vent} if res.vent == "open_meteo" else {}),
                "debut_interet": res.debut_interet.isoformat(), "duree_h": (res.fin - res.debut_interet).total_seconds() / 3600,
                "chauffe_h": res.chauffe_h, "methode_chauffe": res.methode_chauffe, "recalage": rec.en_dict(),
                "simulation_parent": {"debut": res.simulation.debut.isoformat(),
                                      "fichier_2d": res.simulation.fichier_2d.name, "fichier_3d": res.simulation.fichier_3d.name}}
    export = exports.creer(ETAPE, nom_export(res), entrees={"maillage": res.maillage.export.id}, reglages=reglages)
    d = export.dossier
    temps = (c.tau - c.tau[0]).total_seconds().to_numpy()
    bord_mod.ecrire_bord(d / "bord.slf", c.sections, c.x, c.y, temps, c.Z, c.U, c.V,
                         date_origine=c.tau[0].to_pydatetime().replace(tzinfo=None),
                         titre=f"Bord Garonne numerique {res.maillage.zone['id']} {res.debut_interet:%Y%m%d}"[:72])
    res.niveaux_maregraphe().to_csv(d / "maregraphe.csv", index_label="heure_utc")
    rec.paires.to_csv(d / "extrema.csv", index=False)
    fichiers = {"bord": "bord.slf", "maregraphe": "maregraphe.csv", "extrema": "extrema.csv", "debits": "debits.csv",
                "rapport": exports.RAPPORT}
    meteo = None
    if res.meteo is not None:
        vitesse, _ = vitesse_direction(res.meteo)
        if res.meteo_grille:
            ecrire_meteo_slf(res, d / "meteo.slf")
            ch = res.champ_meteo
            meteo = dict(fichier="meteo.slf", format="binaire", **ch.en_dict(),
                         vent_max_ms=round(float(np.hypot(ch.vent_x, ch.vent_y).max()), 2), pression=True)
        else:
            (d / "meteo.dat").write_text(texte_meteo(res), encoding="ascii")
            meteo = dict(fichier="meteo.dat", format="texte",
                         **(res.champ_meteo.en_dict() if res.champ_meteo is not None else {"source": "Gironde XL"}),
                         point_lambert93=[round(v) for v in res.maillage.centre],
                         vent_max_ms=round(float(vitesse.max()), 2), pression="pression" in res.meteo)
        fichiers["meteo"] = meteo["fichier"]
    pd.DataFrame({**{f"vise_{k}": v for k, v in c.debit_vise.items()},
                  **{f"impose_{k}": v for k, v in c.debit_impose.items()}}).to_csv(d / "debits.csv", index_label="heure_utc")
    export.manifeste.update(
        description=f"Forçages {res.maillage.zone['nom']} à partir du {res.debut_interet:%d/%m/%Y %H:%M} UTC",
        depart_utc=res.depart.isoformat(), etale_depart=res.type_depart, debut_interet_utc=res.debut_interet.isoformat(), fin_utc=res.fin.isoformat(),
        duree_calcul_h=(res.fin - res.depart).total_seconds() / 3600, chauffe_h=res.chauffe_h,
        methode_chauffe=res.methode_chauffe, prechauffe_h=round(res.prechauffe_h, 3),
        pas_bord_s=float(temps[1] - temps[0]) if len(temps) > 1 else None,
        cote_initiale_ign69=round(c.cote_initiale, 3), frontieres=c.noms,
        recalage=rec.en_dict(), objectif=res.objectif, etales=etales_de_la_periode(res),
        meteo=meteo, fichiers=fichiers,
        controles=[x.en_dict() for x in res.controles], bilan_controles=ctl.bilan(res.controles))
    export.ecrire_manifeste()
    _rapport(res, export)
    res.dossier = d
    print(f"Export : {d}")
    return res


def _images_vent(res: Resultat) -> str:
    return "".join(f'<p><img style="max-width:100%" src="data:image/png;base64,{_png(f)}"></p>'
                   for f in (figure_vent(res), figure_carte_vent(res)) if f is not None)


def _rapport(res: Resultat, export: exports.Export):
    from html import escape
    from garonne.fond.rapports import _STYLE
    import os
    rec, c, m = res.recalage, res.conditions, res.maillage
    lien = os.path.relpath(m.export.dossier / exports.RAPPORT, export.dossier)
    lignes = [("Zone", m.zone["nom"]), ("Maillage", m.export.dossier.name),
              ("Simulation du parent", res.simulation.libelle()),
              ("Départ du calcul", f"{res.depart:%d/%m/%Y %H:%M} UTC ({res.etale_depart} au marégraphe {rec.maregraphe})"),
              ("Début de la période d'intérêt", f"{res.debut_interet:%d/%m/%Y %H:%M} UTC (chauffe de {res.chauffe_h:g} h au moins)"),
              ("Chauffe", f"{res.chauffe_reelle_h:.1f} h, {METHODES_CHAUFFE[res.methode_chauffe].lower()}"
                          + (f", dont {res.prechauffe_h:.1f} h sur la marée recopiée" if res.prechauffe_h > 0 else "")),
              ("Fin", f"{res.fin:%d/%m/%Y %H:%M} UTC"), ("Pas du fichier de bord", f"{(c.tau[1] - c.tau[0]).total_seconds() / 60:.0f} min"),
              ("Recalage", f"{rec_mod.MODES[rec.mode]}"), ("Écarts utilisés", rec.source),
              ("Avance (PM / BM)", f"{rec.avance_PM:.1f} / {rec.avance_BM:.1f} min"),
              ("Écart de niveau parent - SHOM (PM / BM)", f"{rec.dz_PM:+.2f} / {rec.dz_BM:+.2f} m"),
              ("Cote initiale", f"{c.cote_initiale:.3f} m IGN69"),
              ("Vent et pression", next((x.detail for x in res.controles if x.nom == "Vent et pression"), ""))]
    tableau = "".join(f"<tr><td>{escape(a)}</td><td>{escape(str(b))}</td></tr>" for a, b in lignes)
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8"><title>Forçages</title><style>{_STYLE}</style></head>
<body><h1>Forçages : {escape(m.zone['nom'])}</h1>
<p><b>Export</b> <code>{escape(export.dossier.name)}</code>, fait à partir du maillage <a href="{escape(lien)}">{escape(m.export.dossier.name)}</a>.</p>
<h2>Contrôles avant export {ctl.VOYANTS[ctl.bilan(res.controles)]}</h2>{ctl.tableau_html(res.controles)}
<h2>Chiffres clés</h2><table><thead><tr><th>Grandeur</th><th>Valeur</th></tr></thead><tbody>{tableau}</tbody></table>
<div class="note">Les conditions imposées aux sections viennent de Gironde XL, recalé sur le marégraphe du SHOM le plus
proche : la marée de Gironde XL est décalée et ses niveaux corrigés pour que ses pleines et basses mers tombent à l'heure
et à la hauteur observées. La validation du modèle (niveaux simulés contre le SHOM) se fait ensuite dans
<code>4_essai</code> puis <code>5_modelisation</code>.</div>
<h2>Figures</h2><p><img style="max-width:100%" src="data:image/png;base64,{_png(figure_niveaux(res))}"></p>
<p><img style="max-width:100%" src="data:image/png;base64,{_png(figure_debits(res))}"></p>{_images_vent(res)}
<footer>Garonne numérique, étape 3 (forçages), généré le {datetime.now():%d/%m/%Y %H:%M}</footer></body></html>"""
    export.rapport.write_text(page, encoding="utf-8")
