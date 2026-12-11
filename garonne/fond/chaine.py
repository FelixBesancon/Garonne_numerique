"""
chaine.py : la chaîne complète, de la date cible à l'export du fond.

    catalogue -> sélection -> chargement des points -> assemblage -> masquage -> lissage -> recouvrements
              -> contrôles -> (aperçu dans le notebook) -> export

Repris de NOUVEAU_bathymetrie/bathymetrie/chaine.py. Le calcul et l'écriture sont maintenant
séparés, pour afficher un aperçu et les contrôles AVANT d'écrire quoi que ce soit :

    resultat = chaine.calculer(date_cible, ...)    # rien n'est écrit
    chaine.exporter(resultat)                      # écrit l'export
    chaine.lancer(date_cible, ...)                 # les deux d'un coup (comme avant)

Un export est rangé dans <données>/exports/1_bathymetrie/AAAAMMJJ_<sources>_<id>/ :
    bathy_globale.parquet / .xyz   le résultat (profondeur en m sous le zéro hydrographique)
    manifeste.json                 d'où vient le fond, réglages, contrôles (lu par les notebooks suivants)
    rapport.html                   le tableau de bord : à ouvrir en premier, liens vers tout le reste
    guide_parametres.html          « Comprendre les paramètres »
    carte_emprises.html            la carte interactive des levés
    rapport_selection.html         le levé retenu pour chaque zone, et pourquoi
    rapport_assemblage.html        cotes, répartition, lissage, frontières, recouvrements
    selection.csv, frontieres.csv, recouvrements.csv, masquage.csv, parametres.json
    sondages_bruts.parquet / .xyz  (optionnel) les sondages des levés retenus, un point par mesure,
                                    AVANT l'assemblage en grille (pas de moyenne par carré)

L'identifiant <id> dépend des réglages et des levés retenus : relancer la même date avec les mêmes
réglages et les mêmes levés remplace l'export ; changer un réglage en crée un autre, à côté.
"""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from garonne import controles as ctl
from garonne import exports
from garonne.fond import assemblage, catalogue, config, rapports, recouvrement, selection
from garonne.fond.controles import controler

ETAPE = "fonds"


@dataclass
class Resultat:
    """Ce que renvoient calculer() et lancer() : les tableaux produits et, après export, le dossier."""
    selection: pd.DataFrame
    grille: pd.DataFrame
    frontieres: pd.DataFrame
    recouvrements: pd.DataFrame
    parametres: dict
    points: pd.DataFrame | None = None
    masquage: pd.DataFrame = field(default_factory=pd.DataFrame)
    controles: list = field(default_factory=list)
    dossier: Path | None = None
    fichiers: dict = field(default_factory=dict)

    @property
    def exporte(self) -> bool:
        return self.dossier is not None

    @property
    def rapport(self) -> Path | None:
        return self.dossier / exports.RAPPORT if self.dossier else None


def empreinte_leves(retenus: pd.DataFrame) -> str:
    """Empreinte courte des levés retenus (identifiant et nombre de points de chacun).

    Elle entre dans l'identifiant de l'export : si le socle est reconstruit avec de nouveaux levés,
    le fond de la même date change d'identifiant au lieu d'écraser l'ancien sans le dire.
    """
    lignes = sorted(f"{l.identifiant}|{int(l.nb_points)}" for l in retenus.itertuples())
    return hashlib.sha1("\n".join(lignes).encode("utf-8")).hexdigest()[:12]


def calculer(
    date_cible: date | str,
    mode: str = "STRICT_ANTE",
    lisser: bool = True,
    bande_m: float = assemblage.BANDE_M,
    ecart_max_m: float = assemblage.ECART_MAX_M,
    masquer: bool = False,
    comblement_m: float = assemblage.COMBLEMENT_M,
    resolution_m: float = assemblage.RESOLUTION_M,
    sources: str = catalogue.SOURCE_DEFAUT,
) -> Resultat:
    """Calcule le fond à une date, sans rien écrire sur le disque.

    sources : d'où viennent les levés, une clé de catalogue.CHOIX_SOURCES (par défaut le socle Giros).
    masquer : retirer les carrés des levés secondaires situés dans l'emprise d'un levé prioritaire
        (ex. généraux sous le chenal ou sous une souille). Indépendant du lissage.
    comblement_m : pour définir l'emprise d'un levé, les trous de moins de 2 × comblement_m entre ses
        lignes de sondage sont comblés (25 m par défaut : lignes espacées jusqu'à 50 m).
    """
    catalogue.verifier_sources(sources)     # erreur claire si la clé est inconnue (avant tout calcul)
    date_cible = pd.Timestamp(date_cible).date()
    print(f"═══ Assemblage au {date_cible:%d/%m/%Y} – {catalogue.LIBELLES_SOURCES[sources]} – mode {mode} "
          f"– carrés de {resolution_m:g} m ═══")

    # 1. Catalogue
    cat = catalogue.construire_catalogue(sources)

    # 2. Sélection
    sel = selection.selectionner(cat, date_cible, mode=mode)
    selection.resumer(sel)
    retenus = sel[sel["statut"] != selection.ABSENT]
    if retenus.empty:
        raise RuntimeError("Aucun levé utilisable à cette date avec ce mode.")

    # 3. Points + assemblage
    points = catalogue.charger_points(retenus)
    grille = assemblage.assembler(points, resolution_m=resolution_m)
    assemblage.resumer(grille)

    # 4. Masquage des levés secondaires sous l'emprise des levés prioritaires (au choix)
    masquage = pd.DataFrame()
    if masquer:
        grille, masquage = assemblage.masquer_emprises(grille, comblement_m=comblement_m, resolution_m=resolution_m)
        nb = int(masquage["carres_masques"].sum()) if not masquage.empty else 0
        print(f"Masquage : {nb} carrés de levés secondaires retirés (comblement entre lignes {comblement_m:g} m)")

    # 5. Lissage des transitions (au choix) : ne touche que les vraies frontières qui restent
    frontieres = pd.DataFrame()
    if lisser:
        grille, frontieres = assemblage.lisser_transitions(grille, bande_m=bande_m, ecart_max_m=ecart_max_m,
                                                           resolution_m=resolution_m)
        nb_alertes = int(frontieres["alerte"].sum()) if not frontieres.empty else 0
        print(f"Lissage : {int(grille['lisse'].sum())} carrés lissés"
              + f", correction max {grille['dz'].abs().max():.2f} m, {nb_alertes} frontière(s) en alerte")

    # 6. Recouvrements (contrôle qualité : comparer les levés là où ils se superposent)
    paires = recouvrement.analyser(points, resolution_m=resolution_m)
    recouvrement.resumer(paires)

    parametres = dict(
        date_cible=str(date_cible), sources=sources, mode=mode, lisser=lisser, bande_m=bande_m,
        ecart_max_m=ecart_max_m, masquer=masquer, comblement_m=comblement_m, resolution_m=resolution_m,
        carres_masques=int(masquage["carres_masques"].sum()) if not masquage.empty else 0,
        surface_carre_m2=resolution_m ** 2, surface_min_alerte_m2=assemblage.SURFACE_MIN_M2,
        carres_min_alerte=assemblage.carres_minimum(resolution_m),
        # Sources réellement lues (ajout du 10/12/2026) : une source indisponible est écrite ici
        sources_utilisees=cat.attrs.get("sources_utilisees", []),
        sources_indisponibles=cat.attrs.get("sources_indisponibles", {}),
        empreinte_leves=empreinte_leves(retenus),
        genere_le=datetime.now(config.FUSEAU).isoformat(timespec="seconds"),
        nb_leves_catalogue=len(cat), nb_carres=len(grille),
    )
    resultat = Resultat(sel, grille, frontieres, paires, parametres, points=points, masquage=masquage)

    # 7. Contrôles avant export
    resultat.controles = controler(resultat)
    print(ctl.texte(resultat.controles))
    return resultat


# Réglages qui définissent un fond (et donc son identifiant). La date de calcul n'en fait pas partie.
CLES_REGLAGES = ("date_cible", "sources", "mode", "lisser", "bande_m", "ecart_max_m", "masquer",
                 "comblement_m", "resolution_m", "empreinte_leves")


def nom_export(parametres: dict) -> str:
    """Partie lisible du nom de dossier : AAAAMMJJ_<sources>."""
    return f"{pd.Timestamp(parametres['date_cible']):%Y%m%d}_{parametres['sources']}"


def exporter(resultat: Resultat, forcer: bool = False, sondages: bool = False) -> Resultat:
    """Écrit l'export du fond. Refusé si un contrôle est bloquant (sauf forcer=True).

    sondages : écrit aussi sondages_bruts.parquet/.xyz (ajout du 11/12/2026, option du formulaire,
        décochée par défaut) : les sondages des levés retenus, un point par mesure, avant
        l'assemblage en grille. N'affecte pas l'identifiant de l'export (ni bathy_globale) : ce
        n'est qu'un fichier de plus, pas un réglage du fond.
    """
    if not ctl.exportable(resultat.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(resultat.controles))
    p = resultat.parametres
    reglages = {cle: p[cle] for cle in CLES_REGLAGES}
    export = exports.creer(ETAPE, nom_export(p), entrees={}, reglages=reglages)
    dossier = export.dossier

    fichiers = assemblage.exporter(resultat.grille, dossier)
    resultat.selection.to_csv(dossier / "selection.csv", index=False)
    resultat.frontieres.to_csv(dossier / "frontieres.csv", index=False)
    resultat.recouvrements.to_csv(dossier / "recouvrements.csv", index=False)
    resultat.masquage.to_csv(dossier / "masquage.csv", index=False)
    if resultat.points is not None:
        recouvrement.carte(resultat.points, resultat.selection, resultat.recouvrements, resultat.grille,
                           resultat.frontieres, dossier / "carte_emprises.html")
        if sondages:
            fichiers.update(assemblage.exporter_points(resultat.points, dossier))
    (dossier / "parametres.json").write_text(json.dumps(p, indent=2, ensure_ascii=False), encoding="utf-8")

    # Manifeste : ce que les notebooks suivants lisent
    g = resultat.grille
    fichiers_manifeste = {"grille_parquet": "bathy_globale.parquet", "grille_xyz": "bathy_globale.xyz",
                          "selection": "selection.csv", "frontieres": "frontieres.csv",
                          "recouvrements": "recouvrements.csv", "masquage": "masquage.csv",
                          "parametres": "parametres.json", "carte": "carte_emprises.html", "rapport": exports.RAPPORT}
    if sondages:
        fichiers_manifeste.update(sondages_parquet="sondages_bruts.parquet", sondages_xyz="sondages_bruts.xyz")
    export.manifeste.update(
        description=f"Fond au {pd.Timestamp(p['date_cible']):%d/%m/%Y} ({catalogue.LIBELLES_SOURCES[p['sources']]})",
        reference_verticale="profondeur en m sous le zéro hydrographique local (positive vers le bas)",
        crs="EPSG:2154",
        emprise={"x_min": float(g["x"].min()), "x_max": float(g["x"].max()),
                 "y_min": float(g["y"].min()), "y_max": float(g["y"].max())},
        parametres=p,
        sondages_exportes=sondages,
        fichiers=fichiers_manifeste,
        controles=[c.en_dict() for c in resultat.controles],
        bilan_controles=ctl.bilan(resultat.controles),
    )
    export.ecrire_manifeste()

    # Rapports HTML (rapport.html en dernier : il affiche la taille des autres fichiers)
    rapports.generer(dossier, resultat.selection, g, resultat.frontieres, resultat.recouvrements, p,
                     controles=resultat.controles, manifeste=export.manifeste, masquage=resultat.masquage)

    resultat.dossier = dossier
    resultat.fichiers = {**fichiers, "rapport": dossier / exports.RAPPORT,
                         "manifeste": dossier / exports.MANIFESTE}
    print(f"Export : {dossier}")
    print(f"Tableau de bord : {resultat.rapport}")
    return resultat


def lancer(date_cible: date | str, **reglages) -> Resultat:
    """Calcule puis exporte le fond (comme le lancer() de NOUVEAU_bathymetrie)."""
    return exporter(calculer(date_cible, **reglages))


def ouvrir(dossier: Path | str) -> dict:
    """Relit un export de fond : manifeste, paramètres et grille (pour les notebooks suivants)."""
    export = exports.ouvrir(dossier)
    return {"export": export, "manifeste": export.manifeste,
            "grille": pd.read_parquet(export.chemin("bathy_globale.parquet"))}


def dernier_export(date_cible: date | str | None = None) -> exports.Export | None:
    """Le fond exporté le plus récent (pour une date cible donnée, si précisée)."""
    for export in exports.lister(ETAPE):
        if date_cible is None or export.manifeste.get("reglages", {}).get("date_cible") == str(
                pd.Timestamp(date_cible).date()):
            return export
    return None
