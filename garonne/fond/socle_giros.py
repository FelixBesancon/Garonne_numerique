"""
socle_giros.py : construction du socle des levés depuis Giros (étape 0, notebook 0_socle/0_socle.ipynb).

Trois temps, chacun appelé par un bouton du notebook :

1. ranger(...)      : les .zip téléchargés sur Giros, déposés tels quels dans entrees/giros_telechargements/,
                      sont ouverts et leur contenu rangé dans entrees/giros/ (sans jamais rien écraser) ;
2. analyser(...)    : inventaire des fichiers .xyz (nom, dates, zone, contenu), décisions automatiques,
                      corrections manuelles (corrections_giros.csv) et fichiers restant à trancher ;
3. construire(...)  : écriture du socle (un Parquet par levé), contrôles, rapport.html et manifeste.json.

La lecture des noms (analyser_nom et ses fonctions) vient de l'ancien notebook construction_socle.ipynb,
sans changement de règle.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from html import escape
from pathlib import Path, PurePosixPath

import numpy as np
import pandas as pd

from garonne import config as config_projet
from garonne import controles as ctl
from garonne.controles import ATTENTION, BLOQUANT, OK, Controle
from garonne.fond import config, zones
from garonne.fond.sources import socle
from garonne.fond.sources.giros import EMPRISE_X, EMPRISE_Y, analyser_contenu, lire_xyz

# ---------------------------------------------------------------- dossiers
DOSSIER_BRUT = config.DOSSIER_GIROS_BRUT
DOSSIER_TELECHARGEMENTS = config_projet.dossier_entree("giros_telechargements")
FICHIER_CORRECTIONS = config.RACINE_PROJET / "0_socle" / "corrections_giros.csv"
FICHIER_INVENTAIRE = "inventaire_giros.csv"
DEJA_RANGES = "deja_ranges"                       # sous-dossier des téléchargements une fois rangés

# Dossiers de premier niveau de Giros (en plus des années, 2022 à l'année en cours)
DOSSIERS_FIXES = ("GENERAUX", "QUAIS", "ZONE TERMINAL VERDON")
PREMIERE_ANNEE = 2022
FICHIERS_PARASITES = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini", ".ipynb_checkpoints"}
PROFONDEUR_ARCHIVES = 3                           # archives dans des archives : jusqu'à 3 niveaux


# ================================================================ 1. ranger les téléchargements
def _cle(texte: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", unicodedata.normalize("NFKD", texte).encode("ascii", "ignore")
                  .decode().upper()).strip("_")


def dossier_haut(nom: str) -> str | None:
    """Le nom de dossier de premier niveau de Giros que désigne `nom` (« 2023 », « GENERAUX »…), sinon None."""
    if re.fullmatch(r"20\d\d", nom.strip()):
        return nom.strip()
    for fixe in DOSSIERS_FIXES:
        if _cle(nom) == _cle(fixe):
            return fixe
    return None


def dossiers_attendus(annee: int | None = None) -> list[str]:
    annee = annee or date.today().year
    return [str(a) for a in range(PREMIERE_ANNEE, annee + 1)] + list(DOSSIERS_FIXES)


def chemin_range(parties: tuple[str, ...], indice: str = "") -> PurePosixPath | None:
    """Où ranger un fichier, d'après son chemin dans l'archive ou le dossier déposé.

    On cherche le premier dossier de Giros connu (une année, GENERAUX…) et on garde le chemin à partir de
    lui : « Félix-2022/2022/octobre/x.xyz » -> « 2022/octobre/x.xyz ». Si aucun n'apparaît, `indice` (la fin
    du nom de l'archive, « Félix-2022 » -> « 2022 ») sert de dossier de premier niveau. None sinon."""
    parties = tuple(unicodedata.normalize("NFC", p) for p in parties if p not in ("", ".", ".."))
    for i, p in enumerate(parties[:-1]):
        haut = dossier_haut(p)
        if haut:
            return PurePosixPath(haut, *parties[i + 1:])
    haut = dossier_haut(indice) if indice else None
    return PurePosixPath(haut, *parties) if haut and len(parties) > 1 else None


def _nom_membre(info: zipfile.ZipInfo) -> str:
    """Nom d'un fichier d'archive, accents compris (archives sans l'indicateur UTF-8 : relu en UTF-8)."""
    nom = info.filename
    if not info.flag_bits & 0x800:
        try:
            nom = nom.encode("cp437").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return unicodedata.normalize("NFC", nom)


def _empreinte(chemin: Path) -> str:
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


@dataclass
class Rangement:
    """Bilan d'un rangement : chemins relatifs à DOSSIER_BRUT, et ce qui est resté de côté."""
    sources: list = field(default_factory=list)           # (nom déposé, "rangé" / "gardé dans le dépôt")
    ajoutes: list = field(default_factory=list)
    identiques: list = field(default_factory=list)
    conflits: list = field(default_factory=list)          # (chemin rangé, source)
    hors_rangement: list = field(default_factory=list)    # (source, chemin dans la source)
    erreurs: list = field(default_factory=list)           # (source, motif)
    manquants: list = field(default_factory=list)
    controles: list = field(default_factory=list)


def _poser(flux, cible: Path, rel: str, source: str, bilan: Rangement) -> bool:
    """Copie un fichier à sa place, sans jamais écraser un fichier différent. True si rien n'a coincé."""
    cible.parent.mkdir(parents=True, exist_ok=True)
    temporaire = cible.with_name(cible.name + ".en_cours")
    h = hashlib.sha256()
    with open(temporaire, "wb") as f:
        for bloc in iter(lambda: flux.read(1 << 20), b""):
            h.update(bloc)
            f.write(bloc)
    if cible.exists():
        temporaire.unlink()
        if _empreinte(cible) == h.hexdigest():
            bilan.identiques.append(rel)
            return True
        bilan.conflits.append((rel, source))
        return False
    temporaire.rename(cible)
    bilan.ajoutes.append(rel)
    return True


def _ranger_archive(archive, nom: str, destination: Path, bilan: Rangement, profondeur: int = 0) -> bool:
    ok = True
    indice = Path(nom).stem.rsplit("-", 1)[-1]
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            membre = _nom_membre(info)
            parties = PurePosixPath(membre).parts
            if FICHIERS_PARASITES & set(parties):
                continue
            if membre.lower().endswith(".zip") and profondeur < PROFONDEUR_ARCHIVES:
                try:
                    ok &= _ranger_archive(io.BytesIO(z.read(info)), f"{nom} > {membre}", destination, bilan,
                                          profondeur + 1)
                except zipfile.BadZipFile as erreur:
                    bilan.erreurs.append((f"{nom} > {membre}", f"archive illisible ({erreur})"))
                    ok = False
                continue
            rel = chemin_range(parties, indice)
            if rel is None:
                bilan.hors_rangement.append((nom, membre))
                ok = False
                continue
            with z.open(info) as flux:
                ok &= _poser(flux, destination / rel, rel.as_posix(), nom, bilan)
    return ok


def _ranger_dossier(dossier: Path, destination: Path, bilan: Rangement) -> bool:
    ok = True
    for f in sorted(dossier.rglob("*")):
        rel_source = f.relative_to(dossier.parent)
        if not f.is_file() or FICHIERS_PARASITES & set(rel_source.parts) or f.name.endswith(".en_cours"):
            continue
        if f.suffix.lower() == ".zip":
            try:
                ok &= _ranger_archive(f, f"{dossier.name}/{f.relative_to(dossier).as_posix()}", destination, bilan, 1)
            except zipfile.BadZipFile as erreur:
                bilan.erreurs.append((rel_source.as_posix(), f"archive illisible ({erreur})"))
                ok = False
            continue
        rel = chemin_range(rel_source.parts)
        if rel is None:
            bilan.hors_rangement.append((dossier.name, f.relative_to(dossier).as_posix()))
            ok = False
            continue
        with open(f, "rb") as flux:
            ok &= _poser(flux, destination / rel, rel.as_posix(), dossier.name, bilan)
    return ok


def ranger(depot: Path | None = None, destination: Path | None = None, supprimer: bool = False,
           annee: int | None = None) -> Rangement:
    """Range tout ce qui a été déposé dans `depot` (archives .zip de Giros, ou dossiers déjà dézippés).

    - un fichier déjà présent et identique est sauté ; un fichier présent mais différent n'est JAMAIS
      écrasé (conflit signalé, la source reste dans le dépôt pour qu'on tranche) ;
    - une archive illisible est signalée, les autres continuent ;
    - une source rangée sans accroc part dans depot/deja_ranges/ (ou est supprimée si `supprimer`).
    """
    depot = Path(depot or DOSSIER_TELECHARGEMENTS)
    destination = Path(destination or DOSSIER_BRUT)
    depot.mkdir(parents=True, exist_ok=True)
    destination.mkdir(parents=True, exist_ok=True)
    bilan = Rangement()
    for source in sorted(depot.iterdir()):
        if source.name in FICHIERS_PARASITES or source.name == DEJA_RANGES or source.name.endswith(".en_cours"):
            continue
        try:
            if source.is_dir():
                ok = _ranger_dossier(source, destination, bilan)
            elif source.suffix.lower() == ".zip":
                ok = _ranger_archive(source, source.name, destination, bilan)
            else:
                bilan.hors_rangement.append((source.name, source.name))
                ok = False
        except (zipfile.BadZipFile, OSError) as erreur:
            bilan.erreurs.append((source.name, f"illisible ({erreur})"))
            ok = False
        if ok:
            if supprimer:
                shutil.rmtree(source) if source.is_dir() else source.unlink()
            else:
                (depot / DEJA_RANGES).mkdir(exist_ok=True)
                cible = depot / DEJA_RANGES / source.name
                if cible.exists():
                    shutil.rmtree(cible) if cible.is_dir() else cible.unlink()
                shutil.move(str(source), str(cible))
        bilan.sources.append((source.name, "rangé" if ok else "gardé dans le dépôt"))

    presents = {_cle(p.name) for p in destination.iterdir() if p.is_dir()}
    bilan.manquants = [d for d in dossiers_attendus(annee) if _cle(d) not in presents]
    bilan.controles = controles_rangement(bilan)
    return bilan


def controles_rangement(b: Rangement) -> list[Controle]:
    c = []
    if not b.sources:
        c.append(Controle("Téléchargements", OK, "rien à ranger dans le dossier de dépôt"))
    else:
        c.append(Controle("Téléchargements", OK, f"{len(b.sources)} déposé(s) : {len(b.ajoutes)} fichier(s) ajouté(s), "
                                                  f"{len(b.identiques)} déjà présent(s) à l'identique"))
    if b.erreurs:
        c.append(Controle("Archives illisibles", BLOQUANT,
                          "; ".join(f"{s} : {m}" for s, m in b.erreurs) + ". Les retélécharger depuis Giros."))
    if b.conflits:
        c.append(Controle("Fichiers en conflit", ATTENTION,
                          f"{len(b.conflits)} fichier(s) déjà présent(s) avec un contenu différent, NON écrasé(s) : "
                          + ", ".join(r for r, _ in b.conflits[:5]) + (" …" if len(b.conflits) > 5 else "")
                          + ". Comparer les deux versions, puis remplacer à la main si besoin."))
    if b.hors_rangement:
        c.append(Controle("Fichiers impossibles à ranger", ATTENTION,
                          f"{len(b.hors_rangement)} fichier(s) hors d'un dossier de Giros connu (année, GENERAUX, QUAIS, "
                          "ZONE TERMINAL VERDON) : télécharger le dossier de premier niveau entier, pas un sous-dossier"))
    c.append(Controle("Dossiers de Giros", ATTENTION if b.manquants else OK,
                      ("manquants : " + ", ".join(b.manquants) + " (à télécharger sur Giros, un dossier à la fois)")
                      if b.manquants else "tous présents : " + ", ".join(dossiers_attendus())))
    return c


# ================================================================ 2. lire les noms de fichiers
MOIS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
        "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}
# Mots du nom qui signalent un levé particulier (gardés dans la colonne « drapeaux »)
DRAPEAUX = ("partiel", "non_valide", "complement", "extrait", "ancienne_coupure", "mouillage", "controle", "alerte")
# Mots qui accompagnent le nom de zone sans en faire partie
SUFFIXES = {"MCN", "RTK", "controle", "alerte", "partiel", "partielle"}


def normaliser(texte: str) -> str:
    """Sans accents ; espaces, tirets et virgules -> « _ » ; pas de « _ » en double."""
    texte = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    texte = re.sub(r"[\s\-,]+", "_", texte)
    return re.sub(r"_+", "_", texte).strip("_")


def annee_mois_du_dossier(chemin: Path) -> tuple:
    """L'année et le mois des dossiers parents. Ex : 2026/05 mai/… -> (2026, 5)."""
    annee = mois = None
    for partie in chemin.parts[:-1]:
        p = normaliser(partie).lower()
        if re.fullmatch(r"20\d\d", p):
            annee = int(p)
        m = re.fullmatch(r"(\d{1,2})?_?([a-z]+)", p)
        if m and m.group(2) in MOIS:
            mois = MOIS[m.group(2)]
    return annee, mois


def lire_dates(jetons: list, annee: int, mois: int, jour: int) -> tuple:
    """Date de début, puis les jours supplémentaires qui suivent dans le nom.

    « 5_6_et_8 » (jours du même mois), « 30_et_01_07 » ou « au_06_23 » (mois + jour),
    « 29_et_02 » (on passe au mois suivant), « 17_et_11 » (jours dans le désordre).
    Renvoie (début, fin, jetons restants = la zone et les suffixes).
    """
    debut = fin = date(annee, mois, jour)
    m_courant, i = mois, 0
    while i < len(jetons) and (jetons[i].isdigit() or jetons[i] in ("et", "au")):
        if jetons[i] in ("et", "au"):
            i += 1
            continue
        # « et 05_04 » / « au 06_23 » : deux nombres = un mois et un jour
        if (i + 1 < len(jetons) and jetons[i + 1].isdigit() and i > 0 and jetons[i - 1] in ("au", "et")
                and m_courant <= int(jetons[i]) <= 12 and int(jetons[i + 1]) <= 31):
            m_courant, j = int(jetons[i]), int(jetons[i + 1])
            i += 2
        else:
            j = int(jetons[i])
            i += 1
            if j > 31:
                break
        a = annee
        if j < fin.day and m_courant == fin.month:
            if fin.day >= 20 and j <= 12:          # « 29_et_02 » : mois suivant
                m_courant += 1
            else:                                  # « 17_et_11 » : même mois, jours dans le désordre
                debut = min(debut, date(annee, m_courant, j))
                continue
        if m_courant > 12:
            m_courant, a = 1, annee + 1
        try:
            fin = max(fin, date(a, m_courant, j))
        except ValueError:
            break
    return debut, fin, jetons[i:]


def analyser_nom(chemin: Path) -> dict:
    """Tout ce qu'on peut déduire du nom et des dossiers d'un fichier (chemin relatif à DOSSIER_BRUT)."""
    nom = normaliser(chemin.stem)
    annee_dossier, mois_dossier = annee_mois_du_dossier(chemin)
    info = dict(fichier=unicodedata.normalize("NFC", chemin.as_posix()), annee_dossier=annee_dossier,
                mois_dossier=mois_dossier, hyd=None, famille=None, zone_projet=None, zone_brute=None,
                date_debut=None, date_fin=None, date_source=None)
    bas = nom.lower()
    info["drapeaux"] = ",".join(d for d in DRAPEAUX if d in bas) or None
    info["methode"] = "+".join(m for m in ("MCN", "RTK") if re.search(rf"(^|_|[a-z]){m}(_|$)", nom)) or None

    # ── Généraux : GXF + n° de feuille, années ──
    g = re.search(r"GXF_?(\d\d)", nom, re.IGNORECASE)
    if g:
        info.update(famille="generaux", zone_projet=f"GXF{g.group(1)}", zone_brute=nom)
        annees = [int(a) for a in re.findall(r"(?<!\d)(20\d\d)(?!\d)", nom)]
        if annees:
            info.update(date_debut=date(min(annees), 1, 1), date_fin=date(max(annees), 12, 31),
                        date_source="annees du nom")
        return info

    # ── Chenal et souilles : [HYDnnn_ | nn_] AAAA_MM_JJ [jours…] _Zone [_MCN|_RTK] ──
    m = re.match(r"HYD(\d+)_", nom)
    info["hyd"] = int(m.group(1)) if m else None
    nom = re.sub(r"^HYD\d+_", "", nom)
    nom = re.sub(r"^\d{1,2}_(?=20\d\d_)", "", nom)          # numéro d'ordre « 01_2024_… »

    jetons = nom.split("_")
    reste = jetons
    try:
        if re.fullmatch(r"20\d\d", jetons[0]):
            debut, fin, reste = lire_dates(jetons[3:], int(jetons[0]), int(jetons[1]), int(jetons[2]))
            info["date_source"] = "nom"
        elif jetons[0].isdigit() and jetons[1].isdigit() and annee_dossier:      # année absente du nom
            debut, fin, reste = lire_dates(jetons[2:], annee_dossier, int(jetons[0]), int(jetons[1]))
            info["date_source"] = "nom + année du dossier"
        else:
            raise ValueError
        info.update(date_debut=debut, date_fin=fin)
    except (ValueError, IndexError):
        pass

    reste = [re.sub(r"(?<=[a-z])(MCN|RTK)$", "", j) for j in reste]           # « PauillacMCN »
    zone = "_".join(j for j in reste if j not in SUFFIXES and not re.fullmatch(r"\d{1,2}m", j))
    info["zone_brute"] = zone
    if zone:
        famille, zone_projet, _ = zones.identifier_zone(zone)
        info.update(famille=famille, zone_projet=zone_projet)
    return info


# ================================================================ 3. analyser (inventaire + décisions)
COLONNES_INVENTAIRE = ["fichier", "decision", "motif", "famille", "zone_projet", "date_debut", "date_fin", "etiquette",
                       "hyd", "methode", "nb_points", "espacement_m", "z_min", "z_median", "z_max", "x_min", "x_max",
                       "y_min", "y_max", "drapeaux", "sha256"]
MOTIF_COPIE = "copie exacte de "
MOTIF_VERSION = "ancienne version de "


def inventorier(dossier: Path | None = None, progression=None) -> pd.DataFrame:
    """Une ligne par fichier .xyz : ce que dit son nom et ce que contient le fichier."""
    dossier = Path(dossier or DOSSIER_BRUT)
    fichiers = sorted(p for p in dossier.rglob("*") if p.suffix.lower() == ".xyz"
                      and not FICHIERS_PARASITES & set(p.parts))
    lignes = []
    for k, p in enumerate(fichiers):
        lignes.append({**analyser_nom(p.relative_to(dossier)), **analyser_contenu(p)})
        if progression:
            progression(k + 1, len(fichiers))
    inv = pd.DataFrame(lignes)
    if inv.empty:
        return inv
    for colonne in ("date_debut", "date_fin"):
        inv[colonne] = pd.to_datetime(inv[colonne])
    for colonne in ("erreur_lecture", "hors_estuaire"):
        if colonne not in inv:
            inv[colonne] = None
    return inv


def lire_corrections(fichier: Path | None = None) -> pd.DataFrame:
    corrections = pd.read_csv(fichier or FICHIER_CORRECTIONS, sep=";", dtype=str).fillna("")
    corrections["fichier"] = corrections["fichier"].map(lambda f: unicodedata.normalize("NFC", f))
    return corrections


TYPES_CORRECTION = {
    "zone mal écrite": "Le nom de zone du fichier n'est pas reconnu (faute de frappe, ancien nom, deux zones citées) : "
                       "on le rattache à la zone où tombe la plus grande part de ses points.",
    "levé cumulé": "Le fichier regroupe plusieurs campagnes (« février, mars et 22/04 ») : on le date du dernier "
                   "jour, celui où le fond décrit était à jour.",
    "mauvais dossier": "Le fichier est rangé dans un dossier de Giros qui ne correspond pas à son contenu (un levé de "
                       "chenal parmi les généraux) : on corrige sa famille, comme dans Vigie.",
    "complément de feuille": "Le fichier couvre une bande que la feuille ne couvre pas : zone à part, pour qu'il "
                             "complète la feuille au lieu de la remplacer.",
    "morceau de feuille": "Extrait ou levé local d'un mouillage : il porte le nom d'une feuille entière. Gardé, il "
                          "passerait pour la feuille la plus récente et remplacerait toute la feuille dans le fond à "
                          "date. Exclu.",
    "levé non validé": "Marqué « non validé » par les hydrographes : exclu.",
    "autre": "Voir le motif.",
}


def _type_correction(c: pd.Series) -> str:
    """Le genre de choix fait, pour regrouper et expliquer les corrections (clé de TYPES_CORRECTION)."""
    m = unicodedata.normalize("NFKD", c["motif"].lower()).encode("ascii", "ignore").decode()
    if c["action"] == "exclure":
        if "non valid" in m:
            return "levé non validé"
        if "extrait" in m or "mouillage" in m or "morceau" in m:
            return "morceau de feuille"
        return "autre"
    if "complement" in m:
        return "complément de feuille"
    if c["famille"]:
        return "mauvais dossier"
    if c["date_debut"] or c["date_fin"]:
        return "levé cumulé"
    if c["zone_projet"]:
        return "zone mal écrite"
    return "autre"


def corrections_expliquees(fichier: Path | None = None) -> pd.DataFrame:
    """Les corrections manuelles, regroupées par genre de choix, lisibles sans lancer l'analyse."""
    c = lire_corrections(fichier)
    if c.empty:
        return pd.DataFrame(columns=["type", "fichier", "ce qui change", "motif"])

    def change(l):
        if l["action"] == "exclure":
            return "exclu du socle"
        morceaux = [f"famille {l['famille']}" if l["famille"] else "", f"zone {l['zone_projet']}" if l["zone_projet"] else "",
                    f"du {l['date_debut']} au {l['date_fin']}" if l["date_debut"] else "",
                    f"étiquette {l['etiquette']}" if l["etiquette"] else ""]
        return ", ".join(m for m in morceaux if m)

    vue = pd.DataFrame({"type": c.apply(_type_correction, axis=1), "fichier": c["fichier"],
                        "ce qui change": c.apply(change, axis=1), "motif": c["motif"]})
    ordre = {t: i for i, t in enumerate(TYPES_CORRECTION)}
    return vue.sort_values("type", key=lambda s: s.map(ordre), kind="stable").reset_index(drop=True)


@dataclass
class Analyse:
    inventaire: pd.DataFrame
    decisions: pd.DataFrame
    revue: pd.DataFrame                  # une ligne par correction manuelle : avant, après, motif, état
    a_trancher: pd.DataFrame
    nouveaux: pd.DataFrame               # fichiers absents du socle précédent (empreinte inconnue)
    controles: list = field(default_factory=list)

    @property
    def gardes(self) -> pd.DataFrame:
        return self.decisions[self.decisions["decision"] == "garder"]

    @property
    def exclus(self) -> pd.DataFrame:
        return self.decisions[self.decisions["decision"] == "exclure"]


def _valeur(v) -> str:
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT:
        return "?"
    if isinstance(v, pd.Timestamp):
        return f"{v:%d/%m/%Y}"
    return str(v)


def decider(inventaire: pd.DataFrame, corrections: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Décision pour chaque fichier (garder / exclure, motif), et la revue des corrections manuelles.

    Ordre : corrections manuelles d'abord, puis règles automatiques (copies exactes, anciennes versions)."""
    decisions = inventaire.copy()
    decisions["decision"], decisions["motif"] = "garder", None
    decisions["etiquette"] = np.where(decisions["drapeaux"].fillna("").str.contains("partiel"), "partiel", None)
    illisibles = decisions["erreur_lecture"].notna()
    decisions.loc[illisibles, ["decision", "motif"]] = ["exclure", "illisible"]
    decisions.loc[illisibles, "motif"] = "illisible : " + decisions.loc[illisibles, "erreur_lecture"].astype(str)

    revue = []
    for _, c in corrections.iterrows():
        ligne = decisions["fichier"] == c["fichier"]
        entree = dict(fichier=c["fichier"], type=_type_correction(c), action=c["action"], motif=c["motif"])
        if not ligne.any():
            revue.append({**entree, "avant": "", "apres": "", "etat": "fichier absent de Giros (ignorée)"})
            continue
        avant = decisions[ligne].iloc[0]
        decisions.loc[ligne, "motif"] = "correction manuelle : " + c["motif"]
        if c["action"] == "exclure":
            decisions.loc[ligne, "decision"] = "exclure"
            revue.append({**entree, "avant": f"{_valeur(avant['zone_projet'])}, {_valeur(avant['date_debut'])}",
                          "apres": "exclu", "etat": "appliquée"})
            continue
        changements = []
        for colonne, libelle in (("famille", "famille"), ("zone_projet", "zone"), ("etiquette", "étiquette")):
            if c[colonne]:
                changements.append((libelle, _valeur(avant[colonne]), c[colonne]))
                decisions.loc[ligne, colonne] = c[colonne]
        for colonne, libelle in (("date_debut", "début"), ("date_fin", "fin")):
            if c[colonne]:
                changements.append((libelle, _valeur(avant[colonne]), _valeur(pd.Timestamp(c[colonne]))))
                decisions.loc[ligne, colonne] = pd.Timestamp(c[colonne])
        if c["zone_projet"] and not c["famille"]:          # la famille suit la zone (référentiel)
            decisions.loc[ligne, "famille"] = zones.identifier_zone(c["zone_projet"])[0]
        revue.append({**entree, "avant": " ; ".join(f"{l} {a}" for l, a, _ in changements),
                      "apres": " ; ".join(f"{l} {n}" for l, _, n in changements), "etat": "appliquée"})

    # ── Règle 1 : copies exactes -> on garde le plus ancien ──
    candidats = decisions[(decisions["decision"] == "garder")].sort_values(["date_debut", "fichier"])
    for _, groupe in candidats.groupby("sha256"):
        original = groupe.iloc[0]
        for i in groupe.index[1:]:
            decisions.loc[i, ["decision", "motif"]] = ["exclure", MOTIF_COPIE + original["fichier"]]

    # ── Règle 2 : deux versions d'un même levé -> on garde celle qui finit le plus tard, puis le HYD le plus élevé ──
    candidats = decisions[(decisions["decision"] == "garder") & decisions["famille"].isin(["chenal", "souilles"])]
    candidats = candidats.sort_values(["date_fin", "hyd"], ascending=False, na_position="last")
    for _, groupe in candidats.groupby(["zone_projet", "date_debut"]):
        retenue = groupe.iloc[0]
        for i in groupe.index[1:]:
            decisions.loc[i, ["decision", "motif"]] = ["exclure", MOTIF_VERSION + retenue["fichier"]]
    colonnes_revue = ["type", "fichier", "action", "avant", "apres", "motif", "etat"]
    return decisions, pd.DataFrame(revue, columns=colonnes_revue)


def ligne_correction(l: pd.Series) -> str:
    """Une ligne toute prête pour corrections_giros.csv, à compléter (zone, date…) et justifier."""
    return f"{l['fichier']};corriger;;{'' if pd.isna(l['zone_projet']) else l['zone_projet']};;;;MOTIF À ÉCRIRE"


def analyser(dossier: Path | None = None, corrections: Path | None = None, socle_precedent: Path | None = None,
             progression=None) -> Analyse:
    """Inventaire + décisions, sans rien écrire."""
    inventaire = inventorier(dossier, progression)
    if inventaire.empty:
        vide = pd.DataFrame(columns=COLONNES_INVENTAIRE)
        a = Analyse(inventaire, vide, pd.DataFrame(), vide, vide)
        a.controles = [Controle("Fichiers Giros", BLOQUANT, f"aucun fichier .xyz dans {dossier or DOSSIER_BRUT} : "
                                "ranger d'abord les téléchargements (section 3)")]
        return a
    decisions, revue = decider(inventaire, lire_corrections(corrections))
    gardes = decisions[decisions["decision"] == "garder"]
    a_trancher = gardes[gardes["zone_projet"].isna() | gardes["date_debut"].isna() | gardes["famille"].isna()]
    precedent = Path(socle_precedent or config.DOSSIER_SOCLE) / FICHIER_INVENTAIRE
    if precedent.exists():
        connus = set(pd.read_csv(precedent, usecols=["sha256"])["sha256"])
        nouveaux = inventaire[~inventaire["sha256"].isin(connus)]
    else:
        nouveaux = inventaire                  # premier socle : tout est nouveau
    a = Analyse(inventaire, decisions, revue, a_trancher, nouveaux)
    a.controles = controles_analyse(a, precedent.exists())
    return a


def controles_analyse(a: Analyse, socle_existant: bool) -> list[Controle]:
    inv, d = a.inventaire, a.decisions
    c = [Controle("Fichiers Giros", OK, f"{len(inv)} fichiers .xyz : {len(a.gardes)} gardés, {len(a.exclus)} exclus")]
    illisibles = inv["erreur_lecture"].notna().sum()
    c.append(Controle("Fichiers lisibles", ATTENTION if illisibles else OK,
                      f"{illisibles} illisible(s), exclu(s) avec leur motif" if illisibles else "tous lisibles"))
    hors = int(inv["hors_estuaire"].fillna(False).astype(bool).sum())
    c.append(Controle("Coordonnées dans l'estuaire", ATTENTION if hors else OK,
                      f"{hors} fichier(s) avec des points hors de l'estuaire (X {EMPRISE_X}, Y {EMPRISE_Y}, Lambert 93)"
                      if hors else "tous les points dans l'emprise de l'estuaire (Lambert 93)"))
    absents = (a.revue["etat"] != "appliquée").sum() if len(a.revue) else 0
    c.append(Controle("Corrections manuelles", ATTENTION if absents else OK,
                      f"{len(a.revue) - absents} appliquée(s)" + (f", {absents} pour des fichiers absents de Giros"
                                                                  if absents else "")))
    c.append(Controle("Fichiers à trancher", BLOQUANT if len(a.a_trancher) else OK,
                      f"{len(a.a_trancher)} fichier(s) sans zone ou sans date : ajouter une ligne dans "
                      "corrections_giros.csv, puis relancer l'analyse" if len(a.a_trancher)
                      else "tous les fichiers gardés ont une famille, une zone et une date"))
    if socle_existant:
        c.append(Controle("Nouveaux fichiers", OK, f"{len(a.nouveaux)} fichier(s) absent(s) du socle actuel"
                          if len(a.nouveaux) else "aucun : le socle actuel contient déjà tous ces fichiers"))
    else:
        c.append(Controle("Nouveaux fichiers", OK, "premier socle : tous les fichiers sont nouveaux"))
    return c


# ================================================================ 4. construire le socle
def chemin_socle(l, dossier: Path) -> Path:
    d = l["date_debut"]
    rep = dossier / l["famille"] / f"zone={l['zone_projet']}" / f"year={d:%Y}"
    if l["famille"] != "generaux":
        rep = rep / f"month={d:%m}"
    return rep / f"{d:%Y-%m-%d}.parquet"


@dataclass
class Construction:
    analyse: Analyse
    dossier: Path
    catalogue: pd.DataFrame              # le socle relu par le code du projet (socle.lister_leves)
    couverture: pd.DataFrame
    comparaison: pd.DataFrame | None
    controles: list = field(default_factory=list)


def construire(analyse: Analyse, dossier_brut: Path | None = None, dossier_socle: Path | None = None,
               socle_ancien: Path | None = None, progression=None) -> Construction:
    """Écrit le socle (un Parquet par levé), vérifie qu'il se relit, et produit rapport.html + manifeste.json."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    if not ctl.exportable(analyse.controles):
        raise ValueError("L'analyse a un contrôle bloquant : " + ctl.texte(analyse.controles))
    dossier_brut = Path(dossier_brut or DOSSIER_BRUT)
    dossier_socle = Path(dossier_socle or config.DOSSIER_SOCLE)
    gardes = analyse.gardes.copy()
    gardes["chemin_socle"] = gardes.apply(lambda l: chemin_socle(l, dossier_socle), axis=1)
    collisions = gardes[gardes["chemin_socle"].duplicated(keep=False)]
    if not collisions.empty:
        raise ValueError("Deux levés iraient au même endroit : " + ", ".join(collisions["fichier"]))

    for famille in config.FAMILLES:                       # on repart de zéro
        shutil.rmtree(dossier_socle / famille, ignore_errors=True)
    (dossier_socle / "emprises_leves.parquet").unlink(missing_ok=True)   # recalculées à la demande
    for k, (_, l) in enumerate(gardes.iterrows()):
        a = lire_xyz(dossier_brut / l["fichier"])
        table = pa.table({"x": a[:, 0], "y": a[:, 1], "z": a[:, 2]})
        meta = {"debut_mesures": f"{l['date_debut']:%Y-%m-%d}", "fin_mesures": f"{l['date_fin']:%Y-%m-%d}",
                "source": l["fichier"], "hyd": "" if pd.isna(l["hyd"]) else f"HYD{int(l['hyd'])}",
                "methode": l["methode"] if pd.notna(l["methode"]) else "",
                "etiquette": l["etiquette"] if pd.notna(l["etiquette"]) else "", "sha256": l["sha256"]}
        table = table.replace_schema_metadata({key: str(v) for key, v in meta.items()})
        l["chemin_socle"].parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(table, l["chemin_socle"], compression="zstd")
        if progression:
            progression(k + 1, len(gardes))

    decisions = analyse.decisions.drop(columns="chemin_socle", errors="ignore").merge(
        gardes[["fichier", "chemin_socle"]], on="fichier", how="left")
    decisions[COLONNES_INVENTAIRE + ["chemin_socle"]].to_csv(dossier_socle / FICHIER_INVENTAIRE, index=False)

    # ── Contrôles : le projet relit-il le socle ? rien de perdu ? ──
    catalogue = socle.lister_leves(dossier_socle)
    couverture = catalogue.assign(annee=pd.to_datetime(catalogue["date_mesure"]).dt.year).pivot_table(
        index=["famille", "zone_projet"], columns="annee", values="identifiant", aggfunc="count", fill_value=0) \
        if len(catalogue) else pd.DataFrame()
    c = [Controle("Lecture par le projet", OK if len(catalogue) == len(gardes) else BLOQUANT,
                  f"{len(catalogue)} levés relus sur {len(gardes)} écrits"
                  + (f", {catalogue['zone_projet'].isna().sum()} sans zone" if len(catalogue) else ""))]
    ecart = int(catalogue["nb_points"].sum() - gardes["nb_points"].sum()) if len(catalogue) else -1
    c.append(Controle("Points conservés", OK if ecart == 0 else BLOQUANT,
                      f"{int(gardes['nb_points'].sum()):,} points".replace(",", " ")
                      + ("" if ecart == 0 else f", écart de {ecart} avec les fichiers gardés")))
    comparaison = None
    ancien = Path(socle_ancien or config.DOSSIER_SOCLE_ANCIEN)
    if ancien.exists() and any(ancien.rglob("*.parquet")):
        ancien_lu = socle.lister_leves(ancien)
        cle = ["famille", "zone_projet", "date_mesure"]
        comparaison = ancien_lu[cle + ["nb_points"]].merge(catalogue[cle + ["nb_points"]], on=cle, how="outer",
                                                           suffixes=("_ancien", "_nouveau"), indicator=True)
        comparaison["_merge"] = comparaison["_merge"].map(
            {"both": "dans les deux", "left_only": "ancien socle seulement", "right_only": "nouveau socle seulement"})
        comparaison.to_csv(dossier_socle / "comparaison_ancien_socle.csv", index=False)
        seul_ancien = (comparaison["_merge"] == "ancien socle seulement").sum()
        c.append(Controle("Comparaison avec l'ancien socle", ATTENTION if seul_ancien else OK,
                          ", ".join(f"{v} {k}" for k, v in comparaison["_merge"].value_counts().items())))
    res = Construction(analyse, dossier_socle, catalogue, couverture, comparaison, analyse.controles + c)
    (dossier_socle / "rapport.html").write_text(rapport_html(res), encoding="utf-8")
    ecrire_manifeste(res)
    return res


def ecrire_manifeste(res: Construction) -> Path:
    a = res.analyse
    manifeste = dict(etape="socle", genere_le=datetime.now().isoformat(timespec="seconds"),
                     version_code=_version_code(), entrees=dict(giros=str(DOSSIER_BRUT),
                                                               corrections=str(FICHIER_CORRECTIONS)),
                     fichiers_xyz=len(a.inventaire), gardes=len(a.gardes), exclus=len(a.exclus),
                     corrections=len(a.revue), nouveaux=len(a.nouveaux), points=int(a.gardes["nb_points"].sum()),
                     bilan_controles=ctl.bilan(res.controles),
                     controles=[dict(nom=x.nom, statut=x.statut, detail=x.detail) for x in res.controles])
    chemin = res.dossier / "manifeste.json"
    chemin.write_text(json.dumps(manifeste, ensure_ascii=False, indent=2), encoding="utf-8")
    return chemin


def _version_code() -> str:
    try:
        from garonne import exports
        return exports.version_code()
    except Exception:
        return ""


# ================================================================ figures et rapport
COULEURS_FAMILLES = {"generaux": "#9aa5b1", "chenal": "#2b6cb0", "souilles": "#dd6b20"}


def _axes_km(ax):
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    for axe in (ax.xaxis, ax.yaxis):
        axe.set_major_locator(MaxNLocator(5))
        axe.set_major_formatter(FuncFormatter(lambda v, _: f"{v / 1000:g}"))


def figure_emprises(decisions: pd.DataFrame, surligner: str | None = None):
    """Carte des emprises (rectangles) des levés gardés, par famille ; `surligner` : un fichier mis en avant."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    fig, ax = plt.subplots(figsize=(7, 8))
    gardes = decisions[(decisions["decision"] == "garder") & decisions["x_min"].notna()]
    for famille, couleur in COULEURS_FAMILLES.items():
        for _, l in gardes[gardes["famille"] == famille].iterrows():
            ax.add_patch(Rectangle((l["x_min"], l["y_min"]), l["x_max"] - l["x_min"], l["y_max"] - l["y_min"],
                                   fill=False, edgecolor=couleur, linewidth=.6, alpha=.6))
        ax.plot([], [], color=couleur, label=famille)
    if surligner is not None:
        l = decisions[decisions["fichier"] == surligner]
        if len(l) and pd.notna(l.iloc[0]["x_min"]):
            l = l.iloc[0]
            ax.add_patch(Rectangle((l["x_min"], l["y_min"]), l["x_max"] - l["x_min"], l["y_max"] - l["y_min"],
                                   fill=True, facecolor="#e53e3e", alpha=.35, edgecolor="#e53e3e", linewidth=1.5))
            ax.plot([], [], color="#e53e3e", linewidth=4, alpha=.5, label="fichier choisi")
    if len(gardes):
        ax.set_xlim(gardes["x_min"].min() - 2000, gardes["x_max"].max() + 2000)
        ax.set_ylim(gardes["y_min"].min() - 2000, gardes["y_max"].max() + 2000)
    ax.set_aspect("equal")
    _axes_km(ax)
    ax.set_xlabel("X Lambert 93 (km)")
    ax.set_ylabel("Y Lambert 93 (km)")
    ax.set_title("Emprise des levés du socle (un rectangle par levé)")
    ax.legend(loc="lower right", fontsize=8)
    fig.tight_layout()
    return fig


def figure_correction(decisions: pd.DataFrame, fichier: str, dossier_brut: Path | None = None, maximum: int = 20000):
    """Les points d'un fichier corrigé, sur les emprises des autres levés de la zone retenue : on voit pourquoi
    la zone a été choisie (le fichier tombe dans les emprises habituelles de cette zone)."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    l = decisions[decisions["fichier"] == fichier].iloc[0]
    fig, ax = plt.subplots(figsize=(7, 5))
    voisins = decisions[(decisions["zone_projet"] == l["zone_projet"]) & (decisions["fichier"] != fichier)
                        & decisions["x_min"].notna()]
    for _, v in voisins.iterrows():
        ax.add_patch(Rectangle((v["x_min"], v["y_min"]), v["x_max"] - v["x_min"], v["y_max"] - v["y_min"],
                               fill=False, edgecolor="#2b6cb0", linewidth=.8, alpha=.7))
    ax.plot([], [], color="#2b6cb0", label=f"autres levés de « {l['zone_projet']} » ({len(voisins)})")
    try:
        a = lire_xyz(Path(dossier_brut or DOSSIER_BRUT) / fichier)
        if len(a) > maximum:
            a = a[np.random.default_rng(0).choice(len(a), maximum, replace=False)]
        ax.scatter(a[:, 0], a[:, 1], s=1, color="#e53e3e", label="points du fichier")
    except Exception as erreur:
        ax.set_title(f"Fichier illisible : {erreur}")
    ax.set_aspect("equal")
    _axes_km(ax)
    ax.set_xlabel("X Lambert 93 (km)")
    ax.set_ylabel("Y Lambert 93 (km)")
    ax.legend(loc="best", fontsize=8)
    ax.set_title(Path(fichier).name, fontsize=9)
    fig.tight_layout()
    return fig


def _png(fig) -> str:
    import matplotlib.pyplot as plt

    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=110)
    plt.close(fig)
    return f"<img style='max-width:100%' src='data:image/png;base64,{base64.b64encode(tampon.getvalue()).decode()}'>"


def _table(df: pd.DataFrame, colonnes: dict) -> str:
    if df is None or len(df) == 0:
        return "<p><i>Aucun.</i></p>"
    vue = df[list(colonnes)].rename(columns=colonnes).copy()
    for c in vue.columns:
        if pd.api.types.is_datetime64_any_dtype(vue[c]):
            vue[c] = vue[c].dt.strftime("%d/%m/%Y")
    return vue.to_html(index=False, escape=True, na_rep="", border=0)


def resume_exclusions(decisions: pd.DataFrame) -> pd.DataFrame:
    """Nombre d'exclus par raison (copie, ancienne version, correction manuelle, illisible)."""
    motifs = decisions.loc[decisions["decision"] == "exclure", "motif"].fillna("")
    raisons = np.select([motifs.str.startswith(MOTIF_COPIE), motifs.str.startswith(MOTIF_VERSION),
                         motifs.str.startswith("correction manuelle"), motifs.str.startswith("illisible")],
                        ["copie exacte d'un autre fichier", "ancienne version d'un levé complété ensuite",
                         "correction manuelle", "fichier illisible"], "autre")
    return pd.Series(raisons).value_counts().rename_axis("raison").reset_index(name="fichiers")


_STYLE_SOCLE = "td{overflow-wrap:anywhere;vertical-align:top} table{max-width:100%}"

LECTURE = """<div class="note"><b>Comment lire ce rapport</b><ul>
<li><b>Contrôles</b> : 🟢 tout va bien ; 🟠 à regarder (le socle est construit quand même) ; 🔴 le socle n'est pas fiable.</li>
<li><b>Chiffres clés</b> : combien de fichiers Giros ont été lus, gardés (un levé dans le socle) ou exclus.</li>
<li><b>Nouveaux fichiers</b> : ceux qui n'étaient pas dans le socle précédent (nouveaux levés téléchargés).</li>
<li><b>Corrections manuelles</b> : les choix faits à la main dans <code>corrections_giros.csv</code>, avec ce qui a
changé (avant, après) et pourquoi.</li>
<li><b>Exclusions</b> : chaque fichier écarté et la raison (copie exacte, ancienne version, correction manuelle).</li>
<li><b>Couverture</b> : nombre de levés par zone et par année. Une case à 0 = pas de levé de cette zone cette année-là.</li>
<li><b>Carte</b> : un rectangle par levé, couleur selon la famille (généraux, chenal, souilles).</li></ul></div>"""


def rapport_html(res: Construction) -> str:
    from garonne.fond.rapports import _STYLE

    a = res.analyse
    chiffres = pd.DataFrame([("Fichiers .xyz lus", len(a.inventaire)), ("Levés gardés (dans le socle)", len(a.gardes)),
                             ("Fichiers exclus", len(a.exclus)), ("Corrections manuelles", len(a.revue)),
                             ("Nouveaux depuis le socle précédent", len(a.nouveaux)),
                             ("Points", f"{int(a.gardes['nb_points'].sum()):,}".replace(",", " "))],
                            columns=["", "valeur"])
    couverture = res.couverture.reset_index().to_html(index=False, border=0) if len(res.couverture) else "<p><i>Vide.</i></p>"
    comparaison = ""
    if res.comparaison is not None:
        comparaison = ("<h2>Comparaison avec l'ancien socle</h2>"
                       + res.comparaison.groupby(["famille", "_merge"]).size().unstack(fill_value=0).to_html(border=0))
    corps = f"""<h1>Socle des levés bathymétriques (Giros)</h1>
<p>Construit le {datetime.now():%d/%m/%Y %H:%M} dans <code>{escape(str(res.dossier))}</code>, à partir de
<code>{escape(str(DOSSIER_BRUT))}</code> et de <code>0_socle/corrections_giros.csv</code>.</p>
{LECTURE}
<h2>Contrôles {ctl.VOYANTS[ctl.bilan(res.controles)]}</h2>{ctl.tableau_html(res.controles)}
<h2>Chiffres clés</h2>{chiffres.to_html(index=False, border=0)}
<h2>Nouveaux fichiers ({len(a.nouveaux)})</h2>
{_table(a.nouveaux.head(200), {"fichier": "Fichier", "zone_projet": "Zone", "date_debut": "Début", "nb_points": "Points"})}
<h2>Corrections manuelles ({len(a.revue)})</h2>
{_table(a.revue, {"type": "Type", "fichier": "Fichier", "avant": "Avant", "apres": "Après", "motif": "Pourquoi", "etat": "État"})}
<h2>Exclusions ({len(a.exclus)})</h2>{resume_exclusions(a.decisions).to_html(index=False, border=0)}
<details><summary>Liste complète des fichiers exclus</summary>
{_table(a.exclus, {"fichier": "Fichier", "motif": "Motif"})}</details>
<h2>Couverture : levés par zone et par année</h2>{couverture}
<h2>Carte des emprises</h2>{_png(figure_emprises(a.decisions))}
{comparaison}
<footer>Garonne numérique, étape 0 (socle). Félix Besançon</footer>"""
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="UTF-8"><title>Socle</title>
<style>{_STYLE}{_STYLE_SOCLE}</style></head><body>{corps}</body></html>"""
