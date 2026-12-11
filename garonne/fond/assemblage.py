"""
assemblage.py – Fusionner les levés sélectionnés en une bathymétrie unique (bathy_globale).

Reprend le cœur du notebook 03_assemblage_v3 de l'ancien projet :
1. On découpe l'espace en une grille de carrés (la « maille », 5 m par défaut).
2. Chaque sondage tombe dans un carré.
3. Pour chaque carré, on ne garde que la famille prioritaire présente
   (souilles, puis chenal, puis généraux) et on fait la moyenne de ses Z.
4. Le carré est représenté par son centre : une ligne x, y, z par carré.

Seuls les carrés contenant au moins un sondage existent : pas d'interpolation entre sondages.

Ordre de priorité des familles (« levé prioritaire » / « levé secondaire »)
---------------------------------------------------------------------------
| Rang | Famille | Pourquoi |
|---|---|---|
| 1 | souilles | levées le plus souvent (souvent plusieurs fois par an), lignes serrées, au pied des quais |
| 2 | chenal | levé régulièrement pour la navigation, lignes d'environ 10 à 25 m |
| 3 | généraux | levés rarement (parfois plusieurs années d'écart), lignes espacées |

Quand deux levés couvrent le même endroit, le levé de rang le plus petit est le **levé prioritaire**,
l'autre le **levé secondaire**. Il ne s'agit pas de la précision du sondeur (souvent le même) : c'est un
ordre de confiance fondé sur la fréquence des levés, la densité des lignes et l'âge des données.
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import ndimage
from scipy.spatial import cKDTree

from garonne.fond import config

# Priorité des familles : 0 = prioritaire (souilles), 2 = généraux (même convention que l'ancien projet)
PRIORITE = {famille: rang for rang, famille in enumerate(reversed(config.FAMILLES))}

RESOLUTION_M = 5.0              # taille du carré par défaut (mètres) – celle du projet précédent
RESOLUTIONS_M = (2.5, 5.0, 10.0)  # tailles proposées dans le formulaire (résultats identiques au projet précédent à 5 m seulement)
DECIMALES = 3                   # arrondi des x, y, z exportés

# Seuil pour qu'un écart (frontière ou recouvrement) puisse lever une alerte : il faut que la comparaison
# porte sur une surface suffisante, sinon la médiane ne veut rien dire. Le seuil est exprimé en m² pour
# ne pas dépendre de la taille du carré (500 m² = 20 carrés de 5 m = 80 carrés de 2,5 m = 5 carrés de 10 m).
SURFACE_MIN_M2 = 500.0
MIN_CARRES = 3                  # plancher : jamais d'alerte sur 1 ou 2 carrés, quelle que soit leur taille


# Initiales des familles, pour les tableaux : « C ↔ G » = chenal (prioritaire) et généraux (secondaire)
INITIALES = {"souilles": "S", "chenal": "C", "generaux": "G"}


def sigle_familles(plus_fiable, moins_fiable) -> pd.Series:
    """« C ↔ G » : la famille prioritaire d'abord. Accepte deux colonnes (Series) de noms de familles."""
    return pd.Series(plus_fiable).map(INITIALES).str.cat(pd.Series(moins_fiable).map(INITIALES).to_numpy(), sep=" ↔ ")


def carres_minimum(resolution_m: float = RESOLUTION_M) -> int:
    """Le nombre de carrés qui correspond à SURFACE_MIN_M2 pour cette taille de carré (au moins MIN_CARRES)."""
    return max(MIN_CARRES, int(np.ceil(SURFACE_MIN_M2 / float(resolution_m) ** 2)))


def assembler(points: pd.DataFrame, resolution_m: float = RESOLUTION_M) -> pd.DataFrame:
    """La grille assemblée : une ligne par carré (x, y = centre du carré).

    points : le résultat de catalogue.charger_points(selection) – colonnes x, y, z, famille, zone_projet
    Colonnes produites : x, y, z, priorite, famille, zone_projet, nb_sondages
    """
    pts = points[["x", "y", "z", "famille", "zone_projet"]].assign(priorite=points["famille"].map(PRIORITE))
    r = float(resolution_m)

    requete = f"""
        WITH carres AS (                       -- chaque sondage -> le centre de son carré
            SELECT FLOOR(x / {r}) * {r} + {r} / 2 AS cx,
                   FLOOR(y / {r}) * {r} + {r} / 2 AS cy,
                   z, priorite, famille, zone_projet
            FROM pts
        ),
        meilleure AS (                         -- la famille prioritaire de chaque carré
            SELECT cx, cy, MIN(priorite) AS priorite FROM carres GROUP BY cx, cy
        )
        SELECT c.cx AS x, c.cy AS y, AVG(c.z) AS z, c.priorite,
               MIN(c.famille) AS famille,
               MIN(c.zone_projet) AS zone_projet, COUNT(*) AS nb_sondages
        FROM carres c JOIN meilleure m USING (cx, cy, priorite)
        GROUP BY c.cx, c.cy, c.priorite
        ORDER BY y DESC, x
    """
    with duckdb.connect() as con:
        con.register("pts", pts)
        return con.execute(requete).df()


def resumer(assemblage: pd.DataFrame) -> None:
    """Affiche le bilan : nombre de carrés et répartition par famille."""
    print(f"Assemblage : {len(assemblage):,} carrés".replace(",", " "))
    for famille, nb in assemblage["famille"].value_counts().items():
        print(f"  {famille:<10} {nb:>9,} ({nb / len(assemblage):.1%})".replace(",", " "))


def exporter(assemblage: pd.DataFrame, dossier: Path) -> dict[str, Path]:
    """Écrit bathy_globale.parquet (x, y, z, priorite) et bathy_globale.xyz (« x y z », sans en-tête)."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    sortie = assemblage[["x", "y", "z", "priorite"]].round({"x": DECIMALES, "y": DECIMALES, "z": DECIMALES})

    fichiers = {"parquet": dossier / "bathy_globale.parquet", "xyz": dossier / "bathy_globale.xyz"}
    sortie.to_parquet(fichiers["parquet"], index=False, compression="zstd")
    sortie[["x", "y", "z"]].to_csv(fichiers["xyz"], sep=" ", header=False, index=False)
    return fichiers


# Colonnes gardées pour les sondages bruts (option du formulaire, ajout du 11/12/2026) : de quel
# levé vient chaque point, en plus de x, y, z.
COLONNES_SONDAGES = ("x", "y", "z", "famille", "zone_projet", "date_mesure", "origine", "identifiant")


def exporter_points(points: pd.DataFrame, dossier: Path) -> dict[str, Path]:
    """Écrit sondages_bruts.parquet et sondages_bruts.xyz (option du formulaire, décochée par défaut).

    Les sondages des levés retenus, UN POINT PAR MESURE, avant tout assemblage en grille (pas de
    moyenne par carré, à la différence de bathy_globale) : pour retrouver le semis exact d'un levé
    (comparaison avec un autre système, contrôle fin).

    points : le résultat de catalogue.charger_points(selection), donc resultat.points de chaine.calculer().
    """
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    sortie = points[list(COLONNES_SONDAGES)].round({"x": DECIMALES, "y": DECIMALES, "z": DECIMALES})

    fichiers = {"sondages_parquet": dossier / "sondages_bruts.parquet", "sondages_xyz": dossier / "sondages_bruts.xyz"}
    sortie.to_parquet(fichiers["sondages_parquet"], index=False, compression="zstd")
    sortie[["x", "y", "z"]].to_csv(fichiers["sondages_xyz"], sep=" ", header=False, index=False)
    return fichiers


# ── Masquage des levés secondaires sous l'emprise des levés prioritaires ─────
COMBLEMENT_M = 25.0     # comblement des trous entre lignes de sondage pour définir l'emprise d'un levé


def _disque(rayon_cellules: int) -> np.ndarray:
    k = np.arange(-rayon_cellules, rayon_cellules + 1)
    return (k[:, None] ** 2 + k[None, :] ** 2) <= rayon_cellules ** 2


def masquer_emprises(grille: pd.DataFrame, comblement_m: float = COMBLEMENT_M,
                     resolution_m: float = RESOLUTION_M) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Retire les carrés des levés secondaires situés dans l'emprise d'un levé prioritaire.

    Emprise d'un levé : la zone qu'il couvre, trous entre ses lignes de sondage compris. On la calcule
    sur la grille : les carrés du levé sont élargis de `comblement_m`, puis resserrés d'autant (une
    « fermeture »). Les trous de moins de 2 × comblement_m entre deux lignes sont comblés, sans que
    l'emprise déborde vers l'extérieur.

    Ensuite, tout carré d'un levé secondaire (rang de priorité plus grand) situé dans cette emprise est
    retiré : seul le levé prioritaire décrit le fond à cet endroit. Les souilles servent de référence
    comme les autres (des généraux posés sur une souille sont retirés). Indépendant du lissage, qui peut
    ensuite adoucir la frontière au bord de l'emprise.

    Renvoie (grille sans les carrés masqués, bilan) ; bilan : une ligne par couple (levé secondaire,
    levé prioritaire) avec le nombre de carrés masqués.
    """
    grille = grille.reset_index(drop=True)
    r = float(resolution_m)
    vides = pd.DataFrame(columns=["famille", "zone_projet", "famille_prioritaire", "zone_prioritaire", "carres_masques"])
    if grille.empty:
        return grille, vides
    ix = np.floor(grille["x"].to_numpy() / r).astype(np.int64)
    iy = np.floor(grille["y"].to_numpy() / r).astype(np.int64)
    prio = grille["priorite"].to_numpy()
    rayon = max(1, int(np.ceil(comblement_m / r)))
    disque = _disque(rayon)
    masque = np.zeros(len(grille), dtype=bool)
    par = np.full(len(grille), None, dtype=object)
    familles = grille["famille"].to_numpy()

    for (rang, zone), lignes in grille.groupby(["priorite", "zone_projet"], sort=True).indices.items():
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
        return grille, vides
    m = grille.loc[masque, ["famille", "zone_projet"]].copy()
    m[["famille_prioritaire", "zone_prioritaire"]] = pd.Series(par[masque], index=m.index).str.split("\x1f", expand=True)
    bilan = (m.groupby(["famille", "zone_projet", "famille_prioritaire", "zone_prioritaire"])
             .size().rename("carres_masques").reset_index().sort_values("carres_masques", ascending=False))
    return grille[~masque].reset_index(drop=True), bilan.reset_index(drop=True)


# ── Transitions entre levés ──────────────────────────────────────────────────
BANDE_M = 100.0         # largeur de la zone de mélange le long d'une frontière (mètres)
NB_VOISINS = 4          # nb de carrés prioritaires utilisés pour estimer la profondeur « d'en face »
ECART_MAX_M = 1.0       # au-delà, l'écart est considéré comme un vrai relief (berge, talus) : pas de lissage
CONTACT_M = 50.0        # distance max pour mesurer l'écart au contact d'une frontière (bilan)
SEUIL_ALERTE_M = 0.5    # écart médian au contact au-delà duquel une frontière est signalée (bilan)
SANS_LISSAGE = ("souilles",)  # familles dont les bords sont une vraie marche (fosses draguées) : jamais lissées
# Ancien masquage « de proximité » (NOUVEAU_bathymetrie), lié au lissage : gardé pour l'étude
# notebooks 1_bathymetrie/etudes/etude_masquage_generaux. Le formulaire utilise masquer_emprises().
RAYON_MASQUAGE_M = 20.0


def lisser_transitions(
    grille: pd.DataFrame, bande_m: float = BANDE_M, ecart_max_m: float = ECART_MAX_M,
    resolution_m: float = RESOLUTION_M, masquer: bool = False, rayon_masquage_m: float = RAYON_MASQUAGE_M,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Adoucit les marches entre un levé secondaire et un levé prioritaire voisin.

    Le paramètre masquer est l'ANCIEN masquage « de proximité » de NOUVEAU_bathymetrie (carrés à moins de
    rayon_masquage_m d'un carré prioritaire, souilles exclues), gardé pour reproduire l'étude
    1_bathymetrie/etudes/etude_masquage_generaux. La chaîne utilise masquer_emprises() à la place.

    Pour chaque carré d'une famille secondaire situé à moins de bande_m d'un carré prioritaire :
    - z_haute = profondeur « d'en face » : moyenne des NB_VOISINS carrés prioritaires les plus
      proches, pondérée par l'inverse de la distance
    - si masquer=True et la distance au carré prioritaire le plus proche <= rayon_masquage_m :
        le carré est écarté du résultat (« seuls les levés les plus précis sont pris en compte »
        là où ils se superposent : des généraux à quelques mètres du chenal n'apportent rien de plus,
        et restaient sinon « intercalés » entre les carrés du chenal, voir la section 6 du guide des paramètres).
        Masquage ignoré par défaut (masquer=False) : comportement inchangé.
    - sinon, ecart = z_haute - z (la « marche ») :
        si |ecart| <= ecart_max_m (petit décalage, typiquement des levés d'âges différents) :
            w = 1 - distance / bande_m   (1 au contact de la frontière, 0 au bord de la bande)
            nouveau z = z + w * ecart
        sinon (grand écart = vrai relief : berge, talus…) : on ne touche à rien.
    Les carrés de la famille prioritaire ne sont jamais modifiés.
    Les familles de SANS_LISSAGE (les souilles) sont ignorées : leurs bords sont du vrai relief
    (fosses draguées au pied des quais), on ne les mélange ni ne les masque avec ce qui les entoure
    (et elles ne servent jamais de référence pour masquer ou lisser un levé voisin).

    resolution_m : la taille des carrés de la grille, pour convertir le seuil d'alerte en m² (bilan).
    rayon_masquage_m : doit être <= bande_m (un carré masqué le serait de toute façon lissé sinon).
    Renvoie (grille lissée et démasquée, bilan par frontière).
    Colonnes ajoutées : z_origine, dz, distance_frontiere, zone_voisine, ecart, lisse.
    """
    if masquer and rayon_masquage_m > bande_m:
        raise ValueError(f"rayon_masquage_m ({rayon_masquage_m:g} m) doit être <= bande_m ({bande_m:g} m)")

    # Correction du 10/12/2026 : les carrés sont repérés plus bas par leur POSITION (np.flatnonzero),
    # mais modifiés avec .loc, qui lit des ÉTIQUETTES d'index. Les deux coïncident seulement si l'index
    # est 0, 1, 2… (cas de assembler()). On renumérote pour que ce soit toujours vrai.
    grille = grille.reset_index(drop=True)
    grille["z_origine"] = grille["z"]
    grille[["dz", "distance_frontiere", "ecart"]] = [0.0, np.nan, np.nan]
    grille["zone_voisine"] = None
    grille["lisse"] = False
    grille["masque"] = False

    xy = grille[["x", "y"]].to_numpy()
    z_origine = grille["z_origine"].to_numpy()
    priorites = grille["priorite"].to_numpy()
    zones = grille["zone_projet"].to_numpy()
    sans_lissage = grille["famille"].isin(SANS_LISSAGE).to_numpy()

    for priorite in sorted(np.unique(priorites))[1:]:             # toutes sauf la prioritaire
        haute = np.flatnonzero((priorites < priorite) & ~sans_lissage)
        basse = np.flatnonzero((priorites == priorite) & ~sans_lissage)
        if len(haute) == 0 or len(basse) == 0:
            continue

        # Les k carrés prioritaires les plus proches de chaque carré secondaire (dans la bande)
        k = min(NB_VOISINS, len(haute))
        dist, idx = cKDTree(xy[haute]).query(xy[basse], k=k, distance_upper_bound=bande_m)
        dist, idx = dist.reshape(len(basse), k), idx.reshape(len(basse), k)

        dans_bande = np.isfinite(dist[:, 0])
        dist, idx, basse = dist[dans_bande], idx[dans_bande], basse[dans_bande]

        # Profondeur « d'en face » : moyenne pondérée par l'inverse de la distance
        trouves = np.isfinite(dist)
        poids = np.where(trouves, 1.0 / np.maximum(dist, 1e-6), 0.0)
        z_voisins = np.where(trouves, z_origine[haute[np.minimum(idx, len(haute) - 1)]], 0.0)
        z_haute = (poids * z_voisins).sum(axis=1) / poids.sum(axis=1)

        # Masquage : indépendant de l'écart, c'est une question de proximité (levé redondant), pas de relief
        a_masquer = masquer & (dist[:, 0] <= rayon_masquage_m)

        ecart = z_haute - z_origine[basse]
        a_lisser = ~a_masquer & (np.abs(ecart) <= ecart_max_m)
        w = 1.0 - dist[:, 0] / bande_m
        dz = np.where(a_lisser, w * ecart, 0.0)

        grille.loc[basse, "z"] = z_origine[basse] + dz
        grille.loc[basse, "dz"] = dz
        grille.loc[basse, "distance_frontiere"] = dist[:, 0]
        grille.loc[basse, "ecart"] = ecart
        grille.loc[basse, "zone_voisine"] = zones[haute[idx[:, 0]]]
        grille.loc[basse, "lisse"] = a_lisser
        grille.loc[basse, "masque"] = a_masquer

    bilan = _bilan_frontieres(grille, resolution_m)
    grille = grille[~grille["masque"]].reset_index(drop=True)
    return grille, bilan


def _bilan_frontieres(grille: pd.DataFrame, resolution_m: float = RESOLUTION_M) -> pd.DataFrame:
    """Une ligne par frontière (levé secondaire modifié ↔ levé prioritaire voisin).

    ecart_contact_median : la « marche » typique au contact (carrés lissés à moins de CONTACT_M ;
    les carrés « relief » et les carrés masqués sont exclus, leur écart ne reflète pas un décalage) ;
    un écart important et régulier sur toute une frontière fait penser à un décalage
    de référence entre levés plutôt qu'à l'évolution des fonds → alerte,
    à condition que la marche ait été mesurée sur au moins SURFACE_MIN_M2 (voir carres_minimum)
    pour que la médiane ait un sens.
    carres_masques : carrés du levé secondaire écartés par l'ancien masquage (voir lisser_transitions).
    """
    concernes = grille[grille["zone_voisine"].notna()]
    if concernes.empty:
        return pd.DataFrame()
    au_contact = concernes["ecart"].where((concernes["distance_frontiere"] <= CONTACT_M) & concernes["lisse"])
    bilan = (
        concernes.assign(ecart_contact=au_contact)
        .groupby(["zone_projet", "zone_voisine"])
        .agg(carres_lisses=("lisse", "sum"),
             carres_non_lisses=("lisse", lambda s: (~s).sum()),
             carres_masques=("masque", "sum"),
             dz_max=("dz", lambda s: s.abs().max()),
             ecart_contact_median=("ecart_contact", "median"),
             carres_contact=("ecart_contact", "count"))
        .reset_index()
    )
    # « relief » = ni lissé, ni masqué (un carré masqué n'est pas compté deux fois)
    bilan["carres_relief"] = bilan["carres_non_lisses"] - bilan["carres_masques"]
    bilan = bilan.drop(columns="carres_non_lisses")
    bilan["surface_contact_m2"] = bilan["carres_contact"] * float(resolution_m) ** 2
    # Familles des deux côtés (la zone voisine est la prioritaire) : « C ↔ G »
    famille_de = grille.drop_duplicates("zone_projet").set_index("zone_projet")["famille"]
    bilan["famille"] = bilan["zone_projet"].map(famille_de)
    bilan["famille_voisine"] = bilan["zone_voisine"].map(famille_de)
    bilan["familles"] = sigle_familles(bilan["famille_voisine"], bilan["famille"]).to_numpy()
    # Surface suffisante pour conclure (sinon la ligne est seulement indicative, grisée dans les rapports)
    bilan["suffisant"] = bilan["carres_contact"] >= carres_minimum(resolution_m)
    bilan["alerte"] = (bilan["ecart_contact_median"].abs() > SEUIL_ALERTE_M) & bilan["suffisant"]
    # Tri : d'abord les frontières mesurées sur une surface suffisante, puis par marche décroissante
    bilan["_tri"] = bilan["ecart_contact_median"].abs().fillna(-1)
    return (bilan.sort_values(["suffisant", "_tri"], ascending=False).drop(columns="_tri")
            .reset_index(drop=True))
