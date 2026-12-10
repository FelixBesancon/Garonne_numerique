"""Fichier des conditions aux limites (.cli) de TELEMAC.

Une ligne par nœud de bord, dans l'ordre du contour, sens trigonométrique (domaine à gauche) :

    LIHBOR LIUBOR LIVBOR HBOR UBOR VBOR AUBOR LITBOR TBOR ATBOR BTBOR N K

Codes utilisés par Garonne numérique (TELEMAC-3D v8p2) :

| Type de bord | LIHBOR LIUBOR LIVBOR | LITBOR | Signification |
|---|---|---|---|
| `mur` | 2 2 2 | 2 | rive, paroi |
| `cote_vitesses` | 5 6 6 | 4 | cote et vitesses imposées (fichier binaire de bord), version 2 et suivantes |
| `cote` | 5 4 4 | 4 | cote seule imposée (version 1 du modèle Ambès) |
| `debit` | 4 5 5 | 4 | débit imposé (version 0) |
"""
from __future__ import annotations

from pathlib import Path

CODES = {
    "mur": ("2 2 2", 2),
    "cote_vitesses": ("5 6 6", 4),
    "cote": ("5 4 4", 4),
    "debit": ("4 5 5", 4),
}


def ecrire_cli(chemin, contour: list[int], types: list[str]) -> Path:
    """Écrit le .cli. contour : nœuds de bord (indices à partir de 0) dans l'ordre ; types : un type par nœud."""
    if len(contour) != len(types):
        raise ValueError("contour et types doivent avoir la même longueur")
    lignes = []
    for k, (noeud, t) in enumerate(zip(contour, types), start=1):
        code, litbor = CODES[t]
        lignes.append(f"{code}  0.000 0.000 0.000 0.000  {litbor}  0.000 0.000 0.000 {noeud + 1:11d} {k:11d}   # {t}")
    chemin = Path(chemin)
    chemin.write_text("\n".join(lignes) + "\n", encoding="ascii")
    return chemin


def lire_cli(chemin) -> tuple[list[int], list[str]]:
    """Relit un .cli : nœuds de bord (indices à partir de 0) et type de chaque nœud."""
    inverse = {code: t for t, (code, _) in CODES.items()}
    noeuds, types = [], []
    for ligne in Path(chemin).read_text(encoding="ascii").splitlines():
        champs = ligne.split("#")[0].split()
        if len(champs) < 13:
            continue
        noeuds.append(int(champs[11]) - 1)
        types.append(inverse.get(" ".join(champs[:3]), "inconnu"))
    return noeuds, types


def frontieres_liquides(types: list[str]) -> list[tuple[int, int, str]]:
    """Segments liquides consécutifs dans l'ordre du contour : (premier rang, dernier rang, type).

    TELEMAC numérote les frontières liquides dans cet ordre (frontière 1, 2...).
    """
    segments, debut = [], None
    for k, t in enumerate(types + ["mur"]):
        liquide = t != "mur"
        if liquide and debut is None:
            debut = k
        elif not liquide and debut is not None:
            segments.append((debut, k - 1, types[debut]))
            debut = None
    return segments
