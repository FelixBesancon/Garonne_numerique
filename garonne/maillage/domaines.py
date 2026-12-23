"""Zones à mailler : repère le long du fleuve, zone d'intérêt, découpe du domaine dans le fleuve.

Une zone est décrite par un repère local :

- un **centre** (Lambert-93) ;
- un **cap** : direction de l'axe du fleuve **vers l'aval**, en degrés depuis le nord Lambert ;
- une **zone d'intérêt** [s_min ; s_max] le long de cet axe (mètres depuis le centre, s positif vers
  l'aval), par exemple l'étendue des postes à étudier ;
- une **marge** : distance entre la zone d'intérêt et les sections ouvertes, pour que les conditions
  imposées aux limites n'influencent pas la zone étudiée (500 m par défaut, comme le modèle Ambès v3.1).

Les sections ouvertes sont les droites s = s_min - marge (section **amont**) et s = s_max + marge
(section **aval**), coupées entre les rives. Les rives viennent du contour du modèle parent (Gironde XL) :
le domaine est la partie du fleuve comprise entre les deux sections, îles comprises.

Zone « complète » (type "complet", 11/12/2026) : tout le domaine de Gironde XL, avec ses propres
frontières ouvertes (la mer, la Garonne, la Dordogne), lues dans son fichier de conditions aux limites
(girgc93.cli, à côté de la géométrie). Le centre et le cap ne servent alors qu'au repère des figures.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import polygonize, unary_union

from garonne import config

FICHIER_DOMAINES = config.RACINE_PROJET / "referentiels" / "domaines.json"
LARGEUR_BANDE_M = 20_000.0      # demi-largeur de la bande de découpe en travers du fleuve


@dataclass
class Zone:
    id: str
    nom: str
    centre_x: float
    centre_y: float
    cap_aval_deg: float
    s_min: float
    s_max: float
    marge_m: float = 500.0
    source: str = ""
    type: str = "troncon"           # "troncon" (entre deux sections) ou "complet" (tout Gironde XL)

    @property
    def complet(self) -> bool:
        return self.type == "complet"

    # ---------------------------------------------------------------- repère local
    @property
    def centre(self) -> np.ndarray:
        return np.array([self.centre_x, self.centre_y])

    @property
    def axe_s(self) -> np.ndarray:
        """Vecteur unitaire le long du fleuve, vers l'aval."""
        c = np.radians(self.cap_aval_deg)
        return np.array([np.sin(c), np.cos(c)])

    @property
    def axe_d(self) -> np.ndarray:
        """Vecteur unitaire en travers (à droite de l'axe en regardant vers l'aval)."""
        es = self.axe_s
        return np.array([es[1], -es[0]])

    def vers_sd(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        p = np.c_[np.ravel(x), np.ravel(y)] - self.centre
        return p @ self.axe_s, p @ self.axe_d

    def vers_xy(self, s, d) -> tuple[np.ndarray, np.ndarray]:
        p = self.centre + np.outer(np.ravel(s), self.axe_s) + np.outer(np.ravel(d), self.axe_d)
        return p[:, 0], p[:, 1]

    @property
    def s_amont(self) -> float:
        return self.s_min - self.marge_m

    @property
    def s_aval(self) -> float:
        return self.s_max + self.marge_m

    def en_dict(self) -> dict:
        return asdict(self)

    def bande(self, s0: float, s1: float, largeur: float = LARGEUR_BANDE_M) -> Polygon:
        """Rectangle s0 <= s <= s1, |d| <= largeur, en Lambert-93."""
        x, y = self.vers_xy([s0, s1, s1, s0], [-largeur, -largeur, largeur, largeur])
        return Polygon(np.c_[x, y])


def lire_zones(fichier: Path = FICHIER_DOMAINES) -> dict[str, Zone]:
    """Les zones de la bibliothèque (referentiels/domaines.json)."""
    donnees = json.loads(Path(fichier).read_text(encoding="utf-8"))["zones"]
    return {z["id"]: Zone(**z) for z in donnees}


# ---------------------------------------------------------------- contour du fleuve
def contour_eau(x, y, ikle) -> Polygon | MultiPolygon:
    """Contour de la zone en eau d'un maillage (rives et îles) : arêtes de bord, mises en polygones."""
    ikle = np.asarray(ikle)[:, :3]
    aretes = np.sort(np.concatenate([ikle[:, [0, 1]], ikle[:, [1, 2]], ikle[:, [2, 0]]]), axis=1)
    uniques, nombre = np.unique(aretes, axis=0, return_counts=True)
    bord = uniques[nombre == 1]
    lignes = [LineString([(x[a], y[a]), (x[b], y[b])]) for a, b in bord]
    faces = list(polygonize(lignes))
    if not faces:
        raise ValueError("Impossible de reconstituer le contour du maillage parent")
    # Les arêtes de bord découpent le plan en faces : on garde celles qui sont couvertes par des
    # triangles (l'eau), pas les îles (trous du maillage).
    from matplotlib.tri import Triangulation
    cherche = Triangulation(x, y, ikle).get_trifinder()
    points = np.array([f.representative_point().coords[0] for f in faces])
    eau = [f for f, t in zip(faces, cherche(points[:, 0], points[:, 1])) if t >= 0]
    return unary_union(eau)


@lru_cache(maxsize=2)
def contour_parent(chemin: str) -> Polygon | MultiPolygon:
    """Contour en eau du modèle parent (fichier géométrie Sélafin), gardé en mémoire."""
    from garonne.telemac.selafin import Selafin
    s = Selafin.ouvrir(chemin)
    return contour_eau(s.x[:s.npoin2], s.y[:s.npoin2], s.triangles_2d())


@dataclass
class Domaine:
    """Le domaine à mailler : polygone (avec ses îles) et ses frontières ouvertes.

    ouvertes : [(nom, ligne)] dans l'ordre des codes de frontière (2, 3, 4...) ; pour un tronçon,
    [("amont", section_amont), ("aval", section_aval)]."""
    zone: Zone
    polygone: Polygon
    section_amont: LineString | None = None
    section_aval: LineString | None = None
    ouvertes: list = None

    def __post_init__(self):
        if self.ouvertes is None:
            self.ouvertes = [("amont", self.section_amont), ("aval", self.section_aval)]

    @property
    def aire_km2(self) -> float:
        return self.polygone.area / 1e6

    @property
    def nb_iles(self) -> int:
        return len(self.polygone.interiors)


def _section(polygone: Polygon, zone: Zone, s: float, tolerance: float = 0.01) -> LineString:
    """Partie du bord extérieur du polygone qui est sur la droite s = constante (la section ouverte).

    On prend les arêtes du contour dont les deux extrémités sont sur la droite, et on garde le plus long
    morceau continu (une seule section par extrémité du domaine).
    """
    anneau = np.asarray(polygone.exterior.coords)[:-1]
    sa, _ = zone.vers_sd(anneau[:, 0], anneau[:, 1])
    sur = np.abs(sa - s) < tolerance
    n = len(anneau)
    aretes = [i for i in range(n) if sur[i] and sur[(i + 1) % n]]
    if not aretes:
        raise ValueError(f"La section s = {s:.0f} m ne traverse pas le domaine")
    morceaux, courant = [], [aretes[0]]
    for i in aretes[1:]:
        if i == courant[-1] + 1:
            courant.append(i)
        else:
            morceaux.append(courant)
            courant = [i]
    morceaux.append(courant)
    if len(morceaux) > 1 and morceaux[0][0] == 0 and morceaux[-1][-1] == n - 1:   # morceau à cheval sur le début
        morceaux[0] = morceaux.pop() + morceaux[0]
    lignes = [LineString([anneau[i] for i in m] + [anneau[(m[-1] + 1) % n]]) for m in morceaux]
    return max(lignes, key=lambda l: l.length)


def decouper(zone: Zone, eau: Polygon | MultiPolygon) -> Domaine:
    """Découpe le fleuve entre les deux sections ouvertes de la zone.

    On garde le morceau qui contient le centre de la zone (ou, à défaut, le plus proche) : un méandre
    qui recoupe la bande plus loin n'est pas pris.
    """
    morceau = eau.intersection(zone.bande(zone.s_amont, zone.s_aval))
    polygones = [g for g in getattr(morceau, "geoms", [morceau]) if isinstance(g, Polygon) and g.area > 0]
    if not polygones:
        raise ValueError("La zone ne recoupe pas le fleuve : vérifier le centre et le cap")
    centre = Point(zone.centre)
    polygone = min(polygones, key=lambda p: (0 if p.contains(centre) else 1, p.distance(centre)))
    polygone = polygone.buffer(0)
    return Domaine(zone, polygone, _section(polygone, zone, zone.s_amont), _section(polygone, zone, zone.s_aval))


# ---------------------------------------------------------------- extension aux levés
MARGE_LEVES_M = 12.5          # marge autour des carrés sondés hors des rives de Gironde XL
DISTANCE_MAX_LEVES_M = 150.0  # un morceau qui s'éloigne plus que ça des rives est écarté (bassin, darse, terre-plein)
SURFACE_MIN_LEVES_M2 = 200.0  # morceaux plus petits ignorés (un carré isolé)


@dataclass
class Extension:
    """Ce que l'extension aux levés ajoute au fleuve de Gironde XL (et ce qu'elle écarte)."""
    ajout: Polygon | MultiPolygon        # surfaces ajoutées (hors des rives de Gironde XL)
    ecartes: Polygon | MultiPolygon      # morceaux écartés : non reliés au fleuve ou trop loin des rives
    nb_ajouts: int
    nb_ecartes: int

    @property
    def aire_m2(self) -> float:
        return float(self.ajout.area)

    def texte(self) -> str:
        t = (f"{self.nb_ajouts} morceau(x) ajouté(s), {self.aire_m2 / 1e4:.2f} ha" if self.nb_ajouts
             else "aucun levé hors des rives de Gironde XL")
        if self.nb_ecartes:
            t += (f" ; {self.nb_ecartes} morceau(x) écarté(s), {self.ecartes.area / 1e4:.2f} ha (non relié(s) au "
                  f"fleuve ou à plus de {DISTANCE_MAX_LEVES_M:g} m des rives)")
        return t


def etendre_aux_leves(eau, x, y, resolution_m: float = 5.0, marge_m: float = MARGE_LEVES_M,
                      distance_max_m: float = DISTANCE_MAX_LEVES_M) -> tuple:
    """Étend l'eau de Gironde XL jusqu'aux carrés sondés qui débordent de ses rives (bords de souilles, pieds de
    quais : les rives de Gironde XL ont des mailles de 50 à 100 m).

    Chaque carré sondé hors des rives est élargi de marge_m, l'ensemble est lissé (fermeture), puis découpé en
    morceaux. Un morceau est gardé s'il touche le fleuve et reste à moins de distance_max_m des rives ; sinon il est
    écarté (bassin derrière une écluse, darse, ancien levé d'une zone remblayée). Renvoie (eau étendue, Extension)."""
    vide = Polygon()
    x, y = np.asarray(x, float), np.asarray(y, float)
    dehors = ~shapely.contains_xy(eau, x, y) if len(x) else np.zeros(0, bool)
    if not dehors.any():
        return eau, Extension(vide, vide, 0, 0)
    carres = shapely.buffer(shapely.points(x[dehors], y[dehors]), resolution_m / 2 + marge_m, cap_style="square")
    tache = shapely.union_all(carres)
    tache = tache.buffer(resolution_m, quad_segs=2).buffer(-resolution_m, quad_segs=2).simplify(1.0)
    tache = tache.difference(eau)
    proche = eau.buffer(1.0)
    loin = eau.buffer(distance_max_m)
    gardes, ecartes = [], []
    for g in getattr(tache, "geoms", [tache]):
        if not isinstance(g, Polygon) or g.area < SURFACE_MIN_LEVES_M2:
            continue
        (gardes if g.intersects(proche) and g.within(loin) else ecartes).append(g)
    ajout = unary_union(gardes) if gardes else vide
    etendue = unary_union([eau, *gardes]).buffer(0) if gardes else eau
    return etendue, Extension(ajout, unary_union(ecartes) if ecartes else vide, len(gardes), len(ecartes))


# ---------------------------------------------------------------- domaine complet (Gironde XL)
FICHIER_CLI_PARENT = "girgc93.cli"


def chemin_cli_parent(chemin_geometrie: str | Path) -> Path:
    """Le fichier de conditions aux limites de Gironde XL : GARONNE_CLI_PARENT, sinon à côté de la géométrie."""
    chemin = config.reglage("GARONNE_CLI_PARENT", "")
    return Path(chemin).expanduser() if chemin else Path(chemin_geometrie).with_name(FICHIER_CLI_PARENT)


def _nommer(ligne: LineString, toutes: list[LineString]) -> str:
    """La mer est la plus longue frontière ; parmi les fleuves, la Garonne est la plus au sud."""
    if ligne.length == max(l.length for l in toutes):
        return "mer"
    fleuves = sorted((l for l in toutes if l.length != max(t.length for t in toutes)), key=lambda l: l.centroid.y)
    return "Garonne" if ligne.equals(fleuves[0]) else ("Dordogne" if len(fleuves) == 2 else f"fleuve {fleuves.index(ligne) + 1}")


@lru_cache(maxsize=2)
def frontieres_parent(chemin_geometrie: str) -> tuple:
    """Les frontières ouvertes de Gironde XL : ((nom, LineString), ...), d'après son .cli et sa géométrie."""
    from garonne.telemac.selafin import Selafin
    cli_ = chemin_cli_parent(chemin_geometrie)
    if not cli_.exists():
        raise FileNotFoundError(f"Conditions aux limites de Gironde XL introuvables : {cli_} "
                                f"(déposer {FICHIER_CLI_PARENT} à côté de la géométrie, ou GARONNE_CLI_PARENT)")
    s = Selafin.ouvrir(chemin_geometrie)
    liquides = set()
    for ligne in cli_.read_text(encoding="ascii", errors="replace").splitlines():
        champs = ligne.split("#")[0].split()
        if len(champs) >= 12 and champs[0] + champs[1] + champs[2] != "222":
            liquides.add(int(champs[11]) - 1)
    if not liquides:
        raise ValueError("Frontières ouvertes de Gironde XL non reconnues dans le .cli")
    # contour extérieur du maillage, dans l'ordre : une frontière ouverte peut être coupée par le début
    # du .cli (la mer, à cheval sur la fin et le début de la liste)
    t = s.triangles_2d()
    a_ = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    cle = np.sort(a_, axis=1)
    _, inverse, nombre = np.unique(cle, axis=0, return_inverse=True, return_counts=True)
    bord = a_[nombre[inverse.ravel()] == 1]
    suivant = dict(zip(bord[:, 0], bord[:, 1]))
    boucles, vus = [], set()
    for depart_ in bord[:, 0]:
        if depart_ in vus:
            continue
        boucle = [depart_]
        vus.add(depart_)
        while suivant[boucle[-1]] != depart_:
            boucle.append(suivant[boucle[-1]])
            vus.add(boucle[-1])
        boucles.append(boucle)
    exterieur = max(boucles, key=lambda b: len(set(b) & liquides))
    liquide = np.array([n in liquides for n in exterieur])
    n = len(exterieur)
    depart = int(np.flatnonzero(~liquide)[0])          # on commence sur une rive
    morceaux, courant = [], []
    for k in range(n):
        i = (depart + k) % n
        if liquide[i]:
            courant.append(exterieur[i])
        elif courant:
            morceaux.append(courant)
            courant = []
    if courant:
        morceaux.append(courant)
    lignes = [LineString(np.c_[s.x[m], s.y[m]]) for m in morceaux if len(m) >= 2]
    return tuple((_nommer(l, lignes), l) for l in lignes)


def domaine_complet(zone: Zone, eau: Polygon | MultiPolygon, chemin_geometrie: str) -> Domaine:
    """Tout le domaine de Gironde XL, avec ses frontières ouvertes."""
    polygones = [g for g in getattr(eau, "geoms", [eau]) if isinstance(g, Polygon)]
    polygone = max(polygones, key=lambda p: p.area)
    ouvertes = list(frontieres_parent(str(chemin_geometrie)))
    ouvertes.sort(key=lambda t: {"mer": 0, "Garonne": 1, "Dordogne": 2}.get(t[0], 3))
    return Domaine(zone, polygone, None, None, ouvertes)
