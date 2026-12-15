"""Recalage du modèle parent sur les marégraphes du SHOM.

Gironde XL est en avance sur la marée observée (de 15 min à Royan à près de 2 h à Bordeaux) et son
marnage est trop grand en amont de Pauillac (constats du 09/09/2026, 7 marégraphes). On corrige le
forçage au marégraphe le plus proche de la zone :

- **extrema** (par défaut ; méthode reprise du premier modèle local d'Ambès, « v3.1 ») : avance et écart de niveau mesurés
  **séparément aux pleines mers (PM) et aux basses mers (BM)**, en comparant les extrema du parent à
  ceux du SHOM. Le temps du parent est « déformé » pour que chaque PM et chaque BM tombe à l'heure
  observée, et les niveaux sont recalés demi-marée par demi-marée (la correction passe progressivement
  de celle de la PM à celle de la BM) ;
- **global** : une seule avance (moyenne des PM et des BM) et une correction linéaire des niveaux
  (marnage et niveau moyen), ajustée sur les mêmes extrema ;
- **aucun** : le parent tel quel.

Les écarts sont mesurés sur les heures fiables de la simulation du parent où le SHOM a des
observations. Pour une période sans observation (prévision), on peut saisir les écarts à la main
(par exemple ceux mesurés sur une période récente).

Conventions : temps en UTC, niveaux en m IGN69 (le SHOM, en m ZH, est converti avec l'écart du
marégraphe).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator
from scipy.signal import find_peaks

from garonne.references.maregraphes import MAREGRAPHES

MODES = {"extrema": "Pleines et basses mers séparées",
         "global": "Global : une avance, marnage et niveau moyen", "aucun": "Aucun : Gironde XL tel quel"}
PAIRES_MIN = 2           # au moins 2 PM et 2 BM appariées pour estimer les écarts
FORME_S = np.linspace(0, 1, 25)   # instants normalisés d'une demi-marée (0 : un extremum, 1 : le suivant)
DEFORMATION_MAX = 1.3    # compression (ou étirement) du temps tolérée entre une basse mer et la mi-marée voisine
TOLERANCE_PAIRE_MIN = 30  # un extremum du parent reprend la cote de sa paire SHOM (même heure à 30 min près)
TOLERANCE_H = 4.0        # un extremum SHOM est apparié au plus proche extremum du parent de même type

# Valeurs mesurées au Marquis le 09/09/2026 (5 PM et 5 BM), proposées quand le SHOM manque
ECARTS_REFERENCE = {"Le Marquis": dict(avance_PM=103.6, avance_BM=140.8, dz_PM=0.58, dz_BM=-1.04,
                                       source="mesurés au Marquis du 09 au 11/09/2026")}


def maregraphe_proche(x: float, y: float) -> str:
    return min(MAREGRAPHES, key=lambda n: np.hypot(MAREGRAPHES[n]["xy"][0] - x, MAREGRAPHES[n]["xy"][1] - y))


def zh_vers_ign69(serie_zh: pd.Series, site: str) -> pd.Series:
    return serie_zh - MAREGRAPHES[site]["dzhref"]


def lisser_minute(serie: pd.Series) -> pd.Series:
    """Série horaire -> série à la minute (interpolation PCHIP, sans dépasser les bornes)."""
    s = serie.dropna()
    t = pd.date_range(s.index[0], s.index[-1], freq="1min")
    x = (s.index - s.index[0]).total_seconds().to_numpy()
    xt = (t - s.index[0]).total_seconds().to_numpy()
    return pd.Series(PchipInterpolator(x, s.to_numpy())(xt), index=t)


def extrema(serie: pd.Series, pas_min: float = 1.0) -> pd.DataFrame:
    """Pleines (PM) et basses (BM) mers d'une série régulière, affinées par une parabole sur 3 points."""
    s = serie.dropna()
    v = s.rolling(max(1, int(30 / pas_min)) | 1, center=True, min_periods=1).mean().to_numpy()
    lignes = []
    for signe, type_ in ((1, "PM"), (-1, "BM")):
        idx, _ = find_peaks(signe * v, distance=max(1, int(4 * 60 / pas_min)), prominence=0.5)
        for i in idx:
            if 0 < i < len(v) - 1:
                a, b, c = v[i - 1], v[i], v[i + 1]
                den = a - 2 * b + c
                d = 0.5 * (a - c) / den if den != 0 else 0.0
                lignes.append(dict(type=type_, heure=s.index[i] + pd.Timedelta(minutes=d * pas_min),
                                   niveau=float(b - 0.25 * (a - c) * d)))
    if not lignes:
        return pd.DataFrame(columns=["type", "heure", "niveau"])
    return pd.DataFrame(lignes).sort_values("heure").reset_index(drop=True)


def passage(serie: pd.Series, debut, fin, niveau: float):
    """Heure où une série à la minute franchit un niveau entre deux instants (interpolée), ou None."""
    s = serie[(serie.index >= debut) & (serie.index <= fin)]
    if len(s) < 2:
        return None
    v = s.to_numpy() - niveau
    i = np.where(np.sign(v[:-1]) != np.sign(v[1:]))[0]
    if not len(i):
        return None
    i = i[len(i) // 2]
    return s.index[i] + (s.index[i + 1] - s.index[i]) * float(v[i] / (v[i] - v[i + 1]))


def mi_marees(zp: pd.Series, obs: pd.Series, paires: pd.DataFrame) -> pd.DataFrame:
    """Passages à mi-marée (montée et descente) du parent et du SHOM, entre deux extrema appariés successifs.
    À mi-marée, le niveau varie vite : l'heure de passage se lit à la minute, bien mieux qu'aux étales."""
    colonnes = ["sens", "heure_parent", "heure_SHOM", "avance_min"]
    p = paires.sort_values("heure_parent").reset_index(drop=True)
    lignes = []
    for i in range(len(p) - 1):
        a, b = p.iloc[i], p.iloc[i + 1]
        if a.type == b.type or b.heure_parent - a.heure_parent > pd.Timedelta(hours=9):
            continue
        tp = passage(zp, a.heure_parent, b.heure_parent, 0.5 * (a.niveau_parent + b.niveau_parent))
        to = passage(obs, a.heure_SHOM, b.heure_SHOM, 0.5 * (a.niveau_SHOM + b.niveau_SHOM))
        if tp is not None and to is not None:
            lignes.append(dict(sens="montée" if b.type == "PM" else "descente", heure_parent=tp, heure_SHOM=to,
                               avance_min=(to - tp).total_seconds() / 60))
    return pd.DataFrame(lignes, columns=colonnes)


def apparier(ext_parent: pd.DataFrame, ext_obs: pd.DataFrame, tolerance_h: float = TOLERANCE_H) -> pd.DataFrame:
    """Chaque extremum du parent avec l'extremum observé de même type le plus proche (dans la tolérance)."""
    colonnes = ["type", "heure_parent", "heure_SHOM", "niveau_parent", "niveau_SHOM", "avance_min", "ecart_niveau_m"]
    lignes = []
    for _, m in ext_parent.iterrows():
        cand = ext_obs[ext_obs.type == m.type]
        if not len(cand):
            continue
        o = cand.iloc[int((cand.heure - m.heure).abs().argmin())]
        if abs(o.heure - m.heure) <= pd.Timedelta(hours=tolerance_h):
            lignes.append(dict(type=m.type, heure_parent=m.heure, heure_SHOM=o.heure, niveau_parent=m.niveau,
                               niveau_SHOM=o.niveau, avance_min=(o.heure - m.heure).total_seconds() / 60,
                               ecart_niveau_m=m.niveau - o.niveau))
    return pd.DataFrame(lignes, columns=colonnes)


@dataclass
class Recalage:
    mode: str = "extrema"
    maregraphe: str = "Le Marquis"
    avance_PM: float = 0.0        # minutes : le SHOM est en retard sur le parent de cette durée
    avance_BM: float = 0.0
    dz_PM: float = 0.0            # m : parent - SHOM aux pleines mers
    dz_BM: float = 0.0
    avance_montee: float | None = None    # minutes, à mi-marée (montée) ; None : repères aux seuls extrema
    avance_descente: float | None = None
    forme_montee: list | None = None      # correction de forme (fraction du marnage) aux instants FORME_S de la montée
    forme_descente: list | None = None
    a: float = 1.0                # mode global : niveau SHOM = a × niveau parent + b
    b: float = 0.0
    source: str = ""
    paires: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)
    mi_marees: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)

    def en_dict(self) -> dict:
        d = asdict(self)
        d.pop("paires")
        d.pop("mi_marees")
        d["nb_PM"] = int((self.paires.type == "PM").sum()) if len(self.paires) else 0
        d["nb_BM"] = int((self.paires.type == "BM").sum()) if len(self.paires) else 0
        return d

    @property
    def avance_moyenne(self) -> float:
        return 0.5 * (self.avance_PM + self.avance_BM)


def estimer(z_parent: pd.Series, z_shom_ign69: pd.Series, mode: str, maregraphe: str, debut_fiable,
            forme: bool = True) -> Recalage:
    """Mesure les écarts parent - SHOM sur la période commune (heures fiables du parent).
    forme : mesurer aussi la correction de forme de la cote (mode « extrema »)."""
    if mode not in MODES:
        raise ValueError(f"Mode de recalage inconnu : {mode!r} (attendu : {', '.join(MODES)})")
    if mode == "aucun":
        return Recalage("aucun", maregraphe, source="aucun recalage")
    zp = lisser_minute(z_parent[z_parent.index >= pd.Timestamp(debut_fiable)])
    obs = z_shom_ign69.dropna()
    obs = obs[(obs.index >= zp.index[0] - pd.Timedelta(hours=3)) & (obs.index <= zp.index[-1] + pd.Timedelta(hours=3))]
    if len(obs) < 600:
        raise ValueError(f"Pas assez d'observations SHOM à {maregraphe} pendant la simulation du parent")
    obs = obs.resample("1min").mean().interpolate(limit=10)
    paires = apparier(extrema(zp), extrema(obs))
    nb_pm, nb_bm = int((paires.type == "PM").sum()), int((paires.type == "BM").sum())
    if nb_pm < PAIRES_MIN or nb_bm < PAIRES_MIN:
        raise ValueError(f"Trop peu d'extrema appariés à {maregraphe} ({nb_pm} PM, {nb_bm} BM ; il en faut {PAIRES_MIN})")
    pm, bm = paires[paires.type == "PM"], paires[paires.type == "BM"]
    a, b = np.polyfit(paires.niveau_parent, paires.niveau_SHOM, 1)
    source = (f"{maregraphe}, {len(paires)} extrema appariés du {paires.heure_SHOM.min():%d/%m %H:%M} "
              f"au {paires.heure_SHOM.max():%d/%m %H:%M} UTC")
    mi = mi_marees(zp, obs, paires)
    montee, descente = mi[mi.sens == "montée"], mi[mi.sens == "descente"]
    avance_montee = float(montee.avance_min.mean()) if len(montee) >= PAIRES_MIN else None
    avance_descente = float(descente.avance_min.mean()) if len(descente) >= PAIRES_MIN else None
    rec = Recalage(mode, maregraphe, avance_PM=float(pm.avance_min.mean()), avance_BM=float(bm.avance_min.mean()),
                   dz_PM=float(pm.ecart_niveau_m.mean()), dz_BM=float(bm.ecart_niveau_m.mean()),
                   avance_montee=avance_montee, avance_descente=avance_descente, a=float(a), b=float(b),
                   source=source, paires=paires, mi_marees=mi)
    if mode == "extrema" and forme:
        rec.forme_montee, rec.forme_descente = mesurer_forme(z_parent, obs, rec)
    return rec


def mesurer_forme(z_parent: pd.Series, obs: pd.Series, rec: Recalage):
    """Correction de forme : sur chaque demi-marée recalée couverte par le SHOM (entre deux extrema recalés,
    à l'heure de l'horloge des niveaux), écart entre la cote observée et la cote recalée, en fraction
    du marnage, aux instants FORME_S. Moyenne pour la montée et pour la descente, lissée et raccordée aux extrema
    (_regulariser). Corrige ensuite la cote imposée : descente qui ralentit, basse mer tardive, remontée brusque,
    que Gironde XL (sorties horaires, maillage grossier) arrondit."""
    zp = lisser_minute(z_parent)
    origine = pd.Timestamp("2000-01-01", tz="UTC")             # secondes depuis une origine commune (quelle que
    t_s = lambda idx: (pd.DatetimeIndex(idx).tz_convert("UTC") - origine).total_seconds().to_numpy()  # l'unité)
    grille = pd.date_range(obs.index[0].ceil("10min"), obs.index[-1].floor("10min"), freq="10min")
    ext = deformer(z_parent, rec, grille).extrema_reels.sort_values("heure_niveau").reset_index(drop=True)
    ext = ext.assign(heure_reelle=ext.heure_niveau)            # demi-marées de l'horloge des niveaux
    ecarts = {"montée": [], "descente": []}
    for i in range(len(ext) - 1):
        a, b = ext.iloc[i], ext.iloc[i + 1]
        if a.type == b.type or b.heure_reelle - a.heure_reelle > pd.Timedelta(hours=9):
            continue
        if a.heure_reelle < obs.index[0] or b.heure_reelle > obs.index[-1]:
            continue
        g = pd.DatetimeIndex(a.heure_reelle + (b.heure_reelle - a.heure_reelle) * FORME_S)
        observe = np.interp(t_s(g), t_s(obs.index), obs.to_numpy())
        d = deformer(z_parent, rec, g)
        recale = np.interp(t_s(d.t_parent), t_s(zp.index), zp.to_numpy()) + d.delta
        bas, haut = a.niveau_vise, b.niveau_vise
        ecarts["montée" if haut > bas else "descente"].append((observe - recale) / (haut - bas))
    if len(ecarts["montée"]) < PAIRES_MIN or len(ecarts["descente"]) < PAIRES_MIN:
        return None, None
    return _regulariser(np.mean(ecarts["montée"], axis=0), np.mean(ecarts["descente"], axis=0))


def _regulariser(montee: np.ndarray, descente: np.ndarray):
    """Lissage léger (moyenne glissante sur 3 instants), puis correction nulle aux pleines et basses mers : leurs
    cotes (et leurs heures, sur l'horloge des niveaux) viennent déjà du SHOM, marée par marée ; la forme ne corrige
    que l'entre-deux. La cote imposée reste continue d'une demi-marée à la suivante."""
    lisser = lambda x: np.concatenate([x[:1], np.convolve(x, np.ones(3) / 3, mode="valid"), x[-1:]])
    m, d = lisser(np.asarray(montee, float)), lisser(np.asarray(descente, float))
    m = m - np.interp(FORME_S, [0, 1], [m[0], m[-1]])
    d = d - np.interp(FORME_S, [0, 1], [d[0], d[-1]])
    return [float(x) for x in m], [float(x) for x in d]


@dataclass
class Deformation:
    """Passage du temps réel au temps du parent, et correction des niveaux, aux instants tau."""
    tau: pd.DatetimeIndex          # instants réels (UTC)
    t_parent: pd.DatetimeIndex     # instants du parent à lire
    delta: np.ndarray              # correction à ajouter à la surface libre du parent (m)
    ratio: np.ndarray              # rapport de marnage (recalé / parent) de la demi-marée
    dt_parent: np.ndarray          # d(temps parent) / d(temps réel)
    extrema_reels: pd.DataFrame    # PM et BM recalées au marégraphe (heure réelle, niveau visé)


def _horloge(tau_h, te, lag, mi):
    """Heure du parent (h) pour chaque heure réelle tau_h : repères aux extrema (te + lag) et aux mi-marées."""
    tr = te + lag
    noeuds_p, noeuds_r = te, tr
    if mi:
        p_ = np.concatenate([te, [v[0] for v in mi.values()]])
        r_ = np.concatenate([tr, [v[0] + v[1] for v in mi.values()]])
        ordre = np.argsort(p_)
        if np.all(np.diff(r_[ordre]) > 0):                     # la déformation doit rester croissante
            noeuds_p, noeuds_r = p_[ordre], r_[ordre]
    t_h = np.interp(tau_h, noeuds_r, noeuds_p, left=np.nan, right=np.nan)
    t_h = np.where(tau_h < tr[0], tau_h - lag[0], t_h)       # hors des extrema : décalage du plus proche
    t_h = np.where(tau_h > tr[-1], tau_h - lag[-1], t_h)
    return t_h, tr


def _paire(heure, typ, paires: pd.DataFrame, colonne: str = "heure_parent", col_type: str = "type"):
    """Ligne de `paires` appariée à cet extremum (ou passage) du parent : même type, à TOLERANCE_PAIRE_MIN près."""
    if paires is None or not len(paires):
        return None
    ecart = np.abs((pd.DatetimeIndex(paires[colonne]) - heure).total_seconds()) / 60
    j = int(np.argmin(ecart))
    return paires.iloc[j] if ecart[j] <= TOLERANCE_PAIRE_MIN and paires[col_type].iloc[j] == typ else None


def _cotes_par_maree(ext: pd.DataFrame, paires: pd.DataFrame, Ze: np.ndarray) -> np.ndarray:
    """Cote de chaque pleine et basse mer, marée par marée, là où le SHOM l'a observée ; ailleurs (prévision,
    bords de période), la cote moyenne recalée."""
    Ze = Ze.copy()
    for k, (heure, typ) in enumerate(zip(ext.heure, ext.type)):
        p = _paire(heure, typ, paires)
        if p is not None:
            Ze[k] = p.niveau_SHOM
    return Ze


def deformer(z_parent: pd.Series, rec: Recalage, tau: pd.DatetimeIndex) -> Deformation:
    """Construit la déformation du temps et la correction de niveau (série du parent au marégraphe)."""
    zp = lisser_minute(z_parent)
    ext = extrema(zp)
    t0 = zp.index[0]
    h = lambda idx: (pd.DatetimeIndex(idx) - t0).total_seconds().to_numpy() / 3600
    tau_h = h(tau)
    if rec.mode == "aucun" or len(ext) < 2:
        return Deformation(tau, pd.DatetimeIndex(tau), np.zeros(len(tau)), np.ones(len(tau)),
                           np.ones(len(tau)), ext.assign(heure_reelle=ext.heure, niveau_vise=ext.niveau))
    te, ze, types = h(ext.heure), ext.niveau.to_numpy(), ext.type.to_numpy()
    if rec.mode == "extrema":
        lag = np.where(types == "PM", rec.avance_PM, rec.avance_BM) / 60
        Ze = ze - np.where(types == "PM", rec.dz_PM, rec.dz_BM)
        Ze = _cotes_par_maree(ext, rec.paires, Ze)
    else:
        lag = np.full(len(te), rec.avance_moyenne / 60)
        Ze = rec.a * ze + rec.b

    # Deux horloges. Celle des NIVEAUX suit toutes les heures observées (pleines et basses mers, mi-marées) : la
    # cote imposée a la forme et le calendrier du SHOM, basse mer tardive comprise. Celle des COURANTS (débits,
    # vitesses, lus dans Gironde XL) est la même, sauf aux basses mers longues et plates dont l'heure comprimerait
    # la montée (vitesses gonflées) : là, elle suit les mi-marées voisines. Les deux ne diffèrent qu'autour de
    # ces basses mers ; dans un estuaire, renverse du courant et basse mer ne coïncident d'ailleurs pas.
    mi = {}                                                   # mi[k] : (heure parent, avance) du passage k → k+1
    if rec.mode == "extrema" and rec.avance_montee is not None and rec.avance_descente is not None:
        for k in range(len(te) - 1):
            t = passage(zp, ext.heure.iloc[k], ext.heure.iloc[k + 1], 0.5 * (ze[k] + ze[k + 1]))
            if t is not None:
                avance = rec.avance_montee if ze[k + 1] > ze[k] else rec.avance_descente
                mi[k] = (h([t])[0], avance / 60)
    lag_c = lag.copy()
    for j in range(len(te)):
        voisins = [mi[k] for k in (j - 1, j) if k in mi]
        if types[j] != "BM" or not voisins:
            continue
        rapports = [abs(te[j] - tm) / max(abs((te[j] + lag[j]) - (tm + am)), 1e-6) for tm, am in voisins]
        if max(max(rapports), 1 / min(rapports)) > DEFORMATION_MAX:
            lag_c[j] = np.mean([am for _, am in voisins])
    t_c, tr_c = _horloge(tau_h, te, lag_c, mi)                 # courants
    # Niveaux : là où le SHOM a observé, chaque pleine mer, basse mer et passage à mi-marée prend SON heure
    # observée (le SHOM mesure à la minute : ses basses mers, même pointues, sont nettes) ; ailleurs, la moyenne.
    lag_n, mi_n = lag.copy(), dict(mi)
    if rec.mode == "extrema":
        for k, (heure, typ) in enumerate(zip(ext.heure, ext.type)):
            p = _paire(heure, typ, rec.paires)
            if p is not None:
                lag_n[k] = h([p.heure_SHOM])[0] - te[k]
        for k, (tm, avance) in mi.items():
            sens = "montée" if ze[k + 1] > ze[k] else "descente"
            p = _paire(t0 + pd.Timedelta(hours=tm), sens, rec.mi_marees, col_type="sens")
            if p is not None:
                mi_n[k] = (tm, h([p.heure_SHOM])[0] - tm)
    t_n, tr_n = _horloge(tau_h, te, lag_n, mi_n)               # niveaux
    dt = np.gradient(t_c, tau_h) if len(tau_h) > 1 else np.ones(1)
    interp = PchipInterpolator(h(zp.index), zp.to_numpy(), extrapolate=True)
    z_c, z_n = interp(t_c), interp(t_n)
    # cote visée, sur l'horloge des niveaux
    k = np.clip(np.searchsorted(te, t_n) - 1, 0, len(te) - 2)
    f = np.clip((z_n - ze[k]) / np.where(ze[k + 1] != ze[k], ze[k + 1] - ze[k], 1), 0, 1)
    vise = Ze[k] + f * (Ze[k + 1] - Ze[k])
    if rec.mode == "extrema" and rec.forme_montee is not None and rec.forme_descente is not None:
        # Correction de forme, sur les demi-marées de l'horloge des niveaux (cote seulement)
        j = np.searchsorted(tr_n, tau_h) - 1
        dedans = (j >= 0) & (j < len(tr_n) - 1)
        j = np.clip(j, 0, len(tr_n) - 2)
        s_ = (tau_h - tr_n[j]) / (tr_n[j + 1] - tr_n[j])
        monte = Ze[j + 1] > Ze[j]
        frac = np.where(monte, np.interp(s_, FORME_S, rec.forme_montee), np.interp(s_, FORME_S, rec.forme_descente))
        vise = vise + np.where(dedans, frac * (Ze[j + 1] - Ze[j]), 0.0)
    # rapport des marnages, sur l'horloge des courants (il règle les débits)
    kc = np.clip(np.searchsorted(te, t_c) - 1, 0, len(te) - 2)
    ratio = (Ze[kc + 1] - Ze[kc]) / np.where(ze[kc + 1] != ze[kc], ze[kc + 1] - ze[kc], 1)
    reels = ext.assign(heure_reelle=t0 + pd.to_timedelta(tr_c, unit="h"),
                       heure_niveau=t0 + pd.to_timedelta(tr_n, unit="h"), niveau_vise=Ze)
    # La cote imposée est celle de Gironde XL lue sur l'horloge des courants, plus delta : elle vaut bien « vise ».
    t_h, z_t = t_c, z_c
    return Deformation(tau, t0 + pd.to_timedelta(t_h, unit="h"), vise - z_t, ratio, dt, reels)
