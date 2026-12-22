"""
guide.py – La page « Comprendre les paramètres » (guide_parametres.html), générée à chaque assemblage.

Les explications et les schémas sont toujours les mêmes ; les VALEURS affichées (largeur de transition,
seuil de relief, taille des carrés…) et les chiffres de l'assemblage sont ceux du lancement en cours.
Page autonome : schémas en SVG dans la page, aucune connexion internet nécessaire (peut s'envoyer par mail).

Fonction publique : page(parametres, selection, grille, frontieres, paires) -> str (le HTML)
"""

from html import escape

from pathlib import Path

import numpy as np
import pandas as pd

from garonne.fond import assemblage, catalogue, selection

# ── Couleurs (les mêmes que la carte des levés) ──────────────────────────────
G, C, S = "#3b6fb6", "#2e8b57", "#d9822b"          # généraux, chenal, souilles
ROUGE, GRIS, ENCRE = "#c0392b", "#9aa3ad", "#222"
FOND = "#eef3f8"

# Écart des zéros d'étiage par rapport à l'IGN69 (m), de l'embouchure vers Bordeaux
STATIONS = [("Le Verdon", -2.871), ("Richard", -2.859), ("Lamena", -2.817), ("Pauillac", -2.539),
            ("Île Verte", -2.218), ("La Reuille", -2.027), ("Le Marquis", -1.878), ("Bordeaux", -1.812)]


# ── Petits outils de dessin ───────────────────────────────────────────────────
def _svg(largeur, hauteur, contenu, titre=""):
    return (f'<svg viewBox="0 0 {largeur} {hauteur}" width="100%" style="max-width:{largeur}px" '
            f'role="img" aria-label="{escape(titre)}" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="Arial, sans-serif" font-size="12">{contenu}</svg>')


def _texte(x, y, texte, taille=12, couleur=ENCRE, ancre="start", gras=False):
    poids = ' font-weight="bold"' if gras else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{taille}" fill="{couleur}" text-anchor="{ancre}"{poids}>'
            f'{escape(str(texte))}</text>')


def _ligne(x1, y1, x2, y2, couleur=ENCRE, epaisseur=1, pointilles=None):
    tirets = f' stroke-dasharray="{pointilles}"' if pointilles else ""
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{couleur}" '
            f'stroke-width="{epaisseur}"{tirets}/>')


def _rect(x, y, l, h, remplissage, contour="none", opacite=1.0, rayon=0, epaisseur=1, pointilles=None):
    tirets = f' stroke-dasharray="{pointilles}"' if pointilles else ""
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{l:.1f}" height="{h:.1f}" rx="{rayon}" fill="{remplissage}" '
            f'fill-opacity="{opacite}" stroke="{contour}" stroke-width="{epaisseur}"{tirets}/>')


def _point(x, y, couleur, r=2.2):
    return f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{couleur}"/>'


def _fleche(x1, y1, x2, y2, couleur=ENCRE, epaisseur=1.5):
    return (_ligne(x1, y1, x2, y2, couleur, epaisseur)
            + f'<polygon points="{_pointe(x1, y1, x2, y2)}" fill="{couleur}"/>')


def _pointe(x1, y1, x2, y2, taille=7):
    angle = np.arctan2(y2 - y1, x2 - x1)
    a, b = angle + 2.7, angle - 2.7
    return (f"{x2:.1f},{y2:.1f} {x2 + taille * np.cos(a):.1f},{y2 + taille * np.sin(a):.1f} "
            f"{x2 + taille * np.cos(b):.1f},{y2 + taille * np.sin(b):.1f}")


def _cote(x1, x2, y, texte, couleur=ROUGE):
    """Une cote horizontale : ←– texte –→"""
    return (_ligne(x1, y, x2, y, couleur, 1.2)
            + f'<polygon points="{_pointe(x2, y, x1, y)}" fill="{couleur}"/>'
            + f'<polygon points="{_pointe(x1, y, x2, y)}" fill="{couleur}"/>'
            + _texte((x1 + x2) / 2, y - 6, texte, 12, couleur, "middle", True))


def _couleur_profondeur(z, zmin=0.0, zmax=20.0):
    """Du jaune (peu profond) au bleu nuit (profond), comme la carte du notebook 1_fond_a_date."""
    t = float(np.clip((z - zmin) / (zmax - zmin), 0, 1))
    stops = [(0, (253, 231, 37)), (0.35, (94, 201, 98)), (0.65, (33, 145, 140)), (1, (68, 1, 84))]
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            return "#%02x%02x%02x" % tuple(int(a + f * (b - a)) for a, b in zip(c0, c1))
    return "#440154"


# ── Les sondages d'exemple (toujours les mêmes, pour des schémas stables) ─────
def _sondages_exemple():
    """Trois lignes de sondage obliques, un point tous les 2 m, sur une fenêtre de 100 m × 70 m."""
    rng = np.random.default_rng(3)
    pts = []
    for depart in (8, 30, 52):                       # lignes espacées d'environ 22 m
        for x in np.arange(2, 100, 2.0):
            y = depart + 0.18 * x + rng.normal(0, 0.4)
            if 0 <= y < 70:
                pts.append((x, y, 4 + 0.12 * x + 0.05 * y + rng.normal(0, 0.3)))
    return np.array(pts)


# ── Les sections ──────────────────────────────────────────────────────────────
_SANS_OBJET = "sans objet (points bruts, jamais lissés)"
_NOTE_CONTROLE = "grille de contrôle interne, non livrée, utilisée uniquement pour les contrôles qualité"


def _par_methode(chiffres, cle, unite=None) -> str:
    """« 9 729 pour grille_priorite_carre, 9 375 pour grille_emprise » (méthodes livrées seulement)."""
    lignes = [m for m in chiffres.get("methodes", []) if m.get(cle) is not None]
    return ", ".join(f'<b class="val">{m[cle]}</b>{" " + unite if unite else ""} pour <code>{m["nom"]}</code>'
                     for m in lignes)


def _section_reglages(p, chiffres):
    r = p["resolution_m"]
    bruts = p.get("representation") == "bruts"
    lignes = [
        ("Date cible", f"{pd.Timestamp(p['date_cible']):%d/%m/%Y}", "#selection"),
        ("Sources des levés", catalogue.LIBELLES_SOURCES.get(p.get("sources"), "Socle + Vigie (ancien réglage)"), "#sources"),
        ("Mode de sélection", p["mode"], "#selection"),
        ("Taille des carrés", f"{r:g} m × {r:g} m ({r * r:g} m²)"
         + (f" : {_NOTE_CONTROLE}" if bruts else ""), "#carres"),
        ("Lissage des transitions", _SANS_OBJET if bruts else ("oui" if p["lisser"] else "non"), "#lissage"),
        ("Largeur de transition", _SANS_OBJET if bruts else (f"{p['bande_m']:g} m" if p["lisser"] else "–"), "#lissage"),
        ("Relief au-delà de", _SANS_OBJET if bruts else (f"{p['ecart_max_m']:g} m" if p["lisser"] else "–"), "#relief"),
        *([("Méthodes d'export", ", ".join(p["methodes"]), "#methodes")] if p.get("methodes") else []),
        ("Masquage des levés secondaires (emprise)", "oui" if p.get("masquer") else "non", "#masquage"),
        ("Comblement entre lignes (emprise)", f"{p['comblement_m']:g} m" if p.get("masquer") else "–", "#masquage"),
        ("Seuil d'alerte (écart)", f"{assemblage.SEUIL_ALERTE_M:g} m", "#alertes"),
        ("Surface minimale pour une alerte", f"{assemblage.SURFACE_MIN_M2:g} m², soit {assemblage.carres_minimum(r)} carrés", "#alertes"),
        ("Distance « au contact » d'une frontière", f"{assemblage.CONTACT_M:g} m", "#frontiere"),
    ]
    corps = "".join(f'<tr><td>{escape(n)}</td><td><b>{escape(str(v))}</b></td><td><a href="{a}">voir l\'explication</a></td></tr>'
                    for n, v, a in lignes)
    if chiffres.get("methodes"):          # 11/12/2026 : des chiffres par méthode livrée, jamais globaux
        items = []
        for m in chiffres["methodes"]:
            t = f"<code>{m['nom']}</code> : <b>{m['lignes']}</b> {m['unite']}"
            if m.get("retires") is not None:
                t += f", <b>{m['retires']}</b> {m['unite']} retirés par l'emprise"
            if m.get("lisses") is not None:
                t += (f", <b>{m['lisses']}</b> carrés lissés, <b>{m['relief']}</b> laissés intacts (relief), "
                      f"{m['nb_frontieres']} frontière(s) dont <b>{m['alertes']}</b> en alerte")
            items.append(f"<li>{t}</li>")
        resume = (f"<p>Résultat, méthode par méthode ({chiffres['nb_zones']} zones retenues, "
                  f"<b>{chiffres['nb_recouvrements']}</b> recouvrements comparés dont <b>{chiffres['alertes_recouvrements']}</b> "
                  f"en alerte, communs à toutes les méthodes) :</p><ul>{''.join(items)}</ul>")
    else:
        masquage_resume = (f", <b>{chiffres['carres_masques']}</b> carrés masqués" if p.get("masquer") else "")
        resume = (f"<p>Résultat : <b>{chiffres['nb_carres']}</b> carrés, <b>{chiffres['nb_zones']}</b> zones, "
                  f"<b>{chiffres['carres_lisses']}</b> carrés lissés, <b>{chiffres['carres_relief']}</b> laissés intacts (relief)"
                  f"{masquage_resume}, "
                  f"<b>{chiffres['nb_frontieres']}</b> frontières et <b>{chiffres['nb_recouvrements']}</b> recouvrements comparés, "
                  f"<b>{chiffres['nb_alertes']}</b> alerte(s).</p>")
    return ('<h2 id="reglages">Les réglages de cet assemblage</h2>'
            "<p>Cette page explique chaque réglage avec un schéma. Les schémas sont toujours les mêmes ; "
            "<b>les valeurs en rouge sont celles utilisées pour cet assemblage</b>.</p>"
            f"<table><thead><tr><th>Réglage</th><th>Valeur</th><th></th></tr></thead><tbody>{corps}</tbody></table>"
            + resume)


def _section_sources(p):
    choix = p.get("sources", "socle")          # None : guide général, toutes les sources montrées
    actives = set(catalogue.CHOIX_SOURCES.get(choix, [])) if choix else {"socle", "vigie"}

    def boite(x, y, l, h, titre, lignes, active, couleur):
        bord = couleur if active else GRIS
        s = _rect(x, y, l, h, "#ffffff" if active else "#f4f4f4", bord, 1, 6, 2 if active else 1,
                  None if active else "5 4")
        s += _texte(x + 10, y + 20, titre, 13, bord if active else "#777", gras=True)
        for i, t in enumerate(lignes):
            s += _texte(x + 10, y + 40 + 16 * i, t, 11, ENCRE if active else "#888")
        return s

    c = ""
    c += boite(10, 10, 210, 92, "Plateforme Giros (SFTPGo)", ["fichiers .xyz des hydrographes", "2022 → aujourd'hui, + généraux", "téléchargés une fois (étape 0)"], True, "#555")
    c += _fleche(222, 56, 286, 56)
    c += _texte(254, 48, "préparation", 10, "#555", "middle")
    c += boite(290, 10, 230, 92, "Socle Giros (exports/0_socle)", ["0_socle.ipynb :", "inventaire, corrections,", "un Parquet par levé"], "socle" in actives, C)
    c += boite(290, 118, 230, 80, "Vigie (bucket Google Cloud)", ["levés au fil de l'eau", "pas encore de généraux", "ni d'historique"], "vigie" in actives, G)
    for y in (56, 158):
        c += _fleche(520, y, 580, 150)
    c += _rect(580, 112, 180, 76, "#003366", rayon=6)
    c += _texte(670, 140, "Catalogue", 14, "#fff", "middle", True)
    c += _texte(670, 160, "un levé par ligne,", 11, "#fff", "middle")
    c += _texte(670, 175, "doublons écartés", 11, "#fff", "middle")
    if choix:
        c += _texte(670, 230, f"Choix actuel : {catalogue.LIBELLES_SOURCES.get(choix, choix)}", 12, ROUGE, "middle", True)
    schema = _svg(780, 290, c, "Les sources des levés")
    return ('<h2 id="sources">1. Les sources des levés</h2>' + schema +
            """<ul>
            <li><b>Socle Giros</b> (par défaut) : les fichiers déposés par les hydrographes sur la plateforme Giros,
            nettoyés par <code>0_socle/0_socle.ipynb</code> (zones reconnues, copies et anciennes
            versions écartées, corrections notées dans <code>corrections_giros.csv</code>).</li>
            <li><b>Vigie</b> : les levés envoyés au fil de l'eau dans Vigie-Bathymétrie. Choisir « Socle Giros + Vigie »
            réunit les deux ; si un même levé (même zone, même date) est dans les deux, celui de Vigie est gardé.</li>
            </ul>
            <p class="note"><b>Demain</b> : quand Vigie contiendra aussi les généraux et l'historique, « Vigie seul »
            suffira et le socle Giros pourra disparaître : le reste du calcul ne change pas, seule la source change.</p>""")


def _section_principe(r):
    pts = _sondages_exemple()
    echelle, marge = 2.2, 10                       # 1 m = 2,2 px
    l, h = 100 * echelle, 70 * echelle

    def cadre(dx, titre):
        return _rect(dx, marge + 18, l, h, FOND, "#bbb") + _texte(dx + l / 2, marge + 10, titre, 12, ENCRE, "middle", True)

    c = ""
    # 1. les sondages
    dx = 10
    c += cadre(dx, "1. Les sondages")
    c += "".join(_point(dx + x * echelle, marge + 18 + y * echelle, _couleur_profondeur(z, 3, 18), 1.6) for x, y, z in pts)
    # 2. la grille
    dx = 10 + l + 40
    c += cadre(dx, f"2. La grille de carrés de {r:g} m")
    c += "".join(_point(dx + x * echelle, marge + 18 + y * echelle, "#777", 1.3) for x, y, z in pts)
    for g in np.arange(0, 100.01, r):
        c += _ligne(dx + g * echelle, marge + 18, dx + g * echelle, marge + 18 + h, "#c9d3de", .6)
    for g in np.arange(0, 70.01, r):
        c += _ligne(dx, marge + 18 + g * echelle, dx + l, marge + 18 + g * echelle, "#c9d3de", .6)
    # 3. une profondeur par carré
    dx = 10 + 2 * (l + 40)
    c += cadre(dx, "3. Une profondeur par carré")
    carres = pd.DataFrame(pts, columns=["x", "y", "z"]).assign(i=lambda d: (d.x // r), j=lambda d: (d.y // r))
    for (i, j), z in carres.groupby(["i", "j"])["z"].mean().items():
        c += _rect(dx + i * r * echelle, marge + 18 + j * r * echelle, r * echelle, r * echelle, _couleur_profondeur(z, 3, 18))
    c += _fleche(10 + l + 6, marge + 18 + h / 2, 10 + l + 34, marge + 18 + h / 2)
    c += _fleche(10 + 2 * l + 46, marge + 18 + h / 2, 10 + 2 * l + 74, marge + 18 + h / 2)
    schema = _svg(int(3 * l + 100), int(h + 40), c, "Principe de la grille")
    return ('<h2 id="principe">2. Le principe : des sondages à la grille</h2>' + schema +
            f"""<p>Les hydrographes mesurent la profondeur en <b>points</b> (les sondages), le long des lignes suivies par le
            bateau. On pose sur l'estuaire une grille de carrés de <b class="val">{r:g} m</b>, alignée sur le Lambert 93.
            <b>Chaque carré qui contient au moins un sondage</b> prend la moyenne de leurs profondeurs ;
            <b>un carré sans sondage reste vide</b> : il n'y a pas d'interpolation. Le résultat (<code>bathy_globale</code>)
            est donc un nuage de carrés, avec des trous entre les lignes de sondage.</p>""")


def _section_carres(r_actuel):
    pts = _sondages_exemple()
    echelle, l, h = 2.0, 200, 140
    c = ""
    tailles = list(assemblage.RESOLUTIONS_M)
    for k, r in enumerate(tailles):
        dx = 10 + k * (l + 30)
        carres = pd.DataFrame(pts, columns=["x", "y", "z"]).assign(i=lambda d: (d.x // r), j=lambda d: (d.y // r))
        moy = carres.groupby(["i", "j"])["z"].mean()
        c += _rect(dx, 30, l, h, FOND, ROUGE if r == r_actuel else "#bbb", epaisseur=2.5 if r == r_actuel else 1)
        for (i, j), z in moy.items():
            c += _rect(dx + i * r * echelle, 30 + j * r * echelle, r * echelle, r * echelle, _couleur_profondeur(z, 3, 18))
        rempli = len(moy) * r * r / (100 * 70)
        titre = f"carrés de {r:g} m" + ("  (cet assemblage)" if r == r_actuel else "")
        c += _texte(dx + l / 2, 20, titre, 12, ROUGE if r == r_actuel else ENCRE, "middle", True)
        c += _texte(dx + l / 2, 30 + h + 18, f"{len(moy)} carrés – {rempli:.0%} de la surface couverte", 11, "#444", "middle")
    schema = _svg(int(len(tailles) * (l + 30)), 200, c, "Taille des carrés")
    return ('<h2 id="carres">3. La taille des carrés</h2>' + schema +
            """<p>Les mêmes sondages, vus avec des carrés de tailles différentes :</p>
            <ul><li><b>petits carrés</b> : plus de détail (une fosse étroite reste visible), mais beaucoup de trous entre
            les lignes, et moins de recouvrements détectés (deux levés doivent avoir un sondage <i>dans le même petit carré</i>
            pour être comparés) ;</li>
            <li><b>grands carrés</b> : moins de trous et plus de comparaisons, mais chaque carré moyenne des sondages plus
            éloignés (sur un talus, la moyenne « aplatit » la pente).</li></ul>
            <p>5 m est le réglage par défaut (celui du projet précédent : les résultats sont identiques à 5 m).
            Les seuils d'alerte sont exprimés en m² pour ne pas dépendre de la taille des carrés.</p>""")


def _section_selection(p):
    debut, fin = pd.Timestamp("2024-01-01"), pd.Timestamp("2027-01-01")
    x0, x1 = 80, 470
    X = lambda d: x0 + (pd.Timestamp(d) - debut).days / (fin - debut).days * (x1 - x0)
    cible = pd.Timestamp("2026-04-15")
    c = ""
    for an in range(2024, 2028):
        c += _ligne(X(f"{an}-01-01"), 30, X(f"{an}-01-01"), 215, "#ddd")
        c += _texte(X(f"{an}-01-01"), 22, an, 11, "#777", "middle")
    c += _ligne(X(cible), 30, X(cible), 215, ROUGE, 2, "6 4")
    c += _texte(X(cible), 232, "date cible", 12, ROUGE, "middle", True)

    def zone(y, nom, dates, choisis):
        t = _texte(10, y + 4, nom, 12, ENCRE, gras=True) + _ligne(x0, y, x1, y, "#bbb")
        for d in dates:
            t += _rect(X(d) - 6, y - 6, 12, 12, C, rayon=2)
        for d, lettre, couleur, dy in choisis:
            t += _texte(X(d), y + dy, lettre, 11, couleur, "middle", True)
        return t

    # lettres sous/sur les levés choisis : S = STRICT_ANTE, P = PROCHE, D = ANTE_DEFAUT
    c += zone(70, "Zone A", ["2024-05-10", "2025-03-01", "2026-02-20", "2026-05-10"],
              [("2026-02-20", "S  D", C, 24), ("2026-05-10", "P", "#b8860b", 24)])
    c += zone(160, "Zone B", ["2026-07-01"], [("2026-07-01", "P  D", "#b8860b", 24)])
    # colonne des résultats
    dx = 500
    lignes = [("Zone A", None), ("S  STRICT_ANTE → levé du 20/02/2026", C), ("P  PROCHE → levé du 10/05/2026 (après : ALERTE)", "#b8860b"),
              ("D  ANTE_DEFAUT → levé du 20/02/2026", C), ("", None), ("Zone B", None),
              ("S  STRICT_ANTE → aucun levé avant : ABSENT", ROUGE), ("P  PROCHE → levé du 01/07/2026 (ALERTE)", "#b8860b"),
              ("D  ANTE_DEFAUT → levé du 01/07/2026 (ALERTE)", "#b8860b")]
    for k, (t, coul) in enumerate(lignes):
        c += _texte(dx, 45 + 20 * k, t, 12 if coul is None else 11, coul or ENCRE, gras=coul is None)
    schema = _svg(800, 245, c, "Modes de sélection")
    return ('<h2 id="selection">4. Le mode de sélection</h2>' + schema +
            f"""<p>Pour chaque zone, on retient <b>un seul levé</b>.{f' Mode de cet assemblage : <b class="val">{escape(p["mode"])}</b>.' if p.get("mode") else " Trois modes au choix (STRICT_ANTE par défaut) :"}</p>
            <table><thead><tr><th>Mode</th><th>Règle</th><th>Quand l'utiliser</th></tr></thead><tbody>
            <tr><td>STRICT_ANTE</td><td>le levé le plus récent <b>avant</b> la date cible ; sinon la zone est ABSENTE</td>
                <td>recommandé : on reconstitue ce qu'on savait vraiment à cette date</td></tr>
            <tr><td>PROCHE</td><td>le levé le plus proche, avant <b>ou après</b> ; un levé postérieur est signalé (ALERTE)</td>
                <td>pour l'état réel du fond à une date passée</td></tr>
            <tr><td>ANTE_DEFAUT</td><td>avant si possible, sinon le premier après (ALERTE)</td>
                <td>pour ne laisser aucune zone vide</td></tr></tbody></table>
            <p>Un levé est daté de son <b>premier jour de mesure</b>. Les généraux, levés sur plusieurs mois,
            sont datés du 1er janvier de leur première année.</p>""")


def _section_priorite():
    c = ""
    # vue de dessus
    c += _rect(20, 30, 300, 170, G, opacite=.25) + _texte(30, 48, "Généraux (feuille GXF)", 12, G, gras=True)
    c += '<polygon points="20,150 320,70 320,130 20,200" fill="%s" fill-opacity=".45"/>' % C
    c += _texte(190, 140, "Chenal", 12, C, gras=True)
    c += _rect(230, 92, 50, 34, S, opacite=.85) + _texte(255, 113, "Souille", 10, "#fff", "middle", True)
    c += _texte(170, 222, "Vue de dessus : trois levés qui se superposent", 11, "#555", "middle")
    # dans un carré
    dx = 400
    c += _rect(dx, 50, 130, 130, "#fff", "#555", epaisseur=1.5)
    c += _texte(dx + 65, 40, "dans un carré", 12, ENCRE, "middle", True)
    for (x, y, coul) in [(30, 40, G), (95, 30, G), (60, 90, C), (100, 100, C), (45, 60, S), (80, 70, S)]:
        c += _point(dx + x, 50 + y, coul, 5)
    c += _fleche(dx + 140, 115, dx + 190, 115)
    c += _rect(dx + 200, 80, 70, 70, S)
    c += _texte(dx + 235, 170, "on garde la souille", 11, S, "middle", True)
    c += _texte(dx + 235, 185, "(moyenne de ses sondages)", 10, "#555", "middle")
    schema = _svg(700, 235, c, "Priorité des familles")
    return ('<h2 id="priorite">5. La priorité des familles</h2>' + schema +
            """<p>Trois familles de levés, dans l'<b>ordre de priorité</b> :</p>
            <table><thead><tr><th>Rang</th><th>Famille</th><th>Pourquoi ce rang</th></tr></thead><tbody>
            <tr><td>1</td><td><b style="color:%s">souilles</b> (S)</td><td>levées le plus souvent (souvent plusieurs fois par an),
            lignes serrées, au pied des quais où le fond change vite (dragages, envasement)</td></tr>
            <tr><td>2</td><td><b style="color:%s">chenal</b> (C)</td><td>levé régulièrement pour la navigation (environ tous les mois),
            lignes d'environ 10 à 25 m</td></tr>
            <tr><td>3</td><td><b style="color:%s">généraux</b> (G)</td><td>grandes feuilles levées rarement (tous les 2 à 5 ans),
            lignes espacées de 18 à 40 m</td></tr></tbody></table>
            <p>Quand deux levés couvrent le même endroit, celui de rang le plus petit est le <b>levé prioritaire</b>,
            l'autre le <b>levé secondaire</b>. Ce n'est pas la précision du sondeur (souvent le même) : c'est un ordre de
            confiance, fondé sur la fréquence des levés, la densité des lignes et l'âge des données.
            <b>Dans chaque carré</b>, on garde seulement la famille prioritaire qui y a des sondages.</p>
            <p class="note">⚠️ La règle s'applique <b>carré par carré</b>, pas zone par zone : un carré de généraux situé dans
            le chenal, mais où le chenal n'a aucun sondage (entre deux lignes), reste un carré de généraux (voir le cas 3 de
            la section suivante). Le <b>masquage</b> (section 7bis) retire ces carrés dans toute l'emprise du levé prioritaire.</p>"""
            % (S, C, G))


def _section_frontiere(p, chiffres):
    r = 8   # taille d'un carré dans le schéma (px)
    c = ""

    def damier(dx, dy, nx, ny, couleur, filtre=lambda i, j: True):
        return "".join(_rect(dx + i * r, dy + j * r, r - 1, r - 1, couleur, opacite=.85)
                       for i in range(nx) for j in range(ny) if filtre(i, j))

    # Cas 1 : côte à côte
    dx = 10
    c += _texte(dx + 100, 18, "1. Côte à côte : FRONTIÈRE", 12, ENCRE, "middle", True)
    c += damier(dx, 40, 12, 16, G) + damier(dx + 12 * r, 40, 13, 16, C)
    c += _ligne(dx + 12 * r, 34, dx + 12 * r, 40 + 16 * r + 6, ROUGE, 2)
    c += _cote(dx + 6 * r, dx + 12 * r, 40 + 16 * r + 22, f"≤ {assemblage.CONTACT_M:g} m")
    c += _texte(dx + 100, 40 + 16 * r + 42, "on compare les carrés voisins", 11, "#444", "middle")
    c += _texte(dx + 100, 40 + 16 * r + 56, "(la « marche » au contact)", 11, "#444", "middle")
    # Cas 2 : superposés avec carrés communs
    dx = 260
    c += _texte(dx + 100, 18, "2. Superposés : RECOUVREMENT", 12, ENCRE, "middle", True)
    c += damier(dx, 40, 16, 16, G, lambda i, j: (i + j) % 3 != 0)
    c += damier(dx + 6 * r, 40 + 4 * r, 16, 12, C, lambda i, j: (i * 2 + j) % 3 != 0)
    c += "".join(_rect(dx + (6 + i) * r, 40 + (4 + j) * r, r - 1, r - 1, "#7b3fa0")
                 for i in range(10) for j in range(12) if (i + j + 6 + 4) % 3 != 0 and (i * 2 + j) % 3 != 0)
    c += _texte(dx + 100, 40 + 16 * r + 22, "violet = même carré mesuré par les deux", 11, "#7b3fa0", "middle", True)
    c += _texte(dx + 100, 40 + 16 * r + 42, "on compare carré par carré", 11, "#444", "middle")
    c += _texte(dx + 100, 40 + 16 * r + 56, "(écart = z référence − z autre)", 11, "#444", "middle")
    # Cas 3 : superposés sans carré commun
    dx = 520
    c += _texte(dx + 115, 18, "3. Superposés SANS carré commun", 12, ENCRE, "middle", True)
    c += _rect(dx, 40, 230, 16 * r, FOND, "#ccc")
    for k in range(4):                                   # lignes de généraux tous les 36 m
        y = 52 + k * 34
        c += "".join(_rect(dx + i * r, y, r - 1, r - 1, G) for i in range(0, 29))
    for i in range(2, 28, 2):                            # sondages du chenal tous les 10 m, entre les lignes
        for j in range(0, 16, 2):
            y = 40 + j * r
            if not any(52 + k * 34 <= y < 52 + k * 34 + r for k in range(4)):
                c += _rect(dx + i * r, y, r - 1, r - 1, C)
    c += _texte(dx + 115, 40 + 16 * r + 22, "généraux (lignes) et chenal intercalés", 11, "#444", "middle")
    c += _texte(dx + 115, 40 + 16 * r + 42, "aucun carré commun → traité comme", 11, ROUGE, "middle", True)
    c += _texte(dx + 115, 40 + 16 * r + 56, "une frontière (comparaison de voisins)", 11, ROUGE, "middle", True)
    schema = _svg(770, 40 + 16 * r + 70, c, "Frontière ou recouvrement")
    return ('<h2 id="frontiere">6. Frontière ou recouvrement ?</h2>' + schema +
            f"""<p>Deux levés de zones différentes peuvent être <b>côte à côte</b> ou <b>superposés</b>. Le calcul ne regarde pas
            les contours des zones, mais <b>les carrés</b> :</p>
            <ol><li><b>Frontière</b> : les carrés des deux levés sont voisins. On mesure la « marche » entre eux sur les
            {assemblage.CONTACT_M:g} premiers mètres, et on l'adoucit (section 7). Cet assemblage : <b class="val">{chiffres['nb_frontieres']}</b> frontières.</li>
            <li><b>Recouvrement</b> : les deux levés ont des sondages <b>dans les mêmes carrés</b>. On compare directement
            leurs profondeurs : c'est le meilleur contrôle de qualité. Cet assemblage : <b class="val">{chiffres['nb_recouvrements']}</b> paires.</li>
            <li><b>Superposés sans carré commun</b> : c'est le cas courant entre généraux et chenal. Les généraux suivent
            des lignes espacées de 18 à 40 m, le chenal a un point tous les 10 m : ils ne tombent presque jamais dans le
            même carré. Sur la carte, les deux zones se superposent ; pour le calcul, ce sont des <b>voisins</b>, donc une
            frontière. Conséquence : dans le chenal, des carrés de généraux plus anciens restent intercalés entre les carrés
            du chenal, juste lissés. Le <b>masquage</b> (optionnel, section 7bis) les retire dans toute l'emprise du chenal.</li></ol>""")


def _coupe_lissage(p):
    """Coupe en travers d'une frontière : la marche avant / après lissage, avec la largeur de transition."""
    bande, seuil = p["bande_m"], p["ecart_max_m"]
    marche = round(min(0.4, seuil * 0.5), 2)
    l_m = bande * 1.5
    x0, x1 = 60, 720
    X = lambda d: x0 + (d + l_m * 0.35) / (l_m * 1.35) * (x1 - x0)          # d < 0 : côté prioritaire
    z_fiable, z_autre = 6.0, 6.0 + marche
    Z = lambda z: 80 + (z - z_fiable) / marche * 90                           # la marche occupe 90 px
    c = _texte(x0, 18, "Coupe en travers d'une frontière : une petite marche", 13, ENCRE, gras=True)
    c += _rect(x0, 30, X(0) - x0, 190, C, opacite=.08)
    c += _texte((x0 + X(0)) / 2, 46, "levé prioritaire (jamais modifié)", 11, C, "middle", True)
    c += _rect(X(0), 30, X(bande) - X(0), 190, "#f6d7a7", opacite=.35)
    c += _texte((X(0) + X(bande)) / 2, 46, "levé secondaire : carrés corrigés", 11, "#a0522d", "middle", True)
    c += _ligne(X(0), 30, X(0), 220, ROUGE, 2) + _texte(X(0), 236, "frontière", 11, ROUGE, "middle", True)
    c += _ligne(x0, Z(z_fiable), X(0), Z(z_fiable), C, 3)
    c += _ligne(X(0), Z(z_autre), x1, Z(z_autre), GRIS, 2.5, "6 4") + _ligne(X(0), Z(z_fiable), X(0), Z(z_autre), GRIS, 2.5, "6 4")
    pts = " ".join(f"{X(d):.1f},{Z(z_autre + (1 - min(d, bande) / bande) * (z_fiable - z_autre)):.1f}" for d in np.linspace(0, l_m, 60))
    c += f'<polyline points="{pts}" fill="none" stroke="#a0522d" stroke-width="3"/>'
    c += _ligne(X(0) - 30, Z(z_fiable), X(0) - 30, Z(z_autre), "#555", 1) + _texte(X(0) - 36, (Z(z_fiable) + Z(z_autre)) / 2 + 4, f"{marche:g} m", 11, "#555", "end", True)
    c += _cote(X(0), X(bande), 205, f"largeur de transition : {bande:g} m")
    c += _texte(x1 - 4, Z(z_autre) + 18, "au-delà de la bande : rien ne change", 11, "#777", "end")
    c += _ligne(540, 250, 570, 250, GRIS, 2.5, "6 4") + _texte(576, 254, "avant", 11, "#555")
    c += _ligne(630, 250, 660, 250, "#a0522d", 3) + _texte(666, 254, "après", 11, "#555")
    c += _texte(x0, 254, "profondeur vers le bas (échelle verticale exagérée)", 10, "#777")
    return _svg(740, 262, c, "Coupe du lissage")


def _vue_masquage(p):
    """Vue de dessus : les lignes d'un levé prioritaire, son emprise (trous comblés), les carrés secondaires retirés."""
    comb = p["comblement_m"]
    k = 6                                    # pixels par mètre (le schéma couvre 110 m × 50 m)
    x0, y0 = 30, 40
    c = _texte(x0, 18, "Vue de dessus : emprise d'un levé prioritaire et masquage", 13, ENCRE, gras=True)
    lignes_y = [7.5, 27.5, 47.5]             # trois lignes de sondage du chenal (m), espacées de 20 m
    larg, haut = 110, 55
    comble = 20 <= 2 * comb                  # trous de 20 m comblés si 20 m <= 2 × comblement
    if comble:
        c += _rect(x0 + 15 * k, y0 + (lignes_y[0] - 2.5) * k, 70 * k, (lignes_y[-1] - lignes_y[0] + 5) * k, C, opacite=.10)
    for yl in lignes_y:
        c += _rect(x0 + 15 * k, y0 + (yl - 2.5) * k, 70 * k, 5 * k, C, opacite=.12)
    for gx in np.arange(2.5, larg, 10):      # carrés de généraux (un carré de 5 m tous les 10 m)
        for gy in np.arange(2.5, haut, 10):
            px, py = x0 + gx * k, y0 + gy * k
            dedans = comble and 15 <= gx <= 85 and lignes_y[0] - 2.5 <= gy <= lignes_y[-1] + 2.5
            sur_ligne = 15 <= gx <= 85 and any(abs(gy - yl) < 2.5 for yl in lignes_y)
            if sur_ligne:
                continue                     # même carré qu'un sondage du chenal : le chenal l'emporte déjà
            c += _rect(px - 7, py - 7, 14, 14, G, opacite=.25 if dedans else 1)
            if dedans:
                c += _ligne(px - 8, py - 8, px + 8, py + 8, ROUGE, 2) + _ligne(px - 8, py + 8, px + 8, py - 8, ROUGE, 2)
    for yl in lignes_y:                      # les sondages du chenal, en lignes
        for gx in np.arange(17.5, 85, 5):
            c += _point(x0 + gx * k, y0 + yl * k, C, 4)
    if comble:
        c += (f'<rect x="{x0 + 15 * k:.0f}" y="{y0 + (lignes_y[0] - 2.5) * k:.0f}" width="{70 * k:.0f}" '
              f'height="{(lignes_y[-1] - lignes_y[0] + 5) * k:.0f}" fill="none" stroke="{ROUGE}" stroke-width="2" stroke-dasharray="7 4"/>')
    yl = y0 + haut * k + 24
    c += _point(x0 + 6, yl, C, 5) + _texte(x0 + 16, yl + 4, "sondages du chenal (levé prioritaire)", 11, "#333")
    c += _rect(x0 + 270, yl - 7, 14, 14, G) + _texte(x0 + 290, yl + 4, "carré de généraux gardé", 11, "#333")
    c += _ligne(x0 + 470, yl - 7, x0 + 484, yl + 7, ROUGE, 2) + _ligne(x0 + 470, yl + 7, x0 + 484, yl - 7, ROUGE, 2)
    c += _texte(x0 + 490, yl + 4, "carré de généraux retiré", 11, "#333")
    c += _texte(x0, yl + 26, (f"tiretés : emprise du chenal. Lignes espacées de 20 m : trous comblés, car 20 m ≤ 2 × {comb:g} m"
                              if comble else f"lignes espacées de 20 m > 2 × {comb:g} m : trous non comblés, emprise = les lignes"),
                11, ROUGE if comble else "#555")
    return _svg(740, yl + 40, c, "Vue de dessus du masquage")


def _section_masquage(p, chiffres):
    titre = '<h2 id="masquage">7bis. Le masquage des levés secondaires</h2>'
    explication = f"""<p>Le masquage applique une règle simple : <b>là où un levé prioritaire passe, seul lui décrit le fond</b>.
            Tout carré (méthode <code>grille_emprise</code>) ou tout point (méthode <code>bruts_emprise</code>) d'un levé
            secondaire situé dans l'<b>emprise</b> d'un levé prioritaire est retiré du résultat (généraux sous le chenal
            ou sous une souille, chenal sous une souille).</p>
            <ul><li><b>Emprise d'un levé</b> : la zone qu'il couvre, trous entre ses lignes de sondage compris. On élargit
            chaque carré du levé de <span class="val">{p['comblement_m']:g} m</span> (le <b>comblement entre lignes</b>),
            puis on resserre le tout d'autant : les trous de moins de {2 * p['comblement_m']:g} m entre deux lignes sont
            comblés, et l'emprise ne déborde pas vers l'extérieur.</li>
            <li>Les <b>souilles</b> servent de référence comme les autres familles : des généraux ou du chenal posés sur
            une souille sont retirés.</li>
            <li>Le masquage est <b>indépendant du lissage</b>. Il passe d'abord ; si le lissage est activé, il adoucit
            ensuite la vraie frontière, au bord de l'emprise (section 7).</li>
            <li>Il ne regarde pas l'écart de profondeur : c'est une question de <b>couverture</b> (le levé prioritaire
            couvre déjà cet endroit), pas de différence de cote.</li></ul>"""
    if not p.get("masquer"):
        return (titre + '<p><b>Désactivé pour cet assemblage</b> : les carrés des levés secondaires restent intercalés '
                'entre les lignes des levés prioritaires (et sont lissés si le lissage est activé).</p>'
                + _vue_masquage({**p, "comblement_m": p.get("comblement_m", 25.0)}) + explication)
    if chiffres.get("methodes"):
        return (titre + _vue_masquage(p) + explication +
                f"""<p>Cet assemblage : {_par_methode(chiffres, "retires_brut", "retirés")} (détail par levé :
                <code>masquage.csv</code> de chaque méthode « emprise » et rapport d'assemblage).</p>""")
    return (titre + _vue_masquage(p) + explication +
            f"""<p>Cet assemblage : <b class="val">{chiffres['carres_masques']}</b> carrés masqués (détail par levé :
            <code>masquage.csv</code> de chaque méthode « emprise » et rapport d'assemblage).</p>""")


def _section_methodes(p, vignettes: dict | None = None):
    """Les six méthodes d'export (ajout du 11/12/2026)."""
    from garonne.fond import methodes as meth
    demandees = set(p.get("methodes") or [])
    corps = "".join(
        f"<tr><td><code>{m}</code>{' <b class=\"val\">(exportée)</b>' if m in demandees else ''}</td>"
        f"<td>{escape(meth.REPRESENTATIONS[meth.decomposer(m)[0]])}</td><td>{escape(meth.EXCLUSIONS[meth.decomposer(m)[1]])}</td>"
        f"<td>{escape(meth.EXPLICATIONS[m])}</td>" + (f"<td>{vignettes.get(m, '')}</td>" if vignettes else "")
        + "</tr>" for m in meth.METHODES)
    return ('<h2 id="methodes">Les méthodes d\'export</h2>'
            "<p>Un même assemblage peut être exporté de plusieurs façons, une par sous-dossier. Une méthode combine "
            "deux choix : la <b>représentation</b>, une seule par export (les points de sondage d'origine, ou des "
            "carrés qui en font la moyenne), et une ou plusieurs <b>exclusions des levés secondaires</b> (aucune, par "
            "carré, ou dans toute l'emprise d'un levé prioritaire). Le <b>lissage</b> ne s'applique qu'aux grilles : "
            "les points bruts ne sont jamais modifiés.</p>"
            "<table><thead><tr><th>Méthode</th><th>Représentation</th><th>Exclusion</th><th>Contenu</th>"
            + ("<th>Aperçu (120 m, couleur par famille)</th>" if vignettes else "") + "</tr></thead>"
            f"<tbody>{corps}</tbody></table>")


def _coupe_relief(p):
    """Coupe transversale du lit : à gauche une petite marche (lissée), à droite une berge (laissée intacte)."""
    bande, seuil = p["bande_m"], p["ecart_max_m"]
    petite, berge = round(min(0.4, seuil * 0.5), 2), round(max(seuil * 2.5, 2.0), 1)
    larg_chenal = 1.6 * bande
    gauche, droite = -1.7 * bande, larg_chenal + 1.5 * bande                 # étendue en mètres
    x0, x1 = 40, 760
    X = lambda m: x0 + (m - gauche) / (droite - gauche) * (x1 - x0)
    z_chenal, z_g, z_d = 9.0, 9.0 - petite, 9.0 - berge
    Z = lambda z: 70 + (z - z_d) / (z_chenal - z_d + 0.5) * 150
    c = _texte(x0, 18, "Coupe transversale du lit (de rive à rive)", 13, ENCRE, gras=True)
    c += _rect(X(0), 30, X(larg_chenal) - X(0), 200, C, opacite=.08)
    c += _texte(X(larg_chenal / 2), 46, "chenal (prioritaire, jamais modifié)", 11, C, "middle", True)
    c += _texte(X(gauche / 2), 46, "généraux", 11, G, "middle", True) + _texte(X(larg_chenal - gauche / 2), 46, "généraux", 11, G, "middle", True)
    # chenal
    c += _ligne(X(0), Z(z_chenal), X(larg_chenal), Z(z_chenal), C, 3)
    # gauche : petite marche, lissée
    c += _rect(X(-bande), 30, X(0) - X(-bande), 200, "#f6d7a7", opacite=.35)
    c += _ligne(X(gauche), Z(z_g), X(0), Z(z_g), GRIS, 2.5, "6 4")
    pts = " ".join(f"{X(-d):.1f},{Z(z_g + (1 - min(d, bande) / bande) * (z_chenal - z_g)):.1f}" for d in np.linspace(0, -gauche, 60))
    c += f'<polyline points="{pts}" fill="none" stroke="#a0522d" stroke-width="3"/>'
    c += _texte(X(gauche) + 4, Z(z_g) - 28, f"marche de {petite:g} m < {seuil:g} m", 11, "#a0522d", gras=True)
    c += _texte(X(gauche) + 4, Z(z_g) - 13, "→ adoucie sur la largeur de transition", 11, "#a0522d")
    c += _cote(X(-bande), X(0), 215, f"{bande:g} m")
    # droite : berge, intacte
    c += _ligne(X(larg_chenal), Z(z_chenal), X(larg_chenal), Z(z_d), "#a0522d", 3)
    c += _ligne(X(larg_chenal), Z(z_d), X(droite), Z(z_d), "#a0522d", 3)
    c += _texte(X(droite) - 4, Z(z_d) + 20, f"berge de {berge:g} m > {seuil:g} m", 11, "#a0522d", "end", True)
    c += _texte(X(droite) - 4, Z(z_d) + 35, "→ vrai relief : laissée intacte", 11, "#a0522d", "end")
    # le seuil, comme une petite règle à côté de la berge
    c += _rect(X(larg_chenal) + 12, Z(z_chenal) - seuil / (z_chenal - z_d + 0.5) * 150, 8, seuil / (z_chenal - z_d + 0.5) * 150, ROUGE, opacite=.5)
    c += _texte(X(larg_chenal) + 26, Z(z_chenal) - 6, f"seuil de relief : {seuil:g} m", 11, ROUGE, gras=True)
    c += _ligne(540, 250, 570, 250, GRIS, 2.5, "6 4") + _texte(576, 254, "avant", 11, "#555")
    c += _ligne(630, 250, 660, 250, "#a0522d", 3) + _texte(666, 254, "après", 11, "#555")
    c += _texte(x0, 254, "profondeur vers le bas (échelle verticale exagérée)", 10, "#777")
    return _svg(780, 262, c, "Coupe transversale du relief")


def _section_lissage(p, chiffres):
    if p.get("representation") == "bruts":
        return ('<h2 id="lissage">7. Le lissage des transitions</h2><p><b>Sans objet pour cet assemblage</b> : '
                'les méthodes livrées sont des points bruts, jamais lissés. Le lissage ne s\'applique qu\'aux grilles.</p>')
    if not p["lisser"]:
        return ('<h2 id="lissage">7. Le lissage des transitions</h2><p><b>Désactivé pour cet assemblage</b> : '
                'les marches entre levés sont laissées telles quelles.</p>')
    bande = p["bande_m"]
    c = _texte(60, 18, "Poids de la correction selon la distance à la frontière", 12, ENCRE, gras=True)
    X = lambda d: 60 + d / (bande * 1.2) * 600
    c += _ligne(60, 130, 680, 130, "#999") + _ligne(60, 30, 60, 130, "#999")
    c += f'<polyline points="{X(0):.1f},40 {X(bande):.1f},130 {X(bande * 1.2):.1f},130" fill="none" stroke="#a0522d" stroke-width="3"/>'
    c += _texte(54, 44, "100 %", 11, "#555", "end") + _texte(54, 134, "0 %", 11, "#555", "end")
    for f in (0, .25, .5, .75, 1):
        c += _texte(X(f * bande), 148, f"{f * bande:g} m", 10, "#555", "middle")
    c += _texte(X(bande / 2) + 12, 80, "w = 1 − distance / largeur de transition", 12, "#a0522d", gras=True)
    poids = _svg(700, 160, c, "Poids du lissage")
    return ('<h2 id="lissage">7. Le lissage des transitions</h2>' + _coupe_lissage(p) + poids +
            f"""<p>Deux levés d'âges différents ne donnent pas exactement la même profondeur au même endroit : au raccord apparaît
            une « marche ». Le lissage l'adoucit <b>sur une bande de <span class="val">{bande:g} m</span></b> (la <b>largeur de
            transition</b>), <b>du côté du levé secondaire seulement</b> :</p>
            <ul><li>au contact de la frontière, le carré prend la profondeur du levé prioritaire (poids 100 %) ;</li>
            <li>la correction diminue régulièrement jusqu'à 0 au bord de la bande ;</li>
            <li>la profondeur « d'en face » est la moyenne des {assemblage.NB_VOISINS} carrés prioritaires les plus proches ;</li>
            <li>les bords des <b>souilles</b> ne sont jamais lissés : ce sont des fosses draguées, leur bord est un vrai relief.</li></ul>
            <p>Cet assemblage : {_chiffres_lissage(chiffres)}. Plus la largeur est grande, plus la transition est douce,
            mais plus de carrés sont modifiés.</p>""")


def _chiffres_lissage(chiffres) -> str:
    if chiffres.get("methodes"):
        return "; ".join(f'<b class="val">{m["lisses"]}</b> carrés lissés pour <code>{m["nom"]}</code> (correction maximale '
                         f'<b class="val">{m["dz_max"]}</b>)' for m in chiffres["methodes"] if m.get("lisses") is not None)
    return (f'<b class="val">{chiffres["carres_lisses"]}</b> carrés lissés, correction maximale '
            f'<b class="val">{chiffres["dz_max"]}</b>')


def _section_relief(p, chiffres):
    if p.get("representation") == "bruts":
        return ('<h2 id="relief">8. Le seuil de relief</h2><p><b>Sans objet pour cet assemblage</b> : il ne sert qu\'au '
                'lissage, et les points bruts ne sont jamais lissés.</p>')
    if not p["lisser"]:
        return ""
    seuil = p["ecart_max_m"]
    return ('<h2 id="relief">8. Le seuil de relief</h2>' + _coupe_relief(p) +
            f"""<p>Une marche n'est pas toujours une différence entre levés : ce peut être <b>un vrai relief</b> (une berge, le talus
            du chenal, le bord d'une fosse). On ne lisse donc que les marches <b>plus petites que le seuil de relief
            (<span class="val">{seuil:g} m</span>)</b> ; au-delà, on considère que c'est le terrain et on n'y touche pas.
            La comparaison est faite <b>carré par carré</b> : le long d'une même frontière, certains carrés peuvent être
            lissés et d'autres non (là où la berge est plus marquée).</p>
            <p>Cet assemblage : {_par_methode(chiffres, "relief", "carrés") if chiffres.get("methodes")
                                 else f'<b class="val">{chiffres["carres_relief"]}</b> carrés'} laissés intacts parce que la marche dépassait
            {seuil:g} m. Un seuil plus bas protège davantage le relief mais laisse plus de marches ; un seuil plus haut lisse
            plus, au risque d'adoucir de vraies berges.</p>""")


def _section_alertes(p, paires):
    r = p["resolution_m"]
    rng = np.random.default_rng(5)
    ecarts = np.clip(np.concatenate([rng.normal(0.18, 0.12, 180), rng.normal(0.9, 0.2, 8)]), -0.35, 1.55)
    med, p95, mx = np.median(ecarts), np.quantile(np.abs(ecarts), .95), np.abs(ecarts).max()
    bords = np.linspace(-0.4, 1.6, 41)
    hist, _ = np.histogram(ecarts, bords)
    X = lambda v: 40 + (v + 0.4) / 2.0 * 360
    c = _texte(40, 16, "Écarts carré par carré entre deux levés (exemple)", 12, ENCRE, gras=True)
    for k, n in enumerate(hist):
        c += _rect(X(bords[k]), 170 - n * 4, X(bords[k + 1]) - X(bords[k]) - 1, n * 4, "#7aa6d6")
    c += _ligne(40, 170, 400, 170, "#999")
    for v in (0, 0.5, 1.0, 1.5):
        c += _texte(X(v), 186, f"{v:g} m", 10, "#555", "middle")
    reperes = [(med, f"écart médian : {med:.2f} m", ROUGE, None), (p95, f"p95 : {p95:.2f} m", "#b8860b", "5 3"),
               (mx, f"max : {mx:.2f} m", "#555", "5 3"),
               (assemblage.SEUIL_ALERTE_M, f"seuil d'alerte : {assemblage.SEUIL_ALERTE_M:g} m", ROUGE, "2 3")]
    for k, (v, nom, coul, tirets) in enumerate(reperes):
        c += _ligne(X(v), 30, X(v), 170, coul, 2 if tirets is None else 1.5, tirets)
        c += _ligne(415, 40 + 16 * k, 437, 40 + 16 * k, coul, 2, tirets) + _texte(443, 44 + 16 * k, nom, 11, coul, gras=True)
    # surface minimale
    n_min = assemblage.carres_minimum(r)
    cote = int(np.ceil(np.sqrt(n_min)))
    t = max(4, min(12, int(120 / cote)))
    dx = 630
    c += _texte(dx, 16, f"Surface minimale : {assemblage.SURFACE_MIN_M2:g} m²", 12, ENCRE, gras=True)
    c += "".join(_rect(dx + (k % cote) * t, 30 + (k // cote) * t, t - 1, t - 1, "#7b3fa0") for k in range(n_min))
    c += _texte(dx, 30 + cote * t + 18, f"= {n_min} carrés de {r:g} m", 11, "#7b3fa0", gras=True)
    c += _texte(dx, 30 + cote * t + 34, "en dessous : ligne grisée,", 11, "#555")
    c += _texte(dx, 30 + cote * t + 48, "jamais d'alerte", 11, "#555")
    schema = _svg(800, 210, c, "Lire les écarts")
    exemple = ""
    if paires is not None and not paires.empty:
        l = paires.iloc[0]
        exemple = (f"<p>Exemple dans cet assemblage : <b>{escape(str(l['zone_reference']))}</b> comparé à "
                   f"<b>{escape(str(l['zone_autre']))}</b> sur {l['surface_m2']:,.0f} m² : écart médian "
                   f"{l['ecart_median']:+.2f} m, p95 {l['ecart_p95_abs']:.2f} m, max {l['ecart_max_abs']:.2f} m.</p>"
                   ).replace(",", " ")
    return ('<h2 id="alertes">9. Les alertes et comment lire les tableaux</h2>' + schema +
            f"""<ul><li><b>Écart médian</b> : la valeur du milieu (la moitié des carrés au-dessus, la moitié en dessous).
            Elle ne se laisse pas tromper par quelques carrés extrêmes : c'est elle qui déclenche l'alerte
            (au-delà de <span class="val">{assemblage.SEUIL_ALERTE_M:g} m</span>).</li>
            <li><b>Écart p95</b> : 95 % des carrés ont un écart plus petit (en valeur absolue). Un p95 élevé avec une médiane
            faible = quelques endroits très différents (talus, dragage local), pas un décalage général.</li>
            <li><b>Écart max</b> : le plus grand écart rencontré, souvent un talus ou un sondage isolé.</li>
            <li><b>Surface minimale</b> : une comparaison n'est jugée que si elle porte sur au moins
            <span class="val">{assemblage.SURFACE_MIN_M2:g} m²</span> ; en dessous, la ligne est <b>grisée</b> dans les rapports.</li>
            <li><b>Familles</b> : S = souille, C = chenal, G = généraux, la famille prioritaire en premier (« C ↔ G »).</li></ul>
            <p>Une alerte <b>ne bloque rien</b> : elle signale un raccord à regarder. Un écart régulier entre deux levés
            récents fait penser à un <b>décalage de référence</b> (section 10) ; entre levés d'âges très différents, plutôt à
            l'<b>évolution des fonds</b> (envasement, dragage).</p>""" + exemple)


def _section_reference():
    x0, x1 = 40, 760
    c = _texte(x0, 18, "Écart entre le zéro d'étiage de chaque station et l'IGN69 (m)", 12, ENCRE, gras=True)
    pas = (x1 - x0) / (len(STATIONS) - 1)
    c += _ligne(x0, 60, x1, 60, "#7aa6d6", 6)
    c += _texte(x0, 84, "aval (embouchure)", 10, "#555", "middle") + _texte(x1, 84, "amont", 10, "#555", "middle")
    for k, (nom, ecart) in enumerate(STATIONS):
        x = x0 + k * pas
        c += _point(x, 60, "#003366", 6)
        c += _texte(x, 45, nom, 11, ENCRE, "middle", True)
        h = abs(ecart) * 40
        c += _rect(x - 14, 100, 28, h, "#c0392b", opacite=.7)
        c += _texte(x, 100 + h + 14, f"{ecart:.2f}", 10, ROUGE, "middle", True)
    schema = _svg(800, 230, c, "Stations marégraphiques")
    return ('<h2 id="reference">10. La référence verticale : le zéro d\'étiage</h2>' + schema +
            """<p>Pendant un levé, le bateau mesure la profondeur sous lui, mais <b>la marée monte et descend</b>.
            Pour ramener chaque sondage à une référence fixe, les hydrographes le corrigent avec la hauteur d'eau mesurée
            au même moment par la <b>station marégraphique</b> (marégraphe) la plus proche : c'est la
            <b>réduction de la marée</b>. Les profondeurs sont alors exprimées sous le <b>zéro d'étiage</b> de cette station
            (positives vers le bas).</p>
            <p>Le zéro d'étiage <b>n'est pas le même d'une station à l'autre</b> : de −2,87 m (Le Verdon) à −1,81 m (Bordeaux)
            par rapport à l'IGN69. Conséquences :</p>
            <ul><li>deux levés voisins réduits avec deux stations différentes peuvent présenter un petit décalage
            (Lamena et Pauillac diffèrent de près de 30 cm) : c'est une cause possible d'alerte de frontière ;</li>
            <li>pour passer en altitude NGF (par exemple pour un modèle TELEMAC), il faut une conversion qui varie le long
            de l'estuaire (interpolation entre stations), pas une constante.</li></ul>""")


def _section_lexique():
    termes = [
        ("Sondage", "une mesure de profondeur en un point (x, y, z)."),
        ("Levé", "une campagne de mesures d'une zone à une date (un fichier des hydrographes)."),
        ("Zone", "le secteur couvert par un levé : une passe du chenal, une souille, une feuille de généraux."),
        ("Feuille (GXF00 à GXF12)", "un grand cadre rectangulaire des généraux, orienté le long de l'estuaire ; "
                                     "les feuilles voisines se chevauchent un peu (ou pas : GXF08C comble un vide)."),
        ("Famille", "souilles (S), chenal (C) ou généraux (G), dans l'ordre de priorité (1 souilles, 2 chenal, 3 généraux)."),
        ("Levé prioritaire / secondaire", "quand deux levés couvrent le même endroit, le prioritaire est celui de la "
                                          "famille de plus petit rang (section 5), l'autre est le secondaire."),
        ("Emprise d'un levé", "la zone qu'il couvre, trous entre ses lignes de sondage compris (section 7bis)."),
        ("Carré", "une case de la grille ; il n'existe que s'il contient au moins un sondage."),
        ("Frontière / recouvrement", "carrés voisins de deux levés / mêmes carrés mesurés par deux levés (section 6)."),
        ("Zéro d'étiage", "la référence des profondeurs, propre à chaque station marégraphique (section 10)."),
        ("MCN / RTK", "deux façons de déterminer la hauteur du bateau pendant le levé (marée mesurée à la station, "
                      "ou positionnement GPS précis) ; indiquées dans le nom de certains fichiers."),
    ]
    return ('<h2 id="lexique">11. Lexique</h2><table><tbody>'
            + "".join(f"<tr><td><b>{escape(t)}</b></td><td>{escape(d)}</td></tr>" for t, d in termes)
            + "</tbody></table>")


# ── La page ───────────────────────────────────────────────────────────────────
def page(parametres: dict, sel: pd.DataFrame, grille: pd.DataFrame,
         frontieres: pd.DataFrame, paires: pd.DataFrame, style: str = "", pied: str = "",
         methodes: dict | None = None) -> str:
    """Le HTML complet de guide_parametres.html pour cet assemblage."""
    lisse = grille["lisse"] if "lisse" in grille else pd.Series(dtype=bool)
    concernes = grille["zone_voisine"].notna() if "zone_voisine" in grille else pd.Series(False, index=grille.index)
    dz = grille["dz"].abs().max() if "dz" in grille and grille["dz"].notna().any() else 0
    nb_alertes = (int(frontieres["alerte"].sum()) if not frontieres.empty else 0) + \
                 (int(paires["alerte"].sum()) if not paires.empty else 0)
    fmt = lambda n: f"{int(n):,}".replace(",", " ")
    carres_masques = int(parametres.get("carres_masques", 0))
    chiffres = dict(
        nb_carres=fmt(len(grille)), nb_zones=fmt((sel["statut"] != selection.ABSENT).sum()),
        carres_lisses=fmt(lisse.sum()), carres_relief=fmt((concernes & ~lisse.reindex(grille.index, fill_value=False)).sum()),
        carres_masques=fmt(carres_masques),
        dz_max=f"{dz:.2f} m", nb_frontieres=fmt(len(frontieres)), nb_recouvrements=fmt(len(paires)), nb_alertes=fmt(nb_alertes),
        alertes_recouvrements=fmt(int(paires["alerte"].sum()) if not paires.empty else 0))
    if methodes:        # chiffres des méthodes livrées (11/12/2026)
        liste = []
        for nom, m in methodes.items():
            d = m.donnees
            ligne = dict(nom=nom, unite="points" if m.representation == "bruts" else "carrés", lignes=fmt(len(d)),
                         retires=fmt(m.retires) if m.exclusion == "emprise" else None)
            ligne["retires_brut"] = f'{ligne["retires"]} {ligne["unite"]}' if ligne["retires"] is not None else None
            if m.representation == "grille" and "lisse" in d:
                f = m.frontieres
                zv = d["zone_voisine"].notna() if "zone_voisine" in d else pd.Series(False, index=d.index)
                ligne.update(lisses=fmt(d["lisse"].sum()), relief=fmt((zv & ~d["lisse"]).sum()),
                             dz_max=f"{d['dz'].abs().max():.2f} m", nb_frontieres=fmt(len(f)),
                             alertes=fmt(int(f["alerte"].sum()) if not f.empty else 0))
            liste.append(ligne)
        chiffres["methodes"] = liste
    p = parametres
    sommaire = " · ".join(f'<a href="#{a}">{t}</a>' for a, t in [
        ("sources", "Sources"), ("principe", "Principe"), ("carres", "Taille des carrés"), ("selection", "Sélection"),
        ("priorite", "Priorité"), ("methodes", "Méthodes d'export"), ("frontiere", "Frontière / recouvrement"), ("lissage", "Lissage"),
        ("masquage", "Masquage"), ("relief", "Relief"), ("alertes", "Alertes"), ("reference", "Zéro d'étiage"),
        ("lexique", "Lexique")])
    contenu = "".join([
        f'<p class="sommaire">{sommaire}</p>',
        _section_reglages(p, chiffres), _section_sources(p), _section_principe(p["resolution_m"]),
        _section_carres(p["resolution_m"]), _section_selection(p), _section_priorite(), _section_methodes(p),
        _section_frontiere(p, chiffres), _section_lissage(p, chiffres), _section_masquage(p, chiffres),
        _section_relief(p, chiffres), _section_alertes(p, paires), _section_reference(), _section_lexique(),
    ])
    style_guide = style + """
      .val { color: #c0392b; }
      .sommaire { background: #f8f9fa; padding: 10px 14px; border-radius: 6px; line-height: 1.8; }
      svg { display: block; margin: 10px 0 6px; background: #fff; }
      code { background: #f1f1f1; padding: 1px 4px; border-radius: 3px; }
      td { white-space: normal; }"""
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Comprendre les paramètres</title><style>{style_guide}</style></head>
<body><h1>Comprendre les paramètres de l'assemblage</h1>{contenu}{pied}</body></html>"""


# ================================================================ guide général (tous les cas)
DEFAUTS_GENERAUX = dict(resolution_m=assemblage.RESOLUTION_M, bande_m=assemblage.BANDE_M,
                        ecart_max_m=assemblage.ECART_MAX_M, comblement_m=assemblage.COMBLEMENT_M, lisser=True,
                        masquer=True, representation="grille", sources=None, mode=None)


def _section_representations_reelles(points, centre):
    from garonne.fond import illustrations as il
    if points is None or points.empty:
        return ""
    return ('<h2 id="quadrillages">Sur une vraie carte : points bruts et grilles</h2>'
            + il.png_base64(il.figure_quadrillages(points, centre)) +
            """<p>Des sondages d'exemple (fabriqués, mais réalistes : généraux, chenal et souille), vus à deux niveaux :
            en haut une <b>vue large</b>, en bas un <b>zoom</b> (le carré rouge) placé à cheval sur le bord du chenal, pour
            voir côte à côte ses lignes serrées et les lignes plus espacées des généraux.</p>
            <ul><li><b>Points bruts</b> : chaque sondage tel que mesuré, le long des lignes du bateau ; jamais modifiés.</li>
            <li><b>Grilles</b> : un carré = la moyenne des sondages qu'il contient, sans interpolation (un carré sans
            sondage reste vide).
            <ul><li><b>2,5 m</b> : on voit chaque ligne de sondage, avec beaucoup de vide entre elles ;</li>
            <li><b>5 m</b> (par défaut) : les lignes restent visibles, avec moins de trous ;</li>
            <li><b>10 m</b> : la surface est presque continue, mais chaque carré moyenne des sondages plus éloignés
            (une pente ou une fosse étroite s'aplatit).</li></ul></li></ul>""")


def _section_exclusions_reelles(points, centre):
    from garonne.fond import illustrations as il
    if points is None or points.empty:
        return ""
    return ('<h2 id="exclusions">Sur une vraie carte : les exclusions des levés secondaires</h2>'
            + il.png_base64(il.figure_exclusions(points, centre)) +
            """<ul><li><b>Sans exclusion</b> : toutes les familles sont gardées ; dans une grille, un carré où passent le
            chenal et des généraux fait la moyenne des deux (carrés roses).</li>
            <li><b>Par carré</b> (grille seulement, la grille historique) : dans chaque carré, seule la famille prioritaire
            compte. Les carrés de généraux <i>entre</i> les lignes du chenal restent (gris).</li>
            <li><b>Par emprise</b> : tout ce qui appartient aux généraux et tombe dans l'emprise du chenal (trous entre
            ses lignes compris) est retiré. Il ne reste des généraux qu'en dehors du chenal.</li></ul>""")


USAGES = """<details style="margin:10px 0 18px;padding:8px 14px;background:#fff8e6;border-left:4px solid #e6a700">
<summary style="cursor:pointer;font-size:1.1em"><b>Quel réglage pour quel usage ?</b> · <b><u>cliquer pour le détail</u></b></summary>
<table><thead><tr><th>Je veux…</th><th>Réglages conseillés</th><th>Pourquoi</th></tr></thead><tbody>
<tr><td>un fond pour un <b>maillage TELEMAC</b> (étape 2)</td><td>les réglages par défaut : grille de 5 m, par carré +
par emprise, lissage activé, mode STRICT_ANTE</td><td>une surface régulière, sans marches artificielles entre levés ;
l'étape 2 propose d'elle-même la bonne méthode</td></tr>
<tr><td>envoyer les données à un <b>bureau d'études</b></td><td>points bruts, sans exclusion + par emprise</td>
<td>les sondages d'origine, jamais modifiés ; les deux versions lui laissent le choix de garder ou non les généraux sous
le chenal</td></tr>
<tr><td>regarder une <b>fosse ou une souille étroite</b></td><td>grille de 2,5 m (ou points bruts)</td><td>un carré
plus petit n'aplatit pas les pentes ; on accepte plus de trous entre les lignes</td></tr>
<tr><td>une <b>vue d'ensemble</b> d'une grande zone</td><td>grille de 10 m</td><td>une surface presque continue, un
fichier léger</td></tr>
<tr><td>le fond <b>tel qu'il était réellement</b> à une date passée</td><td>mode PROCHE</td><td>prend aussi un levé
fait juste après la date (signalé en ALERTE)</td></tr>
<tr><td>n'avoir <b>aucune zone vide</b></td><td>mode ANTE_DEFAUT</td><td>à défaut de levé avant la date, prend le
premier après</td></tr>
<tr><td>les <b>levés les plus récents</b></td><td>sources « Socle Giros + Vigie »</td><td>Vigie apporte les levés
arrivés après la construction du socle</td></tr>
<tr><td><b>vérifier un raccord</b> entre deux levés</td><td>lissage désactivé, puis le tableau de bord (frontières,
recouvrements)</td><td>on voit la marche telle qu'elle est, avant correction</td></tr>
</tbody></table></details>"""


def page_generale(points: pd.DataFrame | None = None, style: str = "", pied: str = "",
                  centre: tuple[float, float] | None = None) -> str:
    """Le guide général des réglages (guide_reglages.html) : tous les cas, sans valeurs d'un export particulier.

    points : des sondages réels (catalogue.charger_points) pour les cartes « sur une vraie carte » ; sans eux,
    seuls les schémas sont montrés."""
    import re

    from garonne.fond import illustrations as il

    p = dict(DEFAUTS_GENERAUX)
    if points is not None and not points.empty and centre is None:
        centre = il.choisir_centre(points)
    lissage = ('<h2 id="lissage">Le lissage des transitions et le seuil de relief</h2>' + _coupe_lissage(p)
               + f"""<p><b>Grilles seulement</b> (les points bruts ne sont jamais modifiés). Le long d'une frontière entre
               deux levés, une petite marche (moins de {p['ecart_max_m']:g} m par défaut) est adoucie dans le levé
               secondaire, sur la <b>largeur de transition</b> ({p['bande_m']:g} m par défaut) ; le levé prioritaire n'est
               jamais modifié. Une marche plus grande que le <b>seuil de relief</b> est un vrai relief (berge, talus) :
               elle est laissée intacte. Les bords des souilles ne sont jamais lissés (fosses draguées).</p>"""
               + _coupe_relief(p)
               + (f"<h3>Sur une vraie carte</h3>{il.png_base64(il.figure_lissage(points))}"
                  "<p>Au bord du chenal : la grille sans lissage, avec lissage, et la correction appliquée à chaque carré "
                  "(en gris : carrés non modifiés, dont tout le chenal). Seuls les carrés de généraux proches de la "
                  "frontière bougent, d'autant moins qu'ils en sont loin.</p>" if points is not None and not points.empty
                  else ""))
    masquage = ('<h2 id="masquage">L\'exclusion par emprise</h2>' + _vue_masquage(p)
                + f"""<p>L'<b>emprise</b> d'un levé est la zone qu'il couvre, trous entre ses lignes compris : les trous de
                moins de 2 × le <b>comblement entre lignes</b> ({p['comblement_m']:g} m par défaut, soit des lignes
                espacées jusqu'à {2 * p['comblement_m']:g} m) sont comblés. Tout ce qui appartient à un levé secondaire et
                tombe dans cette emprise est retiré.</p>""")
    contenu = "".join([
        USAGES,
        """<p>Ce guide montre <b>tous les cas</b> proposés par le notebook <code>1_fond_a_date</code>, avec les valeurs
        par défaut, et des cartes faites sur des <b>sondages d'exemple</b> (fabriqués). Sous l'aperçu du notebook, les
        mêmes cartes sont montrées sur les vrais sondages du fond calculé. Chaque export a aussi son propre guide (<code>guide_parametres.html</code>), avec les réglages et les
        chiffres de cet assemblage.</p>""",
        _section_sources(p), _section_selection(p), _section_priorite(), _section_principe(p["resolution_m"]),
        _section_carres(None), _section_representations_reelles(points, centre), _section_methodes({}, il.vignettes_methodes(points) if points is not None and not points.empty else None), masquage,
        _section_exclusions_reelles(points, centre), lissage, _section_alertes(p, None), _section_reference(),
        _section_lexique(),
    ])
    contenu = re.sub(r'(<h2 id="[^"]+">)\d+(bis)?\. ', r"\1", contenu)      # pas de numéros hérités du guide d'export
    contenu = re.sub(r" \(section \d+(bis)?\)", "", contenu).replace(" (voir le cas 3 de\n            la section suivante)", "")
    # sections numérotées dans l'ordre, et sommaire construit à partir d'elles
    titres = []

    def numeroter(m):
        titres.append((m.group(1), m.group(2)))
        return f'<h2 id="{m.group(1)}">{len(titres)}. {m.group(2)}</h2>'

    contenu = re.sub(r'<h2 id="([^"]+)">([^<]+)</h2>', numeroter, contenu)
    sommaire = '<p class="sommaire">' + " · ".join(f'<a href="#{i}">{k}. {escape(t)}</a>'
                                                     for k, (i, t) in enumerate(titres, start=1)) + "</p>"
    contenu = sommaire + contenu
    style_guide = style + """
      .val { color: #c0392b; }
      .sommaire { background: #f8f9fa; padding: 10px 14px; border-radius: 6px; line-height: 1.8; }
      svg { display: block; margin: 10px 0 6px; background: #fff; }
      code { background: #f1f1f1; padding: 1px 4px; border-radius: 3px; }
      td { white-space: normal; }"""
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="UTF-8"><title>Guide des réglages</title><style>{style_guide}</style></head>
<body><h1>Guide des réglages du fond à date (tous les cas)</h1>{contenu}{pied}</body></html>"""


FICHIER_GUIDE_GENERAL = Path(__file__).resolve().parents[2] / "docs" / "guide_reglages.html"


def ecrire_guide_general(dossier=None, points: pd.DataFrame | None = None, style: str = "") -> "Path":
    """Écrit guide_reglages.html (par défaut docs/guide_reglages.html, versionné dans le dépôt) et renvoie son chemin.

    Sans `points`, les cartes sont faites sur des sondages fabriqués (illustrations.sondages_exemple) : le guide du
    dépôt est public, il ne contient aucune donnée du Port."""
    from garonne.fond import illustrations as il

    chemin = Path(dossier) / "guide_reglages.html" if dossier else FICHIER_GUIDE_GENERAL
    if points is None:
        points = il.sondages_exemple()
    chemin.parent.mkdir(parents=True, exist_ok=True)
    pied = "<footer>Garonne numérique, étape 1 (fond à date). Félix Besançon</footer>"
    chemin.write_text(page_generale(points, style=style, pied=pied), encoding="utf-8")
    return chemin
