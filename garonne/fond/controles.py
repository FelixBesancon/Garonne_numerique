"""
controles.py : les contrôles passés par un fond avant son export (étape 1).

Chaque contrôle donne un voyant (vert, orange, rouge, voir garonne/controles.py). Un seul est
bloquant : un fond sans aucun carré. Les autres signalent ce qui mérite d'être regardé avant
d'utiliser le fond pour un maillage : zones sans levé, levés postérieurs à la date, frontières et
recouvrements en alerte, source indisponible, profondeurs hors de l'ordre de grandeur de l'estuaire.
"""

import numpy as np
from scipy.spatial import cKDTree

from garonne.controles import ATTENTION, BLOQUANT, OK, Controle
from garonne.fond import catalogue, selection

# Profondeurs attendues dans l'estuaire, en m sous le zéro hydrographique (positive vers le bas).
# Les levés vont d'environ -4 m (bancs découvrants) à 35 m (fosses) : au-delà, on vérifie.
Z_MIN_PLAUSIBLE = -8.0
Z_MAX_PLAUSIBLE = 40.0
# Un carré est « isolé » si son voisin le plus proche est à plus de ce nombre de tailles de carré
FACTEUR_ISOLE = 4


def _liste(valeurs, maximum=8) -> str:
    valeurs = list(valeurs)
    texte = ", ".join(map(str, valeurs[:maximum]))
    return texte + (f" (+{len(valeurs) - maximum})" if len(valeurs) > maximum else "")


def controler(resultat) -> list[Controle]:
    """Les contrôles d'un résultat de chaine.calculer()."""
    sel, g, p = resultat.selection, resultat.grille, resultat.parametres
    front, paires = resultat.frontieres, resultat.recouvrements
    liste = []

    # 1. Le fond existe
    if g.empty:
        liste.append(Controle("Carrés produits", BLOQUANT, "aucun carré : rien à exporter"))
        return liste
    surface = len(g) * p["resolution_m"] ** 2 / 1e6
    nb = f"{len(g):,}".replace(",", " ")
    gc = p.get("grille_controle") or {}
    portee = ""
    if gc:
        portee = (f" (grille {gc['methode']}, livrée)" if gc.get("livree")
                  else f" ({gc['methode']} : {gc['role']})")
    liste.append(Controle("Carrés produits", OK, f"{nb} carrés de {p['resolution_m']:g} m, environ {surface:.1f} km²" + portee))

    # 1bis. Chaque méthode d'export a des données (ajout du 11/12/2026)
    methodes = getattr(resultat, "methodes", None) or {}
    if methodes:
        vides = [n for n, m in methodes.items() if m.donnees.empty]
        detail = " ; ".join(f"{n} : {len(m.donnees):,} {'points' if n.startswith('bruts') else 'carrés'}".replace(",", " ")
                            + (f" ({m.retires:,} retirés)".replace(",", " ") if m.retires else "")
                            for n, m in methodes.items())
        liste.append(Controle("Méthodes d'export", BLOQUANT if vides else OK,
                              detail + (f" ; vide(s) : {', '.join(vides)}" if vides else "")))

    # 2. Les sources demandées ont toutes été lues
    indispo = p.get("sources_indisponibles") or {}
    if indispo:
        liste.append(Controle("Sources des levés", ATTENTION,
                              f"demandé : {catalogue.LIBELLES_SOURCES[p['sources']]} ; indisponible : "
                              + " ; ".join(f"{n} ({m[:120]})" for n, m in indispo.items())))
    else:
        liste.append(Controle("Sources des levés", OK, catalogue.LIBELLES_SOURCES[p["sources"]]))

    # 3. Couverture : zones sans levé, levés postérieurs à la date
    absentes = sel.loc[sel["statut"] == selection.ABSENT, "zone_projet"]
    liste.append(Controle("Zones sans levé à cette date", ATTENTION if len(absentes) else OK,
                          f"{len(absentes)} zone(s)" + (f" : {_liste(absentes)}" if len(absentes) else "")))
    posterieures = sel.loc[sel["statut"] == selection.ALERTE, "zone_projet"]
    liste.append(Controle("Levés postérieurs à la date", ATTENTION if len(posterieures) else OK,
                          f"{len(posterieures)} zone(s)" + (f" : {_liste(posterieures)}" if len(posterieures) else "")))

    # 4. Espacement des carrés : distance au carré sondé le plus proche
    r = p["resolution_m"]
    if len(g) > 1:
        d = cKDTree(g[["x", "y"]].to_numpy()).query(g[["x", "y"]].to_numpy(), k=2)[0][:, 1]
        isoles = int((d > FACTEUR_ISOLE * r).sum())
        liste.append(Controle(
            "Distance au carré sondé voisin", ATTENTION if isoles > 0.01 * len(g) else OK,
            f"médiane {np.median(d):.1f} m, 95 % sous {np.quantile(d, .95):.1f} m ; "
            f"{isoles} carré(s) isolé(s) à plus de {FACTEUR_ISOLE * r:g} m"))

    # 5. Profondeurs dans l'ordre de grandeur de l'estuaire
    hors = int(((g["z"] < Z_MIN_PLAUSIBLE) | (g["z"] > Z_MAX_PLAUSIBLE)).sum())
    liste.append(Controle("Profondeurs plausibles", ATTENTION if hors else OK,
                          f"de {g['z'].min():.2f} à {g['z'].max():.2f} m ZH"
                          + (f" ; {hors} carré(s) hors de [{Z_MIN_PLAUSIBLE:g} ; {Z_MAX_PLAUSIBLE:g}] m" if hors else "")))

    # 6. Frontières et recouvrements en alerte (décalage de référence possible entre levés)
    if methodes and p.get("representation") == "bruts":
        liste.append(Controle("Frontières entre levés", OK, "sans objet (points bruts, jamais lissés)"))
    elif methodes:      # une ligne par grille livrée (11/12/2026)
        morceaux, total = [], 0
        for n, m in methodes.items():
            f = m.frontieres
            k = int(f["alerte"].sum()) if not f.empty else 0
            total += k
            morceaux.append(f"{n} : " + (f"{k} en alerte ({_liste(f.loc[f['alerte'], 'zone_projet'] + ' / ' + f.loc[f['alerte'], 'zone_voisine'])})"
                                         if k else ("lissage désactivé" if not p["lisser"] else "aucune en alerte")))
        liste.append(Controle("Frontières entre levés", ATTENTION if total else OK, " ; ".join(morceaux)))
    else:
        nb_f = int(front["alerte"].sum()) if not front.empty else 0
        detail_f = (f"{nb_f} frontière(s) : " + _liste(front.loc[front["alerte"], "zone_projet"] + " / "
                                                        + front.loc[front["alerte"], "zone_voisine"])) if nb_f else (
            "lissage désactivé" if not p["lisser"] else "aucune")
        liste.append(Controle("Frontières entre levés", ATTENTION if nb_f else OK, detail_f))
    nb_r = int(paires["alerte"].sum()) if not paires.empty else 0
    detail_r = (f"{nb_r} recouvrement(s) : " + _liste(paires.loc[paires["alerte"], "zone_reference"] + " / "
                                                     + paires.loc[paires["alerte"], "zone_autre"])) if nb_r else "aucun"
    liste.append(Controle("Recouvrements entre levés", ATTENTION if nb_r else OK, detail_r))
    return liste
