"""Triangulation du domaine avec la bibliothèque `triangle` (Python, sans installation système).

Étapes :
1. les bords (rives, îles, sections ouvertes) sont redécoupés avec un pas égal à la taille cible locale ;
2. une première triangulation de qualité (angles d'au moins 28°) est faite avec ces bords, qui ne sont
   plus modifiés ensuite (option Y : les nœuds des sections restent exactement ceux de l'étape 1) ;
3. les triangles trop grands pour la taille cible sont raffinés, en quelques passes, jusqu'à ce que
   presque tous respectent la taille voulue.

Chaque nœud de bord garde son type : 1 = rive ou île, 2 = section amont, 3 = section aval. Les deux
nœuds d'extrémité d'une section (au pied des rives) sont rangés avec la section.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import triangle as tr
from shapely.geometry import LineString, Point, Polygon

RIVE, AMONT, AVAL = 1, 2, 3
ANGLE_MIN = 28.0
TOLERANCE_TAILLE = 1.3       # un triangle est raffiné si son côté équivalent dépasse 1,3 × la taille cible
PASSES_MAX = 10


@dataclass
class Maillage:
    x: np.ndarray
    y: np.ndarray
    ikle: np.ndarray              # (ntri, 3), indices à partir de 0, sens trigonométrique
    marque: np.ndarray            # type de chaque nœud : 0 intérieur, 1 rive, 2 amont, 3 aval
    passes: int = 0

    @property
    def noeuds(self) -> int:
        return len(self.x)

    @property
    def triangles(self) -> int:
        return len(self.ikle)

    def aretes(self) -> np.ndarray:
        a = np.sort(np.concatenate([self.ikle[:, [0, 1]], self.ikle[:, [1, 2]], self.ikle[:, [2, 0]]]), axis=1)
        return np.unique(a, axis=0)

    def longueur_aretes(self) -> np.ndarray:
        a = self.aretes()
        return np.hypot(self.x[a[:, 0]] - self.x[a[:, 1]], self.y[a[:, 0]] - self.y[a[:, 1]])

    def angles_min(self) -> np.ndarray:
        """Plus petit angle de chaque triangle (degrés)."""
        p = np.stack([np.c_[self.x[self.ikle[:, k]], self.y[self.ikle[:, k]]] for k in range(3)], axis=1)
        angles = []
        for k in range(3):
            u = p[:, (k + 1) % 3] - p[:, k]
            v = p[:, (k + 2) % 3] - p[:, k]
            c = (u * v).sum(1) / (np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1))
            angles.append(np.degrees(np.arccos(np.clip(c, -1, 1))))
        return np.min(angles, axis=0)

    def aires(self) -> np.ndarray:
        x, y, k = self.x, self.y, self.ikle
        return 0.5 * ((x[k[:, 1]] - x[k[:, 0]]) * (y[k[:, 2]] - y[k[:, 0]])
                      - (x[k[:, 2]] - x[k[:, 0]]) * (y[k[:, 1]] - y[k[:, 0]]))


def _redecouper(coords: np.ndarray, taille) -> np.ndarray:
    """Points le long d'une ligne ouverte, espacés de la taille cible locale (extrémités gardées)."""
    ligne = LineString(coords)
    longueur = ligne.length
    if longueur == 0:
        return coords[:1]
    abscisses = [0.0]
    while True:
        p = ligne.interpolate(abscisses[-1])
        pas = float(taille(p.x, p.y)[0])
        suivant = abscisses[-1] + pas
        if suivant >= longueur - 0.5 * pas:
            break
        abscisses.append(suivant)
    abscisses.append(longueur)
    # répartition régulière entre les points choisis (évite un dernier segment trop court)
    n = len(abscisses) - 1
    cumul = np.interp(np.linspace(0, 1, n + 1), np.linspace(0, 1, len(abscisses)), abscisses)
    pts = np.array([ligne.interpolate(a).coords[0] for a in cumul])
    # on garde les sommets anguleux du contour d'origine (rives) : à l'identique si proches
    return pts


def _anneau_avec_sections(anneau: np.ndarray, sections: dict[int, LineString], tolerance: float = 0.5):
    """Coupe un anneau (fermé) en morceaux : rive, section amont, section aval, dans l'ordre du contour."""
    anneau = anneau[:-1] if np.allclose(anneau[0], anneau[-1]) else anneau
    n = len(anneau)
    types = np.full(n, RIVE)                       # type de l'arête i -> i+1
    for i in range(n):
        a, b = anneau[i], anneau[(i + 1) % n]
        milieu = Point((a + b) / 2)
        for code, section in sections.items():
            if section.distance(milieu) < tolerance and section.distance(Point(a)) < tolerance \
                    and section.distance(Point(b)) < tolerance:
                types[i] = code
    # on fait commencer l'anneau à un changement de type, pour des morceaux continus
    debut = next((i for i in range(n) if types[i] != types[i - 1]), 0)
    ordre = [(debut + k) % n for k in range(n)]
    morceaux, courant, type_courant = [], [anneau[ordre[0]]], types[ordre[0]]
    for i in ordre:
        if types[i] != type_courant:
            morceaux.append((type_courant, np.array(courant)))
            courant, type_courant = [anneau[i]], types[i]
        courant.append(anneau[(i + 1) % n])
    morceaux.append((type_courant, np.array(courant)))
    return morceaux


def _bords(polygone: Polygon, sections: dict[int, LineString], taille):
    """Sommets et segments des bords redécoupés, avec leur type."""
    sommets, marques, segments, marques_seg, trous = [], [], [], [], []
    anneaux = [np.asarray(polygone.exterior.coords)] + [np.asarray(i.coords) for i in polygone.interiors]
    for k, anneau in enumerate(anneaux):
        debut_anneau = len(sommets)
        for type_morceau, coords in _anneau_avec_sections(anneau, sections if k == 0 else {}):
            pts = _redecouper(coords, taille)
            for j, p in enumerate(pts[:-1]):
                i = len(sommets)
                sommets.append(p)
                # extrémités d'une section : rangées avec la section
                marques.append(type_morceau if (type_morceau != RIVE or j > 0) else RIVE)
                segments.append([i, i + 1])
                marques_seg.append(type_morceau)
        # le dernier sommet est le premier de l'anneau
        segments[-1][1] = debut_anneau
        if k > 0:
            trou = Polygon(anneau)
            trous.append(trou.representative_point().coords[0])
    sommets = np.array(sommets)
    marques = np.array(marques)
    segments = np.array(segments)
    marques_seg = np.array(marques_seg)
    # un sommet au bout d'une section (partagé avec une rive) prend le type de la section
    for s, m in zip(segments, marques_seg):
        if m != RIVE:
            marques[s] = m
    return sommets, marques, segments, marques_seg, trous


def mailler(polygone: Polygon, section_amont: LineString | None, section_aval: LineString | None, taille,
            angle_min: float = ANGLE_MIN, passes_max: int = PASSES_MAX, origine=None,
            ouvertes: dict | None = None) -> Maillage:
    """Maille le polygone (îles comprises). `taille(x, y)` donne la taille cible (m) en tout point.

    ouvertes : {code: ligne} des frontières ouvertes (codes 2, 3, 4...) ; par défaut les deux sections
    d'un tronçon (AMONT, AVAL). Les nœuds d'une frontière portent son code."""
    origine = np.asarray(origine if origine is not None else polygone.bounds[:2], dtype=float)
    taille_loc = lambda x, y: taille(np.asarray(x) + 0 * x, np.asarray(y) + 0 * y)
    if ouvertes is None:
        ouvertes = {AMONT: section_amont, AVAL: section_aval}
    code_max = max(ouvertes) if ouvertes else AVAL
    sommets, marques, segments, marques_seg, trous = _bords(polygone, ouvertes, taille_loc)
    entree = {"vertices": sommets - origine, "vertex_markers": marques[:, None], "segments": segments,
              "segment_markers": marques_seg[:, None]}
    if trous:
        entree["holes"] = np.array(trous) - origine
    options = f"pq{angle_min:g}Y"
    resultat = tr.triangulate(entree, options)
    passes = 0
    for passes in range(1, passes_max + 1):
        v, t = resultat["vertices"], resultat["triangles"]
        centres = v[t].mean(axis=1) + origine
        h = taille(centres[:, 0], centres[:, 1])
        aire_cible = np.sqrt(3) / 4 * h ** 2
        p = v[t]
        aire = 0.5 * np.abs((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1])
                            - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1]))
        trop_grands = aire > TOLERANCE_TAILLE ** 2 * aire_cible
        if trop_grands.mean() < 0.005:
            break
        resultat["triangle_max_area"] = np.where(trop_grands, aire_cible, -1.0)[:, None]
        resultat = tr.triangulate(resultat, f"rpq{angle_min:g}Ya")
    v, t = resultat["vertices"] + origine, resultat["triangles"].astype(np.int64)
    m = resultat["vertex_markers"].ravel().astype(int)
    m[m > code_max] = 0
    # sens trigonométrique
    p = v[t]
    signe = (p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1]) - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1])
    t[signe < 0] = t[signe < 0][:, [0, 2, 1]]
    # nœuds non utilisés (ne devrait pas arriver)
    utilises = np.unique(t)
    if len(utilises) < len(v):
        nouveau = -np.ones(len(v), dtype=np.int64)
        nouveau[utilises] = np.arange(len(utilises))
        v, m, t = v[utilises], m[utilises], nouveau[t]
    return Maillage(v[:, 0], v[:, 1], t, m, passes)


def contour_ordonne(m: Maillage) -> list[np.ndarray]:
    """Nœuds de bord dans l'ordre : contour extérieur dans le sens trigonométrique en commençant par le
    premier nœud de la première frontière ouverte (section amont d'un tronçon, la mer pour le domaine
    complet), puis chaque île dans le sens horaire (convention TELEMAC)."""
    a = np.concatenate([m.ikle[:, [0, 1]], m.ikle[:, [1, 2]], m.ikle[:, [2, 0]]])
    cle = np.sort(a, axis=1)
    _, inverse, nombre = np.unique(cle, axis=0, return_inverse=True, return_counts=True)
    bord = a[nombre[inverse.ravel()] == 1]          # arêtes de bord orientées domaine à gauche
    suivant = dict(zip(bord[:, 0], bord[:, 1]))
    boucles, vus = [], set()
    for depart in bord[:, 0]:
        if depart in vus:
            continue
        boucle = [depart]
        vus.add(depart)
        while suivant[boucle[-1]] != depart:
            boucle.append(suivant[boucle[-1]])
            vus.add(boucle[-1])
        boucles.append(np.array(boucle))
    aire = lambda b: 0.5 * np.sum(m.x[b] * np.roll(m.y[b], -1) - np.roll(m.x[b], -1) * m.y[b])
    exterieur = max(boucles, key=lambda b: abs(aire(b)))
    iles = [b for b in boucles if b is not exterieur]
    # départ : premier nœud de la section amont (précédé d'un nœud qui n'est pas de l'amont)
    mq = m.marque[exterieur]
    debuts = [i for i in range(len(exterieur)) if mq[i] == AMONT and mq[i - 1] != AMONT]
    if debuts:
        exterieur = np.roll(exterieur, -debuts[0])
    return [exterieur] + iles
