"""
affichage.py : petits blocs HTML communs aux notebooks et aux rapports.

- replie(titre, contenu) : un bloc enroulé, le titre reste visible, un clic affiche le détail ;
- tableau(df) : un tableau aligné à gauche (JupyterLab aligne les cellules à droite par défaut) ;
- vignette(chemin) : une image réduite, un clic l'ouvre en grand.

Félix Besançon
"""

from __future__ import annotations

from html import escape

import pandas as pd

TD = "text-align:left;padding:2px 12px;vertical-align:top"


def replie(titre_html: str, contenu_html: str, ouvert: bool = False) -> str:
    """Bloc <details> : `titre_html` toujours visible, `contenu_html` affiché au clic."""
    return (f'<details{" open" if ouvert else ""} style="margin:4px 0">'
            f'<summary style="cursor:pointer">{titre_html} · <b><u>cliquer pour le détail</u></b></summary>'
            f'<div style="margin:6px 0 6px 18px">{contenu_html}</div></details>')


def tableau(df: pd.DataFrame, dates: str = "%d/%m/%Y") -> str:
    """Tableau HTML simple, aligné à gauche, sans index ; les dates au format court."""
    if df is None or len(df) == 0:
        return "<p><i>Aucun.</i></p>"
    vue = df.copy()
    for c in vue.columns:
        if pd.api.types.is_datetime64_any_dtype(vue[c]):
            vue[c] = vue[c].dt.strftime(dates)
    tete = "".join(f'<th style="{TD}">{escape(str(c))}</th>' for c in vue.columns)
    corps = "".join("<tr>" + "".join(f'<td style="{TD}">{"" if pd.isna(v) else escape(str(v))}</td>' for v in l)
                    + "</tr>" for l in vue.itertuples(index=False))
    return f'<table style="border-collapse:collapse;width:auto;margin:0 0 8px 0"><tr>{tete}</tr>{corps}</table>'


def vignette(chemin: str, legende: str = "", largeur: int = 350) -> str:
    """Image réduite à `largeur` pixels ; un clic l'ouvre en grand (onglet JupyterLab ou navigateur)."""
    return (f'<a href="{chemin}" target="_blank"><img src="{chemin}" width="{largeur}" '
            f'style="border:1px solid #ccc" alt="{escape(legende)}"></a>')
