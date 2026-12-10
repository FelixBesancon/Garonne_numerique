"""
catalogue.py – La liste unique de tous les levés disponibles, toutes sources confondues.

Réunit les catalogues des sources choisies en un seul tableau (une ligne par levé),
et écarte les doublons : si un même levé (même famille, même zone, même date de début)
existe dans deux sources, on garde celui de la source prioritaire.

Choix des sources (CHOIX_SOURCES) :
- « socle »        : le socle construit depuis Giros (par défaut)
- « socle_vigie »  : le socle + Vigie, Vigie prioritaire en cas de doublon
- « vigie »        : Vigie seul (pour plus tard : Vigie n'a pas encore les généraux ni l'historique)
- « ancien_socle » : l'ancien socle, pour comparaison

Fonctions publiques :
- construire_catalogue(sources)   : le tableau de tous les levés
- charger_points(leves)    : les points d'une sélection de levés, quelle que soit leur source
"""

import pandas as pd

from garonne.fond import config
from garonne.fond.sources import socle, vigie

# Une clé = un levé. Deux lignes avec la même clé sont considérées comme le même levé.
CLE_LEVE = ["famille", "zone_projet", "date_mesure"]

# Les choix proposés : pour chacun, les sources à réunir, dans l'ordre de priorité (la première gagne)
CHOIX_SOURCES = {
    "socle": ["socle"],
    "socle_vigie": ["vigie", "socle"],
    "vigie": ["vigie"],
    "ancien_socle": ["ancien_socle"],
}
SOURCE_DEFAUT = "socle"
LIBELLES_SOURCES = {
    "socle": "Socle Giros",
    "socle_vigie": "Socle Giros + Vigie (Vigie prioritaire)",
    "vigie": "Vigie seul",
    "ancien_socle": "Ancien socle (comparaison)",
}

# Comment lister les levés de chaque source, et comment charger leurs points
_LISTER = {
    "vigie": vigie.lister_leves,
    "socle": lambda: socle.lister_leves(config.DOSSIER_SOCLE, origine="socle"),
    "ancien_socle": lambda: socle.lister_leves(config.DOSSIER_SOCLE_ANCIEN, origine="ancien_socle"),
}
_CHARGER = {"vigie": vigie.charger_points, "socle": socle.charger_points, "ancien_socle": socle.charger_points}


def _lister_source(nom: str, indisponibles: dict | None = None) -> pd.DataFrame:
    """Le catalogue d'une source. Si elle est indisponible, on prévient et on continue sans elle.

    Correction du 10/12/2026 : la raison est aussi rangée dans `indisponibles` ({source: message}),
    reportée dans les attributs du catalogue (attrs["sources_indisponibles"]), puis dans les réglages,
    le manifeste et les contrôles de l'export. Avant, elle n'était qu'affichée : un fond demandé
    « socle + Vigie » pouvait être produit sans Vigie, et le noter quand même « socle + Vigie ».
    """
    try:
        return _LISTER[nom]()
    except Exception as erreur:
        print(f"⚠️ Source « {nom} » indisponible, ignorée : {erreur}")
        if indisponibles is not None:
            indisponibles[nom] = f"{type(erreur).__name__} : {erreur}"
        return pd.DataFrame()


def verifier_sources(sources: str) -> None:
    """Erreur claire si la clé de sources est inconnue (ajout du 10/12/2026)."""
    if sources not in CHOIX_SOURCES:
        raise ValueError(f"Sources inconnues : {sources!r} (choix possibles : {', '.join(CHOIX_SOURCES)})")


def construire_catalogue(sources: str = SOURCE_DEFAUT, afficher_doublons: bool = False) -> pd.DataFrame:
    """Tous les levés des sources choisies, sans doublon, triés par famille, zone et date.

    sources : une clé de CHOIX_SOURCES (« socle », « socle_vigie », « vigie », « ancien_socle »)
    afficher_doublons=True : affiche la liste des levés écartés car présents dans deux sources.
    """
    verifier_sources(sources)
    priorite = CHOIX_SOURCES[sources]
    indisponibles: dict[str, str] = {}
    tous = pd.concat([_lister_source(nom, indisponibles) for nom in priorite], ignore_index=True)
    if tous.empty:
        raise RuntimeError(f"Aucune source disponible ({LIBELLES_SOURCES[sources]}) : "
                           "impossible de construire le catalogue.")

    # Les levés sans zone ou sans date ne peuvent pas être sélectionnés : on les écarte
    tous = tous.dropna(subset=CLE_LEVE)

    # Doublons : on trie par priorité de source, puis on garde la première ligne de chaque clé
    tous["_rang"] = tous["origine"].map(priorite.index)
    tous = tous.sort_values("_rang")
    doublon = tous.duplicated(subset=CLE_LEVE, keep="first")

    print(f"Catalogue : {(~doublon).sum()} levés "
          f"({', '.join(f'{n} {k}' for k, n in tous.loc[~doublon, 'origine'].value_counts().items())})"
          f" – {doublon.sum()} doublon(s) écarté(s)")
    if afficher_doublons and doublon.any():
        print(tous.loc[doublon, ["origine", *CLE_LEVE, "nb_points", "source"]].to_string(index=False))

    resultat = (
        tous.loc[~doublon]
        .drop(columns="_rang")
        .sort_values(["famille", "zone_projet", "date_mesure"])
        .reset_index(drop=True)
    )
    resultat.attrs.update(sources=sources, sources_utilisees=[n for n in priorite if n not in indisponibles],
                          sources_indisponibles=indisponibles)
    return resultat


def charger_points(leves: pd.DataFrame) -> pd.DataFrame:
    """Les points des levés donnés (des lignes du catalogue), quelle que soit leur source.

    Chaque point garde la trace de son levé : famille, zone_projet, date_mesure, origine.
    """
    morceaux = []
    for origine, groupe in leves.groupby("origine"):
        points = _CHARGER[origine](groupe["identifiant"].tolist())
        infos = groupe[["identifiant", "origine", *CLE_LEVE]]
        morceaux.append(points.merge(infos, on="identifiant", how="left"))
    return pd.concat(morceaux, ignore_index=True)


# ── Emprises (ex-index spatial de l'ancien projet) ──────────────────────────────────────
COLONNES_EMPRISE = ["x_min", "x_max", "y_min", "y_max"]


def ajouter_emprises(leves: pd.DataFrame) -> pd.DataFrame:
    """Ajoute à chaque levé son emprise : le rectangle x_min, x_max, y_min, y_max (Lambert 93).

    Les emprises sont gardées dans config.FICHIER_EMPRISES : seules celles des levés
    nouveaux (ou modifiés, c.-à-d. dont le nombre de points a changé) sont calculées.
    """
    fichier = config.FICHIER_EMPRISES
    cle = ["identifiant", "nb_points"]

    if fichier.exists():
        connues = pd.read_parquet(fichier)
        deja = leves[cle].merge(connues[cle], on=cle, how="inner")
        a_calculer = leves[~leves.set_index(cle).index.isin(deja.set_index(cle).index)]
    else:
        connues = pd.DataFrame(columns=cle + COLONNES_EMPRISE)
        a_calculer = leves

    if not a_calculer.empty:
        print(f"Calcul des emprises de {len(a_calculer)} levé(s)…")
        points = charger_points(a_calculer)
        nouvelles = (
            points.groupby("identifiant")
            .agg(x_min=("x", "min"), x_max=("x", "max"), y_min=("y", "min"), y_max=("y", "max"))
            .reset_index()
            .merge(a_calculer[cle], on="identifiant")
        )
        # On remplace les anciennes valeurs des levés recalculés, on garde les autres
        connues = pd.concat(
            [connues[~connues["identifiant"].isin(nouvelles["identifiant"])], nouvelles],
            ignore_index=True,
        ).astype({"nb_points": "int64", **{c: "float64" for c in COLONNES_EMPRISE}})
        fichier.parent.mkdir(parents=True, exist_ok=True)
        connues.to_parquet(fichier, index=False)

    return leves.merge(connues[cle + COLONNES_EMPRISE], on=cle, how="left")
