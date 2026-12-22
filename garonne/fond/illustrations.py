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
                        large_m: float = COTE_LARGE_M, zoom_m: float = COTE_ZOOM_M):
    """Deux lignes (vue large, puis zoom) × quatre colonnes (points bruts, grilles 2,5, 5 et 10 m), en profondeur."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.patches import Rectangle

    centre = centre or choisir_centre(points)
    large = extraire(points, centre, large_m)
    zoom = extraire(points, centre, zoom_m)
    vmin, vmax = (large["z"].quantile(0.02), large["z"].quantile(0.98)) if len(large) else (0, 1)
    norme = Normalize(vmin, vmax)
    tailles = list(assemblage.RESOLUTIONS_M)
    fig, axes = plt.subplots(2, 1 + len(tailles), figsize=(4 * (1 + len(tailles)), 8.6))
    for ligne, (donnees, cote) in enumerate([(large, large_m), (zoom, zoom_m)]):
        ax = axes[ligne, 0]
        ax.scatter(donnees["x"], donnees["y"], c=donnees["z"], cmap="viridis_r", norm=norme,
                   s=0.4 if ligne == 0 else 6, linewidths=0)
        ax.set_title(f"Points bruts ({len(donnees):,} sondages)".replace(",", " "), fontsize=10)
        _cadre(ax, centre, cote)
        for k, r in enumerate(tailles, start=1):
            ax = axes[ligne, k]
            g = _grille(donnees, "grille_priorite_carre", r) if len(donnees) else donnees
            if len(g):
                _dessiner_carres(ax, g, r, g["z"].to_numpy(), cmap="viridis_r", norm=norme)
            ax.set_title(f"Grille de {r:g} m ({len(g):,} carrés)".replace(",", " "), fontsize=10)
            _cadre(ax, centre, cote)
        axes[ligne, 0].set_ylabel(f"vue de {cote:,.0f} m de côté".replace(",", " "), fontsize=10)
    for ax in axes[0]:            # où se trouve le zoom, sur la vue large
        ax.add_patch(Rectangle((centre[0] - zoom_m / 2, centre[1] - zoom_m / 2), zoom_m, zoom_m, fill=False,
                               edgecolor="#d62728", linewidth=1.5))
    barre = fig.colorbar(plt.cm.ScalarMappable(norm=norme, cmap="viridis_r"), ax=axes, shrink=0.7, pad=0.01)
    barre.set_label("profondeur (m sous le zéro d'étiage)")
    fig.suptitle("Les mêmes sondages, en points bruts et en grilles de 2,5, 5 et 10 m "
                 f"(en haut : vue large ; en bas : zoom sur le carré rouge)", fontsize=12)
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
