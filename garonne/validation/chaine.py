"""
chaine.py : validation d'un calcul TELEMAC contre les marégraphes du SHOM (essai, étape 4 ; calcul complet,
étape 5).

    calcul terminé : r2d_*.slf
        -> surface libre simulée aux marégraphes compris dans le domaine, convertie en m ZH
        -> observations SHOM (m ZH, cache dans <données>/entrees/shom/) et, en option, Gironde XL brut
        -> indicateurs sur la période d'intérêt (chauffe écartée) : biais, RMSE, corrélation, et pour
           chaque pleine et basse mer, l'écart de cote et l'écart d'heure
        -> verdict (favorable / à revoir / non évaluable) selon des seuils réglables
        -> export : <données>/exports/4_essai/validations/ (essai) ou 5_modelisation/validations/ (calcul
           complet), rapport.html (page unique, figures intégrées) et manifeste.json (verdict, empreinte, indicateurs)

Un verdict favorable de l'essai ouvre le calcul complet du même modèle (même empreinte) à l'étape 5. Une fois
l'essai validé, son dossier est allégé (alleger_essai) : on garde rapport, manifeste, fichier de calcul et journal.

Conventions : temps en UTC ; écart = modèle - SHOM (positif : modèle trop haut) ; avance = heure SHOM -
heure modèle (positif : le modèle est en avance).
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.tri import LinearTriInterpolator, Triangulation

from garonne import controles as ctl
from garonne import exports
from garonne.controles import ATTENTION, BLOQUANT, OK, Controle
from garonne.forcages import parent as parent_mod
from garonne.forcages import recalage as rec_mod
from garonne.references.maregraphes import MAREGRAPHES
from garonne.telemac.selafin import Selafin

# rmse_m : seuil de principe ; marge_forcages_m : l'essai ne peut pas faire mieux que la marée qu'on lui impose,
# donc le seuil de RMSE monte à « RMSE des forçages + marge » quand les forçages dépassent déjà le seuil de principe
SEUILS_DEFAUT = dict(rmse_m=0.20, ecart_niveau_m=0.20, ecart_heure_min=15.0, marge_forcages_m=0.05)
FAVORABLE, A_REVOIR, NON_EVALUABLE = "favorable", "à revoir", "non évaluable"
VOYANTS_VERDICT = {FAVORABLE: "🟢", A_REVOIR: "🟠", NON_EVALUABLE: "⚪"}
NOMS_SURFACE = ("FREE SURFACE", "SURFACE LIBRE")


# ---------------------------------------------------------------- essais
def fichier_resultat(essai: exports.Export) -> Path:
    noms = essai.manifeste.get("resultats") or ["r2d_essai.slf"]
    return essai.dossier / noms[0]


def essais_termines(etape: str = "essais") -> list[exports.Export]:
    """Calculs qui ont un fichier de résultats 2D (du plus récent au plus ancien) : essais de l'étape 4
    (etape="essais") ou calculs complets de l'étape 5 (etape="calculs")."""
    return [e for e in exports.lister(etape) if fichier_resultat(e).exists()]


GARDES_ESSAI = ("manifeste.json", "rapport.html", "calcul.log")


def alleger_essai(essai: exports.Export) -> list[str]:
    """Essai validé : ne garde que le manifeste, le rapport, le fichier de calcul et le journal (les entrées se
    retrouvent dans les exports de maillage et de forçages ; les résultats ont servi à la validation). Renvoie
    les noms supprimés, notés dans le manifeste."""
    import shutil
    garder = set(GARDES_ESSAI) | {p.name for p in essai.dossier.glob("t3d_*.cas")}
    supprimes = []
    for p in sorted(essai.dossier.iterdir()):
        if p.name in garder:
            continue
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        supprimes.append(p.name)
    essai.manifeste["allege"] = {"le": datetime.now().isoformat(timespec="seconds"), "supprimes": supprimes}
    essai.ecrire_manifeste()
    return supprimes


def _forcages(essai: exports.Export) -> exports.Export | None:
    return exports.trouver(essai.manifeste.get("entrees", {}).get("forcages", ""))


# ---------------------------------------------------------------- séries
class PointsMaillage:
    """Interpolation linéaire d'un champ du maillage aux points demandés (NaN hors du maillage)."""

    def __init__(self, s: Selafin, x, y):
        n2 = s.npoin2
        self.tri = Triangulation(s.x[:n2], s.y[:n2], s.triangles_2d())
        self.x, self.y = np.atleast_1d(np.asarray(x, float)), np.atleast_1d(np.asarray(y, float))
        self.dedans = self.tri.get_trifinder()(self.x, self.y) >= 0
        self.n2 = n2

    def __call__(self, champ: np.ndarray) -> np.ndarray:
        return np.asarray(LinearTriInterpolator(self.tri, champ[:self.n2])(self.x, self.y).filled(np.nan))


def maregraphes_dans(s: Selafin) -> list[str]:
    noms = list(MAREGRAPHES)
    p = PointsMaillage(s, [MAREGRAPHES[n]["xy"][0] for n in noms], [MAREGRAPHES[n]["xy"][1] for n in noms])
    return [n for n, d in zip(noms, p.dedans) if d]


def series_modele(s: Selafin, sites: list[str], debut: pd.Timestamp) -> pd.DataFrame:
    """Surface libre simulée aux marégraphes, en m ZH, une colonne par site."""
    if not sites:
        return pd.DataFrame()
    nom = next(v for v in s.variables if v.upper() in NOMS_SURFACE)
    p = PointsMaillage(s, [MAREGRAPHES[n]["xy"][0] for n in sites], [MAREGRAPHES[n]["xy"][1] for n in sites])
    valeurs = np.array([p(s.lire(nom, k)) for k in range(len(s.temps))])
    index = pd.DatetimeIndex([debut + pd.Timedelta(seconds=float(t)) for t in s.temps])
    df = pd.DataFrame(valeurs, index=index, columns=sites)
    for n in sites:
        df[n] += MAREGRAPHES[n]["dzhref"]          # IGN69 -> ZH
    return df


def _sur(serie: pd.Series, index: pd.DatetimeIndex) -> pd.Series:
    """Série ramenée aux instants voulus (interpolation linéaire, rien en dehors de ses bornes)."""
    s = serie.dropna()
    if len(s) < 2:
        return pd.Series(np.nan, index=index)
    x = (s.index - s.index[0]).total_seconds().to_numpy()
    xi = (index - s.index[0]).total_seconds().to_numpy()
    v = np.interp(xi, x, s.to_numpy(), left=np.nan, right=np.nan)
    return pd.Series(v, index=index)


def _minute(serie: pd.Series) -> pd.Series:
    s = serie.dropna()
    return rec_mod.lisser_minute(s) if len(s) >= 4 else s


# ---------------------------------------------------------------- indicateurs
@dataclass
class Site:
    nom: str
    niveaux: pd.DataFrame                 # colonnes modele, shom, parent (m ZH), pas du modèle
    extrema: pd.DataFrame                 # modèle / SHOM appariés sur la période d'intérêt
    indicateurs: dict
    indicateurs_parent: dict | None
    verdict: str
    raisons: list = field(default_factory=list)
    pistes: list = field(default_factory=list)
    rmse_forcages_m: float | None = None    # marée imposée (Gironde XL recalé) contre le SHOM, même période


def indicateurs(modele: pd.Series, obs: pd.Series) -> dict:
    ok = modele.notna() & obs.notna()
    if ok.sum() < 3:
        return dict(n=int(ok.sum()), biais_m=np.nan, rmse_m=np.nan, correlation=np.nan, ecart_max_m=np.nan)
    d = modele[ok] - obs[ok]
    return dict(n=int(ok.sum()), biais_m=float(d.mean()), rmse_m=float(np.sqrt((d ** 2).mean())),
                correlation=float(np.corrcoef(modele[ok], obs[ok])[0, 1]), ecart_max_m=float(d.abs().max()))


def extrema_apparies(modele: pd.Series, obs: pd.Series, debut, fin) -> pd.DataFrame:
    em = rec_mod.extrema(_minute(modele))
    eo = rec_mod.extrema(obs.dropna())
    em = em[(em.heure >= debut) & (em.heure <= fin)]
    eo = eo[(eo.heure >= debut - pd.Timedelta(hours=3)) & (eo.heure <= fin + pd.Timedelta(hours=3))]
    paires = rec_mod.apparier(em, eo, tolerance_h=3.0)
    return paires.rename(columns={"heure_parent": "heure_modele", "niveau_parent": "niveau_modele"})


def seuil_rmse(seuils: dict, rmse_forcages: float | None) -> float:
    """Seuil de RMSE : le seuil de principe, ou la RMSE des forçages plus une marge si elle est plus grande (l'essai
    ne peut pas faire mieux que la marée imposée à ses sections ; on vérifie qu'il ne la dégrade pas)."""
    if rmse_forcages is None or not np.isfinite(rmse_forcages):
        return seuils["rmse_m"]
    return max(seuils["rmse_m"], rmse_forcages + seuils.get("marge_forcages_m", 0.05))


def juger(ind: dict, ext: pd.DataFrame, seuils: dict, rmse_forcages: float | None = None) -> tuple[str, list[str]]:
    if not np.isfinite(ind.get("rmse_m", np.nan)):
        return NON_EVALUABLE, ["pas assez d'observations SHOM sur la période"]
    raisons = []
    limite = seuil_rmse(seuils, rmse_forcages)
    if ind["rmse_m"] > limite:
        relatif = limite > seuils["rmse_m"]
        raisons.append(f"RMSE {ind['rmse_m']:.2f} m > {limite:.2f} m"
                       + (f" (forçages {rmse_forcages:.2f} m + {seuils.get('marge_forcages_m', 0.05):.2f} m de marge)"
                          if relatif else ""))
    types = set(ext.type) if len(ext) else set()
    if not {"PM", "BM"} <= types:
        raisons.append("pas de pleine et de basse mer appariées sur la période")
    else:
        pire_z = ext.ecart_niveau_m.abs().max()
        pire_t = ext.avance_min.abs().max()
        if pire_z > seuils["ecart_niveau_m"]:
            raisons.append(f"écart de cote jusqu'à {pire_z:.2f} m > {seuils['ecart_niveau_m']:.2f} m")
        if pire_t > seuils["ecart_heure_min"]:
            raisons.append(f"écart d'heure jusqu'à {pire_t:.0f} min > {seuils['ecart_heure_min']:.0f} min")
    return (A_REVOIR if raisons else FAVORABLE), raisons



FLOT_H = 2.5      # fenêtre « début du flot » après chaque basse mer observée


def pistes(niveaux: pd.DataFrame, ext: pd.DataFrame, ind: dict, seuils: dict, debut, fin,
           rmse_forcages: float | None = None) -> list[str]:
    """Réglages à revoir quand le verdict est « à revoir », d'après la forme des écarts (diagnostic simple,
    à confirmer en regardant les courbes). Une liste vide si rien ne ressort."""
    if not np.isfinite(ind.get("rmse_m", np.nan)):
        return []
    out = []
    if rmse_forcages is not None and np.isfinite(rmse_forcages) and ind["rmse_m"] <= rmse_forcages + 0.02:
        out.append(f"L'essai ne dégrade presque pas la marée qu'on lui impose (RMSE {ind['rmse_m']:.2f} m, forçages "
                   f"{rmse_forcages:.2f} m) : l'écart vient surtout du recalage de Gironde XL. C'est à l'étape 3 qu'il "
                   "faut regarder (courbe « recalé - SHOM »), pas au frottement.")
    types = set(ext.type) if len(ext) else set()
    if not {"PM", "BM"} <= types:
        out.append("Allonger l'essai (étape 4, curseur « Durée de l'essai ») pour qu'il contienne une pleine et une "
                   "basse mer après la chauffe.")
    periode = niveaux[(niveaux.index >= debut) & (niveaux.index <= fin)].dropna(subset=["modele", "shom"])
    d = periode.modele - periode.shom
    if len(d) and (d ** 2).sum() > 0:
        carres = d ** 2
        # part de l'écart concentrée au début du flot (juste après les basses mers observées)
        bm = ext[ext.type == "BM"].heure_SHOM if len(ext) else []
        flot = pd.Series(False, index=d.index)
        for h in bm:
            flot |= (d.index >= h) & (d.index <= h + pd.Timedelta(hours=FLOT_H))
        part_flot = float(carres[flot].sum() / carres.sum()) if flot.any() else 0.0
        part_biais = ind["biais_m"] ** 2 / ind["rmse_m"] ** 2 if ind["rmse_m"] > 0 else 0.0
        if part_flot > 0.5:
            sens = "en retard" if d[flot].mean() < 0 else "en avance"
            out.append(f"{part_flot:.0%} de l'écart se trouve au début du flot (dans les {FLOT_H:g} h après les basses "
                       f"mers) : le calcul monte {sens} sur le SHOM. Regarder d'abord le rapport des forçages "
                       "(étape 3) : si la courbe « recalé - SHOM » montre déjà ce creux, c'est le recalage ; sinon, "
                       + ("essayer un frottement plus faible (ks 3 mm au lieu de 7, étape 4)." if sens == "en retard"
                          else "essayer un frottement plus fort (ks 10 à 15 mm, étape 4)."))
        if abs(ind["biais_m"]) > 0.05 and part_biais > 0.5:
            sens = "trop haut" if ind["biais_m"] > 0 else "trop bas"
            out.append(f"Le calcul est {sens} en moyenne ({ind['biais_m']:+.2f} m) : vérifier le recalage des niveaux "
                       "(étape 3, mode « pleines et basses mers ») et la référence verticale du marégraphe.")
    if {"PM", "BM"} <= types:
        av = ext.avance_min
        if av.abs().max() > seuils["ecart_heure_min"] and ((av > 0).all() or (av < 0).all()):
            sens = "en avance" if av.mean() > 0 else "en retard"
            out.append(f"La marée du calcul est régulièrement {sens} ({av.mean():+.0f} min en moyenne) : revoir le "
                       "recalage en heure (étape 3) ou le frottement (plus faible si en retard, plus fort si en avance).")
        bms = ext[ext.type == "BM"].ecart_niveau_m
        if len(bms) and bms.abs().max() > seuils["ecart_niveau_m"]:
            sens = "trop hautes" if bms.mean() > 0 else "trop basses"
            out.append(f"Les basses mers sont {sens} : vérifier le fond près du marégraphe (étape 1, levés récents) "
                       "et le maillage des bancs (étape 2, préréglage Fin), puis le frottement.")
    if out and ind["rmse_m"] <= seuil_rmse(seuils, rmse_forcages) * 1.3:
        out.append("L'écart reste proche du seuil : on peut aussi lancer le calcul complet (étape 5, voyant orange) "
                   "après avoir regardé les courbes.")
    return out


# ---------------------------------------------------------------- calcul
@dataclass
class Resultat:
    essai: exports.Export
    forcages: exports.Export | None
    seuils: dict
    debut: pd.Timestamp                   # début de la période d'intérêt
    fin: pd.Timestamp
    depart: pd.Timestamp
    sites: list = field(default_factory=list)
    hors_domaine: list = field(default_factory=list)
    avec_parent: bool = True
    controles: list = field(default_factory=list)
    dossier: Path | None = None

    @property
    def exporte(self) -> bool:
        return self.dossier is not None

    @property
    def rapport(self) -> Path | None:
        return self.dossier / exports.RAPPORT if self.dossier else None

    @property
    def verdict(self) -> str:
        evalues = [s.verdict for s in self.sites if s.verdict != NON_EVALUABLE]
        if not evalues:
            return NON_EVALUABLE
        return FAVORABLE if all(v == FAVORABLE for v in evalues) else A_REVOIR


def rmse_forcages(forcages: exports.Export | None, site: str, debut, fin) -> float | None:
    """RMSE de la marée imposée (Gironde XL recalé) contre le SHOM sur la période, au marégraphe du recalage
    (fichier maregraphe.csv des forçages). None si les forçages n'ont pas été recalés sur ce marégraphe."""
    if forcages is None:
        return None
    rec = forcages.manifeste.get("recalage") or {}
    chemin = forcages.dossier / "maregraphe.csv"
    if rec.get("maregraphe") != site or not chemin.exists():
        return None
    try:
        n = pd.read_csv(chemin, index_col=0)
        n.index = pd.DatetimeIndex(pd.to_datetime(n.index, utc=True))
        n = n[(n.index >= debut) & (n.index <= fin)].dropna(subset=["parent_recale", "shom"])
        return float(np.sqrt(((n.parent_recale - n.shom) ** 2).mean())) if len(n) > 30 else None
    except Exception:
        return None


def _observations_par_defaut(site, debut, fin):
    from garonne.forcages.chaine import observations_shom
    return observations_shom(site, debut, fin)


def calculer(essai: exports.Export, seuils: dict | None = None, avec_parent: bool = True,
             observations=_observations_par_defaut) -> Resultat:
    """Compare l'essai aux marégraphes du SHOM. Rien n'est écrit.

    observations(site, debut, fin) -> série en m ZH (UTC) ; par défaut le SHOM, avec cache.
    """
    seuils = {**SEUILS_DEFAUT, **(seuils or {})}
    s = Selafin.ouvrir(fichier_resultat(essai))
    m_essai = essai.manifeste
    forcages = _forcages(essai)
    depart_cas = pd.Timestamp(m_essai.get("reglages", {}).get("depart_utc"))
    depart = pd.Timestamp(s.date_origine) if s.date_origine else depart_cas
    depart = depart.tz_localize("UTC") if depart.tzinfo is None else depart.tz_convert("UTC")
    fin_sim = depart + pd.Timedelta(seconds=float(s.temps[-1]))
    if forcages is not None:
        debut = pd.Timestamp(forcages.manifeste["debut_interet_utc"])
        fin = min(fin_sim, pd.Timestamp(forcages.manifeste["fin_utc"]))
    else:
        debut, fin = depart + pd.Timedelta(hours=1), fin_sim
    res = Resultat(essai, forcages, seuils, debut, fin, depart, avec_parent=avec_parent)

    dedans = maregraphes_dans(s)
    res.hors_domaine = [n for n in MAREGRAPHES if n not in dedans]
    modele = series_modele(s, dedans, depart)
    fichier_parent = None
    if avec_parent and forcages is not None:
        nom = forcages.manifeste.get("reglages", {}).get("simulation_parent", {}).get("fichier_2d")
        if nom and (parent_mod.dossier_entrees() / nom).exists():
            fichier_parent = parent_mod.dossier_entrees() / nom
            debut_parent = pd.Timestamp(forcages.manifeste["reglages"]["simulation_parent"]["debut"])
    for n in dedans:
        try:
            obs = observations(n, depart - pd.Timedelta(hours=1), fin_sim + pd.Timedelta(hours=1))
        except Exception:
            obs = pd.Series(dtype=float)
        obs = obs if obs is not None else pd.Series(dtype=float)
        if len(obs):
            obs.index = pd.DatetimeIndex(obs.index)
            obs.index = obs.index.tz_localize("UTC") if obs.index.tz is None else obs.index.tz_convert("UTC")
        niveaux = pd.DataFrame({"modele": modele[n]})
        niveaux["shom"] = _sur(obs, niveaux.index) if len(obs) else np.nan
        ind_parent = None
        if fichier_parent is not None:
            xy = MAREGRAPHES[n]["xy"]
            brut = parent_mod.serie_surface(str(fichier_parent), debut_parent, xy[0], xy[1]) + MAREGRAPHES[n]["dzhref"]
            niveaux["parent"] = _sur(_minute(brut), niveaux.index)
        periode = (niveaux.index >= debut) & (niveaux.index <= fin)
        ind = indicateurs(niveaux.modele[periode], niveaux.shom[periode])
        if "parent" in niveaux:
            ind_parent = indicateurs(niveaux.parent[periode], niveaux.shom[periode])
        ext = extrema_apparies(niveaux.modele, obs, debut, fin) if len(obs) else pd.DataFrame(
            columns=["type", "heure_modele", "heure_SHOM", "niveau_modele", "niveau_SHOM", "avance_min", "ecart_niveau_m"])
        rmse_f = rmse_forcages(forcages, n, debut, fin)
        verdict, raisons = juger(ind, ext, seuils, rmse_f)
        conseils = pistes(niveaux, ext, ind, seuils, debut, fin, rmse_f) if verdict == A_REVOIR else []
        res.sites.append(Site(n, niveaux, ext, ind, ind_parent, verdict, raisons, conseils, rmse_f))
    res.controles = controler(res, s)
    return res


def controler(res: Resultat, s: Selafin) -> list[Controle]:
    liste = []
    from garonne.modelisation import chaine as mod
    etat = (f"calcul {mod.suivi(res.essai.dossier)['etat']}" if (res.essai.dossier / "calcul.log").exists()
            else "pas de calcul.log")
    duree = float(s.temps[-1]) / 3600
    prevue = float(res.essai.manifeste.get("reglages", {}).get("duree_h", duree))
    complet = duree >= prevue - 0.2
    liste.append(Controle("Résultats de l'essai", OK if complet else ATTENTION,
                          f"{fichier_resultat(res.essai).name} : {len(s.temps)} sorties, {duree:.1f} h sur {prevue:g} h prévues"
                          + ("" if complet else " (calcul interrompu ou en cours)") + f" ; {etat}"))
    if res.forcages is None:
        liste.append(Controle("Forçages de l'essai", ATTENTION,
                              "export des forçages introuvable : période d'intérêt = tout le calcul sauf la première heure"))
    ecart_depart = abs((res.depart - pd.Timestamp(res.essai.manifeste.get("reglages", {}).get("depart_utc", res.depart)))
                       .total_seconds()) / 60
    liste.append(Controle("Date des résultats", OK if ecart_depart < 1 else ATTENTION,
                          f"départ {res.depart:%d/%m/%Y %H:%M} UTC" + ("" if ecart_depart < 1 else
                                                                         f", {ecart_depart:.0f} min d'écart avec le fichier de calcul")))
    liste.append(Controle("Marégraphes dans le domaine", OK if res.sites else BLOQUANT,
                          ", ".join(x.nom for x in res.sites) if res.sites else
                          "aucun marégraphe SHOM dans le domaine : pas de validation possible ici"))
    evaluables = [x for x in res.sites if x.verdict != NON_EVALUABLE]
    if res.sites:
        liste.append(Controle("Observations SHOM", OK if len(evaluables) == len(res.sites) else ATTENTION,
                              f"{len(evaluables)} marégraphe(s) sur {len(res.sites)} avec des observations sur "
                              f"{res.debut:%d/%m %H:%M} - {res.fin:%d/%m %H:%M} UTC"))
    if res.avec_parent and res.sites and not any("parent" in x.niveaux for x in res.sites):
        liste.append(Controle("Gironde XL brut", ATTENTION, "simulation de Gironde XL introuvable : comparaison omise"))
    return liste


# ---------------------------------------------------------------- figures et rapport
def figure_site(res: Resultat, site: Site):
    n = site.niveaux
    fig, (ax, ax2) = plt.subplots(2, 1, figsize=(12, 6.5), sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    if "parent" in n:
        ax.plot(n.index, n.parent, color="#999", lw=1, label="Gironde XL brut")
    ax.plot(n.index, n.shom, color="k", lw=1.2, ls="--", label="SHOM observé")
    ax.plot(n.index, n.modele, color="#1f6fb2", lw=2, label="Garonne numérique (essai)")
    for a in (ax, ax2):
        a.axvspan(n.index[0], res.debut, color="#f6d7a7", alpha=.5)
        a.grid(alpha=.3)
    if len(site.extrema):
        ax.scatter(site.extrema.heure_SHOM, site.extrema.niveau_SHOM, color="k", s=14, zorder=3)
        ax.scatter(site.extrema.heure_modele, site.extrema.niveau_modele, color="#1f6fb2", s=14, zorder=3)
    ax.set_ylabel("niveau (m ZH)")
    ax.set_title(f"{site.nom} : niveaux (zone orangée : chauffe, écartée)")
    ax.legend(fontsize=8, loc="upper right")
    ax2.plot(n.index, n.modele - n.shom, color="#1f6fb2", lw=1.5, label="essai - SHOM")
    if "parent" in n:
        ax2.plot(n.index, n.parent - n.shom, color="#999", lw=1, label="Gironde XL - SHOM")
    ax2.axhline(0, color="k", lw=.8)
    for signe in (1, -1):
        ax2.axhline(signe * res.seuils["ecart_niveau_m"], color="#c0392b", lw=.8, ls=":")
    ecart = (n.modele - n.shom).abs().max()
    limite = max(3 * res.seuils["ecart_niveau_m"], 1.5 * ecart if np.isfinite(ecart) else 0, 0.3)
    ax2.set_ylim(-limite, limite)                  # l'écart de Gironde XL, souvent bien plus grand, est coupé
    ax2.set_ylabel("écart (m)")
    ax2.legend(fontsize=8, loc="upper right")
    fig.autofmt_xdate()
    fig.tight_layout()
    return fig


def _png(fig) -> str:
    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=110)
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(tampon.getvalue()).decode()


def _f(v, fmt):
    return "-" if v is None or (isinstance(v, float) and not np.isfinite(v)) else format(v, fmt)


def tableau_sites(res: Resultat) -> pd.DataFrame:
    lignes = []
    for x in res.sites:
        i, p = x.indicateurs, x.indicateurs_parent or {}
        ext = x.extrema
        lignes.append({"": VOYANTS_VERDICT[x.verdict], "marégraphe": x.nom, "verdict": x.verdict,
                       "biais (m)": _f(i["biais_m"], "+.2f"), "RMSE (m)": _f(i["rmse_m"], ".2f"),
                       "corrélation": _f(i["correlation"], ".3f"),
                       "PM / BM": f"{(ext.type == 'PM').sum()} / {(ext.type == 'BM').sum()}" if len(ext) else "0 / 0",
                       "pire écart de cote (m)": _f(float(ext.ecart_niveau_m.abs().max()) if len(ext) else None, ".2f"),
                       "pire écart d'heure (min)": _f(float(ext.avance_min.abs().max()) if len(ext) else None, ".0f"),
                       "RMSE forçages (m)": _f(x.rmse_forcages_m, ".2f"),
                       "seuil RMSE (m)": _f(seuil_rmse(res.seuils, x.rmse_forcages_m), ".2f"),
                       "RMSE Gironde XL (m)": _f(p.get("rmse_m"), ".2f")})
    return pd.DataFrame(lignes)


def _tableau_extrema(site: Site) -> str:
    if not len(site.extrema):
        return "<p>Aucune pleine ou basse mer appariée.</p>"
    e = site.extrema
    lignes = "".join(
        f"<tr><td>{r.type}</td><td>{pd.Timestamp(r.heure_SHOM):%d/%m %H:%M}</td><td>{pd.Timestamp(r.heure_modele):%d/%m %H:%M}</td>"
        f"<td class='num'>{r.avance_min:+.0f}</td><td class='num'>{r.niveau_SHOM:.2f}</td><td class='num'>{r.niveau_modele:.2f}</td>"
        f"<td class='num'>{r.ecart_niveau_m:+.2f}</td></tr>" for r in e.itertuples())
    return ("<table><thead><tr><th>Type</th><th>Heure SHOM</th><th>Heure essai</th><th>Avance de l'essai (min)</th>"
            "<th>Cote SHOM (m ZH)</th><th>Cote essai (m ZH)</th><th>Écart (m)</th></tr></thead><tbody>"
            + lignes + "</tbody></table>")


def rapport_html(res: Resultat) -> str:
    from garonne.fond.rapports import _STYLE
    zone = res.essai.manifeste.get("description", res.essai.dossier.name)
    s = res.seuils
    tableau = tableau_sites(res)
    sections = ""
    for x in res.sites:
        raisons = ("<p>" + " ; ".join(escape(r) for r in x.raisons) + "</p>") if x.raisons else ""
        if x.pistes:
            raisons += ("<p><b>Réglages à revoir</b></p><ul>" + "".join(f"<li>{escape(c)}</li>" for c in x.pistes)
                        + "</ul>")
        sections += (f"<h2>{VOYANTS_VERDICT[x.verdict]} {escape(x.nom)} : {escape(x.verdict)}</h2>{raisons}"
                     f"<img style='max-width:100%' src='{_png(figure_site(res, x))}'>"
                     f"<h3>Pleines et basses mers</h3>{_tableau_extrema(x)}")
    hors = ", ".join(res.hors_domaine) or "aucun"
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8"><title>Validation</title><style>{_STYLE}</style></head>
<body><h1>Validation : {escape(zone)}</h1>
<p style="font-size:1.3em"><b>Verdict : {VOYANTS_VERDICT[res.verdict]} {escape(res.verdict)}</b></p>
<p>Essai <code>{escape(res.essai.dossier.name)}</code> (empreinte du modèle
<code>{escape(str(res.essai.manifeste.get('empreinte_modele', '')))}</code>), départ {res.depart:%d/%m/%Y %H:%M} UTC.
Période comparée : {res.debut:%d/%m/%Y %H:%M} à {res.fin:%d/%m/%Y %H:%M} UTC (chauffe écartée).
Niveaux en m au-dessus du zéro hydrographique local de chaque marégraphe.</p>
<p>Seuils d'un verdict favorable : RMSE sous {s['rmse_m']:.2f} m, ou sous celle des forçages plus
{s.get('marge_forcages_m', 0.05):.2f} m si elle est plus grande (l'essai ne peut pas faire mieux que la marée imposée à
ses sections : on vérifie qu'il ne la dégrade pas) ; et à chaque pleine et basse mer un écart de cote
sous {s['ecart_niveau_m']:.2f} m et un écart d'heure sous {s['ecart_heure_min']:.0f} min. Un verdict favorable de
l'essai ouvre le calcul complet du même modèle (même empreinte) à l'étape 5.</p>
{tableau.to_html(index=False, escape=False, classes='tableau') if len(tableau) else ''}
<p>Marégraphes hors du domaine : {escape(hors)}.</p>
<h2>Contrôles {ctl.VOYANTS[ctl.bilan(res.controles)]}</h2>{ctl.tableau_html(res.controles)}
{sections}
<h2>Conventions</h2><p>Écart = essai - SHOM (positif : l'essai est trop haut). Avance = heure SHOM - heure de l'essai
(positif : l'essai est en avance). Les pleines et basses mers sont repérées sur les séries au pas de la minute,
puis appariées à 3 h près.</p>
<footer>Garonne numérique, validation ({"essai, étape 4" if res.essai.manifeste.get("etape") == "essais" else "calcul complet, étape 5"}), générée le {datetime.now():%d/%m/%Y %H:%M}. Félix Besançon</footer>
</body></html>"""


# ---------------------------------------------------------------- export
def exporter(res: Resultat, forcer: bool = False) -> Resultat:
    if not ctl.exportable(res.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(res.controles))
    m = res.essai.manifeste
    nom = m.get("nom", "essai")
    essai_etape4 = m.get("etape") == "essais"
    export = exports.creer("validations_essais" if essai_etape4 else "validations", nom, entrees={"essai": res.essai.id},
                           reglages={"seuils": res.seuils, "avec_parent": res.avec_parent})
    export.manifeste.update(
        description=f"Validation : {m.get('description', res.essai.dossier.name)}",
        verdict=res.verdict, empreinte_modele=m.get("empreinte_modele"),
        periode_utc=[res.debut.isoformat(), res.fin.isoformat()],
        sites={x.nom: dict(verdict=x.verdict, raisons=x.raisons, pistes=x.pistes, **{k: (None if not np.isfinite(v) else round(v, 4))
                                                                     for k, v in x.indicateurs.items() if k != "n"},
                           points=x.indicateurs["n"], pleines_mers=int((x.extrema.type == "PM").sum()) if len(x.extrema) else 0,
                           basses_mers=int((x.extrema.type == "BM").sum()) if len(x.extrema) else 0)
               for x in res.sites},
        fichiers={"rapport": exports.RAPPORT},
        controles=[c.en_dict() for c in res.controles], bilan_controles=ctl.bilan(res.controles))
    export.ecrire_manifeste()
    export.rapport.write_text(rapport_html(res), encoding="utf-8")
    res.dossier = export.dossier
    print(f"Export : {export.dossier}")
    if essai_etape4:
        alleger_essai(res.essai)
        print("Essai allégé : rapport, manifeste, fichier de calcul et journal gardés.")
    return res
