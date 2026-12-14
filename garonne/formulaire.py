"""
formulaire.py : morceaux de formulaire communs aux notebooks (ipywidgets).

ChoixFormat : deux cases « Dossier » et « Archive .zip » (au moins une cochée), puis, après l'export,
l'archivage et les liens.
"""
from __future__ import annotations

from pathlib import Path

import ipywidgets as w
from IPython.display import HTML, display

from garonne import exports


class ChoixFormat:
    """Format de l'export : dossier (lu par les étapes suivantes), archive .zip (à télécharger), ou les deux.

    Une case ne peut pas être décochée si l'autre l'est déjà : il en reste toujours au moins une.
    """

    def __init__(self, zip_par_defaut: bool = False, largeur_libelle: str = "170px"):
        self.dossier = w.Checkbox(description="Dossier (lu par les étapes suivantes)", value=True, indent=False,
                                  layout=w.Layout(width="290px"))
        self.zip = w.Checkbox(description="Archive .zip (à télécharger)", value=zip_par_defaut, indent=False,
                              layout=w.Layout(width="240px"))
        self.dossier.observe(self._au_moins_un, names="value")
        self.zip.observe(self._au_moins_un, names="value")
        # le libellé ne rétrécit jamais ; les cases passent à la ligne si la colonne est étroite
        self.widget = w.HBox([w.Label("Format de l'export", layout=w.Layout(width=largeur_libelle,
                                                                             min_width=largeur_libelle)),
                              self.dossier, self.zip], layout=w.Layout(flex_flow="row wrap"))

    def _au_moins_un(self, changement):
        if not self.dossier.value and not self.zip.value:
            changement["owner"].value = True

    def imposer_dossier(self, imposer: bool):
        """Pour un export qui doit rester un dossier (ex. essai à lancer sur le hub)."""
        if imposer:
            self.dossier.value = True
        self.dossier.disabled = imposer

    @property
    def garde_dossier(self) -> bool:
        return self.dossier.value

    def appliquer(self, dossier: Path) -> Path | None:
        """À appeler juste après l'export : archive si demandé, supprime le dossier si seul le zip est voulu,
        et affiche le lien de l'archive."""
        if not self.zip.value:
            return None
        archive = exports.zipper(dossier, garder_dossier=self.dossier.value)
        taille = archive.stat().st_size / 1e6
        message = (f"<h3>Archive</h3><p style='font-size:1.1em'>📦 {exports.lien_html(archive, archive.name)} "
                   f"({taille:.1f} Mo) : cliquer pour télécharger.</p>")
        if not self.dossier.value:
            message += ("<p>⚠️ Seule l'archive a été gardée : cet export n'apparaîtra pas dans les notebooks "
                        "suivants. Pour l'y retrouver, refaire l'export avec la case « Dossier ».</p>")
        display(HTML(message))
        return archive
