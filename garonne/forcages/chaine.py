"""
chaine.py : d'un maillage exporté et d'une période aux forçages du modèle (étape 3).

    maillage (étape 2) + période + simulation du parent (Gironde XL) + marégraphe SHOM
        -> recalage : écarts parent - SHOM aux pleines et basses mers           (recalage.py)
        -> heure de départ : la pleine mer qui précède le début, moins la chauffe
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
from garonne.forcages import parent as parent_mod
from garonne.forcages import recalage as rec_mod
from garonne.references import maregraphes
from garonne.telemac import bord as bord_mod
from garonne.telemac import frontieres as cli
from garonne.telemac.selafin import Selafin

ETAPE = "forcages"
PAS_BORD_MIN = 10
CHAUFFE_H = 1.0           # tronçon de quelques km : la marée s'établit en quelques minutes
CHAUFFE_COMPLET_H = 6.0   # estuaire complet (plus de 150 km) : il faut plusieurs heures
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
    return Maillage(export, export.manifeste["reglages"]["zone"], g.x, g.y, g.lire("BOTTOM", 0), sections, noms)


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
        brut = np.interp((d.tau - self.z_parent.index[0]).total_seconds().to_numpy(), tz, self.z_parent.to_numpy())
        df = pd.DataFrame({"parent_brut": brut, "parent_recale": recale}, index=d.tau)
        if self.z_shom is not None and len(self.z_shom):
            df["shom"] = self.z_shom.reindex(d.tau, method="nearest", tolerance=pd.Timedelta("5min")).to_numpy()
        return df


def calculer(maillage_export: exports.Export, simulation: parent_mod.Simulation, debut_interet, duree_h: float = DUREE_H,
             chauffe_h: float = CHAUFFE_H, mode: str = "extrema", maregraphe: str | None = None,
             ecarts_saisis: dict | None = None, observations=observations_shom, pas_min: int = PAS_BORD_MIN) -> Resultat:
    """Recalage, départ, conditions aux sections. Rien n'est écrit (sauf le cache SHOM)."""
    m = lire_maillage(maillage_export)
    maregraphe = maregraphe or rec_mod.maregraphe_proche(*m.centre)
    debut_interet = pd.Timestamp(debut_interet)
    debut_interet = debut_interet.tz_localize("UTC") if debut_interet.tzinfo is None else debut_interet.tz_convert("UTC")
    fin = debut_interet + pd.Timedelta(hours=duree_h)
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
        rec = rec_mod.estimer(z_parent, z_shom, mode, maregraphe, simulation.debut_fiable)

    # Départ : la pleine mer réelle qui précède (début - chauffe), au pas de la grille
    grossier = pd.date_range(simulation.debut_fiable, simulation.fin, freq="10min")
    d0 = rec_mod.deformer(z_parent, rec, grossier)
    pm = d0.extrema_reels[d0.extrema_reels.type == "PM"].heure_reelle
    avant = pm[pm <= debut_interet - pd.Timedelta(hours=chauffe_h)]
    depart = (avant.max() if len(avant) else debut_interet - pd.Timedelta(hours=chauffe_h)).floor(f"{pas_min}min")
    tau = pd.date_range(depart, fin, freq=f"{pas_min}min")
    deform = rec_mod.deformer(z_parent, rec, tau)
    if deform.t_parent.min() < simulation.debut_fiable or deform.t_parent.max() > simulation.fin:
        raise ValueError(
            f"La simulation du parent ({simulation.libelle()}) ne couvre pas la période : départ {depart:%d/%m %H:%M}, "
            f"fin {fin:%d/%m %H:%M} UTC (temps du parent lu : {deform.t_parent.min():%d/%m %H:%M} à "
            f"{deform.t_parent.max():%d/%m %H:%M}). Déposer une simulation qui commence plus tôt.")
    c = cond_mod.construire(simulation, deform, m.sections, m.noms, m.x, m.y, m.fond, m.directions,
                            retouches=not m.complet,
                            nplan=int(m.export.manifeste.get("couches_verticales", 0)) or None)
    res = Resultat(m, simulation, rec, deform, c, debut_interet, fin, chauffe_h, z_parent, z_shom)
    res.controles = controler(res)
    return res


# ---------------------------------------------------------------- contrôles
def controler(res: Resultat) -> list[Controle]:
    c, rec = res.conditions, res.recalage
    liste = [Controle("Simulation du parent", OK, f"{res.simulation.libelle()} ; départ {res.depart:%d/%m %H:%M}, "
                      f"fin {res.fin:%d/%m %H:%M} UTC ({(res.fin - res.depart).total_seconds() / 3600:.1f} h)")]
    complet = res.maillage.complet
    if complet and rec.mode != "aucun":
        liste.append(Controle("Recalage SHOM", ATTENTION,
                              "domaine complet : les frontières sont celles de Gironde XL (marée en mer, débits des "
                              "fleuves) ; recaler sur un seul marégraphe déformerait la marée imposée en mer. "
                              "Mode « aucun » conseillé ; la validation (étape 5) compare ensuite à tous les marégraphes"))
    elif rec.mode == "aucun":
        liste.append(Controle("Recalage SHOM", OK if complet else ATTENTION,
                              "aucun : frontières de Gironde XL, imposées telles quelles" if complet else
                              "aucun : Gironde XL est en avance sur la marée et son marnage est trop grand en amont "
                              "de Pauillac"))
    else:
        liste.append(Controle("Recalage SHOM", OK if len(rec.paires) else ATTENTION,
                              f"{rec_mod.MODES[rec.mode]} ; {rec.source} ; avance PM {rec.avance_PM:.0f} min, "
                              f"BM {rec.avance_BM:.0f} min ; écart de niveau PM {rec.dz_PM:+.2f} m, BM {rec.dz_BM:+.2f} m"))
    n = res.niveaux_maregraphe()
    if "shom" in n and n["shom"].notna().sum() > 30:
        ok = n["shom"].notna()
        rmse = float(np.sqrt(((n.parent_recale - n.shom)[ok] ** 2).mean()))
        brut = float(np.sqrt(((n.parent_brut - n.shom)[ok] ** 2).mean()))
        liste.append(Controle("Écart au SHOM sur la période", ATTENTION if rmse > SEUIL_RMSE_M else OK,
                              f"écart quadratique au marégraphe {rec.maregraphe} : {rmse:.2f} m recalé, {brut:.2f} m brut "
                              f"({ok.sum()} instants)"))
    else:
        liste.append(Controle("Écart au SHOM sur la période", OK, "pas d'observation SHOM sur la période (prévision) : "
                                                                  "vérification à faire après coup dans 5_validation"))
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
                                                f"pleine mer : courant faible, démarrage calme)"))
    return liste


# ---------------------------------------------------------------- export
def _png(fig) -> str:
    b = io.BytesIO()
    fig.savefig(b, format="png", dpi=110)
    plt.close(fig)
    return base64.b64encode(b.getvalue()).decode()


def figure_niveaux(res: Resultat):
    n = res.niveaux_maregraphe()
    fig, ax = plt.subplots(figsize=(12, 4.5))
    ax.plot(n.index, n.parent_brut, color="#999", lw=1, label="Gironde XL brut")
    ax.plot(n.index, n.parent_recale, color="#1f6fb2", lw=2, label="Gironde XL recalé (imposé)")
    if "shom" in n:
        ax.plot(n.index, n.shom, color="k", lw=1, ls="--", label="SHOM observé")
    ax.axvspan(res.depart, res.debut_interet, color="#f6d7a7", alpha=.5, label="chauffe")
    ax.set_ylabel("niveau (m IGN69)")
    ax.set_title(f"Niveaux au marégraphe {res.recalage.maregraphe}")
    ax.legend(fontsize=8, loc="upper right")
    ax.grid(alpha=.3)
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


def nom_export(res: Resultat) -> str:
    return f"{res.maillage.zone['id']}_{res.debut_interet:%Y%m%d}"


def exporter(res: Resultat, forcer: bool = False) -> Resultat:
    if not ctl.exportable(res.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(res.controles))
    rec, c = res.recalage, res.conditions
    reglages = {"debut_interet": res.debut_interet.isoformat(), "duree_h": (res.fin - res.debut_interet).total_seconds() / 3600,
                "chauffe_h": res.chauffe_h, "recalage": rec.en_dict(),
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
    pd.DataFrame({**{f"vise_{k}": v for k, v in c.debit_vise.items()},
                  **{f"impose_{k}": v for k, v in c.debit_impose.items()}}).to_csv(d / "debits.csv", index_label="heure_utc")
    export.manifeste.update(
        description=f"Forçages {res.maillage.zone['nom']} à partir du {res.debut_interet:%d/%m/%Y %H:%M} UTC",
        depart_utc=res.depart.isoformat(), debut_interet_utc=res.debut_interet.isoformat(), fin_utc=res.fin.isoformat(),
        duree_calcul_h=(res.fin - res.depart).total_seconds() / 3600, chauffe_h=res.chauffe_h,
        pas_bord_s=float(temps[1] - temps[0]) if len(temps) > 1 else None,
        cote_initiale_ign69=round(c.cote_initiale, 3), frontieres=c.noms,
        recalage=rec.en_dict(),
        fichiers={"bord": "bord.slf", "maregraphe": "maregraphe.csv", "extrema": "extrema.csv", "debits": "debits.csv",
                  "rapport": exports.RAPPORT},
        controles=[x.en_dict() for x in res.controles], bilan_controles=ctl.bilan(res.controles))
    export.ecrire_manifeste()
    _rapport(res, export)
    res.dossier = d
    print(f"Export : {d}")
    return res


def _rapport(res: Resultat, export: exports.Export):
    from html import escape
    from garonne.fond.rapports import _STYLE
    import os
    rec, c, m = res.recalage, res.conditions, res.maillage
    lien = os.path.relpath(m.export.dossier / exports.RAPPORT, export.dossier)
    lignes = [("Zone", m.zone["nom"]), ("Maillage", m.export.dossier.name),
              ("Simulation du parent", res.simulation.libelle()),
              ("Départ du calcul", f"{res.depart:%d/%m/%Y %H:%M} UTC (pleine mer au marégraphe {rec.maregraphe})"),
              ("Début de la période d'intérêt", f"{res.debut_interet:%d/%m/%Y %H:%M} UTC (chauffe de {res.chauffe_h:g} h au moins)"),
              ("Fin", f"{res.fin:%d/%m/%Y %H:%M} UTC"), ("Pas du fichier de bord", f"{(c.tau[1] - c.tau[0]).total_seconds() / 60:.0f} min"),
              ("Recalage", f"{rec_mod.MODES[rec.mode]}"), ("Écarts utilisés", rec.source),
              ("Avance (PM / BM)", f"{rec.avance_PM:.1f} / {rec.avance_BM:.1f} min"),
              ("Écart de niveau parent - SHOM (PM / BM)", f"{rec.dz_PM:+.2f} / {rec.dz_BM:+.2f} m"),
              ("Cote initiale", f"{c.cote_initiale:.3f} m IGN69")]
    tableau = "".join(f"<tr><td>{escape(a)}</td><td>{escape(str(b))}</td></tr>" for a, b in lignes)
    page = f"""<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8"><title>Forçages</title><style>{_STYLE}</style></head>
<body><h1>Forçages : {escape(m.zone['nom'])}</h1>
<p><b>Export</b> <code>{escape(export.dossier.name)}</code>, fait à partir du maillage <a href="{escape(lien)}">{escape(m.export.dossier.name)}</a>.</p>
<h2>Contrôles avant export {ctl.VOYANTS[ctl.bilan(res.controles)]}</h2>{ctl.tableau_html(res.controles)}
<h2>Chiffres clés</h2><table><thead><tr><th>Grandeur</th><th>Valeur</th></tr></thead><tbody>{tableau}</tbody></table>
<div class="note">Les conditions imposées aux sections viennent de Gironde XL, recalé sur le marégraphe du SHOM le plus
proche : la marée de Gironde XL est décalée et ses niveaux corrigés pour que ses pleines et basses mers tombent à l'heure
et à la hauteur observées. La validation du modèle (niveaux simulés contre le SHOM) se fait ensuite dans
<code>5_validation</code>.</div>
<h2>Figures</h2><p><img style="max-width:100%" src="data:image/png;base64,{_png(figure_niveaux(res))}"></p>
<p><img style="max-width:100%" src="data:image/png;base64,{_png(figure_debits(res))}"></p>
<footer>Garonne numérique, étape 3 (forçages), généré le {datetime.now():%d/%m/%Y %H:%M}</footer></body></html>"""
    export.rapport.write_text(page, encoding="utf-8")
