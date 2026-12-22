"""
chaine.py : la chaîne complète, de la date cible à l'export du fond.

    catalogue -> sélection -> chargement des points -> méthodes d'export (bruts / grille, exclusion des
              levés secondaires, lissage des grilles) -> recouvrements -> contrôles -> (aperçu) -> export

Repris de NOUVEAU_bathymetrie/bathymetrie/chaine.py. Le calcul et l'écriture sont maintenant
séparés, pour afficher un aperçu et les contrôles AVANT d'écrire quoi que ce soit :

    resultat = chaine.calculer(date_cible, ...)    # rien n'est écrit
    chaine.exporter(resultat)                      # écrit l'export
    chaine.lancer(date_cible, ...)                 # les deux d'un coup (comme avant)

Un export est rangé dans <données>/exports/1_bathymetrie/AAAAMMJJ_<sources>_<id>/ :
    <methode>/<methode>.parquet / .xyz   le résultat de chaque méthode demandée (profondeur en m sous le
                                   zéro hydrographique), avec masquage.csv (exclusion par emprise) et
                                   frontieres.csv (lissage) ; voir methodes.py
    manifeste.json                 d'où vient le fond, réglages, contrôles (lu par les notebooks suivants)
    rapport.html                   le tableau de bord : à ouvrir en premier, liens vers tout le reste
    guide_parametres.html          « Comprendre les paramètres »
    carte_emprises.html            la carte interactive des levés
    rapport_selection.html         le levé retenu pour chaque zone, et pourquoi
    rapport_assemblage.html        cotes, répartition, lissage, frontières, recouvrements
    selection.csv, recouvrements.csv, parametres.json

Avant le 11/12/2026, le résultat était bathy_globale.parquet / .xyz à la racine (aujourd'hui la méthode
grille_priorite_carre, ou grille_emprise avec le masquage) : ces exports restent lisibles.

L'identifiant <id> dépend des réglages, des méthodes demandées et des levés retenus : relancer la même date avec les mêmes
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
from garonne.fond import assemblage, catalogue, config, methodes as meth, rapports, recouvrement, selection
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
    methodes: dict = field(default_factory=dict)     # {nom: methodes.Methode}, les méthodes à exporter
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
    masquer: bool | None = None,
    comblement_m: float = assemblage.COMBLEMENT_M,
    resolution_m: float = assemblage.RESOLUTION_M,
    sources: str = catalogue.SOURCE_DEFAUT,
    methodes: list[str] | None = None,
    representation: str | None = None,
    exclusions: list[str] | None = None,
) -> Resultat:
    """Calcule le fond à une date, sans rien écrire sur le disque.

    sources : d'où viennent les levés, une clé de catalogue.CHOIX_SOURCES (par défaut le socle Giros).
    representation, exclusions : la façon habituelle de choisir les méthodes d'export (voir methodes.py) :
        representation="grille" (exclusions parmi "aucune", "priorite_carre", "emprise") ou "bruts"
        ("aucune", "emprise") ; une ou plusieurs exclusions ; par défaut grille + priorite_carre (le
        comportement historique). Le lissage ne touche que les grilles : pour des points bruts, lisser
        vaut toujours False (sans objet).
    methodes : les mêmes, écrites en entier (["grille_priorite_carre", "grille_emprise"]) ; une seule
        représentation par export.
    masquer : ancien réglage, gardé pour les scripts : sans « methodes », masquer=True équivaut à
        ["grille_emprise"] et masquer=False à ["grille_priorite_carre"].
    comblement_m : pour définir l'emprise d'un levé, les trous de moins de 2 × comblement_m entre ses
        lignes de sondage sont comblés (25 m par défaut : lignes espacées jusqu'à 50 m).
    """
    catalogue.verifier_sources(sources)     # erreur claire si la clé est inconnue (avant tout calcul)
    if representation is not None or exclusions is not None:
        methodes = meth.construire(representation or "grille", exclusions or ["priorite_carre"])
    if methodes is None:
        methodes = ["grille_emprise"] if masquer else list(meth.DEFAUT)
    methodes = meth.normaliser(methodes)
    ref = meth.reference(methodes)
    rep_export = meth.representation_de(methodes)
    lisser = bool(lisser and rep_export == "grille")      # points bruts : jamais lissés (sans objet)
    date_cible = pd.Timestamp(date_cible).date()
    print(f"═══ Assemblage au {date_cible:%d/%m/%Y} – {catalogue.LIBELLES_SOURCES.get(sources, sources)} – mode {mode} "
          f"– carrés de {resolution_m:g} m ═══")

    # 1. Catalogue
    cat = catalogue.construire_catalogue(sources)

    # 2. Sélection
    sel = selection.selectionner(cat, date_cible, mode=mode)
    selection.resumer(sel)
    retenus = sel[sel["statut"] != selection.ABSENT]
    if retenus.empty:
        raise RuntimeError("Aucun levé utilisable à cette date avec ce mode.")

    # 3. Points, puis chaque méthode d'export (assemblage, exclusion des levés secondaires, lissage)
    points = catalogue.charger_points(retenus)
    produites = meth.produire(points, methodes + ([ref] if ref not in methodes else []), resolution_m, lisser,
                              bande_m, ecart_max_m, comblement_m)
    for nom, m in produites.items():
        print(f"Méthode {nom} : {len(m.donnees):,} {meth.unite(nom)}".replace(",", " ")
              + (f", {m.retires:,} retirés".replace(",", " ") if m.retires else "")
              + (f", {int(m.donnees['lisse'].sum())} carrés lissés" if "lisse" in m.donnees else "")
              + ("" if nom in methodes else f" ({meth.NOTE_GRILLE_CONTROLE})"))
    reference = produites[ref]
    grille, masquage, frontieres = reference.donnees, reference.masquage, reference.frontieres
    assemblage.resumer(grille)

    # 6. Recouvrements (contrôle qualité : comparer les levés là où ils se superposent)
    paires = recouvrement.analyser(points, resolution_m=resolution_m)
    recouvrement.resumer(paires)

    parametres = dict(
        date_cible=str(date_cible), sources=sources, mode=mode, lisser=lisser, bande_m=bande_m,
        ecart_max_m=ecart_max_m, masquer=any(m.endswith("_emprise") for m in methodes),
        comblement_m=comblement_m, resolution_m=resolution_m,
        representation=rep_export, methodes=methodes, methode_reference=ref,
        # Retirés par l'exclusion « emprise », méthode par méthode (jamais un total global : 11/12/2026)
        carres_masques_par_methode={n: int(m.retires) for n, m in produites.items()
                                    if n in methodes and n.startswith("grille_") and n.endswith("_emprise")},
        points_masques_par_methode={n: int(m.retires) for n, m in produites.items()
                                    if n in methodes and n.startswith("bruts_") and n.endswith("_emprise")},
        surface_carre_m2=resolution_m ** 2, surface_min_alerte_m2=assemblage.SURFACE_MIN_M2,
        carres_min_alerte=assemblage.carres_minimum(resolution_m),
        # Sources réellement lues (ajout du 10/12/2026) : une source indisponible est écrite ici
        sources_utilisees=cat.attrs.get("sources_utilisees", []),
        sources_indisponibles=cat.attrs.get("sources_indisponibles", {}),
        empreinte_leves=empreinte_leves(retenus),
        genere_le=datetime.now(config.FUSEAU).isoformat(timespec="seconds"),
        nb_leves_catalogue=len(cat),
        # La grille sur laquelle portent les contrôles d'espacement et de profondeur
        grille_controle=dict(methode=ref, livree=ref in methodes, nb_carres=len(grille),
                             role="méthode livrée, grille des contrôles qualité" if ref in methodes
                             else meth.NOTE_GRILLE_CONTROLE),
    )
    resultat = Resultat(sel, grille, frontieres, paires, parametres, points=points, masquage=masquage,
                        methodes={n: produites[n] for n in methodes})
    parametres["resume_methodes"] = {n: m.resume() for n, m in resultat.methodes.items()}

    # 7. Contrôles avant export
    resultat.controles = controler(resultat)
    print(ctl.texte(resultat.controles))
    return resultat


# Réglages qui définissent un fond (et donc son identifiant). La date de calcul n'en fait pas partie.
CLES_REGLAGES = ("date_cible", "sources", "mode", "lisser", "bande_m", "ecart_max_m", "methodes",
                 "comblement_m", "resolution_m", "empreinte_leves")


def nom_export(parametres: dict) -> str:
    """Partie lisible du nom de dossier : AAAAMMJJ_<sources>."""
    return f"{pd.Timestamp(parametres['date_cible']):%Y%m%d}_{parametres['sources']}"


def exporter(resultat: Resultat, forcer: bool = False, sondages: bool = False) -> Resultat:
    """Écrit l'export du fond : un sous-dossier par méthode, et les rapports communs.
    Refusé si un contrôle est bloquant (sauf forcer=True).

    sondages : réglage du 11/12/2026 au matin, remplacé le jour même par la représentation « bruts »
        (methodes=["bruts_aucune"]) : un export n'a plus qu'une représentation.
    """
    if sondages:
        raise ValueError("sondages=True est remplacé par la représentation « bruts » : "
                         "chaine.calculer(..., methodes=[\"bruts_aucune\"]) dans un export à part.")
    if not ctl.exportable(resultat.controles) and not forcer:
        raise RuntimeError("Export refusé : un contrôle est bloquant.\n" + ctl.texte(resultat.controles))
    p = resultat.parametres
    reglages = {cle: p[cle] for cle in CLES_REGLAGES}
    export = exports.creer(ETAPE, nom_export(p), entrees={}, reglages=reglages)
    dossier = export.dossier

    fichiers_methodes = {nom: meth.ecrire(m, dossier) for nom, m in resultat.methodes.items()}
    resultat.selection.to_csv(dossier / "selection.csv", index=False)
    resultat.recouvrements.to_csv(dossier / "recouvrements.csv", index=False)
    if resultat.points is not None:
        recouvrement.carte(resultat.points, resultat.selection, resultat.recouvrements, resultat.grille,
                           resultat.frontieres, dossier / "carte_emprises.html")
    (dossier / "parametres.json").write_text(json.dumps(p, indent=2, ensure_ascii=False), encoding="utf-8")

    # Manifeste : ce que les notebooks suivants lisent
    g = resultat.grille
    grilles = [n for n in resultat.methodes if n.startswith("grille_")]
    export.manifeste.update(
        description=f"Fond au {pd.Timestamp(p['date_cible']):%d/%m/%Y} ({catalogue.LIBELLES_SOURCES.get(p['sources'], p['sources'])})",
        reference_verticale="profondeur en m sous le zéro hydrographique local (positive vers le bas)",
        crs="EPSG:2154",
        emprise={"x_min": float(g["x"].min()), "x_max": float(g["x"].max()),
                 "y_min": float(g["y"].min()), "y_max": float(g["y"].max())},
        parametres=p,
        methodes={nom: {**resultat.methodes[nom].resume(), "fichiers": f} for nom, f in fichiers_methodes.items()},
        methode_maillage=grilles[0] if grilles else next(iter(resultat.methodes)),
        fichiers={"selection": "selection.csv", "recouvrements": "recouvrements.csv", "parametres": "parametres.json",
                  "carte": "carte_emprises.html", "rapport": exports.RAPPORT},
        controles=[c.en_dict() for c in resultat.controles],
        bilan_controles=ctl.bilan(resultat.controles),
    )
    export.ecrire_manifeste()

    # Rapports HTML (rapport.html en dernier : il affiche la taille des autres fichiers)
    rapports.generer(dossier, resultat.selection, g, resultat.frontieres, resultat.recouvrements, p,
                     controles=resultat.controles, manifeste=export.manifeste, masquage=resultat.masquage,
                     methodes=resultat.methodes)

    resultat.dossier = dossier
    resultat.fichiers = {**{f"{nom}_{cle}": dossier / chemin for nom, f in fichiers_methodes.items()
                            for cle, chemin in f.items()},
                         "rapport": dossier / exports.RAPPORT, "manifeste": dossier / exports.MANIFESTE}
    print(f"Export : {dossier}")
    print(f"Méthodes : {', '.join(resultat.methodes)}")
    print(f"Tableau de bord : {resultat.rapport}")
    return resultat


def lancer(date_cible: date | str, **reglages) -> Resultat:
    """Calcule puis exporte le fond (comme le lancer() de NOUVEAU_bathymetrie)."""
    return exporter(calculer(date_cible, **reglages))


def methodes_exportees(export: exports.Export) -> list[str]:
    """Les méthodes d'un fond exporté ; [] pour un export d'avant le 11/12/2026 (bathy_globale à la racine)."""
    return list(export.manifeste.get("methodes", {}))


def lire_methode(export: exports.Export, methode: str | None = None) -> pd.DataFrame:
    """Les données d'une méthode d'un fond exporté (par défaut celle proposée pour le maillage).
    Un export d'avant le 11/12/2026 n'a qu'une grille : bathy_globale.parquet."""
    noms = methodes_exportees(export)
    if not noms:
        if methode not in (None, "bathy_globale"):
            raise ValueError(f"Ce fond d'avant le 11/12/2026 n'a qu'une grille (bathy_globale), pas {methode!r}")
        return pd.read_parquet(export.chemin("bathy_globale.parquet"))
    methode = methode or export.manifeste.get("methode_maillage") or noms[0]
    if methode not in noms:
        raise ValueError(f"Méthode {methode!r} absente de ce fond (disponibles : {', '.join(noms)})")
    return pd.read_parquet(export.dossier / export.manifeste["methodes"][methode]["fichiers"]["parquet"])


def ouvrir(dossier: Path | str, methode: str | None = None) -> dict:
    """Relit un export de fond : manifeste, paramètres et grille (pour les notebooks suivants)."""
    export = exports.ouvrir(dossier)
    return {"export": export, "manifeste": export.manifeste, "grille": lire_methode(export, methode)}


def dernier_export(date_cible: date | str | None = None) -> exports.Export | None:
    """Le fond exporté le plus récent (pour une date cible donnée, si précisée)."""
    for export in exports.lister(ETAPE):
        if date_cible is None or export.manifeste.get("reglages", {}).get("date_cible") == str(
                pd.Timestamp(date_cible).date()):
            return export
    return None
