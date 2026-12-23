"""Contrôles d'un maillage avant export (étape 2).

| Contrôle | Orange si | Rouge si |
|---|---|---|
| Nœuds | plus de 150 000 (calcul long) | aucun triangle |
| Qualité des triangles | plus de 1 % des triangles ont un angle sous 20° | un triangle plat (aire nulle) |
| Taille des mailles | taille plancher sous 5 m (le fond n'apporte plus d'information) | |
| Sections ouvertes | section à moins de 60° des rives, ou section qui coupe une île | une section manquante |
| Fond | plus de 25 % des nœuds de la zone d'intérêt loin de tout sondage | |
| Nœuds secs | (information) part des nœuds au-dessus du ZH, découverts à basse mer | |
| Frontières liquides | | pas exactement deux frontières liquides (amont, aval) |
"""
from __future__ import annotations

import numpy as np

from garonne.controles import ATTENTION, BLOQUANT, OK, Controle
from garonne.maillage import fond as fond_mod
from garonne.maillage import tailles
from garonne.maillage.triangulation import AMONT, AVAL

ANGLE_ALERTE = 20.0
ANGLE_SECTION_MIN = 60.0
PART_PARENT_ALERTE = 0.25


def _angle_section_rive(resultat, code: int) -> float:
    """Angle (degrés) entre la section et la rive, à chaque extrémité de la section (le plus petit)."""
    m, contour = resultat.maillage, resultat.contour[0]
    mq = m.marque[contour]
    n = len(contour)
    idx = np.flatnonzero(mq == code)
    if len(idx) < 2:
        return np.nan
    angles = []
    sec = np.array([m.x[contour[idx[-1]]] - m.x[contour[idx[0]]], m.y[contour[idx[-1]]] - m.y[contour[idx[0]]]])
    for bout, sens in ((idx[0], -1), (idx[-1], +1)):
        # direction de la rive sur ~5 nœuds à partir du bout de la section
        k = bout
        pts = [contour[k]]
        for _ in range(5):
            k = (k + sens) % n
            if mq[k] >= AMONT:
                break
            pts.append(contour[k])
        if len(pts) < 2:
            continue
        rive = np.array([m.x[pts[-1]] - m.x[pts[0]], m.y[pts[-1]] - m.y[pts[0]]])
        c = abs(rive @ sec) / (np.linalg.norm(rive) * np.linalg.norm(sec))
        angles.append(np.degrees(np.arccos(np.clip(c, 0, 1))))
    return float(min(angles)) if angles else np.nan


PART_EXTENSION_ALERTE = 0.10    # extension aux levés de plus de 10 % du domaine : à regarder


def controler(resultat) -> list[Controle]:
    m, f, finesse, zone = resultat.maillage, resultat.fond, resultat.finesse, resultat.domaine.zone
    liste = []

    # Nœuds et coût
    if m.triangles == 0:
        return [Controle("Nœuds", BLOQUANT, "aucun triangle produit")]
    sep = lambda n: f"{n:,}".replace(",", " ")
    est = resultat.estimation
    liste.append(Controle("Nœuds et coût", ATTENTION if m.noeuds > tailles.SEUIL_NOEUDS_ALERTE else OK,
                          f"{sep(m.noeuds)} nœuds, {sep(m.triangles)} triangles ; pas de temps {est.pas_de_temps_s:g} s, "
                          f"48 h simulées : environ {est.minutes_48h:.0f} min sur 4 cœurs du hub"
                          + (f" ; au-delà de {sep(tailles.SEUIL_NOEUDS_ALERTE)} nœuds, le calcul devient long"
                             if m.noeuds > tailles.SEUIL_NOEUDS_ALERTE else "")))

    # Qualité
    aires = m.aires()
    angles = m.angles_min()
    plats = int((aires <= 1e-6).sum())
    part_pointus = float((angles < ANGLE_ALERTE).mean())
    statut = BLOQUANT if plats else (ATTENTION if part_pointus > 0.01 else OK)
    liste.append(Controle("Qualité des triangles", statut,
                          f"angle minimal {angles.min():.1f}°, médian {np.median(angles):.1f}° ; "
                          f"{part_pointus:.2%} des triangles sous {ANGLE_ALERTE:g}°"
                          + (f" ; {plats} triangle(s) plat(s)" if plats else "")))

    # Tailles
    longueurs = m.longueur_aretes()
    liste.append(Controle("Taille des mailles", ATTENTION if finesse.taille_min < tailles.TAILLE_MIN_UTILE_M else OK,
                          f"arêtes de {np.percentile(longueurs, 5):.1f} m (5 %) à {np.percentile(longueurs, 95):.1f} m "
                          f"(95 %), médiane {np.median(longueurs):.1f} m"
                          + (" ; sous 5 m, le fond (grille de 5 m) n'apporte plus d'information"
                             if finesse.taille_min < tailles.TAILLE_MIN_UTILE_M else "")))

    # Sections ouvertes
    details, statut = [], OK
    for k, (nom, ligne) in enumerate(resultat.domaine.ouvertes):
        code = AMONT + k
        nb_noeuds = int((m.marque == code).sum())
        if nb_noeuds < 2:
            statut = BLOQUANT
            details.append(f"section {nom} absente")
            continue
        angle = _angle_section_rive(resultat, code)
        if np.isfinite(angle) and angle < ANGLE_SECTION_MIN and not zone.complet:
            statut = ATTENTION if statut == OK else statut
        details.append(f"{nom} : {ligne.length:.0f} m, {nb_noeuds} nœuds, angle avec les rives {angle:.0f}°")
    liste.append(Controle("Sections ouvertes en travers" if not zone.complet else "Frontières ouvertes de Gironde XL",
                          statut, " ; ".join(details)))

    # Frontières liquides
    nb_front = len(resultat.frontieres)
    liste.append(Controle("Frontières liquides", OK if nb_front == len(resultat.domaine.ouvertes) else BLOQUANT,
                          " ; ".join(f"{k + 1} = {fr['nom']} ({fr['noeuds']} nœuds)" for k, fr in enumerate(resultat.frontieres))
                          or "aucune"))

    # Fond : part des nœuds loin des sondages, dans la zone d'intérêt
    s, _ = zone.vers_sd(m.x, m.y)
    interet = np.ones(m.noeuds, bool) if zone.complet else (s >= zone.s_min) & (s <= zone.s_max)
    part_parent = float((f.origine[interet] == fond_mod.ORIGINE_PARENT).mean()) if interet.any() else 0.0
    parts = f.parts()
    liste.append(Controle("Fond aux nœuds", ATTENTION if part_parent > PART_PARENT_ALERTE else OK,
                          f"levé {parts[1]:.0%}, interpolé {parts[2]:.0%}, modèle parent {parts[3]:.0%} ; "
                          f"dans la zone d'intérêt, {part_parent:.0%} des nœuds loin de tout sondage"))

    # Extension du fleuve aux levés
    ext = resultat.apercu.extension
    if ext is None:
        liste.append(Controle("Extension aux levés", OK, "non demandée : rives de Gironde XL"))
    else:
        grande = ext.aire_m2 > PART_EXTENSION_ALERTE * resultat.domaine.polygone.area
        liste.append(Controle("Extension aux levés", ATTENTION if (grande or ext.nb_ecartes) else OK,
                              ext.texte() + (f" ; plus de {PART_EXTENSION_ALERTE:.0%} du domaine : regarder la carte du "
                                             f"domaine (en vert)" if grande else "")
                              + (" ; morceaux écartés en rouge sur la carte du domaine" if ext.nb_ecartes else "")))

    # Nœuds secs (information)
    secs = float((f.profondeur_zh < 0).mean())
    liste.append(Controle("Nœuds découvrants", OK,
                          f"{secs:.0%} des nœuds au-dessus du zéro hydrographique (découverts à basse mer) ; "
                          f"profondeur de {f.profondeur_zh.min():.1f} à {f.profondeur_zh.max():.1f} m ZH"))
    return liste
