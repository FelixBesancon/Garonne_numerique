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


class SuiviCalcul:
    """Avancement d'un calcul TELEMAC lancé sur le hub (essai, étape 4 ; calcul complet, étape 5) : une barre mise
    à jour toutes les `periode_s` secondes dans un fil d'arrière-plan, un message de fin, et, en cas d'erreur,
    l'arrêt du calcul et la suppression de son dossier (journal gardé : modelisation.chaine.nettoyer_echec).

    suite : texte affiché à la fin d'un calcul réussi (la prochaine étape)."""

    def __init__(self, suite: str = "", periode_s: int = 30):
        self.widget = w.HTML()
        self.suite, self.periode_s = suite, periode_s
        self._dossier = None

    @staticmethod
    def _duree(secondes: float) -> str:
        m, s = divmod(int(secondes), 60)
        return f"{m // 60} h {m % 60:02d} min" if m >= 60 else f"{m} min {s:02d} s"

    def _barre(self, dossier, etat, ecoule, couleur, message):
        import time
        pct = max(0.0, min(100.0, etat["pourcentage"]))
        reste = f" ; reste environ {self._duree(ecoule * (100 - pct) / pct)}" if 2 < pct < 100 else ""
        return (f"<div style='max-width:620px;font-family:sans-serif;margin:6px 0'>"
                f"<div style='display:flex;justify-content:space-between;font-size:.9em'>"
                f"<b>{dossier.name}</b><span>{pct:.0f} %</span></div>"
                f"<div style='background:#e9ecef;border-radius:8px;height:16px;overflow:hidden;margin:4px 0'>"
                f"<div style='width:{pct:.1f}%;height:100%;background:{couleur};transition:width .6s'></div></div>"
                f"<div style='font-size:.8em;color:#555'>pas {etat['pas']} / {etat['nb_pas']} ; écoulé "
                f"{self._duree(ecoule)}{reste} (mis à jour à {time.strftime('%H:%M:%S')}, toutes les "
                f"{self.periode_s} s)</div><div style='margin-top:6px'>{message}</div></div>")

    def suivre(self, dossier: Path, fin=None):
        """Démarre le suivi de ce calcul (un nouveau suivi remplace le précédent). fin : fonction appelée sans
        argument quand le calcul est terminé (par exemple, ouvrir l'étape suivante)."""
        import threading
        self._dossier = Path(dossier)
        threading.Thread(target=self._boucle, args=(self._dossier, fin), daemon=True).start()

    def _boucle(self, dossier: Path, fin=None):
        import time
        from html import escape
        from garonne.modelisation import chaine
        attente, debut = 0, time.time()
        while self._dossier == dossier:
            etat = chaine.suivi(dossier)
            ecoule = time.time() - debut
            if etat["etat"] == "pas lancé":
                attente += 1
                if attente > 4:          # 2 min sans journal : le lancement a échoué (message sous les boutons)
                    self.widget.value = (f"<p>⚠️ <b>{dossier.name}</b> : le calcul n'a pas démarré (pas de "
                                         f"calcul.log après 2 min). Voir le message affiché sous les boutons.</p>")
                    return
            if etat["etat"] == "terminé":
                etat["pourcentage"] = 100.0
                self.widget.value = self._barre(dossier, etat, ecoule, "#2e9e5b",
                                                f"✅ <b>Calcul terminé</b> en {self._duree(ecoule)}. {self.suite}")
                if fin is not None:
                    fin()
                return
            if etat["etat"] == "erreur":
                garde = chaine.nettoyer_echec(dossier)
                self.widget.value = self._barre(
                    dossier, etat, ecoule, "#c0392b",
                    f"🛑 <b>Erreur</b> : calcul arrêté et dossier supprimé. Journal gardé : <code>{garde}</code>"
                    f"<pre style='font-size:.8em;white-space:pre-wrap'>{escape(etat.get('extrait', ''))}</pre>")
                return
            self.widget.value = self._barre(dossier, etat, ecoule, "linear-gradient(90deg,#1f6fb2,#4aa3df)",
                                            "⏳ Calcul en cours ; il continue si le notebook est fermé.")
            time.sleep(self.periode_s)
