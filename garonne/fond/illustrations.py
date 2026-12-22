"""
illustrations.py : les réglages de l'étape 1 montrés sur de vrais sondages.

- choisir_centre(points)       : un endroit parlant, où un levé de chenal recouvre des généraux ;
- figure_quadrillages(points)  : points bruts et grilles de 2,5, 5 et 10 m, à deux niveaux de zoom ;
- figure_exclusions(points)    : sans exclusion, par carré, par emprise (grille et points bruts), couleur par famille.

Utilisé par le notebook 1 (sous l'aperçu, sur le fond en cours) et par le guide général des réglages
(guide.page_generale). Rien n'est écrit : ce sont des figures.

Félix Besançon
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from garonne.fond import assemblage
from garonne.fond import methodes as meth

COULEURS_FAMILLES = {"generaux": "#9e9e9e", "chenal": "#0072B2", "souilles": "#D55E00"}
LIBELLES_FAMILLES = {"generaux": "généraux", "chenal": "chenal", "souilles": "souilles"}
MELANGE = "#CC79A7"
COTE_LARGE_M = 1500.0
COTE_ZOOM_M = 150.0
COTE_EXCLUSIONS_M = 300.0


def sondages_exemple(graine: int = 0) -> pd.DataFrame:
    """Des sondages fabriqués, réalistes, pour le guide général versionné dans le dépôt (aucune donnée du Port) :
    une feuille de généraux (lignes à 35 m), un chenal en biais (lignes à 15 m) au fond plus creux, et une souille
    (lignes à 6 m) draguée au bord du chenal. Profondeurs en m sous le zéro d'étiage."""
    r = np.random.default_rng(graine)
    x0, y0, morceaux = 400_000.0, 6_450_000.0, []

    def fond(x, y):                     # un chenal plus profond, en biais, au milieu de la vue
        axe = y - y0 - 0.15 * (x - x0) - 150
        return 5.5 + 4.5 * np.exp(-(axe / 260) ** 2) + 0.4 * np.sin((x - x0) / 180)

    def lignes(famille, zone, xa, xb, ya, yb, espacement, pas, decalage):
        for y in np.arange(ya, yb, espacement):
            x = np.arange(xa, xb, pas) + r.normal(0, .5, len(np.arange(xa, xb, pas)))
            yy = y + r.normal(0, .8, len(x)) + 0.15 * (x - xa)
            morceaux.append(pd.DataFrame(dict(x=x, y=yy, z=fond(x, yy) + decalage + r.normal(0, .08, len(x)),
                                              famille=famille, zone_projet=zone)))

    lignes("generaux", "GXF_exemple", x0 - 900, x0 + 900, y0 - 1050, y0 + 700, 35, 3, 0.0)
    lignes("chenal", "chenal_exemple", x0 - 900, x0 + 900, y0 - 150, y0 + 150, 15, 1.5, 0.3)
    lignes("souilles", "souille_exemple", x0 + 150, x0 + 400, y0 + 50, y0 + 150, 6, 1, 2.0)
    return pd.concat(morceaux, ignore_index=True)


def choisir_centre(points: pd.DataFrame, cote_m: float = COTE_EXCLUSIONS_M) -> tuple[float, float]:
    """Le centre d'une fenêtre de `cote_m` où se mêlent le plus de sondages de chenal (ou de souille) et de
    généraux : c'est là que les réglages font une différence visible. À défaut, la fenêtre la plus dense."""
    if points.empty:
        raise ValueError("Aucun sondage.")
    ix = np.floor(points["x"].to_numpy() / cote_m).astype(np.int64)
    iy = np.floor(points["y"].to_numpy() / cote_m).astype(np.int64)
    d = pd.DataFrame({"ix": ix, "iy": iy, "secondaire": (points["famille"] == "generaux").to_numpy()})
    comptes = d.groupby(["ix", "iy"])["secondaire"].agg(["sum", "size"])
    comptes["prioritaires"] = comptes["size"] - comptes["sum"]
    comptes["score"] = np.minimum(comptes["sum"], comptes["prioritaires"])
    meilleur = comptes["score"].idxmax() if comptes["score"].max() > 0 else comptes["size"].idxmax()
    return (meilleur[0] + 0.5) * cote_m, (meilleur[1] + 0.5) * cote_m


def centre_frontiere(points: pd.DataFrame, centre: tuple[float, float], large_m: float = COTE_LARGE_M,
                     zoom_m: float = COTE_ZOOM_M, maille_m: float = 15.0) -> tuple[float, float]:
    """Dans la vue large, le centre d'un zoom à cheval sur le bord d'un levé prioritaire : autant de petites mailles
    couvertes par le chenal (ou une souille) que de mailles couvertes seulement par les généraux. On y voit côte à
    côte des lignes de sondage serrées et des lignes plus espacées."""
    d = extraire(points, centre, large_m)
    if d.empty:
        return centre
    x0, y0 = centre[0] - large_m / 2, centre[1] - large_m / 2
    n = int(np.ceil(large_m / maille_m))
    i = np.clip(((d["x"] - x0) // maille_m).astype(int), 0, n - 1)
    j = np.clip(((d["y"] - y0) // maille_m).astype(int), 0, n - 1)
    prioritaire = np.zeros((n, n), dtype=bool)
    secondaire = np.zeros((n, n), dtype=bool)
    est_gen = (d["famille"] == "generaux").to_numpy()
    prioritaire[i[~est_gen], j[~est_gen]] = True
    secondaire[i[est_gen], j[est_gen]] = True
    secondaire &= ~prioritaire
    k = max(1, int(round(zoom_m / maille_m)))
    from numpy.lib.stride_tricks import sliding_window_view
    if n < k:
        return centre
    a = sliding_window_view(prioritaire, (k, k)).sum(axis=(2, 3))
    b = sliding_window_view(secondaire, (k, k)).sum(axis=(2, 3))
    score = np.minimum(a, b)
    if score.max() == 0:
        return centre
    ia, ja = np.unravel_index(np.argmax(score), score.shape)
    return x0 + (ia + k / 2) * maille_m, y0 + (ja + k / 2) * maille_m


def extraire(points: pd.DataFrame, centre: tuple[float, float], cote_m: float) -> pd.DataFrame:
    cx, cy = centre
    h = cote_m / 2
    return points[points["x"].between(cx - h, cx + h) & points["y"].between(cy - h, cy + h)].reset_index(drop=True)


def _grille(points: pd.DataFrame, methode: str, r: float) -> pd.DataFrame:
    return meth.produire(points, [methode], r, lisser=False, bande_m=assemblage.BANDE_M,
                         ecart_max_m=assemblage.ECART_MAX_M, comblement_m=assemblage.COMBLEMENT_M)[methode].donnees


def _dessiner_carres(ax, g: pd.DataFrame, r: float, couleurs, **kw):
    """Chaque carré dessiné à sa vraie taille (pas de lissage visuel)."""
    from matplotlib.collections import PatchCollection
    from matplotlib.patches import Rectangle

    carres = [Rectangle((x - r / 2, y - r / 2), r, r) for x, y in zip(g["x"], g["y"])]
    coll = PatchCollection(carres, linewidth=0, **kw)
    valeurs = np.asarray(couleurs)
    if valeurs.dtype.kind in "fiu":          # des profondeurs : couleur par la palette
        coll.set_array(valeurs)
    else:                                    # des couleurs déjà choisies (une par famille)
        coll.set_facecolor(list(couleurs))
    ax.add_collection(coll)
    return coll


def _cadre(ax, centre, cote):
    cx, cy = centre
    ax.set_xlim(cx - cote / 2, cx + cote / 2)
    ax.set_ylim(cy - cote / 2, cy + cote / 2)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])


def figure_quadrillages(points: pd.DataFrame, centre: tuple[float, float] | None = None,
                        large_m: float = COTE_LARGE_M, zoom_m: float = COTE_ZOOM_M,
                        centre_zoom: tuple[float, float] | None = None):
    """Deux lignes (vue large, puis zoom) × quatre colonnes (points bruts, grilles 2,5, 5 et 10 m), en profondeur.

    Le zoom est placé à cheval sur le bord du chenal (centre_frontiere) : lignes serrées et espacées côte à côte."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle

    centre = centre or choisir_centre(points)
    centre_zoom = centre_zoom or centre_frontiere(points, centre, large_m, zoom_m)
    large = extraire(points, centre, large_m)
    zoom = extraire(points, centre_zoom, zoom_m)
    vmin, vmax = (large["z"].quantile(0.02), large["z"].quantile(0.98)) if len(large) else (0, 1)
    norme = Normalize(vmin, vmax)
    tailles = list(assemblage.RESOLUTIONS_M)
    colonnes = ["Points bruts"] + [f"Grille de {r:g} m".replace(".", ",") for r in tailles]
    lignes_titres = [f"Vue large\n{large_m / 1000:g} km de côté".replace(".", ","), f"Zoom\n{zoom_m:g} m de côté"]
    fig, axes = plt.subplots(2, 1 + len(tailles), figsize=(4.2 * (1 + len(tailles)) + 1.5, 9.6))
    fig.subplots_adjust(left=0.10, right=0.86, top=0.86, bottom=0.04, wspace=0.18, hspace=0.30)
    for ligne, (donnees, cote, ctr) in enumerate([(large, large_m, centre), (zoom, zoom_m, centre_zoom)]):
        ax = axes[ligne, 0]
        ax.scatter(donnees["x"], donnees["y"], c=donnees["z"], cmap="viridis_r", norm=norme,
                   s=0.4 if ligne == 0 else 6, linewidths=0)
        ax.set_title(f"{len(donnees):,} sondages".replace(",", " "), fontsize=9, color="#555")
        _cadre(ax, ctr, cote)
        for k, r in enumerate(tailles, start=1):
            ax = axes[ligne, k]
            g = _grille(donnees, "grille_priorite_carre", r) if len(donnees) else donnees
            if len(g):
                _dessiner_carres(ax, g, r, g["z"].to_numpy(), cmap="viridis_r", norm=norme)
            ax.set_title(f"{len(g):,} carrés".replace(",", " "), fontsize=9, color="#555")
            _cadre(ax, ctr, cote)
    for ax in axes[0]:            # où se trouve le zoom, sur la vue large
        ax.add_patch(Rectangle((centre_zoom[0] - zoom_m / 2, centre_zoom[1] - zoom_m / 2), zoom_m, zoom_m, fill=False,
                               edgecolor="#d62728", linewidth=1.8))
    # titres des colonnes (en haut) et des lignes (à gauche), plus gros que les sous-titres de chaque vue
    for k, titre in enumerate(colonnes):
        boite = axes[0, k].get_position()
        fig.text((boite.x0 + boite.x1) / 2, 0.93, titre, ha="center", va="center", fontsize=14, fontweight="bold")
    for ligne, titre in enumerate(lignes_titres):
        boite = axes[ligne, 0].get_position()
        fig.text(0.045, (boite.y0 + boite.y1) / 2, titre, ha="center", va="center", fontsize=13, fontweight="bold",
                 rotation=90)
    # séparateurs entre les colonnes et entre les deux lignes
    for k in range(1, len(colonnes)):
        x = (axes[0, k - 1].get_position().x1 + axes[0, k].get_position().x0) / 2
        fig.add_artist(Line2D([x, x], [0.03, 0.96], transform=fig.transFigure, color="#bbbbbb", linewidth=1.2))
    y = (axes[0, 0].get_position().y0 + axes[1, 0].get_position().y1) / 2 - 0.012
    fig.add_artist(Line2D([0.02, 0.86], [y, y], transform=fig.transFigure, color="#bbbbbb", linewidth=1.2))
    barre = fig.colorbar(plt.cm.ScalarMappable(norm=norme, cmap="viridis_r"),
                         cax=fig.add_axes([0.88, 0.2, 0.015, 0.6]))
    barre.set_label("profondeur (m sous le zéro d'étiage)")
    fig.suptitle("Les mêmes sondages, en points bruts et en grilles (en bas : zoom sur le carré rouge)", fontsize=12,
                 y=0.995)
    return fig


def figure_exclusions(points: pd.DataFrame, centre: tuple[float, float] | None = None, cote_m: float = COTE_EXCLUSIONS_M,
                      resolution_m: float = assemblage.RESOLUTION_M):
    """Les exclusions des levés secondaires, couleur par famille : grilles (sans exclusion, par carré, par emprise),
    puis points bruts (sans exclusion, par emprise)."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    centre = centre or choisir_centre(points, cote_m)
    donnees = extraire(points, centre, cote_m)
    cas = [("grille_aucune", "Grille, sans exclusion"), ("grille_priorite_carre", "Grille, par carré"),
           ("grille_emprise", "Grille, par emprise"), ("bruts_aucune", "Points bruts, sans exclusion"),
           ("bruts_emprise", "Points bruts, par emprise")]
    fig, axes = plt.subplots(2, 3, figsize=(13, 9.2))
    for ax, (methode, titre) in zip(axes.ravel(), cas):
        d = _grille(donnees, methode, resolution_m) if len(donnees) else donnees
        couleurs = [COULEURS_FAMILLES.get(f, "#000") for f in d["famille"]] if len(d) else []
        if methode == "grille_aucune" and len(d):          # carrés où deux familles sont moyennées ensemble
            couleurs = [MELANGE if n > 1 else c for c, n in zip(couleurs, d["nb_familles"])]
        if methode.startswith("grille_"):
            if len(d):
                _dessiner_carres(ax, d, resolution_m, couleurs)
            unite = "carrés"
        else:
            ax.scatter(d["x"], d["y"], c=couleurs, s=5, linewidths=0)
            unite = "points"
        generaux = int((d["famille"] == "generaux").sum()) if len(d) else 0
        ax.set_title(f"{titre}\n{len(d):,} {unite}, dont {generaux:,} de généraux".replace(",", " "), fontsize=10)
        _cadre(ax, centre, cote_m)
    axes[1, 2].axis("off")
    axes[1, 2].legend(handles=[Patch(color=c, label=LIBELLES_FAMILLES[f]) for f, c in COULEURS_FAMILLES.items()]
                      + [Patch(color=MELANGE, label="carré mélangé : moyenne de deux familles")],
                      loc="center", fontsize=11, title="famille du levé", frameon=False)
    fig.suptitle(f"Les exclusions des levés secondaires, sur {cote_m:.0f} m de côté (grilles de {resolution_m:g} m)",
                 fontsize=12)
    fig.tight_layout()
    return fig


def png_base64(fig, dpi: int = 90) -> str:
    """La figure en image intégrée (<img>), pour une page HTML autonome ; ferme la figure."""
    import base64
    import io

    import matplotlib.pyplot as plt

    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return (f"<img style='max-width:100%' "
            f"src='data:image/png;base64,{base64.b64encode(tampon.getvalue()).decode()}'>")


COTE_LISSAGE_M = 500.0
COTE_VIGNETTE_M = 120.0


def figure_lissage(points: pd.DataFrame, centre: tuple[float, float] | None = None, cote_m: float = COTE_LISSAGE_M,
                   resolution_m: float = assemblage.RESOLUTION_M):
    """Le lissage des transitions au bord d'un levé prioritaire : la grille avant, après, et la correction
    appliquée à chaque carré (le levé prioritaire n'est jamais modifié)."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize, TwoSlopeNorm

    centre = centre or centre_frontiere(points, choisir_centre(points), zoom_m=cote_m)
    d = extraire(points, centre, cote_m * 1.6)            # un peu plus large : le lissage regarde au-delà du cadre
    g = meth.produire(d, ["grille_priorite_carre"], resolution_m, lisser=True, bande_m=assemblage.BANDE_M,
                      ecart_max_m=assemblage.ECART_MAX_M, comblement_m=assemblage.COMBLEMENT_M)[
        "grille_priorite_carre"].donnees
    fig, axes = plt.subplots(1, 3, figsize=(16, 5.8), layout="constrained")
    if g.empty:
        return fig
    norme = Normalize(g["z_origine"].quantile(0.02), g["z_origine"].quantile(0.98))
    for ax, colonne, titre in [(axes[0], "z_origine", "Sans lissage"), (axes[1], "z", "Avec lissage")]:
        _dessiner_carres(ax, g, resolution_m, g[colonne].to_numpy(), cmap="viridis_r", norm=norme)
        ax.set_title(titre, fontsize=13, fontweight="bold")
        _cadre(ax, centre, cote_m)
    corr = g[g["lisse"]]
    borne = max(float(corr["dz"].abs().max()) if len(corr) else 0.1, 0.05)
    _dessiner_carres(axes[2], g[~g["lisse"]], resolution_m, ["#eeeeee"] * int((~g["lisse"]).sum()))
    if len(corr):
        _dessiner_carres(axes[2], corr, resolution_m, corr["dz"].to_numpy(), cmap="RdBu_r",
                         norm=TwoSlopeNorm(0, -borne, borne))
    axes[2].set_title(f"Correction appliquée\n({len(corr):,} carrés lissés)".replace(",", " "), fontsize=13,
                      fontweight="bold")
    _cadre(axes[2], centre, cote_m)
    fig.colorbar(plt.cm.ScalarMappable(norm=norme, cmap="viridis_r"), ax=axes[:2], shrink=.8, pad=.02,
                 label="profondeur (m sous le zéro d'étiage)")
    fig.colorbar(plt.cm.ScalarMappable(norm=TwoSlopeNorm(0, -borne, borne), cmap="RdBu_r"), ax=axes[2], shrink=.8,
                 pad=.02, label="correction (m) ; gris : carré non modifié")
    return fig


def vignettes_methodes(points: pd.DataFrame, centre: tuple[float, float] | None = None,
                       cote_m: float = COTE_VIGNETTE_M, resolution_m: float = assemblage.RESOLUTION_M) -> dict[str, str]:
    """Une petite carte par méthode d'export (couleur par famille), pour le tableau des méthodes du guide :
    {méthode: <img>}. Placée à cheval sur le bord du chenal."""
    import matplotlib.pyplot as plt

    centre = centre or centre_frontiere(points, choisir_centre(points), zoom_m=cote_m)
    donnees = extraire(points, centre, cote_m)
    sortie = {}
    for methode in meth.METHODES:
        fig, ax = plt.subplots(figsize=(2.3, 2.3))
        d = _grille(donnees, methode, resolution_m) if len(donnees) else donnees
        couleurs = [COULEURS_FAMILLES.get(f, "#000") for f in d["famille"]] if len(d) else []
        if methode == "grille_aucune" and len(d):
            couleurs = [MELANGE if n > 1 else c for c, n in zip(couleurs, d["nb_familles"])]
        if methode.startswith("grille_"):
            if len(d):
                _dessiner_carres(ax, d, resolution_m, couleurs)
        else:
            ax.scatter(d["x"], d["y"], c=couleurs, s=3, linewidths=0)
        _cadre(ax, centre, cote_m)
        fig.subplots_adjust(0.02, 0.02, 0.98, 0.98)
        sortie[methode] = png_base64(fig, dpi=80).replace("max-width:100%", "width:170px")
    return sortie
