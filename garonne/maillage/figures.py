"""Figures du maillage, communes au notebook et au rapport : domaine, maillage, fond, fiabilité."""
from __future__ import annotations

import base64
import io

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.tri import Triangulation

COULEURS_FAMILLES = {"generaux": "#3b6fb6", "chenal": "#2e8b57", "souilles": "#d9822b"}


def _cadre(ax, zone, x, y, titre):
    ax.set_aspect("equal")
    ax.set_title(titre, fontsize=11)
    ax.set_xlabel("X (Lambert 93)")
    ax.set_ylabel("Y (Lambert 93)")
    ax.ticklabel_format(useOffset=False, style="plain")
    ax.tick_params(labelsize=8)


COULEURS_OUVERTES = ("#c0392b", "#1f6fb2", "#2e8b57", "#8e44ad")


def _zone_interet(ax, zone, polygone=None):
    """Contour de la zone d'intérêt (limité au domaine s'il est donné) ; rien pour le domaine complet."""
    from shapely.geometry import Polygon
    if getattr(zone, "complet", False):
        return
    x, y = zone.vers_xy([zone.s_min, zone.s_max, zone.s_max, zone.s_min], [-5000, -5000, 5000, 5000])
    interet = Polygon(np.c_[x, y])
    if polygone is not None:
        interet = interet.intersection(polygone)
    for g in getattr(interet, "geoms", [interet]):
        if hasattr(g, "exterior"):
            ax.plot(*g.exterior.xy, ":", color="#555", lw=1.2, label="zone d'intérêt")


def figure_domaine(domaine, fond, eau=None, taille=(9, 8), extension=None):
    """Le domaine découpé, les sections ouvertes, les carrés du fond par famille ; avec l'extension aux levés, les
    surfaces ajoutées (vert) et les morceaux écartés (rouge)."""
    fig, ax = plt.subplots(figsize=taille)
    xmin, ymin, xmax, ymax = domaine.polygone.buffer(400).bounds
    if eau is not None:
        geoms = getattr(eau, "geoms", [eau])
        for g in geoms:
            ax.plot(*g.exterior.xy, color="#999", lw=0.8)
    if fond is not None and len(fond):
        dedans = fond[(fond.x > xmin) & (fond.x < xmax) & (fond.y > ymin) & (fond.y < ymax)]
        for famille, couleur in COULEURS_FAMILLES.items():
            sous = dedans[dedans["famille"] == famille]
            ax.scatter(sous.x, sous.y, s=0.3, c=couleur, label=f"fond : {famille}", rasterized=True)
    if extension is not None:
        for geom, couleur, libelle in ((extension.ajout, "#2ca02c", "ajouté (levés hors des rives de Gironde XL)"),
                                       (extension.ecartes, "#d62728", "écarté (non relié ou trop loin des rives)")):
            for k, g in enumerate(getattr(geom, "geoms", [geom])):
                if not g.is_empty and hasattr(g, "exterior"):
                    ax.fill(*g.exterior.xy, color=couleur, alpha=.55, lw=0, label=libelle if k == 0 else None)
    ax.plot(*domaine.polygone.exterior.xy, color="k", lw=1.2, label="domaine")
    for ile in domaine.polygone.interiors:
        ax.plot(*ile.xy, color="k", lw=1)
    for (nom, ligne), couleur in zip(domaine.ouvertes, COULEURS_OUVERTES):
        ax.plot(*ligne.xy, color=couleur, lw=3, label=f"frontière ouverte : {nom}")
    _zone_interet(ax, domaine.zone, domaine.polygone)
    ax.plot(*domaine.zone.centre, "k+", ms=12)
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    _cadre(ax, domaine.zone, None, None, f"{domaine.zone.nom} : domaine de {domaine.aire_km2:.2f} km²")
    ax.legend(loc="best", fontsize=8, markerscale=15)
    fig.tight_layout()
    return fig


def figure_maillage(resultat, taille=(15, 6.5)):
    """Maillage (à gauche) et taille des mailles (à droite)."""
    m = resultat.maillage
    tri = Triangulation(m.x, m.y, m.ikle)
    fig, axs = plt.subplots(1, 2, figsize=taille)
    axs[0].triplot(tri, lw=0.15, color="#333")
    for code, couleur in ((2, "#c0392b"), (3, "#1f6fb2")):
        sel = m.marque == code
        axs[0].plot(m.x[sel], m.y[sel], ".", color=couleur, ms=3)
    _zone_interet(axs[0], resultat.domaine.zone, resultat.domaine.polygone)
    _cadre(axs[0], None, None, None, f"Maillage : {m.noeuds:,} nœuds ; {m.triangles:,} triangles".replace(",", " "))
    # taille locale : racine de l'aire des triangles voisins, moyennée aux nœuds
    cote = np.sqrt(np.abs(m.aires()) * 4 / np.sqrt(3))
    im = axs[1].tripcolor(tri, facecolors=cote, cmap="viridis", vmin=0,
                          vmax=float(np.percentile(cote, 99)))
    fig.colorbar(im, ax=axs[1], shrink=0.8, label="côté des triangles (m)")
    _cadre(axs[1], None, None, None, "Taille des mailles")
    fig.tight_layout()
    return fig


def figure_fond(resultat, taille=(15, 6.5)):
    """Fond aux nœuds (cote IGN69) et distance au sondage le plus proche (fiabilité)."""
    m, f = resultat.maillage, resultat.fond
    tri = Triangulation(m.x, m.y, m.ikle)
    fig, axs = plt.subplots(1, 2, figsize=taille)
    im = axs[0].tripcolor(tri, f.profondeur_zh, cmap="viridis_r", shading="gouraud",
                          vmin=float(np.percentile(f.profondeur_zh, 1)), vmax=float(np.percentile(f.profondeur_zh, 99)))
    fig.colorbar(im, ax=axs[0], shrink=0.8, label="profondeur (m sous le ZH)")
    _cadre(axs[0], None, None, None, "Fond aux nœuds (TELEMAC le reçoit en cote IGN69)")
    im = axs[1].tripcolor(tri, np.minimum(f.distance_sondage, 200), cmap="magma_r", shading="gouraud", vmin=0, vmax=200)
    fig.colorbar(im, ax=axs[1], shrink=0.8, label="distance au carré sondé le plus proche (m, plafonnée à 200)")
    _cadre(axs[1], None, None, None, "Fiabilité du fond")
    fig.tight_layout()
    return fig


def en_png_base64(fig, dpi=110) -> str:
    tampon = io.BytesIO()
    fig.savefig(tampon, format="png", dpi=dpi)
    plt.close(fig)
    return base64.b64encode(tampon.getvalue()).decode("ascii")


def figure_apercu_local(maillage, carre, ap, finesse, taille=(8, 8)):
    """Aperçu local : triangles du maillage sur le carré, sondages du fond en couleur de famille."""
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=taille)
    xmin, ymin, xmax, ymax = carre.bounds
    f = ap.fond
    dedans = f[(f.x >= xmin) & (f.x <= xmax) & (f.y >= ymin) & (f.y <= ymax)]
    couleurs = {"souilles": "#c0392b", "chenal": "#1f6fb2", "generaux": "#2e8b57"}
    for fam, c in couleurs.items():
        pts = dedans[dedans.famille == fam]
        if len(pts):
            ax.scatter(pts.x, pts.y, s=3, color=c, alpha=.35, label=f"sondages : {fam}", zorder=1)
    ax.triplot(maillage.x, maillage.y, maillage.ikle, color="#333", lw=.35, zorder=2)
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    l = maillage.longueur_aretes()
    noeuds = f"{maillage.noeuds:,}".replace(",", " ")
    ax.set_title(f"Aperçu local ({xmax - xmin:.0f} m de côté) : {noeuds} nœuds, "
                 f"mailles de {np.percentile(l, 5):.0f} à {np.percentile(l, 95):.0f} m", fontsize=10)
    if len(dedans):
        ax.legend(fontsize=8, loc="upper right", markerscale=3)
    else:            # aucun sondage : les mailles suivent la finesse « rives, non sondé »
        ax.text(0.5, 0.02, "Aucun sondage dans ce carré : les mailles suivent la finesse « rives, non sondé ».\n"
                "Déplacer le carré sur une zone levée pour juger la finesse des souilles ou du chenal.",
                transform=ax.transAxes, ha="center", va="bottom", fontsize=9, color="#b35900",
                bbox=dict(facecolor="white", edgecolor="#f0c27a", alpha=.9))
    ax.set_xticks([]); ax.set_yticks([])
    fig.tight_layout()
    return fig
