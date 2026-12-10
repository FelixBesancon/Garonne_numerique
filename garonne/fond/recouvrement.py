"""
recouvrement.py – Contrôle qualité : comparer les levés là où ils se superposent, et les montrer sur une carte.

Un « recouvrement », c'est un endroit mesuré par DEUX levés (ex. une passe du chenal levée en 2026
qui déborde sur une feuille de généraux levée en 2023). Au même point, les deux profondeurs devraient
être proches : la différence dit si les levés sont cohérents.

On compare toujours la référence (le levé de la famille la plus fiable, ou à famille égale le plus
récent) à l'autre :  ecart = z_reference - z_autre
    ecart > 0 : la référence est plus profonde (ex. dragage depuis l'autre levé)
    ecart < 0 : la référence est moins profonde (ex. envasement)
Un écart important ET régulier sur toute la zone commune fait penser à un décalage de référence
verticale entre levés → alerte (mêmes seuils que le lissage, voir assemblage.py).

Fonctions publiques :
- analyser(points)  : une ligne par paire de levés qui se superposent
- carte(...)        : la carte interactive des levés (carte_emprises.html)
"""

from pathlib import Path

import duckdb
import folium
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import ConvexHull

from garonne.fond import assemblage, config

_VERS_GPS = Transformer.from_crs(config.CRS_PROJET, "EPSG:4326", always_xy=True)
COULEURS = {"generaux": "#1a56a0", "chenal": "#1a7a35", "souilles": "#c05010"}

# Fonds de carte proposés (choix dans le menu des calques ; le premier est affiché par défaut).
# Les tuiles sont chargées par le navigateur à l'ouverture de la carte. Seuls les fonds IGN (Géoplateforme,
# service public, sans clé) fonctionnent depuis Jupyter : OpenStreetMap refuse les pages qui n'envoient
# pas de « Referer » (c'est le cas des pages servies par JupyterHub) et CARTO exige une clé d'API.
_IGN = ("https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&STYLE=normal"
        "&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}")
FONDS_DE_CARTE = [
    ("Plan IGN", _IGN + "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&FORMAT=image/png", "© IGN Géoplateforme"),
    ("Photos aériennes IGN", _IGN + "&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&FORMAT=image/jpeg", "© IGN Géoplateforme"),
]


def analyser(points: pd.DataFrame, resolution_m: float = assemblage.RESOLUTION_M) -> pd.DataFrame:
    """Les paires de levés qui se superposent, avec l'écart de profondeur mesuré au même endroit.

    points : le résultat de catalogue.charger_points(selection) – un levé = un identifiant
    Colonnes : zone_reference, zone_autre (+ familles et dates), familles (« C ↔ G »), ecart_jours,
    carres_communs, surface_m2, suffisant (surface ≥ assemblage.SURFACE_MIN_M2), ecart_median,
    ecart_p95_abs, ecart_max_abs, x_centre, y_centre (centre de la zone commune), alerte
    """
    r = float(resolution_m)
    pts = points[["x", "y", "z", "identifiant"]]
    infos = (points.drop_duplicates("identifiant")[["identifiant", "famille", "zone_projet", "date_mesure"]]
             .assign(priorite=lambda d: d["famille"].map(assemblage.PRIORITE)))

    requete = f"""
        WITH carres AS (                          -- profondeur moyenne de chaque levé dans chaque carré
            SELECT identifiant,
                   FLOOR(x / {r}) * {r} + {r} / 2 AS cx,
                   FLOOR(y / {r}) * {r} + {r} / 2 AS cy,
                   AVG(z) AS z
            FROM pts GROUP BY identifiant, cx, cy
        ),
        carres_infos AS (SELECT c.*, i.priorite, i.date_mesure FROM carres c JOIN infos i USING (identifiant))
        SELECT a.identifiant AS id_reference, b.identifiant AS id_autre,
               a.cx, a.cy, a.z - b.z AS ecart
        FROM carres_infos a JOIN carres_infos b
          ON a.cx = b.cx AND a.cy = b.cy AND a.identifiant <> b.identifiant
        -- a = la référence : famille plus fiable, ou même famille mais plus récent
        WHERE a.priorite < b.priorite
           OR (a.priorite = b.priorite AND (a.date_mesure > b.date_mesure
               OR (a.date_mesure = b.date_mesure AND a.identifiant > b.identifiant)))
    """
    with duckdb.connect() as con:
        con.register("pts", pts)
        con.register("infos", infos)
        communs = con.execute(requete).df()
    if communs.empty:
        return pd.DataFrame()

    paires = (
        communs.groupby(["id_reference", "id_autre"])
        .agg(carres_communs=("ecart", "size"), ecart_median=("ecart", "median"),
             ecart_p95_abs=("ecart", lambda s: s.abs().quantile(0.95)),
             ecart_max_abs=("ecart", lambda s: s.abs().max()),
             x_centre=("cx", "mean"), y_centre=("cy", "mean"))
        .reset_index()
    )
    paires["surface_m2"] = paires["carres_communs"] * r * r

    ref = infos.set_index("identifiant")
    for cote in ("reference", "autre"):
        lignes = ref.loc[paires[f"id_{cote}"]]
        paires[f"zone_{cote}"] = lignes["zone_projet"].to_numpy()
        paires[f"famille_{cote}"] = lignes["famille"].to_numpy()
        paires[f"date_{cote}"] = lignes["date_mesure"].to_numpy()
    paires["ecart_jours"] = (pd.to_datetime(paires["date_reference"]) - pd.to_datetime(paires["date_autre"])).dt.days

    paires["familles"] = assemblage.sigle_familles(paires["famille_reference"], paires["famille_autre"]).to_numpy()

    # Alerte : écart régulier important, sur une surface commune suffisante (assemblage.SURFACE_MIN_M2).
    # Les souilles comptent aussi : deux levés au même endroit doivent concorder, sauf dragage entre les deux
    # (l'écart de dates permet d'en juger).
    paires["suffisant"] = paires["carres_communs"] >= assemblage.carres_minimum(r)
    paires["alerte"] = (paires["ecart_median"].abs() > assemblage.SEUIL_ALERTE_M) & paires["suffisant"]

    colonnes = ["zone_reference", "famille_reference", "date_reference", "zone_autre", "famille_autre",
                "date_autre", "familles", "ecart_jours", "carres_communs", "surface_m2", "suffisant",
                "ecart_median", "ecart_p95_abs", "ecart_max_abs", "x_centre", "y_centre", "alerte",
                "id_reference", "id_autre"]
    # Tri : d'abord les comparaisons sur une surface suffisante, puis par écart décroissant
    return (paires[colonnes].assign(_tri=paires["ecart_median"].abs())
            .sort_values(["suffisant", "_tri"], ascending=False).drop(columns="_tri").reset_index(drop=True))


def resumer(paires: pd.DataFrame) -> None:
    if paires.empty:
        print("Recouvrements : aucun")
        return
    print(f"Recouvrements : {len(paires)} paires de levés, {int(paires['alerte'].sum())} en alerte")


# ── Carte ────────────────────────────────────────────────────────────────────
def _gps(x, y) -> list[list[float]]:
    lon, lat = _VERS_GPS.transform(np.asarray(x), np.asarray(y))
    return np.column_stack([lat, lon]).tolist()


def _contour(xy: np.ndarray) -> np.ndarray | None:
    """Le contour d'un levé : l'enveloppe convexe de ses points (None si trop peu de points)."""
    xy = np.unique(xy, axis=0)
    if len(xy) < 3:
        return None
    try:
        return xy[ConvexHull(xy).vertices]
    except Exception:          # points alignés
        return None


def carte(points: pd.DataFrame, selection: pd.DataFrame, paires: pd.DataFrame,
          grille: pd.DataFrame, frontieres: pd.DataFrame, fichier: Path) -> Path:
    """Carte interactive : contour de chaque levé (couleur = famille, trait plein = Vigie,
    pointillé = socle), recouvrements et frontières en alerte. Écrite dans `fichier`."""
    m = folium.Map(tiles=None, control_scale=True)
    for nom, url, attribution in FONDS_DE_CARTE:      # le premier ajouté est affiché par défaut
        folium.TileLayer(tiles=url, attr=attribution, name=nom, max_zoom=19).add_to(m)
    calques = {f: folium.FeatureGroup(name=f"Levés – {f}") for f in config.FAMILLES}
    calque_recouv = folium.FeatureGroup(name="Recouvrements en alerte")
    calque_front = folium.FeatureGroup(name="Frontières en alerte (lissage)")

    infos = selection.dropna(subset=["identifiant"]).set_index("identifiant")
    toutes = []
    for identifiant, pts in points.groupby("identifiant"):
        contour = _contour(pts[["x", "y"]].to_numpy())
        if contour is None:
            continue
        leve = infos.loc[identifiant]
        coords = _gps(contour[:, 0], contour[:, 1])
        toutes.extend(coords)
        folium.Polygon(
            coords, color=COULEURS.get(leve["famille"], "#666"), weight=2, fill=True, fill_opacity=0.15,
            dash_array=None if leve["origine"] == "vigie" else "6 4",
            tooltip=f"{leve['zone_projet']} – {leve['date_mesure']}",
            popup=folium.Popup(
                f"<b>{leve['zone_projet']}</b><br>Famille : {leve['famille']}<br>Date : {leve['date_mesure']}"
                f"<br>Source : {leve['origine']}<br>Points : {int(leve['nb_points']):,}".replace(",", " ")
                + f"<br><small>{leve['source']}</small>", max_width=300),
        ).add_to(calques[leve["famille"]])

    if not paires.empty:
        for _, p in paires[paires["alerte"]].iterrows():
            folium.CircleMarker(
                _gps(p["x_centre"], p["y_centre"])[0], radius=9, color="#cc2222", fill=True, fill_opacity=0.7,
                tooltip=f"Recouvrement {p['zone_reference']} / {p['zone_autre']} : {p['ecart_median']:+.2f} m",
                popup=folium.Popup(
                    f"<b>Recouvrement en alerte</b><br>{p['zone_reference']} ({p['date_reference']})<br>"
                    f"vs {p['zone_autre']} ({p['date_autre']})<br>Écart médian : {p['ecart_median']:+.2f} m"
                    f"<br>Sur {int(p['carres_communs'])} carrés communs", max_width=300),
            ).add_to(calque_recouv)

    if not frontieres.empty and "zone_voisine" in grille:
        for _, f in frontieres[frontieres["alerte"]].iterrows():
            zone = grille[(grille["zone_projet"] == f["zone_projet"]) & (grille["zone_voisine"] == f["zone_voisine"])
                          & (grille["distance_frontiere"] <= assemblage.CONTACT_M)]
            if zone.empty:
                continue
            folium.CircleMarker(
                _gps(zone["x"].mean(), zone["y"].mean())[0], radius=9, color="#e08000", fill=True, fill_opacity=0.7,
                tooltip=f"Frontière {f['zone_projet']} / {f['zone_voisine']} : marche {f['ecart_contact_median']:+.2f} m",
            ).add_to(calque_front)

    for calque in [*calques.values(), calque_recouv, calque_front]:
        calque.add_to(m)
    folium.LayerControl(collapsed=False).add_to(m)
    if toutes:
        lat, lon = np.array(toutes).T
        m.fit_bounds([[lat.min(), lon.min()], [lat.max(), lon.max()]])

    legende = """<div style="position:fixed;bottom:30px;left:10px;z-index:9999;background:white;padding:8px 12px;
      border:1px solid #bbb;border-radius:6px;font:12px Arial;line-height:1.8">
      <b>Légende</b><br>
      <span style="color:#1a56a0">■</span> Généraux &nbsp; <span style="color:#1a7a35">■</span> Chenal &nbsp;
      <span style="color:#c05010">■</span> Souilles<br>
      Trait plein : levé Vigie &nbsp;|&nbsp; pointillé : levé d'un socle<br>
      <span style="color:#cc2222">●</span> Recouvrement en alerte &nbsp; <span style="color:#e08000">●</span> Frontière en alerte
    </div>"""
    m.get_root().html.add_child(folium.Element(legende))
    m.save(str(fichier))
    return Path(fichier)
