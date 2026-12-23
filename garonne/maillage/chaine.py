"""
chaine.py : de la zone choisie au maillage TELEMAC exporté (étape 2).

    fond exporté (étape 1) + zone + finesse
        -> domaine découpé dans le fleuve (rives du modèle parent, deux sections ouvertes)
        -> estimation rapide (nœuds, coût)                       : apercu()
        -> triangulation, fond aux nœuds, conditions aux limites  : calculer()   (rien n'est écrit)
        -> contrôles, puis export                                 : exporter()

Un export est rangé dans <données>/exports/2_maillage/<zone>_<préréglage>_<id>/ :
    geometrie.slf        maillage et fond (BOTTOM, cote IGN69) : le fichier de géométrie de TELEMAC
    conditions.cli       conditions aux limites : rives (2 2 2), sections amont et aval (5 6 6)
    controle_fond.slf    pour QGIS ou BlueKenue : profondeur ZH, distance au sondage, origine du fond,
                         taille cible
    domaine.geojson      domaine, sections ouvertes et zone d'intérêt (Lambert-93)
    manifeste.json       origine (fond utilisé), réglages, frontières liquides, contrôles : lu par l'étape 3
    rapport.html         rapport autonome (figures, chiffres, contrôles, lien vers le fond)
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import mapping

from garonne import config, controles as ctl, exports
from garonne.maillage import domaines, figures, rapport, tailles, triangulation
from garonne.maillage import fond as fond_mod
from garonne.maillage.controles import controler
from garonne.telemac import frontieres as cli
from garonne.telemac import selafin

ETAPE = "maillages"

NOMS_FRONTIERES = {triangulation.AMONT: "amont", triangulation.AVAL: "aval"}


# ---------------------------------------------------------------- entrées
def geometrie_parent() -> Path:
    """Fichier de géométrie du modèle parent (Gironde XL).

    Dans l'ordre : GARONNE_GEOMETRIE_PARENT (fichier .env), sinon celle du dépôt (referentiels/gironde_xl/), sinon
    l'ancien emplacement dans les données (entrees/gironde_xl/geometrie/). Les frontières ouvertes (girgc93.cli)
    sont lues à côté de la géométrie retenue."""
    reglage = config.reglage("GARONNE_GEOMETRIE_PARENT")
    candidats = ([Path(reglage).expanduser()] if reglage else
                 [config.DOSSIER_GIRONDE_XL_DEPOT / config.FICHIER_GEOMETRIE_PARENT,
                  config.dossier_entree("gironde_xl_geometrie") / config.FICHIER_GEOMETRIE_PARENT])
    for chemin in candidats:
        if chemin.exists():
            return chemin
    raise FileNotFoundError(
        f"Géométrie de Gironde XL introuvable : {candidats[0]}. Elle est versionnée dans le dépôt "
        "(referentiels/gironde_xl/) : faire un git pull, ou indiquer son emplacement dans le .env "
        "(GARONNE_GEOMETRIE_PARENT).")


@lru_cache(maxsize=2)
def _parent(chemin: str):
    s = selafin.Selafin.ouvrir(chemin)
    n = s.npoin2
    return s.x[:n], s.y[:n], s.lire("BOTTOM", 0)[:n]


def charger_fond(export: exports.Export, methode: str | None = None) -> pd.DataFrame:
    """Les carrés (ou les points bruts) d'un fond exporté (étape 1), avec leur famille.

    methode : une méthode d'export du fond (depuis le 11/12/2026, voir garonne/fond/methodes.py) ; par
    défaut celle que le fond propose pour le maillage. Un fond plus ancien n'a que bathy_globale.
    """
    from garonne.fond.chaine import lire_methode
    grille = lire_methode(export, methode)
    if "famille" not in grille:
        grille["famille"] = grille["priorite"].map(tailles.PRIORITE_FAMILLE)
    grille.attrs["resolution_m"] = float(export.manifeste.get("reglages", {}).get("resolution_m", 5.0))
    noms = list(export.manifeste.get("methodes", {}))
    grille.attrs["methode"] = (methode or export.manifeste.get("methode_maillage") or noms[0]) if noms else None
    return grille


# ---------------------------------------------------------------- aperçu rapide
@dataclass
class Apercu:
    fond_export: exports.Export
    fond: pd.DataFrame
    domaine: domaines.Domaine
    surfaces_m2: dict
    eau: object = None
    grille_xy: np.ndarray | None = None      # points réguliers dans le domaine, pour l'estimation
    aire_point_m2: float = 0.0
    loin: object = None                      # domaine complet : taille de Gironde XL loin des sondages
    extension: domaines.Extension | None = None   # extension du fleuve aux levés (None : non demandée)

    def champ(self, finesse: tailles.Finesse) -> tailles.ChampTaille:
        return tailles.ChampTaille(self.fond[["x", "y"]].to_numpy(), self.fond["famille"].to_numpy(), finesse,
                                   loin=self.loin)

    def estimation(self, finesse: tailles.Finesse) -> tailles.Estimation:
        """Nombre de nœuds et coût estimés pour cette finesse (une fraction de seconde)."""
        return tailles.estimer_champ(self.grille_xy, self.aire_point_m2, self.champ(finesse), self.surfaces_m2)

    @property
    def couverture(self) -> float:
        """Part du domaine couverte par des carrés sondés."""
        sonde = sum(v for k, v in self.surfaces_m2.items() if k != "rives")
        return sonde / self.domaine.polygone.area


def etendre_par_defaut(zone: domaines.Zone) -> bool:
    """Extension aux levés : oui pour un tronçon, non pour l'estuaire complet (bassins, terre-pleins)."""
    return not zone.complet


def apercu(fond_export: exports.Export, zone: domaines.Zone, chemin_parent: Path | None = None,
           fond: pd.DataFrame | None = None, methode: str | None = None, etendre: bool | None = None) -> Apercu:
    """Découpe le domaine et calcule les surfaces par famille (quelques secondes, rien n'est écrit).

    etendre : étendre le fleuve de Gironde XL aux levés qui débordent de ses rives (domaines.etendre_aux_leves) ;
    par défaut, oui pour un tronçon et non pour l'estuaire complet."""
    chemin_parent = str(chemin_parent or geometrie_parent())
    eau = domaines.contour_parent(chemin_parent)
    fond = charger_fond(fond_export, methode) if fond is None else fond
    r = fond.attrs.get("resolution_m", 5.0)
    etendre = etendre_par_defaut(zone) if etendre is None else etendre
    extension, eau_domaine = None, eau
    if etendre:
        bande = zone.bande(zone.s_amont, zone.s_aval) if not zone.complet else None
        bx, by = fond.x.to_numpy(), fond.y.to_numpy()
        if bande is not None:
            xmin_b, ymin_b, xmax_b, ymax_b = bande.bounds
            sel = (bx >= xmin_b) & (bx <= xmax_b) & (by >= ymin_b) & (by <= ymax_b)
            sel[sel] = shapely.contains_xy(bande, bx[sel], by[sel])
            bx, by = bx[sel], by[sel]
        eau_domaine, extension = domaines.etendre_aux_leves(eau, bx, by, r)
    domaine = (domaines.domaine_complet(zone, eau_domaine, chemin_parent) if zone.complet
               else domaines.decouper(zone, eau_domaine))
    xmin, ymin, xmax, ymax = domaine.polygone.bounds
    proche = fond[(fond.x >= xmin) & (fond.x <= xmax) & (fond.y >= ymin) & (fond.y <= ymax)]
    dedans = proche[shapely.contains_xy(domaine.polygone, proche.x.to_numpy(), proche.y.to_numpy())]
    # surface sondée par famille : carrés de r m distincts (une grille a un point par carré, des points
    # bruts en ont souvent plusieurs)
    cellules = pd.DataFrame({"i": np.floor(dedans.x.to_numpy() / r), "j": np.floor(dedans.y.to_numpy() / r),
                             "famille": dedans["famille"].to_numpy()}).drop_duplicates()
    surfaces = {f: float((cellules["famille"] == f).sum() * r * r) for f in tailles.FAMILLES}
    surfaces["rives"] = max(0.0, domaine.polygone.area - sum(surfaces.values()))
    # grille régulière d'environ 50 000 points dans le domaine, pour l'estimation du nombre de nœuds
    pas = max(2.0, float(np.sqrt(domaine.polygone.area / 50_000)))
    gx, gy = np.meshgrid(np.arange(xmin, xmax, pas) + pas / 2, np.arange(ymin, ymax, pas) + pas / 2)
    gx, gy = gx.ravel(), gy.ravel()
    garde = shapely.contains_xy(domaine.polygone, gx, gy)
    # on garde le fond utile (autour du domaine) pour alléger les calculs suivants
    marge = 1000.0
    fond_local = fond[(fond.x >= xmin - marge) & (fond.x <= xmax + marge)
                      & (fond.y >= ymin - marge) & (fond.y <= ymax + marge)].reset_index(drop=True)
    fond_local.attrs = dict(fond.attrs)
    return Apercu(fond_export, fond_local, domaine, surfaces, eau, np.c_[gx[garde], gy[garde]], pas * pas,
                  loin=_tailles_parent(chemin_parent) if zone.complet else None, extension=extension)


@lru_cache(maxsize=2)
def _tailles_parent(chemin: str):
    """Taille des mailles de Gironde XL en tout point (longueur moyenne des arêtes du nœud le plus proche)."""
    from scipy.spatial import cKDTree
    s = selafin.Selafin.ouvrir(chemin)
    n = s.npoin2
    t = s.triangles_2d()
    a = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    long_ = np.hypot(s.x[a[:, 0]] - s.x[a[:, 1]], s.y[a[:, 0]] - s.y[a[:, 1]])
    somme = np.bincount(a.ravel(), weights=np.repeat(long_, 2), minlength=n)
    nombre = np.bincount(a.ravel(), minlength=n)
    taille = somme / np.maximum(nombre, 1)
    arbre = cKDTree(np.c_[s.x[:n], s.y[:n]])
    return lambda x, y: taille[arbre.query(np.c_[np.ravel(x), np.ravel(y)])[1]]


# ---------------------------------------------------------------- aperçu local du maillage
APERCU_LOCAL_COTE_M = 600.0


APERCU_LOCAL_MAX_M = 5000.0        # au-delà, l'aperçu devient un maillage complet : trop long pour un aperçu


def centre_zone(ap: Apercu) -> tuple[float, float]:
    """Le milieu de la zone d'intérêt (sur son axe), en Lambert-93."""
    z = ap.domaine.zone
    x, y = z.vers_xy(np.array([(z.s_min + z.s_max) / 2]), np.array([0.0]))
    return float(x[0]), float(y[0])


def apercu_local(ap: Apercu, finesse: tailles.Finesse, cote_m: float = APERCU_LOCAL_COTE_M, s: float = 0.0,
                 centre: tuple[float, float] | None = None):
    """Le vrai maillage, mais seulement sur un carré de cote_m (en quelques secondes), pour juger d'un réglage de
    finesse avant de tout mailler. Carré centré sur `centre` (Lambert-93), sinon sur le point s de l'axe de la zone.
    Bords = rives et bords du carré (pas de frontière ouverte). Renvoie (maillage, carré, morceau de domaine maillé)."""
    from shapely.geometry import LineString, box
    if centre is None:
        z = ap.domaine.zone
        cx, cy = z.vers_xy(np.array([s]), np.array([0.0]))
    else:
        cx, cy = np.array([centre[0]]), np.array([centre[1]])
    carre = box(cx[0] - cote_m / 2, cy[0] - cote_m / 2, cx[0] + cote_m / 2, cy[0] + cote_m / 2)
    morceau = ap.domaine.polygone.intersection(carre)
    if morceau.is_empty:
        raise ValueError("Pas d'eau dans le carré d'aperçu : déplacer le centre.")
    if morceau.geom_type != "Polygon":
        morceau = max(getattr(morceau, "geoms", [morceau]), key=lambda g: g.area)
    champ = ap.champ(finesse)
    loin = LineString([(cx[0] + 1e7, cy[0]), (cx[0] + 1e7 + 1, cy[0])])      # aucune frontière ouverte
    m = triangulation.mailler(morceau, loin, loin, champ)
    return m, carre, morceau


# ---------------------------------------------------------------- maillage complet
@dataclass
class Resultat:
    apercu: Apercu
    finesse: tailles.Finesse
    prereglage: str
    maillage: triangulation.Maillage
    fond: fond_mod.FondNoeuds
    contour: list
    types_cli: list
    frontieres: list
    taille_cible: np.ndarray
    estimation: tailles.Estimation
    chemin_parent: Path
    controles: list = field(default_factory=list)
    dossier: Path | None = None
    interpolation: str = fond_mod.INTERPOLATION_DEFAUT

    @property
    def domaine(self) -> domaines.Domaine:
        return self.apercu.domaine

    @property
    def exporte(self) -> bool:
        return self.dossier is not None

    @property
    def rapport(self) -> Path | None:
        return self.dossier / exports.RAPPORT if self.dossier else None

    @property
    def ipobo(self) -> np.ndarray:
        ipobo = np.zeros(self.maillage.noeuds, dtype=np.int64)
        tous = np.concatenate(self.contour)
        ipobo[tous] = np.arange(1, len(tous) + 1)
        return ipobo


def calculer(ap: Apercu, finesse: tailles.Finesse, prereglage: str = "standard",
             chemin_parent: Path | None = None, interpolation: str = fond_mod.INTERPOLATION_DEFAUT) -> Resultat:
    """Maille le domaine, calcule le fond aux nœuds (interpolation : fond.INTERPOLATIONS) et les conditions aux
    limites. Rien n'est écrit."""
    chemin_parent = Path(chemin_parent or geometrie_parent())
    fond = ap.fond
    champ = ap.champ(finesse)
    d = ap.domaine
    codes = {triangulation.AMONT + k: ligne for k, (_, ligne) in enumerate(d.ouvertes)}
    noms = {triangulation.AMONT + k: nom for k, (nom, _) in enumerate(d.ouvertes)}
    m = triangulation.mailler(d.polygone, None, None, champ, ouvertes=codes)

    px, py, pc = _parent(str(chemin_parent))
    tailles_noeuds = champ(m.x, m.y)
    f = fond_mod.fond_aux_noeuds(m.x, m.y, fond.x.to_numpy(), fond.y.to_numpy(), fond.z.to_numpy(),
                                 px, py, pc, resolution_m=fond.attrs.get("resolution_m", 5.0),
                                 interpolation=interpolation, tailles_noeuds=tailles_noeuds)

    contour = triangulation.contour_ordonne(m)
    tous = np.concatenate(contour)
    types = ["cote_vitesses" if q in codes else "mur" for q in m.marque[tous]]
    frontieres = []
    for debut, fin, _ in cli.frontieres_liquides(types):
        code = int(m.marque[tous[debut]])
        frontieres.append({"rang": len(frontieres) + 1, "nom": noms.get(code, "?"),
                           "premier_rang_cli": debut + 1, "dernier_rang_cli": fin + 1, "noeuds": fin - debut + 1,
                           "type_cli": "cote_vitesses"})

    # estimation recalée sur le maillage réel
    est = ap.estimation(finesse)
    est = tailles.Estimation(m.noeuds, est.surfaces_m2, est.pas_de_temps_s, est.pas_48h,
                             tailles.minutes_calcul(m.noeuds, finesse.couches, est.pas_48h))
    resultat = Resultat(ap, finesse, prereglage, m, f, contour, types, frontieres, tailles_noeuds, est, chemin_parent,
                        interpolation=interpolation)
    resultat.controles = controler(resultat)
    return resultat


# ---------------------------------------------------------------- export
def nom_export(resultat: Resultat) -> str:
    return f"{resultat.domaine.zone.id}_{resultat.prereglage}_{fond_mod.INTERPOLATIONS[resultat.interpolation][0]}"


def _geojson(resultat: Resultat) -> dict:
    d = resultat.domaine
    z = d.zone
    objets = [("domaine", d.polygone)] + [(f"section {nom}", ligne) for nom, ligne in d.ouvertes]
    if not z.complet:
        xi, yi = z.vers_xy([z.s_min, z.s_max, z.s_max, z.s_min, z.s_min], [-3000, -3000, 3000, 3000, -3000])
        objets.append(("zone d'intérêt", shapely.geometry.Polygon(np.c_[xi, yi]).intersection(d.polygone)))
    return {"type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::2154"}},
            "features": [{"type": "Feature", "properties": {"nom": nom}, "geometry": mapping(g)} for nom, g in objets]}


def exporter(resultat: Resultat, forcer: bool = False) -> Resultat:
    """Écrit l'export du maillage. Refusé si un contrôle est bloquant (sauf forcer=True)."""
    if not ctl.exportable(resultat.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(resultat.controles))
    m, f, z = resultat.maillage, resultat.fond, resultat.domaine.zone
    parent = resultat.chemin_parent
    reglages = {"zone": z.en_dict(), "prereglage": resultat.prereglage, "finesse": resultat.finesse.en_dict(),
                "interpolation_fond": resultat.interpolation,
                "etendre_aux_leves": resultat.apercu.extension is not None,
                "geometrie_parent": {"fichier": parent.name, "octets": parent.stat().st_size}}
    fond_id = resultat.apercu.fond_export.id
    methode = resultat.apercu.fond.attrs.get("methode")
    if methode:          # fond à plusieurs méthodes : la méthode fait partie du maillage
        reglages["methode_fond"] = methode
    export = exports.creer(ETAPE, nom_export(resultat), entrees={"fond": fond_id}, reglages=reglages)
    dossier = export.dossier
    origine = (int(np.floor(m.x.min())), int(np.floor(m.y.min())))

    selafin.ecrire(dossier / "geometrie.slf", m.x, m.y, m.ikle, [("BOTTOM", "M")], [0.0], [[f.cote_ign69]],
                   titre=f"Garonne numerique : {z.nom}"[:72], ipobo=resultat.ipobo, origine=origine)
    cli.ecrire_cli(dossier / "conditions.cli", list(np.concatenate(resultat.contour)), resultat.types_cli)
    selafin.ecrire(dossier / "controle_fond.slf", m.x, m.y, m.ikle,
                   [("BOTTOM", "M"), ("PROFONDEUR ZH", "M"), ("DIST SONDAGE", "M"), ("ORIGINE FOND", ""),
                    ("TAILLE CIBLE", "M")], [0.0],
                   [[f.cote_ign69, f.profondeur_zh, f.distance_sondage, f.origine.astype(float), resultat.taille_cible]],
                   titre=f"Garonne numerique : controle du fond, {z.nom}"[:72], ipobo=resultat.ipobo, origine=origine)
    (dossier / "domaine.geojson").write_text(json.dumps(_geojson(resultat), ensure_ascii=False), encoding="utf-8")

    est = resultat.estimation
    export.manifeste.update(
        description=(f"Maillage {z.nom}, préréglage "
                     f"{tailles.LIBELLES_PREREGLAGES.get(resultat.prereglage, resultat.prereglage)}, fond interpolé : "
                     f"{fond_mod.INTERPOLATIONS[resultat.interpolation][1].lower()}"),
        crs="EPSG:2154", reference_verticale="BOTTOM en cote IGN69 (TELEMAC) ; PROFONDEUR ZH positive vers le bas",
        noeuds=m.noeuds, triangles=m.triangles, aire_km2=resultat.domaine.aire_km2,
        couches_verticales=resultat.finesse.couches,
        repartition_couches="resserrées près du fond, raison 1,2 (Gironde XL, user_mesh_transf.f)",
        pas_de_temps_propose_s=est.pas_de_temps_s, minutes_48h_estimees=round(est.minutes_48h, 1),
        frontieres_liquides=resultat.frontieres,
        extension_leves=(None if resultat.apercu.extension is None else
                         {"aire_m2": round(resultat.apercu.extension.aire_m2), "morceaux": resultat.apercu.extension.nb_ajouts,
                          "ecartes": resultat.apercu.extension.nb_ecartes, "detail": resultat.apercu.extension.texte()}),
        sections={nom: list(ligne.coords) for nom, ligne in resultat.domaine.ouvertes},
        origine_coordonnees=origine,
        fond={"id": fond_id, "dossier": str(resultat.apercu.fond_export.dossier), "methode": methode or "bathy_globale",
              "parts_origine": f.parts()},
        fichiers={"geometrie": "geometrie.slf", "conditions": "conditions.cli", "controle_fond": "controle_fond.slf",
                  "domaine": "domaine.geojson", "rapport": exports.RAPPORT},
        controles=[c.en_dict() for c in resultat.controles],
        bilan_controles=ctl.bilan(resultat.controles),
    )
    export.ecrire_manifeste()
    rapport.ecrire(resultat, export)
    resultat.dossier = dossier
    print(f"Export : {dossier}")
    print(f"Rapport : {resultat.rapport}")
    return resultat


def lancer(fond_export: exports.Export, zone: domaines.Zone, prereglage: str = "standard",
           finesse: tailles.Finesse | None = None, methode: str | None = None,
           interpolation: str = fond_mod.INTERPOLATION_DEFAUT, etendre: bool | None = None) -> Resultat:
    """Aperçu, maillage et export d'un coup (pour un script ou un test)."""
    finesse = finesse or tailles.prereglage(prereglage)
    return exporter(calculer(apercu(fond_export, zone, methode=methode, etendre=etendre), finesse, prereglage,
                             interpolation=interpolation))


def ouvrir(dossier: Path | str) -> dict:
    """Relit un export de maillage (pour l'étape 3)."""
    export = exports.ouvrir(dossier)
    return {"export": export, "manifeste": export.manifeste,
            "geometrie": selafin.Selafin.ouvrir(export.chemin("geometrie.slf")),
            "cli": cli.lire_cli(export.chemin("conditions.cli"))}


# ---------------------------------------------------------------- distance à la mer (le long du fleuve)
@lru_cache(maxsize=2)
def distance_a_la_mer(chemin: str | None = None):
    """Distance à la mer (m) **le long du fleuve**, en tout point : plus court chemin sur les arêtes du
    maillage de Gironde XL depuis sa frontière en mer. Sert à reconnaître l'aval (le plus près de la mer),
    même dans un méandre ou d'un bras à l'autre. Sans girgc93.cli : distance à vol d'oiseau à
    l'embouchure (moins sûre dans les méandres). Renvoie une fonction (x, y) -> distance."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree
    chemin = str(chemin or geometrie_parent())
    s = selafin.Selafin.ouvrir(chemin)
    n = s.npoin2
    x, y = s.x[:n], s.y[:n]
    arbre = cKDTree(np.c_[x, y])
    try:
        mer = dict(domaines.frontieres_parent(chemin))["mer"]
        sources = np.unique(arbre.query(np.asarray(mer.coords))[1])
        t = s.triangles_2d()
        a = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
        longueur = np.hypot(x[a[:, 0]] - x[a[:, 1]], y[a[:, 0]] - y[a[:, 1]])
        graphe = coo_matrix((longueur, (a[:, 0], a[:, 1])), shape=(n, n)).tocsr()
        distance = dijkstra(graphe, directed=False, indices=sources, min_only=True)
    except (FileNotFoundError, KeyError, ValueError):
        from garonne.maillage.carte import EMBOUCHURE
        distance = np.hypot(x - EMBOUCHURE[0], y - EMBOUCHURE[1])
    return lambda px, py: distance[arbre.query(np.c_[np.ravel(px), np.ravel(py)])[1]]
