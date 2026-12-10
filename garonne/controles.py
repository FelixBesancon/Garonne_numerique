"""Contrôles passés avant chaque export, communs à toutes les étapes.

Un contrôle a un nom, un statut et un détail en clair. Trois statuts :

| Statut | Voyant | Sens |
|---|---|---|
| ok | vert | rien à signaler |
| attention | orange | l'export est possible, mais un point mérite d'être regardé |
| bloquant | rouge | l'export est refusé tant que le problème n'est pas réglé |

Les contrôles sont affichés dans le notebook avant le bouton d'export, puis enregistrés dans le
manifeste et repris dans le rapport de l'export.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from html import escape

OK, ATTENTION, BLOQUANT = "ok", "attention", "bloquant"
STATUTS = (OK, ATTENTION, BLOQUANT)
VOYANTS = {OK: "🟢", ATTENTION: "🟠", BLOQUANT: "🔴"}
COULEURS = {OK: "#d4edda", ATTENTION: "#fff3cd", BLOQUANT: "#f8d7da"}


@dataclass
class Controle:
    nom: str
    statut: str
    detail: str = ""

    def __post_init__(self):
        if self.statut not in STATUTS:
            raise ValueError(f"Statut inconnu : {self.statut!r} (attendu : {', '.join(STATUTS)})")

    def en_dict(self) -> dict:
        return asdict(self)


def bilan(controles: list[Controle]) -> str:
    """Le statut le plus grave d'une liste de contrôles."""
    statuts = {c.statut for c in controles}
    for statut in (BLOQUANT, ATTENTION):
        if statut in statuts:
            return statut
    return OK


def exportable(controles: list[Controle]) -> bool:
    return bilan(controles) != BLOQUANT


def texte(controles: list[Controle]) -> str:
    """Les contrôles en texte, une ligne par contrôle (pour print)."""
    return "\n".join(f"{VOYANTS[c.statut]} {c.nom} : {c.detail}" for c in controles)


def tableau_html(controles: list[Controle]) -> str:
    """Les contrôles en tableau HTML autonome (notebook ou rapport)."""
    lignes = "".join(
        f'<tr style="background:{COULEURS[c.statut]}"><td>{VOYANTS[c.statut]}</td>'
        f'<td style="white-space:nowrap"><b>{escape(c.nom)}</b></td>'
        f'<td style="white-space:normal">{escape(c.detail)}</td></tr>'
        for c in controles)
    return ('<table style="border-collapse:collapse;width:100%"><thead><tr><th></th><th style="text-align:left">Contrôle</th>'
            '<th style="text-align:left">Détail</th></tr></thead>'
            f"<tbody>{lignes}</tbody></table>")
