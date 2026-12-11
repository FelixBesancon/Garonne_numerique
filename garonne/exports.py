"""Exports : dossiers datés, manifestes, liens et inventaire, communs à toutes les étapes.

Chaque export d'une étape est un dossier qui contient toujours :

1. les fichiers de données de l'étape ;
2. `manifeste.json` : d'où vient l'export (exports utilisés), réglages, date, version du code,
   contrôles passés. C'est ce fichier que lisent les notebooks suivants ;
3. `rapport.html` : un rapport unique et autonome, pour un humain.

L'identifiant d'un export est calculé à partir de l'étape, des exports utilisés et des réglages :
deux exports identiques portent le même identifiant.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from garonne import config

MANIFESTE = "manifeste.json"
RAPPORT = "rapport.html"
VERSION_MANIFESTE = 1


def _jsonable(objet):
    """Rend un objet sérialisable en JSON (chemins, dates, tableaux numpy)."""
    if isinstance(objet, dict):
        return {str(k): _jsonable(v) for k, v in objet.items()}
    if isinstance(objet, (list, tuple)):
        return [_jsonable(v) for v in objet]
    if isinstance(objet, Path):
        return str(objet)
    if isinstance(objet, datetime):
        return objet.isoformat()
    if hasattr(objet, "isoformat"):
        return objet.isoformat()
    if hasattr(objet, "item"):            # scalaires numpy
        return objet.item()
    if hasattr(objet, "tolist"):          # tableaux numpy
        return objet.tolist()
    return objet


def identifiant(etape: str, entrees: dict, reglages: dict, longueur: int = 8) -> str:
    """Identifiant court et stable, calculé sur l'étape, les exports utilisés et les réglages."""
    texte = json.dumps({"etape": etape, "entrees": _jsonable(entrees), "reglages": _jsonable(reglages)},
                       sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(texte.encode("utf-8")).hexdigest()[:longueur]


def version_code() -> str:
    """Commit Git du dépôt si disponible, sinon « inconnue »."""
    try:
        sortie = subprocess.run(["git", "-C", str(config.RACINE_PROJET), "rev-parse", "--short", "HEAD"],
                                capture_output=True, text=True, timeout=5)
        return sortie.stdout.strip() or "inconnue"
    except Exception:
        return "inconnue"


@dataclass
class Export:
    """Un export d'une étape du parcours."""

    dossier: Path
    manifeste: dict = field(default_factory=dict)

    @property
    def etape(self) -> str:
        return self.manifeste.get("etape", "")

    @property
    def id(self) -> str:
        return self.manifeste.get("id", self.dossier.name)

    @property
    def rapport(self) -> Path:
        return self.dossier / RAPPORT

    def chemin(self, nom: str) -> Path:
        return self.dossier / nom

    def ecrire_manifeste(self) -> Path:
        chemin = self.dossier / MANIFESTE
        chemin.write_text(json.dumps(_jsonable(self.manifeste), indent=2, ensure_ascii=False), encoding="utf-8")
        return chemin

    def ajouter_controles(self, controles: list[dict]) -> None:
        """Enregistre les contrôles passés avant l'export : [{'nom', 'statut', 'detail'}]."""
        self.manifeste["controles"] = controles
        self.ecrire_manifeste()

    def taille_octets(self) -> int:
        return sum(f.stat().st_size for f in self.dossier.rglob("*") if f.is_file())


def creer(etape: str, nom: str, entrees: dict | None = None, reglages: dict | None = None,
          remplacer: bool = True) -> Export:
    """Crée le dossier d'un export et son manifeste.

    etape    : fonds, maillages, forcages, essais, lisos ou validations
    nom      : partie lisible du nom de dossier (ex. « ambes_standard »)
    entrees  : exports utilisés, {rôle: identifiant} (ex. {"maillage": "a1b2c3d4"})
    reglages : réglages de l'étape (sérialisables en JSON)
    """
    entrees, reglages = entrees or {}, reglages or {}
    ident = identifiant(etape, entrees, reglages)
    dossier = config.dossier_etape(etape) / f"{nom}_{ident}"
    if dossier.exists() and remplacer:
        shutil.rmtree(dossier)
    if remplacer:
        dossier.with_name(dossier.name + ".zip").unlink(missing_ok=True)      # archive d'un export précédent
    dossier.mkdir(parents=True, exist_ok=True)
    export = Export(dossier, {
        "version_manifeste": VERSION_MANIFESTE,
        "etape": etape,
        "id": ident,
        "nom": nom,
        "cree_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "version_code": version_code(),
        "entrees": entrees,
        "reglages": reglages,
        "fichiers": {},
        "controles": [],
    })
    export.ecrire_manifeste()
    return export


def ouvrir(dossier: Path | str) -> Export:
    dossier = Path(dossier)
    chemin = dossier / MANIFESTE
    manifeste = json.loads(chemin.read_text(encoding="utf-8")) if chemin.exists() else {}
    return Export(dossier, manifeste)


def lister(etape: str) -> list[Export]:
    """Exports d'une étape, du plus récent au plus ancien."""
    racine = config.dossier_etape(etape)
    if not racine.exists():
        return []
    exports = [ouvrir(d) for d in racine.iterdir() if (d / MANIFESTE).exists()]
    # à la seconde près, deux exports peuvent avoir la même date : la date du fichier départage
    return sorted(exports, key=lambda e: (e.manifeste.get("cree_le", ""), (e.dossier / MANIFESTE).stat().st_mtime_ns),
                  reverse=True)


def trouver(identifiant_export: str) -> Export | None:
    """Retrouve un export par son identifiant, quelle que soit l'étape."""
    for etape in config.ETAPES:
        if etape == "socle":            # le socle n'a pas de manifeste
            continue
        for export in lister(etape):
            if export.id == identifiant_export:
                return export
    return None


def utilisateurs(identifiant_export: str) -> list[Export]:
    """Exports qui utilisent l'export donné (directement)."""
    trouves = []
    for etape in config.ETAPES:
        if etape == "socle":            # le socle n'a pas de manifeste
            continue
        for export in lister(etape):
            if identifiant_export in export.manifeste.get("entrees", {}).values():
                trouves.append(export)
    return trouves


def lien_jupyter(fichier: Path) -> str:
    """Adresse pour ouvrir un fichier du serveur Jupyter dans un nouvel onglet."""
    prefixe = os.environ.get("JUPYTERHUB_SERVICE_PREFIX", "/")
    try:
        relatif = Path(fichier).resolve().relative_to(Path.home().resolve())
    except ValueError:
        return str(fichier)
    return f"{prefixe}files/{relatif.as_posix()}"


def lien_html(fichier: Path, texte: str) -> str:
    return f'<a href="{lien_jupyter(fichier)}" target="_blank">{texte}</a>'


def zipper(dossier: Path | str, garder_dossier: bool = True) -> Path:
    """Archive un export en <dossier>.zip, à côté du dossier (fichiers cachés compris, ex. .lisos.toml).

    L'archive contient un dossier du même nom : décompressée, elle redonne l'export tel quel.
    garder_dossier=False supprime le dossier après l'archivage : l'export n'est alors plus vu par les
    notebooks suivants (ils ne lisent que les dossiers).
    """
    import zipfile
    dossier = Path(dossier)
    archive = dossier.with_name(dossier.name + ".zip")
    provisoire = archive.with_suffix(".zip.partiel")
    with zipfile.ZipFile(provisoire, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for fichier in sorted(dossier.rglob("*")):
            if fichier.is_file():
                z.write(fichier, Path(dossier.name) / fichier.relative_to(dossier))
    provisoire.replace(archive)
    if not garder_dossier:
        shutil.rmtree(dossier)
    return archive
