"""
carte.py : carte interactive de la zone à mailler (notebook 2_maillage), avec ipyleaflet.

Ce que montre la carte : le contour en eau de Gironde XL, l'axe de la zone (centre et direction de
l'aval), la zone d'intérêt, et, une fois le domaine affiché, le domaine et ses frontières ouvertes.

Pour définir une zone personnalisée sur la carte : mode « Clic = centre », cliquer sur le poste ou le
tronçon étudié ; puis mode « Clic = vers l'aval », cliquer un peu plus en aval sur le fleuve (le cap
est calculé). Les champs du formulaire se remplissent ; la zone d'intérêt et la marge se règlent
ensuite dans le formulaire.

Les tuiles (OpenStreetMap, orthophoto IGN) sont chargées par le navigateur, pas par le serveur.
"""
from __future__ import annotations

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, Polygon, mapping
from shapely.ops import transform

VERS_WGS84 = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
VERS_L93 = Transformer.from_crs("EPSG:4326", "EPSG:2154", always_xy=True)
URL_ORTHO_IGN = ("https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0"
                 "&LAYER=ORTHOIMAGERY.ORTHOPHOTOS&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX={z}"
                 "&TILEROW={y}&TILECOL={x}&FORMAT=image/jpeg")
COULEURS_OUVERTES = ("#c0392b", "#1f6fb2", "#2e8b57", "#8e44ad")


def en_wgs84(geom):
    return transform(lambda x, y, z=None: VERS_WGS84.transform(x, y), geom)


def cap_depuis(centre_xy, point_xy) -> float:
    """Cap (degrés depuis le nord Lambert) du centre vers un point, comme Zone.cap_aval_deg."""
    dx, dy = point_xy[0] - centre_xy[0], point_xy[1] - centre_xy[1]
    return float(np.degrees(np.arctan2(dx, dy)) % 360)


def _geojson(geom, style, nom):
    from ipyleaflet import GeoJSON
    return GeoJSON(data={"type": "Feature", "properties": {}, "geometry": mapping(en_wgs84(geom))},
                   style=style, name=nom)


class CarteZone:
    """La carte et ses calques. on_centre(x, y) et on_aval(cap) sont appelés au clic (Lambert-93)."""

    def __init__(self, eau, on_centre=None, on_aval=None, hauteur="520px"):
        import ipywidgets as w
        from ipyleaflet import LayersControl, Map, TileLayer, basemaps
        self.on_centre, self.on_aval = on_centre, on_aval
        lon, lat = VERS_WGS84.transform(419487.0, 6440170.0)
        self.carte = Map(center=(lat, lon), zoom=12, basemap=basemaps.OpenStreetMap.Mapnik, scroll_wheel_zoom=True,
                         layout=w.Layout(height=hauteur, width="100%"))
        self.carte.add(TileLayer(url=URL_ORTHO_IGN, name="Orthophoto IGN", attribution="IGN Géoplateforme",
                                 max_zoom=19, visible=False))
        simple = eau.simplify(30)
        self.carte.add(_geojson(simple, {"color": "#555", "weight": 1, "fillColor": "#9cc3e6", "fillOpacity": 0.25},
                                "Gironde XL (en eau)"))
        self.carte.add(LayersControl(position="topright"))
        self.mode = w.ToggleButtons(options=[("Clic = rien", "rien"), ("Clic = centre", "centre"),
                                             ("Clic = vers l'aval", "aval")], value="rien",
                                    description="Sur la carte", style={"description_width": "170px", "button_width": "auto"})
        self.message = w.HTML()
        self._calques = []
        self._centre = None
        self.carte.on_interaction(self._clic)
        self.widget = w.VBox([self.mode, self.message, self.carte])

    # ---------------------------------------------------------------- clics
    def _clic(self, **evenement):
        if evenement.get("type") != "click" or self.mode.value == "rien":
            return
        lat, lon = evenement["coordinates"]
        x, y = VERS_L93.transform(lon, lat)
        if self.mode.value == "centre":
            if self.on_centre:
                self.on_centre(round(x, 2), round(y, 2))
            self.message.value = "<i>Centre placé. Mode « vers l'aval » : cliquer un peu plus en aval sur le fleuve.</i>"
            self.mode.value = "aval"
        elif self.mode.value == "aval" and self._centre is not None:
            if self.on_aval:
                self.on_aval(round(cap_depuis(self._centre, (x, y)), 1))
            self.message.value = "<i>Cap calculé. Régler la zone d'intérêt et la marge dans le formulaire.</i>"
            self.mode.value = "rien"

    # ---------------------------------------------------------------- dessin
    def dessiner(self, zone, domaine=None, recentrer: bool = False):
        """Axe et zone d'intérêt d'une zone ; domaine et frontières ouvertes s'ils sont donnés."""
        from ipyleaflet import CircleMarker, LayerGroup
        for calque in self._calques:
            self.carte.remove(calque)
        self._calques = []
        self._centre = (zone.centre_x, zone.centre_y)
        groupe = LayerGroup(name="Zone")
        if not getattr(zone, "complet", False):
            x, y = zone.vers_xy([zone.s_min, zone.s_max, zone.s_max, zone.s_min], [-1500, -1500, 1500, 1500])
            groupe.add(_geojson(Polygon(np.c_[x, y]), {"color": "#555", "weight": 1, "dashArray": "4 4", "fillOpacity": 0.05},
                                "zone d'intérêt"))
            xa, ya = zone.vers_xy([zone.s_amont, zone.s_aval], [0, 0])
            groupe.add(_geojson(LineString(np.c_[xa, ya]), {"color": "#333", "weight": 2}, "axe (vers l'aval)"))
            xs, ys = zone.vers_xy([zone.s_aval], [0])
            fin = VERS_WGS84.transform(xs[0], ys[0])
            groupe.add(CircleMarker(location=(fin[1], fin[0]), radius=4, color="#333", fill_color="#333"))
        lon, lat = VERS_WGS84.transform(zone.centre_x, zone.centre_y)
        groupe.add(CircleMarker(location=(lat, lon), radius=6, color="#c0392b", fill_color="#c0392b", fill_opacity=1))
        if domaine is not None:
            groupe.add(_geojson(domaine.polygone.simplify(5), {"color": "#000", "weight": 2, "fillOpacity": 0.1}, "domaine"))
            for (nom, ligne), couleur in zip(domaine.ouvertes, COULEURS_OUVERTES):
                groupe.add(_geojson(ligne, {"color": couleur, "weight": 5}, f"frontière {nom}"))
        self.carte.add(groupe)
        self._calques.append(groupe)
        if recentrer:
            if domaine is not None:
                xmin, ymin, xmax, ymax = domaine.polygone.bounds
                (lo0, la0), (lo1, la1) = VERS_WGS84.transform(xmin, ymin), VERS_WGS84.transform(xmax, ymax)
                self.carte.fit_bounds([[la0, lo0], [la1, lo1]])
            else:
                self.carte.center = (lat, lon)
