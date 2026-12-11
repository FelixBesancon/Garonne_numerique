"""Finesse du maillage : préréglages, taille cible en tout point, estimation du nombre de nœuds et du coût.

La taille cible (longueur d'arête visée) dépend de la famille du fond le plus proche :

| Famille | Standard | Pourquoi |
|---|---|---|
| souilles et quais | 5 m | la souille fait 50 à 60 m de large : une dizaine de mailles en travers |
| chenal | 15 m | |
| généraux et bancs | 30 m | |
| rives et zones non sondées | 50 m | |

Entre deux familles, la taille grandit progressivement : la **progressivité** (1,2 par défaut) est le
rapport maximal entre deux mailles voisines. En pratique, la taille cible en un point vaut

    min(taille des rives, min sur les familles (taille de la famille + (progressivité - 1) × distance))

Le nombre de couches verticales (9 par défaut, comme Gironde XL) ne change pas le maillage horizontal,
mais entre dans le coût de calcul.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.spatial import cKDTree

FAMILLES = ("souilles", "chenal", "generaux")
PRIORITE_FAMILLE = {0: "souilles", 1: "chenal", 2: "generaux"}   # colonne priorite du fond (étape 1)

# Référence de coût : essai Ambès sur le hub (25 694 nœuds, 9 couches, 6 480 pas de 5 s : 20 min, 4 cœurs)
REF_NOEUDS, REF_COUCHES, REF_PAS, REF_MINUTES = 25_694, 9, 6_480, 20.0
FACTEUR_NOEUDS = 1.15          # nœuds ≈ 1,15 × surface / taille² (triangles équilatéraux, théorie)
# Avec la taille cible intégrée sur le domaine, le maillage réel a environ 1,7 fois plus de nœuds que la
# théorie (tolérance de raffinement, bords, angles minimaux) : facteur calé sur la zone d'Ambès, trois
# préréglages, le 10/12/2026 (écart de -6 % à +4 %).
FACTEUR_NOEUDS_CHAMP = 2.0
SEUIL_NOEUDS_ALERTE = 150_000
TAILLE_MIN_UTILE_M = 5.0       # sous 5 m, le fond (grille de 5 m) n'apporte plus d'information


@dataclass
class Finesse:
    souilles: float = 5.0
    chenal: float = 15.0
    generaux: float = 30.0
    rives: float = 50.0
    progressivite: float = 1.2
    couches: int = 9

    def taille(self, famille: str) -> float:
        return getattr(self, famille)

    @property
    def taille_min(self) -> float:
        return min(self.souilles, self.chenal, self.generaux, self.rives)

    def en_dict(self) -> dict:
        return asdict(self)


PREREGLAGES = {
    "economique": Finesse(10.0, 25.0, 50.0, 80.0, 1.3, 7),
    "standard": Finesse(),
    "fin": Finesse(3.0, 10.0, 20.0, 30.0, 1.15, 12),        # 12 couches verticales (11/12/2026)
}
LIBELLES_PREREGLAGES = {"economique": "Économique", "standard": "Standard (modèle Ambès v3.1)",
                        "fin": "Fin", "expert": "Expert (réglages libres)"}


def prereglage(nom: str) -> Finesse:
    if nom not in PREREGLAGES:
        raise ValueError(f"Préréglage inconnu : {nom!r} (attendu : {', '.join(PREREGLAGES)})")
    return replace(PREREGLAGES[nom])


class ChampTaille:
    """Taille cible en tout point, à partir des carrés du fond rangés par famille."""

    def __init__(self, fond_xy: np.ndarray, fond_famille: np.ndarray, finesse: Finesse, loin=None):
        """loin(x, y) : taille loin de tout sondage, si elle varie (domaine complet : celle de Gironde XL,
        jamais plus fine que finesse.rives) ; par défaut finesse.rives partout."""
        self.finesse = finesse
        self.loin = loin
        self.arbres = {f: cKDTree(fond_xy[fond_famille == f]) for f in FAMILLES if (fond_famille == f).any()}

    def __call__(self, x, y) -> np.ndarray:
        pts = np.c_[np.ravel(x), np.ravel(y)]
        f = self.finesse
        pente = f.progressivite - 1.0
        h = (np.full(len(pts), f.rives, dtype=float) if self.loin is None
             else np.maximum(f.rives, self.loin(pts[:, 0], pts[:, 1])))
        borne = float(h.max()) if len(h) else f.rives
        for famille, arbre in self.arbres.items():
            d, _ = arbre.query(pts, distance_upper_bound=(borne - f.taille(famille)) / max(pente, 1e-6) + 1)
            d = np.where(np.isfinite(d), d, np.inf)
            h = np.minimum(h, f.taille(famille) + pente * d)
        return h


def pas_de_temps(finesse: Finesse) -> float:
    """Pas de temps proposé (s) : environ 1 s par mètre de la plus petite maille, entre 2 et 10 s.

    Le modèle Ambès v3.1 tourne à 5 s avec des mailles de 5 m.
    """
    return float(np.clip(round(finesse.taille_min), 2, 10))


def minutes_calcul(noeuds: int, couches: int, pas: int) -> float:
    """Durée estimée sur 4 cœurs du hub, proportionnelle à nœuds × couches × pas de temps."""
    return REF_MINUTES * (noeuds / REF_NOEUDS) * (couches / REF_COUCHES) * (pas / REF_PAS)


@dataclass
class Estimation:
    noeuds: int
    surfaces_m2: dict
    pas_de_temps_s: float
    pas_48h: int
    minutes_48h: float

    def texte(self) -> str:
        nb = f"{self.noeuds:,}".replace(",", " ")
        return (f"environ {nb} nœuds, pas de temps {self.pas_de_temps_s:g} s, "
                f"calcul de 48 h : environ {self.minutes_48h:.0f} min sur 4 cœurs du hub")


def estimer(surfaces_m2: dict, finesse: Finesse, facteur: float = FACTEUR_NOEUDS) -> Estimation:
    """Estimation par famille : nœuds ≈ facteur × surface / taille², somme sur les familles.

    surfaces_m2 : surface du domaine par famille de fond ({'souilles': …, 'rives': …}), la surface non
    sondée comptant comme « rives ». Méthode rapide mais grossière (elle ignore les transitions entre
    familles) : le notebook utilise plutôt estimer_champ().
    """
    noeuds = int(sum(facteur * s / finesse.taille(f) ** 2 for f, s in surfaces_m2.items()))
    return _estimation(noeuds, surfaces_m2, finesse)


def estimer_champ(points_xy: np.ndarray, aire_point_m2: float, champ: "ChampTaille", surfaces_m2: dict | None = None,
                  facteur: float = FACTEUR_NOEUDS_CHAMP) -> Estimation:
    """Estimation à partir de la taille cible en des points répartis sur le domaine (grille régulière) :
    nœuds ≈ facteur × somme(aire de la maille de grille / taille cible²). Tient compte des transitions."""
    h = champ(points_xy[:, 0], points_xy[:, 1])
    noeuds = int(facteur * np.sum(aire_point_m2 / h ** 2))
    return _estimation(noeuds, surfaces_m2 or {}, champ.finesse)


def _estimation(noeuds: int, surfaces_m2: dict, finesse: Finesse) -> Estimation:
    dt = pas_de_temps(finesse)
    pas = int(round(48 * 3600 / dt))
    return Estimation(noeuds, surfaces_m2, dt, pas, minutes_calcul(noeuds, finesse.couches, pas))
