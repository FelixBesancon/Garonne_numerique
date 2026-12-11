"""
methodes.py : les méthodes d'export d'un même assemblage (ajout du 11/12/2026).

Une méthode combine deux choix :

Axe 1, la représentation
    bruts   les sondages d'origine, un point par mesure, jamais modifiés (ni moyenne, ni lissage)
    grille  des carrés (5 m par défaut), z = moyenne des sondages gardés dans le carré, sans interpolation

Axe 2, l'exclusion des levés secondaires (ordre de priorité : souilles > chenal > généraux)
    aucune          on garde tout
    priorite_carre  dans chaque carré, seule la famille prioritaire qui y a des sondages est gardée
                    (comportement historique de bathy_globale, identique à NOUVEAU_bathymetrie)
    emprise         tout point ou carré d'un levé secondaire situé dans l'emprise d'un levé prioritaire
                    est retiré (emprise : la zone couverte par le levé, trous entre ses lignes comblés)

Le nom d'une méthode est « <représentation>_<exclusion> », par exemple « grille_emprise ». Le lissage des
raccords entre levés est une option qui ne s'applique qu'aux méthodes « grille ».

Un export a **une seule représentation** (grille ou points bruts) et une ou plusieurs exclusions : une
seule exécution produit toutes les méthodes demandées ; la sélection des levés, les contrôles et les
rapports sont communs. Chaque méthode est écrite dans son sous-dossier de l'export :
    <export>/<methode>/<methode>.parquet et .xyz   (+ masquage.csv pour « emprise », frontieres.csv si lissage)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from garonne.fond import assemblage

REPRESENTATIONS = {"bruts": "Points bruts", "grille": "Grille"}
EXCLUSIONS = {"aucune": "aucune exclusion", "priorite_carre": "priorité par carré",
              "emprise": "emprise des levés prioritaires"}
METHODES = tuple(f"{r}_{e}" for r in REPRESENTATIONS for e in EXCLUSIONS)
DEFAUT = ("grille_priorite_carre",)

EXPLICATIONS = {
    "bruts_aucune": "tous les sondages des levés retenus, un point par mesure",
    "bruts_priorite_carre": "les sondages, sauf ceux d'une famille secondaire dans un carré où une famille "
                            "prioritaire a des sondages",
    "bruts_emprise": "les sondages, sauf ceux d'un levé secondaire dans l'emprise d'un levé prioritaire",
    "grille_aucune": "moyenne de tous les sondages du carré, toutes familles confondues",
    "grille_priorite_carre": "moyenne des sondages de la famille prioritaire du carré (historique, bathy_globale)",
    "grille_emprise": "comme la précédente, sans les carrés d'un levé secondaire dans l'emprise d'un levé prioritaire",
}


# Textes d'aide du formulaire (notebook 1), courts, au moment du choix
AIDES_REPRESENTATION = {
    "grille": "un carré de 5 m = la moyenne des sondages qu'il contient ; un carré sans sondage n'existe pas "
              "(pas d'interpolation). Le lissage des raccords entre levés est possible.",
    "bruts": "les sondages d'origine, un point par mesure, jamais modifiés (ni moyenne, ni lissage).",
}
LIBELLES_EXCLUSION = {"aucune": "Aucune : on garde tout", "priorite_carre": "Par carré",
                      "emprise": "Par emprise"}
AIDES_EXCLUSION = {
    "grille": {
        "aucune": "moyenne de tous les sondages du carré, toutes familles confondues.",
        "priorite_carre": "dans chaque carré, seule la famille prioritaire présente compte (souilles > chenal > "
                          "généraux) : la grille historique, par défaut.",
        "emprise": "comme « par carré », et en plus les carrés d'un levé secondaire situés dans toute l'emprise "
                   "d'un levé prioritaire (trous entre ses lignes compris) sont retirés : par exemple les "
                   "généraux intercalés entre les lignes du chenal.",
    },
    "bruts": {
        "aucune": "tous les sondages des levés retenus.",
        "priorite_carre": "on retire les sondages d'une famille secondaire là où leur carré de 5 m contient "
                          "aussi des sondages d'une famille prioritaire.",
        "emprise": "on retire les sondages d'un levé secondaire situés dans toute l'emprise d'un levé "
                   "prioritaire (trous entre ses lignes compris), par exemple les généraux entre les lignes du chenal.",
    },
}


def decomposer(methode: str) -> tuple[str, str]:
    representation, _, exclusion = methode.partition("_")
    return representation, exclusion


def libelle(methode: str) -> str:
    r, e = decomposer(methode)
    return f"{REPRESENTATIONS[r]}, {EXCLUSIONS[e]}"


def unite(methode: str) -> str:
    return "points" if decomposer(methode)[0] == "bruts" else "carrés"


def construire(representation: str, exclusions) -> list[str]:
    """Les méthodes d'une représentation et d'une ou plusieurs exclusions : ("grille", ["emprise"])."""
    if representation not in REPRESENTATIONS:
        raise ValueError(f"Représentation inconnue : {representation!r} (attendu : {', '.join(REPRESENTATIONS)})")
    return normaliser([f"{representation}_{e}" for e in ([exclusions] if isinstance(exclusions, str) else exclusions)])


def normaliser(methodes) -> list[str]:
    """Liste validée, sans doublon, dans l'ordre canonique de METHODES, d'une seule représentation."""
    if isinstance(methodes, str):
        methodes = [methodes]
    methodes = list(methodes or [])
    inconnues = [m for m in methodes if m not in METHODES]
    if inconnues:
        raise ValueError(f"Méthode(s) inconnue(s) : {', '.join(inconnues)} (attendu : {', '.join(METHODES)})")
    if not methodes:
        raise ValueError("Choisir au moins une méthode d'export.")
    representations = {decomposer(m)[0] for m in methodes}
    if len(representations) > 1:
        raise ValueError("Un export a une seule représentation : grille OU points bruts (faire deux exports).")
    return [m for m in METHODES if m in methodes]


def reference(methodes: list[str]) -> str:
    """La grille qui sert aux contrôles, aux rapports et à la carte : la première grille demandée,
    sinon grille_priorite_carre (calculée pour les contrôles, non exportée)."""
    grilles = [m for m in methodes if m.startswith("grille_")]
    return grilles[0] if grilles else "grille_priorite_carre"


# ---------------------------------------------------------------- calcul
@dataclass
class Methode:
    nom: str
    donnees: pd.DataFrame                     # points (bruts) ou carrés (grille)
    masquage: pd.DataFrame = field(default_factory=pd.DataFrame)    # bilan de l'exclusion par emprise
    frontieres: pd.DataFrame = field(default_factory=pd.DataFrame)  # bilan du lissage (grille)
    retires: int = 0                          # points ou carrés retirés par l'exclusion

    @property
    def representation(self) -> str:
        return decomposer(self.nom)[0]

    @property
    def exclusion(self) -> str:
        return decomposer(self.nom)[1]

    @property
    def lisse(self) -> bool:
        return "lisse" in self.donnees and bool(self.donnees["lisse"].any())

    def resume(self) -> dict:
        d = self.donnees
        return dict(libelle=libelle(self.nom), representation=self.representation, exclusion=self.exclusion,
                    lignes=int(len(d)), unite=unite(self.nom), retires=int(self.retires),
                    lissage=bool("lisse" in d), z_min=float(d["z"].min()) if len(d) else None,
                    z_max=float(d["z"].max()) if len(d) else None)


def _cellules(x, y, r):
    return np.floor(np.asarray(x) / r).astype(np.int64), np.floor(np.asarray(y) / r).astype(np.int64)


def points_priorite_carre(points: pd.DataFrame, resolution_m: float) -> tuple[pd.DataFrame, int]:
    """Les sondages de la famille prioritaire de leur carré (les autres sont retirés)."""
    ix, iy = _cellules(points["x"], points["y"], float(resolution_m))
    prio = points["famille"].map(assemblage.PRIORITE).to_numpy()
    cle = pd.Series(ix * 4_294_967_296 + iy)
    meilleure = pd.Series(prio).groupby(cle.to_numpy()).transform("min").to_numpy()
    garde = prio == meilleure
    return points[garde].reset_index(drop=True), int((~garde).sum())


def points_emprise(points: pd.DataFrame, comblement_m: float, resolution_m: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Les sondages sans ceux d'un levé secondaire situés dans l'emprise d'un levé prioritaire.

    Même emprise que masquer_emprises() : carrés couverts par le levé, fermés par un disque de rayon
    comblement_m. Pas de moyenne ni de lissage : un simple filtrage des points.
    Renvoie (points gardés, bilan par couple levé secondaire / levé prioritaire, en points).
    """
    r = float(resolution_m)
    vides = pd.DataFrame(columns=["famille", "zone_projet", "famille_prioritaire", "zone_prioritaire", "points_masques"])
    if points.empty:
        return points, vides
    pts = points.reset_index(drop=True)
    ix, iy = _cellules(pts["x"], pts["y"], r)
    prio = pts["famille"].map(assemblage.PRIORITE).to_numpy()
    zones = pts["zone_projet"].to_numpy()
    rayon = max(1, int(np.ceil(comblement_m / r)))
    disque = assemblage._disque(rayon)
    masque = np.zeros(len(pts), dtype=bool)
    par = np.full(len(pts), None, dtype=object)
    familles = pts["famille"].to_numpy()
    from scipy import ndimage
    for (rang, zone), lignes in pd.DataFrame({"p": prio, "z": zones}).groupby(["p", "z"], sort=True).indices.items():
        candidats = np.flatnonzero((prio > rang) & ~masque)
        if len(candidats) == 0:
            continue
        i0, i1 = ix[lignes].min() - rayon - 1, ix[lignes].max() + rayon + 2
        j0, j1 = iy[lignes].min() - rayon - 1, iy[lignes].max() + rayon + 2
        dans_cadre = candidats[(ix[candidats] >= i0) & (ix[candidats] < i1) & (iy[candidats] >= j0) & (iy[candidats] < j1)]
        if len(dans_cadre) == 0:
            continue
        couvert = np.zeros((i1 - i0, j1 - j0), dtype=bool)
        couvert[ix[lignes] - i0, iy[lignes] - j0] = True
        emprise = ndimage.binary_closing(couvert, structure=disque)
        dedans = dans_cadre[emprise[ix[dans_cadre] - i0, iy[dans_cadre] - j0]]
        masque[dedans] = True
        par[dedans] = f"{familles[lignes[0]]}\x1f{zone}"
    if not masque.any():
        return pts, vides
    m = pts.loc[masque, ["famille", "zone_projet"]].copy()
    m[["famille_prioritaire", "zone_prioritaire"]] = pd.Series(par[masque], index=m.index).str.split("\x1f", expand=True)
    bilan = (m.groupby(["famille", "zone_projet", "famille_prioritaire", "zone_prioritaire"])
             .size().rename("points_masques").reset_index().sort_values("points_masques", ascending=False))
    return pts[~masque].reset_index(drop=True), bilan.reset_index(drop=True)


def grille_sans_exclusion(points: pd.DataFrame, resolution_m: float) -> pd.DataFrame:
    """Moyenne de tous les sondages du carré, toutes familles confondues. famille / priorite / zone_projet :
    celles de la famille prioritaire présente (pour le lissage et les cartes)."""
    r = float(resolution_m)
    ix, iy = _cellules(points["x"], points["y"], r)
    d = pd.DataFrame({"ix": ix, "iy": iy, "z": points["z"].to_numpy(),
                      "priorite": points["famille"].map(assemblage.PRIORITE).to_numpy(),
                      "famille": points["famille"].to_numpy(), "zone_projet": points["zone_projet"].to_numpy()})
    moyenne = d.groupby(["ix", "iy"], sort=False).agg(z=("z", "mean"), nb_sondages=("z", "size"),
                                                       nb_familles=("priorite", "nunique")).reset_index()
    tete = d.sort_values(["priorite", "famille", "zone_projet"]).drop_duplicates(["ix", "iy"])[
        ["ix", "iy", "priorite", "famille", "zone_projet"]]
    g = moyenne.merge(tete, on=["ix", "iy"])
    g["x"] = g["ix"] * r + r / 2
    g["y"] = g["iy"] * r + r / 2
    return (g[["x", "y", "z", "priorite", "famille", "zone_projet", "nb_sondages", "nb_familles"]]
            .sort_values(["y", "x"], ascending=[False, True]).reset_index(drop=True))


def produire(points: pd.DataFrame, methodes: list[str], resolution_m: float, lisser: bool, bande_m: float,
             ecart_max_m: float, comblement_m: float, grille_prioritaire: pd.DataFrame | None = None) -> dict[str, Methode]:
    """Toutes les méthodes demandées (dict ordonné). grille_prioritaire : assembler(points), si déjà calculée."""
    r = float(resolution_m)
    sortie: dict[str, Methode] = {}
    base = grille_prioritaire

    def lissee(m: Methode) -> Methode:
        if lisser and len(m.donnees):
            m.donnees, m.frontieres = assemblage.lisser_transitions(m.donnees, bande_m=bande_m, ecart_max_m=ecart_max_m,
                                                                    resolution_m=r)
        return m

    for nom in methodes:
        if nom == "bruts_aucune":
            sortie[nom] = Methode(nom, points.reset_index(drop=True))
        elif nom == "bruts_priorite_carre":
            gardes, retires = points_priorite_carre(points, r)
            sortie[nom] = Methode(nom, gardes, retires=retires)
        elif nom == "bruts_emprise":
            gardes, bilan = points_emprise(points, comblement_m, r)
            sortie[nom] = Methode(nom, gardes, masquage=bilan, retires=len(points) - len(gardes))
        elif nom == "grille_aucune":
            sortie[nom] = lissee(Methode(nom, grille_sans_exclusion(points, r)))
        else:
            if base is None:
                base = assemblage.assembler(points, resolution_m=r)
            if nom == "grille_priorite_carre":
                sortie[nom] = lissee(Methode(nom, base.copy()))
            else:   # grille_emprise
                g, bilan = assemblage.masquer_emprises(base.copy(), comblement_m=comblement_m, resolution_m=r)
                sortie[nom] = lissee(Methode(nom, g, masquage=bilan, retires=len(base) - len(g)))
    return sortie


# ---------------------------------------------------------------- écriture
COLONNES_GRILLE = ("x", "y", "z", "priorite")


def ecrire(m: Methode, dossier: Path) -> dict[str, str]:
    """Écrit le sous-dossier d'une méthode ; renvoie les chemins relatifs au dossier de l'export."""
    sous = Path(dossier) / m.nom
    sous.mkdir(parents=True, exist_ok=True)
    if m.representation == "bruts":
        colonnes = [c for c in assemblage.COLONNES_SONDAGES if c in m.donnees]
    else:
        colonnes = list(COLONNES_GRILLE) + [c for c in ("nb_sondages", "nb_familles") if c in m.donnees]
    d = assemblage.DECIMALES
    sortie = m.donnees[colonnes].round({"x": d, "y": d, "z": d})
    sortie.to_parquet(sous / f"{m.nom}.parquet", index=False, compression="zstd")
    sortie[["x", "y", "z"]].to_csv(sous / f"{m.nom}.xyz", sep=" ", header=False, index=False)
    fichiers = {"parquet": f"{m.nom}/{m.nom}.parquet", "xyz": f"{m.nom}/{m.nom}.xyz"}
    if m.exclusion == "emprise":
        m.masquage.to_csv(sous / "masquage.csv", index=False)
        fichiers["masquage"] = f"{m.nom}/masquage.csv"
    if m.representation == "grille" and "lisse" in m.donnees:
        m.frontieres.to_csv(sous / "frontieres.csv", index=False)
        fichiers["frontieres"] = f"{m.nom}/frontieres.csv"
    return fichiers
