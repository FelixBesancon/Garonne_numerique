"""Rapport autonome d'un maillage exporté (rapport.html) : figures, chiffres clés, contrôles, liens."""
from __future__ import annotations

import os
from datetime import datetime
from html import escape

import numpy as np

from garonne import controles as ctl
from garonne import exports
from garonne.fond.config import FUSEAU
from garonne.fond.rapports import _STYLE
from garonne.maillage import figures, tailles
from garonne.maillage import fond as fond_mod


def _ligne(a, b) -> str:
    return f"<tr><td>{escape(str(a))}</td><td>{escape(str(b))}</td></tr>"


def _tableau(lignes) -> str:
    return ("<table><thead><tr><th>Grandeur</th><th>Valeur</th></tr></thead><tbody>"
            + "".join(_ligne(a, b) for a, b in lignes) + "</tbody></table>")


def ecrire(resultat, export: exports.Export) -> None:
    m, f, fin, z, d = resultat.maillage, resultat.fond, resultat.finesse, resultat.domaine.zone, resultat.domaine
    est = resultat.estimation
    fond_export = resultat.apercu.fond_export
    lien_fond = os.path.relpath(fond_export.dossier / exports.RAPPORT, export.dossier)
    longueurs = m.longueur_aretes()
    angles = m.angles_min()
    bilan = ctl.bilan(resultat.controles)
    parts = f.parts()
    methode = resultat.apercu.fond.attrs.get("methode")
    methode_fond = f", méthode <code>{escape(methode)}</code>" if methode else ""

    chiffres = _tableau([
        ("Zone", f"{z.nom} ({z.id})"),
        *([("Zone d'intérêt", "tout le domaine de Gironde XL"),
           ("Frontières ouvertes", "celles de Gironde XL : " + ", ".join(f"{n} ({l.length / 1000:.1f} km)" for n, l in d.ouvertes))]
          if z.complet else
          [("Zone d'intérêt", f"s de {z.s_min:g} à {z.s_max:g} m autour du centre ({z.centre_x:.0f} ; {z.centre_y:.0f}), cap aval {z.cap_aval_deg:g}°"),
           ("Sections ouvertes", f"amont à s = {z.s_amont:g} m ({d.section_amont.length:.0f} m de large), "
                                 f"aval à s = {z.s_aval:g} m ({d.section_aval.length:.0f} m), marge {z.marge_m:g} m")]),
        ("Domaine", f"{d.aire_km2:.3f} km², {d.nb_iles} île(s)"),
        ("Extension aux levés", resultat.apercu.extension.texte() if resultat.apercu.extension is not None
                                else "non (rives de Gironde XL)"),
        ("Nœuds / triangles", f"{m.noeuds:,} / {m.triangles:,}".replace(",", " ")),
        ("Arêtes", f"{np.percentile(longueurs, 5):.1f} m (5 %), médiane {np.median(longueurs):.1f} m, "
                   f"{np.percentile(longueurs, 95):.1f} m (95 %)"),
        ("Angle minimal des triangles", f"{angles.min():.1f}° (médiane des minimums {np.median(angles):.1f}°)"),
        ("Couches verticales", f"{fin.couches} (resserrées près du fond, raison 1,2, comme Gironde XL)"),
        ("Pas de temps proposé", f"{est.pas_de_temps_s:g} s"),
        ("Coût estimé", f"environ {est.minutes_48h:.0f} min pour 48 h simulées, sur 4 cœurs du hub"),
        ("Fond aux nœuds", f"levé {parts[1]:.0%}, interpolé {parts[2]:.0%}, modèle parent {parts[3]:.0%}"),
        ("Frontières liquides", " ; ".join(f"{fr['rang']} = {fr['nom']} ({fr['noeuds']} nœuds, rangs {fr['premier_rang_cli']} "
                                           f"à {fr['dernier_rang_cli']} du .cli)" for fr in resultat.frontieres)),
    ])
    reglages = _tableau([
        ("Préréglage", tailles.LIBELLES_PREREGLAGES.get(resultat.prereglage, resultat.prereglage)),
        ("Souilles et quais", f"{fin.souilles:g} m"), ("Chenal", f"{fin.chenal:g} m"),
        ("Généraux et bancs", f"{fin.generaux:g} m"), ("Rives et zones non sondées", f"{fin.rives:g} m"),
        ("Progressivité", f"{fin.progressivite:g}"),
        ("Interpolation du fond aux nœuds", f"{fond_mod.INTERPOLATIONS[resultat.interpolation][1]} : "
                                            f"{fond_mod.INTERPOLATIONS[resultat.interpolation][2]}"),
        ("Modèle parent (rives, fond loin des sondages)", resultat.chemin_parent.name),
    ])
    images = "".join(f'<p><img style="max-width:100%" src="data:image/png;base64,{figures.en_png_base64(fig)}"></p>'
                     for fig in (figures.figure_domaine(d, resultat.apercu.fond, resultat.apercu.eau,
                                                        extension=resultat.apercu.extension),
                                 figures.figure_maillage(resultat), figures.figure_fond(resultat)))
    fichiers = "".join(
        f'<tr><td><a href="{nom}">{nom}</a></td><td>{escape(texte)}</td>'
        f'<td class="num">{(export.dossier / nom).stat().st_size / 1e6:.2f} Mo</td></tr>'
        for nom, texte in [("geometrie.slf", "Géométrie TELEMAC : maillage et fond (BOTTOM, cote IGN69)"),
                           ("conditions.cli", "Conditions aux limites : rives 2 2 2, sections amont et aval 5 6 6"),
                           ("controle_fond.slf", "Pour QGIS ou BlueKenue : profondeur ZH, distance au sondage, "
                                                 "origine du fond (1 levé, 2 interpolé, 3 parent), taille cible"),
                           ("domaine.geojson", "Domaine, sections ouvertes, zone d'intérêt (Lambert-93)"),
                           (exports.MANIFESTE, "Manifeste : lu par le notebook 3_forcages")]
        if (export.dossier / nom).exists())
    origines = "".join(f"<li>{k} : {escape(v)}</li>" for k, v in fond_mod.LIBELLES_ORIGINE.items())
    contenu = f"""
<p><b>Export</b> <code>{escape(export.dossier.name)}</code> (identifiant {escape(export.id)}),
fait à partir du fond <a href="{escape(lien_fond)}">{escape(fond_export.dossier.name)}</a>{methode_fond}.</p>
<h2>Contrôles avant export {ctl.VOYANTS[bilan]}</h2>{ctl.tableau_html(resultat.controles)}
<h2>Chiffres clés</h2>{chiffres}
<h2>Réglages</h2>{reglages}
<h2>Figures</h2>
<div class="note">Le fond vient du fond à date là où il y a des sondages, du modèle parent loin de tout sondage
(plus de {fond_mod.DISTANCE_PARENT_M:g} m). Origine de la valeur en chaque nœud (variable ORIGINE FOND de
controle_fond.slf) :<ul>{origines}</ul></div>
{images}
<h2>Fichiers</h2>
<table><thead><tr><th>Fichier</th><th>Contenu</th><th>Taille</th></tr></thead><tbody>{fichiers}</tbody></table>
"""
    page = f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Maillage {escape(z.nom)}</title><style>{_STYLE}</style></head>
<body><h1>Maillage : {escape(z.nom)}</h1>{contenu}
<footer>Garonne numérique, étape 2 (maillage), généré le {datetime.now(FUSEAU):%d/%m/%Y %H:%M}</footer>
</body></html>"""
    export.rapport.write_text(page, encoding="utf-8")
