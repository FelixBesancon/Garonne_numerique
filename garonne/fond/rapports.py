"""
rapports.py – Les rapports HTML d'un assemblage, lisibles dans n'importe quel navigateur.

Produits dans le dossier de l'export (à côté de bathy_globale) :
    rapport.html             le tableau de bord : À OUVRIR EN PREMIER, liens vers tout le reste
                             (s'appelait index.html dans NOUVEAU_bathymetrie ; il reprend en plus
                             les contrôles avant export et le manifeste)
    guide_parametres.html    « Comprendre les paramètres » (écrit par guide.py)
    (+ carte_emprises.html, produite par recouvrement.py)
    rapport_selection.html   le levé retenu pour chaque zone, et pourquoi
    rapport_assemblage.html  la bathymétrie produite : cotes, répartition, lissage, frontières, recouvrements

Fichiers autonomes (aucune connexion internet nécessaire).
"""

from datetime import datetime
from html import escape
from pathlib import Path

import pandas as pd

from garonne import controles as ctl
from garonne import exports
from garonne.fond import assemblage, catalogue, config, guide, selection
from garonne.fond import methodes as meth

_STYLE = """
  body  { font-family: Arial, sans-serif; margin: 30px; color: #222; max-width: 1200px; }
  h1    { color: #003366; }
  h2    { color: #005580; margin-top: 30px; border-bottom: 2px solid #005580; padding-bottom: 4px; }
  table { border-collapse: collapse; width: 100%; font-size: .9em; margin-bottom: 20px; }
  th    { background: #003366; color: #fff; padding: 8px 12px; text-align: left; }
  td    { padding: 6px 12px; border-bottom: 1px solid #ddd; white-space: nowrap; }
  tr:hover td { background: #f0f4ff; }
  .boite { display: inline-block; padding: 10px 20px; margin: 5px; border-radius: 6px; font-weight: bold; }
  .ok    { background: #d4edda; color: #155724; }
  .alerte{ background: #fff3cd; color: #856404; }
  .absent{ background: #f8d7da; color: #721c24; }
  .info  { background: #d1ecf1; color: #0c5460; }
  .note  { background: #f8f9fa; border-left: 4px solid #005580; padding: 10px 14px; margin: 10px 0; }
  .num   { text-align: right; font-variant-numeric: tabular-nums; }
  tr.faible td { background: #f4f4f4; color: #6b6b6b; }     /* surface trop petite pour conclure */
  .legende { font-size: .85em; color: #555; margin: -10px 0 20px; }
  .legende .pastille { display: inline-block; width: 14px; height: 10px; vertical-align: middle;
                       border: 1px solid #ccc; margin: 0 4px 0 10px; }
  a      { color: #005580; }
  footer { margin-top: 40px; font-size: .8em; color: #888; }
"""

_CLASSE_STATUT = {selection.OK: "ok", selection.ALERTE: "alerte", selection.ABSENT: "absent"}


def _classe_comparaison(ligne) -> str:
    """Couleur d'une ligne de frontière ou de recouvrement : alerte (jaune), indicative (grisée) ou normale."""
    if ligne["alerte"]:
        return "alerte"
    return "" if ligne["suffisant"] else "faible"


def _legende_tableau(parametres: dict) -> str:
    return (f'<p class="legende"><b>Familles</b> : S = souille, C = chenal, G = généraux, la famille prioritaire en premier '
            f'(« C ↔ G » : chenal et généraux).'
            f'<span class="pastille" style="background:#fff3cd"></span>alerte'
            f'<span class="pastille" style="background:#f4f4f4"></span>moins de {_seuil_surface(parametres)} : '
            f'trop peu de surface pour conclure, valeurs seulement indicatives (jamais d\'alerte).</p>')
_SYMBOLE_STATUT = {selection.OK: "✓", selection.ALERTE: "⚠", selection.ABSENT: "✗"}


def _page(titre: str, contenu: str) -> str:
    """Enveloppe commune à tous les rapports."""
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>{escape(titre)}</title><style>{_STYLE}</style></head>
<body>
<h1>{escape(titre)}</h1>
{contenu}
<footer>Bathymétrie GPMB – Jumeaux Numériques du Fleuve – généré le {datetime.now(config.FUSEAU):%d/%m/%Y %H:%M}</footer>
</body></html>"""


def _formater(valeur) -> str:
    """Une valeur lisible : tiret si vide, entiers sans décimales, espaces pour les milliers."""
    if pd.isna(valeur):
        return "–"
    if pd.api.types.is_integer(valeur) or (pd.api.types.is_float(valeur) and float(valeur).is_integer()):
        return f"{int(valeur):,}".replace(",", " ")
    if pd.api.types.is_float(valeur):
        return f"{valeur:,.2f}".replace(",", " ")
    return str(valeur)


def _tableau(df: pd.DataFrame, colonnes: dict[str, str], numeriques: tuple = (), classe_ligne=None,
             decimales: tuple = ()) -> str:
    """Un tableau HTML. colonnes = {nom de colonne: titre affiché}.

    decimales : colonnes affichées avec 2 décimales (écarts en mètres : « 1.00 » et non « 1 »).
    """
    entete = "".join(f"<th>{escape(titre)}</th>" for titre in colonnes.values())
    lignes = []
    for _, ligne in df.iterrows():
        cellules = []
        for col in colonnes:
            valeur = ligne[col]
            texte = f"{valeur:.2f}" if col in decimales and pd.notna(valeur) else _formater(valeur)
            cellules.append(f'<td class="{"num" if col in numeriques else ""}">{escape(texte)}</td>')
        style = f' class="{classe_ligne(ligne)}"' if classe_ligne else ""
        lignes.append(f"<tr{style}>{''.join(cellules)}</tr>")
    return f"<table><thead><tr>{entete}</tr></thead><tbody>{''.join(lignes)}</tbody></table>"


def _seuil_surface(parametres: dict) -> str:
    """Le seuil d'alerte en clair : « 500 m², soit 20 carrés de 5 m »."""
    r = parametres["resolution_m"]
    return (f"{_formater(assemblage.SURFACE_MIN_M2)} m², soit {assemblage.carres_minimum(r)} carrés de {r:g} m")


def _en_tete(parametres: dict) -> str:
    r = parametres["resolution_m"]
    noms = parametres.get("methodes")
    if noms:
        masquage = ", ".join(noms) + (f" (comblement {parametres['comblement_m']:g} m)"
                                      if any(n.endswith("_emprise") for n in noms) else "")
    else:   # export d'avant le 11/12/2026
        masquage = (f"oui, comblement {parametres['comblement_m']:g} m" if parametres.get("masquer") else "non")
    return (f"<p><b>Date cible :</b> {pd.Timestamp(parametres['date_cible']):%d/%m/%Y} &nbsp;|&nbsp; "
            f"<b>Sources :</b> {escape(catalogue.LIBELLES_SOURCES.get(parametres.get('sources'), 'Socle + Vigie (ancien réglage)'))} &nbsp;|&nbsp; "
            + (f"<span style='color:#b00'>(indisponible : {escape(', '.join(parametres['sources_indisponibles']))})"
               "</span> &nbsp;|&nbsp; " if parametres.get("sources_indisponibles") else "")
            + f"<b>Mode de sélection :</b> {escape(parametres['mode'])} &nbsp;|&nbsp; "
            f"<b>Carrés :</b> {r:g} m × {r:g} m ({_formater(r * r)} m²) &nbsp;|&nbsp; "
            f"<b>{'Méthodes' if noms else 'Masquage'} :</b> {escape(masquage)} &nbsp;|&nbsp; "
            f"<b>Lissage :</b> {_lissage_texte(parametres)}</p>")


def _lissage_texte(parametres: dict) -> str:
    if parametres.get("representation") == "bruts":
        return "sans objet (points bruts, jamais lissés)"
    return f"oui, bande {parametres['bande_m']:g} m" if parametres["lisser"] else "non"


def rapport_selection(sel: pd.DataFrame, parametres: dict) -> str:
    comptes = sel["statut"].value_counts()
    boites = "".join(
        f'<span class="boite {_CLASSE_STATUT[s]}">{_SYMBOLE_STATUT[s]} {s} : {comptes.get(s, 0)}</span>'
        for s in (selection.OK, selection.ALERTE, selection.ABSENT))
    explication = """<div class="note">
      <b>OK</b> : levé antérieur ou égal à la date cible. &nbsp;
      <b>ALERTE</b> : levé postérieur à la date cible (modes PROCHE / ANTE_DEFAUT). &nbsp;
      <b>ABSENT</b> : aucun levé utilisable pour cette zone.<br>
      <b>Écart</b> : nombre de jours entre le levé retenu et la date cible (négatif = avant).</div>"""
    sections = []
    for famille, groupe in sel.groupby("famille", sort=False):
        sections.append(f"<h2>{escape(famille)} ({len(groupe)} zones)</h2>" + _tableau(
            groupe,
            {"zone_projet": "Zone", "statut": "Statut", "date_mesure": "Date du levé",
             "ecart_jours": "Écart (j)", "nb_leves_dispo": "Levés dispo.", "origine": "Source",
             "source": "Fichier d'origine"},
            numeriques=("ecart_jours", "nb_leves_dispo"),
            classe_ligne=lambda l: _CLASSE_STATUT[l["statut"]] if l["statut"] != selection.OK else ""))
    return _page("Rapport de sélection des levés", _en_tete(parametres) + boites + explication + "".join(sections))


def _section_methodes(methodes: dict, parametres: dict, numero: int) -> str:
    """Le tableau des méthodes exportées (ajout du 11/12/2026)."""
    lignes = []
    for nom, m in methodes.items():
        r = m.resume()
        lignes.append({"methode": f'<a href="#{nom}">{nom}</a>', "explication": meth.EXPLICATIONS[nom],
                       "lignes": f"{_formater(r['lignes'])} {r['unite']}",
                       "retires": _formater(r["retires"]) if r["retires"] else "–",
                       "lissage": ("oui" if r["lissage"] else "non") if m.representation == "grille" else "sans objet",
                       "fichiers": f'<a href="{nom}/{nom}.xyz">{nom}.xyz</a> · <a href="{nom}/{nom}.parquet">.parquet</a>'})
    ref = parametres.get("methode_reference")
    note = ("<p>Chaque méthode est dans son sous-dossier et décrite en entier dans sa section. Les contrôles "
            f"d'espacement et de profondeur portent sur la grille <b>{escape(ref)}</b>"
            + ("" if ref in methodes else f" ({meth.NOTE_GRILLE_CONTROLE})") + ".</p>")
    tableau = pd.DataFrame(lignes)
    corps = "".join("<tr>" + "".join(f"<td style='white-space:normal'>{v}</td>" for v in l.values()) + "</tr>"
                    for l in lignes)
    entete = "".join(f"<th>{t}</th>" for t in ("Méthode", "Contenu", "Taille",
                                               "Retirés", "Lissage", "Fichiers"))
    return (f"<h2>{numero}. Méthodes exportées</h2>" + note
            + f"<table><thead><tr>{entete}</tr></thead><tbody>{corps}</tbody></table>") if len(tableau) else ""


def _section_masquage(masquage, parametres: dict, numero: int, methodes: dict | None = None) -> str:
    titre = f"<h2>{numero}. Masquage des levés secondaires</h2>"
    emprises = {n: m for n, m in (methodes or {}).items() if n.endswith("_emprise")}
    if methodes:
        if not emprises:
            return titre + ("<p>Aucune méthode « emprise » demandée : les levés secondaires ne sont retirés "
                            "nulle part par emprise.</p>")
        morceaux = [titre, f"""<div class="note">
      Ordre de priorité des familles : <b>1. souilles</b>, <b>2. chenal</b>, <b>3. généraux</b>. Là où un levé
      prioritaire passe, seul lui décrit le fond : les points ou carrés d'un levé secondaire situés dans son
      <b>emprise</b> (la zone qu'il couvre, trous entre ses lignes de moins de {2 * parametres['comblement_m']:g} m
      comblés) sont retirés. Explication et schéma : <a href="guide_parametres.html#masquage">guide des paramètres</a>.</div>"""]
        for nom, m in emprises.items():
            col = "points_masques" if m.representation == "bruts" else "carres_masques"
            mot = "Points retirés" if m.representation == "bruts" else "Carrés retirés"
            morceaux.append(f"<h3>{escape(nom)} : {_formater(m.retires)} {meth.unite(nom)} retirés</h3>")
            if m.retires and not m.masquage.empty:
                t = m.masquage.assign(familles=assemblage.sigle_familles(m.masquage["famille_prioritaire"],
                                                                         m.masquage["famille"]))
                morceaux.append(_tableau(t, {"familles": "Familles", "zone_prioritaire": "Levé prioritaire",
                                             "zone_projet": "Levé secondaire", col: mot}, numeriques=(col,)))
        return "".join(morceaux)
    if not parametres.get("masquer"):
        return titre + ("<p>Masquage désactivé : les carrés des levés secondaires (ex. généraux) restent intercalés "
                        "entre les lignes des levés prioritaires (ex. chenal).</p>")
    total = int(masquage["carres_masques"].sum()) if masquage is not None and not masquage.empty else 0
    note = f"""<div class="note">
      Ordre de priorité des familles : <b>1. souilles</b>, <b>2. chenal</b>, <b>3. généraux</b>. Là où un levé
      prioritaire passe, seul lui décrit le fond : les carrés d'un levé secondaire situés dans son <b>emprise</b>
      (la zone qu'il couvre, trous entre ses lignes de moins de {2 * parametres['comblement_m']:g} m comblés) sont retirés.
      Indépendant du lissage. Explication et schéma : <a href="guide_parametres.html#masquage">guide des paramètres</a>.<br>
      <b>{_formater(total)} carrés retirés.</b></div>"""
    if not total:
        return titre + note
    tableau = masquage.assign(familles=assemblage.sigle_familles(masquage["famille_prioritaire"], masquage["famille"]))
    return titre + note + _tableau(tableau, {"familles": "Familles", "zone_prioritaire": "Levé prioritaire",
                                             "zone_projet": "Levé secondaire (carrés retirés)",
                                             "carres_masques": "Carrés retirés"}, numeriques=("carres_masques",))


_COLONNES_FRONTIERES = {"familles": "Familles", "zone_projet": "Levé secondaire (modifié)", "zone_voisine": "Levé prioritaire",
                        "ecart_contact_median": "Marche médiane (m)", "carres_contact": "Carrés au contact",
                        "surface_contact_m2": "Surface au contact (m²)", "carres_lisses": "Carrés lissés",
                        "carres_relief": "Carrés relief", "dz_max": "Correction max (m)"}


def _bloc_methode(nom: str, m, parametres: dict, numero: str) -> str:
    """Tout ce qu'il faut savoir d'une méthode : contenu, cotes, familles, exclusion, lissage (11/12/2026)."""
    d, r = m.donnees, m.resume()
    unite = meth.unite(nom)
    morceaux = [f'<h2 id="{nom}">{numero}. {escape(nom)} : {escape(meth.libelle(nom))}</h2>',
                f"<p>{escape(meth.EXPLICATIONS[nom])}. Fichiers : <a href=\"{nom}/{nom}.xyz\">{nom}.xyz</a> · "
                f"<a href=\"{nom}/{nom}.parquet\">{nom}.parquet</a>.</p>"]
    if d.empty:
        return "".join(morceaux) + "<p><b>Aucune donnée.</b></p>"
    repartition = (d["famille"].value_counts().rename_axis("famille").reset_index(name="n")
                   .assign(part=lambda t: (100 * t["n"] / len(d)).round(1).astype(str) + " %"))
    chiffres = [{"indicateur": f"Nombre de {unite}", "valeur": _formater(len(d))},
                {"indicateur": f"{unite.capitalize()} retirés par l'exclusion", "valeur": _formater(r["retires"]) if r["retires"] else "aucun"},
                {"indicateur": "Profondeur min / moyenne / max", "valeur": f"{d.z.min():.2f} / {d.z.mean():.2f} / {d.z.max():.2f} m"}]
    if "nb_familles" in d:
        chiffres.append({"indicateur": "Carrés où plusieurs familles sont moyennées",
                         "valeur": f"{_formater(int((d['nb_familles'] > 1).sum()))}"})
    morceaux.append(_tableau(pd.DataFrame(chiffres), {"indicateur": "Indicateur", "valeur": "Valeur"}))
    morceaux.append("<h3>Répartition par famille</h3>" + _tableau(
        repartition, {"famille": "Famille", "n": unite.capitalize(), "part": "Part"}, numeriques=("n", "part")))
    if m.exclusion == "emprise":
        col = "points_masques" if m.representation == "bruts" else "carres_masques"
        morceaux.append(f"<h3>Retirés par l'emprise des levés prioritaires ({_formater(m.retires)} {unite})</h3>")
        if m.retires and not m.masquage.empty:
            t = m.masquage.assign(familles=assemblage.sigle_familles(m.masquage["famille_prioritaire"], m.masquage["famille"]))
            morceaux.append(_tableau(t, {"familles": "Familles", "zone_prioritaire": "Levé prioritaire",
                                         "zone_projet": "Levé secondaire", col: f"{unite.capitalize()} retirés"},
                                     numeriques=(col,)))
    if m.representation == "grille":
        if "lisse" not in d:
            morceaux.append("<h3>Lissage</h3><p>Aucun lissage appliqué.</p>")
        else:
            f = m.frontieres
            alertes = f[f["alerte"]] if not f.empty else f
            morceaux.append(f"<h3>Lissage</h3><p><b>{_formater(int(d['lisse'].sum()))} carrés lissés</b> (correction max "
                            f"{d['dz'].abs().max():.2f} m), {_formater(int(f['carres_relief'].sum()) if not f.empty else 0)} "
                            f"gardés intacts (relief) ; {len(f)} frontière(s), <b>{len(alertes)} en alerte</b>. "
                            f"Toutes les frontières : <a href=\"{nom}/frontieres.csv\">frontieres.csv</a>.</p>")
            if len(alertes):
                morceaux.append(_tableau(alertes, _COLONNES_FRONTIERES, numeriques=tuple(list(_COLONNES_FRONTIERES)[3:]),
                                         classe_ligne=lambda l: "alerte", decimales=("ecart_contact_median", "dz_max")))
    else:
        morceaux.append("<p>Points bruts : jamais lissés, jamais moyennés.</p>")
    return "".join(morceaux)


def rapport_assemblage_methodes(methodes: dict, paires: pd.DataFrame, parametres: dict) -> str:
    """Rapport d'assemblage d'un export à plusieurs méthodes : une section complète par méthode."""
    contenu = [_en_tete(parametres), f"""<div class="note">
      Cet export contient <b>{len(methodes)} méthode(s)</b>, un sous-dossier chacune. Toutes partent des mêmes
      levés (rapport de sélection) ; elles diffèrent par la représentation (points bruts ou grille de
      {parametres['resolution_m']:g} m, moyenne des sondages, sans interpolation) et par l'exclusion des levés
      secondaires (priorité : 1. souilles, 2. chenal, 3. généraux). Le lissage ne touche que les grilles.
      Chaque méthode est décrite en entier ci-dessous ; les recouvrements entre levés, communs, sont à la fin.</div>"""]
    contenu.append(_section_methodes(methodes, parametres, 1))
    for k, (nom, m) in enumerate(methodes.items(), start=1):
        contenu.append(_bloc_methode(nom, m, parametres, f"2.{k}"))
    if parametres["lisser"] and any(m.representation == "grille" for m in methodes.values()):
        contenu.append(f"""<div class="note">Lissage : le long des frontières entre un levé secondaire et un levé
          prioritaire, les petites marches sont adoucies sur {parametres['bande_m']:g} m, du côté du levé secondaire.
          Les marches de plus de {parametres['ecart_max_m']:g} m sont du vrai relief (laissées intactes) ; les bords des
          souilles ne sont jamais lissés. Une frontière est en alerte si sa marche médiane au contact dépasse
          {assemblage.SEUIL_ALERTE_M:g} m sur au moins {_seuil_surface(parametres)}.</div>""")
    contenu.append(_section_recouvrements(paires, parametres, 3))
    return _page("Rapport d'assemblage bathymétrique", "".join(contenu))


def rapport_assemblage(grille: pd.DataFrame, frontieres: pd.DataFrame, paires: pd.DataFrame, parametres: dict,
                       masquage: pd.DataFrame | None = None, methodes: dict | None = None) -> str:
    if methodes:
        return rapport_assemblage_methodes(methodes, paires, parametres)
    z = grille["z"]
    repartition = (grille["famille"].value_counts().rename_axis("famille").reset_index(name="carres")
                   .assign(part=lambda d: (100 * d["carres"] / len(grille)).round(1).astype(str) + " %"))
    surface_km2 = len(grille) * parametres["resolution_m"] ** 2 / 1e6
    boites = (f'<span class="boite info">{_formater(len(grille))} carrés de {parametres["resolution_m"]:g} m</span>'
              f'<span class="boite info">Surface sondée ≈ {surface_km2:.1f} km²</span>')

    contenu = [_en_tete(parametres), boites, """<div class="note">
      Pour chaque carré de la grille, la profondeur retenue est la moyenne des sondages de la famille
      prioritaire présente (1. souilles, 2. chenal, 3. généraux). Seuls les carrés contenant au moins
      un sondage existent : il n'y a pas d'interpolation entre les sondages.</div>"""]

    contenu.append("<h2>1. Cotes</h2>" + _tableau(pd.DataFrame([
        {"indicateur": "Profondeur minimale", "valeur": f"{z.min():.2f} m"},
        {"indicateur": "Profondeur maximale", "valeur": f"{z.max():.2f} m"},
        {"indicateur": "Profondeur moyenne", "valeur": f"{z.mean():.2f} m"},
        {"indicateur": "Étendue X (Lambert 93)", "valeur": f"{grille.x.min():.0f} – {grille.x.max():.0f} m"},
        {"indicateur": "Étendue Y (Lambert 93)", "valeur": f"{grille.y.min():.0f} – {grille.y.max():.0f} m"},
    ]), {"indicateur": "Indicateur", "valeur": "Valeur"}))

    contenu.append("<h2>2. Répartition par famille</h2>" + _tableau(
        repartition, {"famille": "Famille", "carres": "Carrés", "part": "Part"}, numeriques=("carres", "part")))

    # Sections numérotées au fil de l'eau (le lissage ajoute deux sections)
    numero = 3
    if methodes:
        contenu.append(_section_methodes(methodes, parametres, numero))
        numero += 1
    contenu.append(_section_masquage(masquage, parametres, numero, methodes))
    numero += 1
    contenu.append(f"<h2>{numero}. Lissage des transitions</h2>")
    numero += 1
    if not parametres["lisser"] or frontieres.empty:
        contenu.append("<p>Aucun lissage appliqué.</p>")
    else:
        lisses = int(grille["lisse"].sum())
        relief = int(frontieres["carres_relief"].sum())
        contenu.append(f"""<div class="note">
          Le long des frontières entre un levé secondaire et un levé prioritaire, les petites marches sont adoucies
          sur {parametres['bande_m']:g} m, du côté du levé secondaire. Les marches de plus de {parametres['ecart_max_m']:g} m
          sont considérées comme du vrai relief (berges, talus) et laissées intactes. Les bords des souilles (fosses
          draguées au pied des quais) ne sont jamais lissés.<br>
          <b>{_formater(lisses)} carrés lissés</b> (correction max {grille['dz'].abs().max():.2f} m) –
          <b>{_formater(relief)} carrés gardés intacts</b> (relief).</div>""")
        alertes = frontieres[frontieres["alerte"]]
        contenu.append(f"<h2>{numero}. Frontières en alerte ({len(alertes)})</h2>")
        numero += 1
        contenu.append(f"""<p>Marche médiane au contact supérieure à {assemblage.SEUIL_ALERTE_M:g} m tout le long de la
          frontière (mesurée sur au moins {_seuil_surface(parametres)}) : plus probablement un décalage de
          référence entre les deux levés (MCN / RTK…) qu'une évolution des fonds. <b>À signaler.</b></p>"""
                       if len(alertes) else "<p>Aucune.</p>")
        colonnes = {"familles": "Familles", "zone_projet": "Levé secondaire (modifié)", "zone_voisine": "Levé prioritaire",
                    "ecart_contact_median": "Marche médiane (m)", "carres_contact": "Carrés au contact",
                    "surface_contact_m2": "Surface au contact (m²)",
                    "carres_lisses": "Carrés lissés",
                    "carres_relief": "Carrés relief", "dz_max": "Correction max (m)"}
        numeriques = tuple(list(colonnes)[3:])
        if len(alertes):
            contenu.append(_tableau(alertes, colonnes, numeriques=numeriques, classe_ligne=lambda l: "alerte",
                                    decimales=("ecart_contact_median", "dz_max")))
        contenu.append(f"<h2>{numero}. Toutes les frontières</h2>"
                       "<p>Triées par fiabilité : d'abord les frontières mesurées sur une surface suffisante, "
                       "par marche décroissante, puis les autres (grisées).</p>"
                       + _tableau(frontieres, colonnes, numeriques=numeriques, classe_ligne=_classe_comparaison,
                                  decimales=("ecart_contact_median", "dz_max"))
                       + _legende_tableau(parametres))

        numero += 1
    # Correction du 10/12/2026 : numéro calculé au lieu de 6 en dur (sautait 4 et 5 sans lissage)
    contenu.append(_section_recouvrements(paires, parametres, numero))
    return _page("Rapport d'assemblage bathymétrique", "".join(contenu))


def _section_recouvrements(paires: pd.DataFrame, parametres: dict, numero: int = 6) -> str:
    """Section « Recouvrements » : les levés qui se superposent, comparés au même endroit."""
    titre = f"<h2>{numero}. Recouvrements entre levés</h2>"
    if paires.empty:
        return titre + "<p>Aucun levé ne se superpose à un autre.</p>"
    note = f"""<div class="note">
      Là où deux levés ont mesuré au <b>même endroit</b>, on compare leurs profondeurs.
      La <b>référence</b> est le levé prioritaire (ou, à famille égale, le plus récent).
      <b>Écart = profondeur de la référence − profondeur de l'autre levé</b> :
      positif = la référence est plus profonde (ex. dragage depuis), négatif = moins profonde (ex. envasement).<br>
      Alerte si l'écart médian dépasse {assemblage.SEUIL_ALERTE_M:g} m sur une surface commune d'au moins
      {_seuil_surface(parametres)}. À comparer avec l'écart de dates : un grand écart entre levés récents
      fait penser à un décalage de référence ; avec une souille, un dragage entre les deux levés l'explique.<br>
      <b>Écart p95</b> : 95 % des carrés communs ont un écart plus petit (en valeur absolue) ;
      <b>écart max</b> : le plus grand écart rencontré (souvent un talus ou un sondage isolé).<br>
      Triés par fiabilité : d'abord les comparaisons sur une surface suffisante, par écart décroissant,
      puis les autres (grisées).</div>"""
    colonnes = {"familles": "Familles", "zone_reference": "Référence", "date_reference": "Date réf.",
                "zone_autre": "Autre levé", "date_autre": "Date autre", "ecart_jours": "Écart dates (j)",
                "carres_communs": "Carrés communs", "surface_m2": "Surface commune (m²)",
                "ecart_median": "Écart médian (m)", "ecart_p95_abs": "Écart p95 (m)", "ecart_max_abs": "Écart max (m)"}
    return titre + note + _tableau(paires, colonnes, numeriques=tuple(list(colonnes)[5:]),
                                   classe_ligne=_classe_comparaison,
                                   decimales=("ecart_median", "ecart_p95_abs", "ecart_max_abs")) + _legende_tableau(parametres)


def _section_controles(controles) -> str:
    if not controles:
        return ""
    bilan = ctl.bilan(controles)
    return (f"<h2>Contrôles avant export {ctl.VOYANTS[bilan]}</h2>"
            "<p>Les mêmes contrôles sont affichés dans le notebook avant le bouton d'export, et enregistrés "
            "dans <code>manifeste.json</code>.</p>" + ctl.tableau_html(controles))


def _section_manifeste(manifeste) -> str:
    if not manifeste:
        return ""
    lignes = [("Identifiant", manifeste.get("id")), ("Étape", manifeste.get("etape")),
              ("Créé le (UTC)", manifeste.get("cree_le")), ("Version du code", manifeste.get("version_code")),
              ("Empreinte des levés", manifeste.get("reglages", {}).get("empreinte_leves")),
              ("Référence verticale", manifeste.get("reference_verticale")),
              ("Exports utilisés", "aucun (première étape du parcours)")]
    if manifeste.get("methodes"):
        lignes += [("Méthodes", ", ".join(manifeste["methodes"])),
                   ("Méthode proposée pour le maillage", manifeste.get("methode_maillage"))]
    corps = "".join(f"<tr><td>{escape(str(a))}</td><td>{escape(str(b))}</td></tr>" for a, b in lignes)
    return ("<h2>Manifeste</h2><p>Résumé de <code>manifeste.json</code>, le fichier que lisent les notebooks "
            "suivants (maillage).</p>"
            f"<table><thead><tr><th>Champ</th><th>Valeur</th></tr></thead><tbody>{corps}</tbody></table>")


def index(dossier: Path, sel: pd.DataFrame, frontieres: pd.DataFrame, paires: pd.DataFrame, parametres: dict,
          controles=None, manifeste=None, methodes: dict | None = None) -> str:
    comptes = sel["statut"].value_counts()
    boites = (f'<span class="boite ok">✓ {comptes.get(selection.OK, 0)} zones OK</span>'
              f'<span class="boite {"alerte" if comptes.get(selection.ALERTE, 0) else "ok"}">'
              f'⚠ {comptes.get(selection.ALERTE, 0)} zone(s) en alerte</span>'
              f'<span class="boite {"absent" if comptes.get(selection.ABSENT, 0) else "ok"}">'
              f'✗ {comptes.get(selection.ABSENT, 0)} zone(s) absente(s)</span>')
    nb_r = int(paires["alerte"].sum()) if not paires.empty else 0
    if methodes:        # 11/12/2026 : recouvrements (communs) et frontières (par grille livrée) séparés
        boites += f'<span class="boite {"alerte" if nb_r else "ok"}">{nb_r} recouvrement(s) en alerte</span>'
        for nom, m in methodes.items():
            if m.representation == "grille" and not m.frontieres.empty:
                k = int(m.frontieres["alerte"].sum())
                boites += f'<span class="boite {"alerte" if k else "ok"}">{escape(nom)} : {k} frontière(s) en alerte</span>'
    else:
        nb_alertes = nb_r + (int(frontieres["alerte"].sum()) if not frontieres.empty else 0)
        boites += f'<span class="boite {"alerte" if nb_alertes else "ok"}">{nb_alertes} écart(s) entre levés à signaler</span>'

    def lien(nom, description):
        chemin = dossier / nom
        taille = f"{chemin.stat().st_size / 1e6:.2f} Mo" if chemin.exists() else "absent"
        return f'<tr><td><a href="{nom}">{nom}</a></td><td>{description}</td><td class="num">{taille}</td></tr>'

    rapports = [("guide_parametres.html", "📘 Comprendre les paramètres : schémas et explications, avec les valeurs de cet assemblage"),
                ("carte_emprises.html", "Carte interactive des levés utilisés, des recouvrements et des alertes"),
                ("rapport_selection.html", "Le levé retenu pour chaque zone, et pourquoi"),
                ("rapport_assemblage.html", "La bathymétrie produite : cotes, répartition, masquage, lissage, frontières, recouvrements")]
    fichiers = [("bathy_globale.xyz", "Résultat « X Y Z » (QGIS, Civil 3D, TELEMAC…)"),
                ("bathy_globale.parquet", "Résultat au format Parquet (Python, DuckDB)"),
                ("sondages_bruts.xyz", "Sondages des levés retenus, un point par mesure (option décochée par défaut)"),
                ("sondages_bruts.parquet", "Les mêmes sondages, avec famille, zone et date, au format Parquet"),
                ("selection.csv", "Sélection au format tableur"),
                ("frontieres.csv", "Bilan des frontières au format tableur"),
                ("recouvrements.csv", "Recouvrements entre levés au format tableur"),
                ("masquage.csv", "Carrés retirés par le masquage, par levé secondaire et levé prioritaire"),
                ("parametres.json", "Réglages utilisés pour cet assemblage"),
                (exports.MANIFESTE, "Manifeste de l'export : origine, réglages, contrôles (lu par le notebook 2)")]
    fichiers = [f for f in fichiers if not f[0].startswith("sondages_bruts") or (dossier / f[0]).exists()]
    if methodes:      # depuis le 11/12/2026 : un sous-dossier par méthode
        par_methode = []
        for nom, m in methodes.items():
            par_methode += [(f"{nom}/{nom}.xyz", f"<b>{escape(nom)}</b> : {escape(meth.EXPLICATIONS[nom])} (« X Y Z »)"),
                            (f"{nom}/{nom}.parquet", f"{escape(nom)} au format Parquet"
                             + (" (avec famille, zone, date et levé de chaque point)" if m.representation == "bruts" else ""))]
            if m.exclusion == "emprise":
                par_methode.append((f"{nom}/masquage.csv", f"{escape(nom)} : {meth.unite(nom)} retirés, par levé secondaire et levé prioritaire"))
            if m.representation == "grille" and "lisse" in m.donnees:
                par_methode.append((f"{nom}/frontieres.csv", f"{escape(nom)} : bilan des frontières du lissage"))
        communs = [f for f in fichiers if f[0] in ("selection.csv", "recouvrements.csv", "parametres.json", exports.MANIFESTE)]
        fichiers = par_methode + communs
    tableau = lambda elements: ("<table><thead><tr><th>Fichier</th><th>Contenu</th><th>Taille</th></tr></thead><tbody>"
                                + "".join(lien(n, d) for n, d in elements) + "</tbody></table>")
    contenu = (_en_tete(parametres) + boites + _section_controles(controles) + "<h2>Rapports</h2>"
               + tableau(rapports) + ("<h2>Fichiers</h2>" if not methodes else
                                      f"<h2>Fichiers ({len(methodes)} méthode(s), un sous-dossier chacune)</h2>")
               + tableau(fichiers) + _section_manifeste(manifeste))
    return _page(f"Bathymétrie GPMB au {pd.Timestamp(parametres['date_cible']):%d/%m/%Y}", contenu)


def generer(dossier: Path, sel: pd.DataFrame, grille: pd.DataFrame,
            frontieres: pd.DataFrame, paires: pd.DataFrame, parametres: dict,
            controles=None, manifeste=None, masquage: pd.DataFrame | None = None,
            methodes: dict | None = None) -> Path:
    """Écrit les pages HTML dans le dossier de l'export. Renvoie le chemin de rapport.html."""
    dossier = Path(dossier)
    pied = f"<footer>Bathymétrie GPMB – Jumeaux Numériques du Fleuve – généré le {datetime.now(config.FUSEAU):%d/%m/%Y %H:%M}</footer>"
    (dossier / "guide_parametres.html").write_text(
        guide.page(parametres, sel, grille, frontieres, paires, style=_STYLE, pied=pied, methodes=methodes),
        encoding="utf-8")
    (dossier / "rapport_selection.html").write_text(rapport_selection(sel, parametres), encoding="utf-8")
    (dossier / "rapport_assemblage.html").write_text(rapport_assemblage(grille, frontieres, paires, parametres, masquage, methodes),
                                                    encoding="utf-8")
    chemin_index = dossier / exports.RAPPORT    # en dernier : il affiche la taille des autres fichiers
    chemin_index.write_text(index(dossier, sel, frontieres, paires, parametres, controles, manifeste, methodes),
                            encoding="utf-8")
    return chemin_index
