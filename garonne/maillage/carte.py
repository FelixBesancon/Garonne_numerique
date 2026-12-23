"""
carte.py : carte interactive de la zone à mailler (notebook 2_maillage), avec ipyleaflet.

La carte montre le contour en eau de Gironde XL, la zone d'intérêt et les deux sections ouvertes (là où
le domaine sera coupé), puis, après « Valider la zone », le domaine et ses frontières ouvertes.

Deux façons de définir une zone (14/12/2026) :
- **faire glisser les repères** 🔴 Amont et 🔵 Aval aux deux bouts du tronçon étudié ;
- **tracer un rectangle** (outil carré, à gauche de la carte) autour du tronçon : les repères se placent
  aux deux bouts de la partie en eau du rectangle.
Le repère Aval est **toujours le plus près de la mer, en suivant le fleuve** : si on pose l'Amont plus en
aval que l'Aval, les deux repères s'échangent (distance_a_la_mer, méandres et bras compris).
La zone d'intérêt va d'un repère à l'autre ; la marge (formulaire) place les sections au-delà. Le reste
du temps, un clic ou un glisser sur la carte sert seulement à naviguer.

Fond de carte : plan OpenStreetMap ou photos aériennes IGN, au choix dans le bouton des couches en haut à
droite de la carte (qui permet aussi de masquer des couches). Les tuiles sont chargées par le navigateur,
pas par le serveur.
"""
from __future__ import annotations

import numpy as np
from pyproj import Transformer
from shapely.geometry import LineString, Polygon, box, mapping, Point
from shapely.ops import transform

VERS_WGS84 = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
VERS_L93 = Transformer.from_crs("EPSG:4326", "EPSG:2154", always_xy=True)
EMBOUCHURE = VERS_L93.transform(-1.07, 45.57)          # entre Royan et Le Verdon : « vers l'aval »
_WMTS_IGN = ("https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&LAYER={couche}"
             "&STYLE=normal&TILEMATRIXSET=PM&TILEMATRIX={{z}}&TILEROW={{y}}&TILECOL={{x}}&FORMAT={format}")
FONDS = {     # fonds de carte, au choix dans le bouton des couches (en haut à droite de la carte)
    "Plan (OpenStreetMap)": ("https://tile.openstreetmap.org/{z}/{x}/{y}.png", "© OpenStreetMap", 19),
    "Photos aériennes (IGN)": (_WMTS_IGN.format(couche="ORTHOIMAGERY.ORTHOPHOTOS", format="image/jpeg"),
                               "IGN Géoplateforme", 19),
}
COULEURS_OUVERTES = ("#c0392b", "#1f6fb2", "#2e8b57", "#8e44ad")
LONGUEUR_MIN_M = 100.0


def en_wgs84(geom):
    return transform(lambda x, y, z=None: VERS_WGS84.transform(x, y), geom)


def cap_depuis(depart_xy, arrivee_xy) -> float:
    """Cap (degrés depuis le nord Lambert) d'un point vers un autre, comme Zone.cap_aval_deg."""
    dx, dy = arrivee_xy[0] - depart_xy[0], arrivee_xy[1] - depart_xy[1]
    return float(np.degrees(np.arctan2(dx, dy)) % 360)


def zone_entre(amont_xy, aval_xy) -> dict:
    """Centre, cap et zone d'intérêt d'une zone qui va du repère amont au repère aval."""
    a, b = np.asarray(amont_xy, float), np.asarray(aval_xy, float)
    longueur = float(np.hypot(*(b - a)))
    c = (a + b) / 2
    return dict(centre_x=round(float(c[0]), 2), centre_y=round(float(c[1]), 2),
                cap_aval_deg=round(cap_depuis(a, b), 1), s_min=round(-longueur / 2), s_max=round(longueur / 2))


LONGUEUR_PUNAISE_M = 1500.0      # longueur de zone proposée autour du marqueur


def axe_du_fleuve(eau, x: float, y: float, rayon_m: float = 1000.0) -> np.ndarray:
    """La direction du fleuve autour d'un point : l'axe principal (le plus long) de l'eau dans un carré de
    2 × rayon_m centré sur le point (vecteur unitaire, Lambert-93)."""
    import shapely
    piece = eau.intersection(box(x - rayon_m, y - rayon_m, x + rayon_m, y + rayon_m))
    if piece.is_empty:
        raise ValueError("Pas d'eau autour du marqueur : le poser sur le fleuve.")
    gx, gy = np.meshgrid(np.linspace(x - rayon_m, x + rayon_m, 80), np.linspace(y - rayon_m, y + rayon_m, 80))
    dedans = shapely.contains_xy(piece, gx.ravel(), gy.ravel())
    pts = np.c_[gx.ravel()[dedans], gy.ravel()[dedans]]
    if len(pts) < 3:
        return np.array([1.0, 0.0])
    valeurs, vecteurs = np.linalg.eigh(np.cov((pts - pts.mean(axis=0)).T))
    u = vecteurs[:, int(np.argmax(valeurs))]
    return u / np.hypot(*u)


def axe_par_distance(eau, distance_mer, x: float, y: float, rayon_m: float) -> np.ndarray | None:
    """La direction du fleuve d'après la distance à la mer le long du fleuve : la pente de cette distance autour
    du point (plan ajusté sur les points en eau d'un disque). Suit le fleuve même là où l'estuaire est plus large
    que la zone, où l'axe de la surface en eau ne dit rien. None si le calcul n'est pas possible."""
    import shapely
    a = np.linspace(0, 2 * np.pi, 24, endpoint=False)
    r = np.repeat([rayon_m / 3, 2 * rayon_m / 3, rayon_m], len(a))
    px, py = x + r * np.tile(np.cos(a), 3), y + r * np.tile(np.sin(a), 3)
    dedans = shapely.contains_xy(eau, px, py)
    if dedans.sum() < 6:
        return None
    px, py = px[dedans], py[dedans]
    d = np.ravel(distance_mer(px, py)).astype(float)
    pente, *_ = np.linalg.lstsq(np.c_[px - x, py - y, np.ones_like(px)], d, rcond=None)
    g = pente[:2]
    return g / np.hypot(*g) if np.hypot(*g) > 0 else None


def reperes_autour(eau, x: float, y: float, longueur_m: float = LONGUEUR_PUNAISE_M,
                   distance_mer=None) -> tuple[tuple, tuple]:
    """Les repères (amont, aval) de part et d'autre d'un point posé sur le fleuve, le long du fleuve."""
    if not eau.contains(Point(x, y)):
        raise ValueError("Le marqueur n'est pas dans l'eau : le poser sur le fleuve.")
    u = axe_par_distance(eau, distance_mer, x, y, min(max(longueur_m / 2, 400.0), 1500.0)) \
        if distance_mer is not None else None
    if u is None:
        u = axe_du_fleuve(eau, x, y, min(max(longueur_m / 2, 400.0), 1000.0))
    demi = max(longueur_m, LONGUEUR_MIN_M) / 2
    return ordonner((x - u[0] * demi, y - u[1] * demi), (x + u[0] * demi, y + u[1] * demi), distance_mer)


def reperes_du_rectangle(eau, rectangle, distance_mer=None) -> tuple[tuple, tuple]:
    """Les deux bouts (amont, aval) de la partie en eau d'un rectangle (Lambert-93), l'aval du côté de
    l'embouchure. Axe : l'axe principal (le plus long) de la surface en eau du rectangle."""
    piece = eau.intersection(rectangle)
    if piece.is_empty or piece.area < 1.0:
        raise ValueError("Pas d'eau dans le rectangle : le tracer sur le fleuve.")
    import shapely
    xmin, ymin, xmax, ymax = piece.bounds
    gx, gy = np.meshgrid(np.linspace(xmin, xmax, 80), np.linspace(ymin, ymax, 80))
    dedans = shapely.contains_xy(piece, gx.ravel(), gy.ravel())
    pts = np.c_[gx.ravel()[dedans], gy.ravel()[dedans]]
    centre = pts.mean(axis=0) if len(pts) >= 3 else np.asarray(piece.centroid.coords[0])
    if len(pts) >= 3:                                   # axe principal de la surface en eau
        valeurs, vecteurs = np.linalg.eigh(np.cov((pts - centre).T))
        u = vecteurs[:, int(np.argmax(valeurs))]
    else:
        u = np.array([1.0, 0.0])
    u = u / np.hypot(*u)
    points = np.vstack([np.asarray(g.exterior.coords) for g in getattr(piece, "geoms", [piece])])
    t = (points - centre) @ u
    milieu = centre + u * (t.max() + t.min()) / 2
    demi = max((t.max() - t.min()) / 2, LONGUEUR_MIN_M / 2)
    a, b = tuple(milieu - u * demi), tuple(milieu + u * demi)
    return ordonner(a, b, distance_mer)


def ordonner(p, q, distance_mer=None) -> tuple[tuple, tuple]:
    """(amont, aval) : l'aval est le plus près de la mer en suivant le fleuve (distance_mer(x, y)), sinon
    le plus près de l'embouchure à vol d'oiseau."""
    if distance_mer is not None:
        dp, dq = (float(np.ravel(distance_mer(*pt))[0]) for pt in (p, q))
    else:
        dp, dq = (float(np.hypot(pt[0] - EMBOUCHURE[0], pt[1] - EMBOUCHURE[1])) for pt in (p, q))
    return (p, q) if dp >= dq else (q, p)


def _geojson(geom, style, nom):
    from ipyleaflet import GeoJSON
    return GeoJSON(data={"type": "Feature", "properties": {}, "geometry": mapping(en_wgs84(geom))},
                   style=style, name=nom)


def _latlon(x, y):
    lon, lat = VERS_WGS84.transform(x, y)
    return (lat, lon)


# La carte reste sur l'estuaire et ses abords (Gironde XL va de l'océan, au large du Verdon, à l'amont de Bordeaux)
LIMITES = [[44.3, -2.4], [46.2, 0.4]]       # [[sud, ouest], [nord, est]] en degrés
ZOOM_MIN = 9


def _rester_dans_la_region(changement):
    """ipyleaflet n'a pas de limites de déplacement : si le centre sort de la région, on l'y ramène."""
    (sud, ouest), (nord, est) = LIMITES
    lat, lon = changement["new"]
    ramene = (min(max(lat, sud), nord), min(max(lon, ouest), est))
    if ramene != (lat, lon):
        changement["owner"].center = ramene


# Vue de départ de la carte des zones : tout l'estuaire, de Royan à Bordeaux
CENTRE_DEPART = (45.28, -0.85)
ZOOM_DEPART = 9


def _carte(hauteur, zoom, centre=None):
    """Une carte ipyleaflet avec les deux fonds (plan, photos aériennes) et le bouton des couches."""
    import ipywidgets as w
    from ipyleaflet import LayersControl, Map, TileLayer
    # Tous les fonds restent « visible » : ipyleaflet rend transparente (opacité 0) une couche créée
    # invisible, même une fois choisie dans le bouton des couches. Le dernier ajouté passe devant :
    # on les ajoute à l'envers pour afficher le premier de FONDS (le plan) au départ.
    fonds = [TileLayer(url=url, attribution=attribution, max_zoom=zmax, name=nom, base=True)
             for nom, (url, attribution, zmax) in reversed(FONDS.items())]
    carte = Map(center=centre or _latlon(419487.0, 6440170.0), zoom=zoom, basemap=fonds[0], scroll_wheel_zoom=True,
                min_zoom=ZOOM_MIN, layout=w.Layout(height=hauteur, width="100%"))
    carte.observe(_rester_dans_la_region, names="center")
    for fond in fonds[1:]:
        carte.add(fond)
    carte.add(LayersControl(position="topright"))
    return carte


class CarteZone:
    """La carte, ses repères et ses calques. on_zone(dict) est appelé quand l'utilisateur déplace un
    repère ou trace un rectangle (clés de zone_entre)."""

    def __init__(self, eau, on_zone=None, hauteur="520px", distance_mer=None):
        import ipywidgets as w
        from ipyleaflet import AwesomeIcon, DrawControl, Marker
        self.eau, self.on_zone, self.distance_mer = eau, on_zone, distance_mer
        self.carte = _carte(hauteur, ZOOM_DEPART, CENTRE_DEPART)
        self.carte.add(_geojson(eau.simplify(30), {"color": "#555", "weight": 1, "fillColor": "#9cc3e6",
                                                    "fillOpacity": 0.25}, "Gironde XL (en eau)"))
        self._interne = False
        self.amont = Marker(location=_latlon(419000, 6440600), draggable=True, title="Amont", name="Repère amont",
                            icon=AwesomeIcon(name="arrow-up", marker_color="red", icon_color="white"))
        self.aval = Marker(location=_latlon(420000, 6439700), draggable=True, title="Aval", name="Repère aval",
                           icon=AwesomeIcon(name="arrow-down", marker_color="blue", icon_color="white"))
        for m in (self.amont, self.aval):
            m.observe(self._repere_deplace, names="location")
        self._reperes_visibles = False
        dessin = DrawControl(polyline={}, polygon={}, circlemarker={}, circle={}, marker={},
                             rectangle={"shapeOptions": {"color": "#f39c12", "weight": 2, "fillOpacity": 0.1}})
        dessin.on_draw(self._rectangle)
        self.dessin = dessin
        self.carte.add(dessin)
        # Le marqueur : un clic sur le fleuve le pose (ou le déplace), un clic sur lui le retire
        self.marqueur = Marker(location=(0, 0), draggable=True, title="Marqueur : cliquer dessus pour le retirer",
                               name="Marqueur", icon=AwesomeIcon(name="map-marker", marker_color="green",
                                                                 icon_color="white"))
        self.marqueur.on_click(lambda **_: self._retirer_marqueur())
        self._marqueur_visible = False
        self.carte.on_interaction(self._clic)
        self.autour = w.Button(description="Placer les repères autour du marqueur", icon="map-pin",
                               disabled=True, layout=w.Layout(width="320px"),
                               tooltip="Repères Amont et Aval de part et d'autre du marqueur, le long du fleuve")
        self.autour.on_click(self._autour)
        self.message = w.HTML("<i>Cliquer sur le fleuve pour poser un marqueur.</i>")
        self._calques = []
        self.widget = w.VBox([w.HBox([self.autour, self.message], layout=w.Layout(align_items="center")),
                              self.carte])

    # ---------------------------------------------------------------- repères et rectangle
    def _xy(self, marker):
        lat, lon = marker.location
        return VERS_L93.transform(lon, lat)

    def _signaler(self):
        if self.on_zone:
            self.on_zone(zone_entre(self._xy(self.amont), self._xy(self.aval)))

    def _repere_deplace(self, _changement):
        if self._interne:
            return
        if np.hypot(*np.subtract(self._xy(self.aval), self._xy(self.amont))) < LONGUEUR_MIN_M:
            self.message.value = "<i>Repères trop proches : les écarter d'au moins 100 m.</i>"
            return
        a, b = self._xy(self.amont), self._xy(self.aval)
        amont, aval = ordonner(a, b, self.distance_mer)
        if amont != a:                                  # l'Amont était plus en aval : on échange
            self._placer_reperes(amont, aval)
            self.message.value = ("<i>Repères échangés : l'Aval est toujours le plus près de la mer, "
                                  "en suivant le fleuve.</i>")
        else:
            self.message.value = ""
        self._signaler()

    def _placer_reperes(self, amont_xy, aval_xy):
        self._interne = True
        self.amont.location, self.aval.location = _latlon(*amont_xy), _latlon(*aval_xy)
        self._interne = False
        if not self._reperes_visibles:
            self.carte.add(self.amont)
            self.carte.add(self.aval)
            self._reperes_visibles = True

    def _cacher_reperes(self):
        if self._reperes_visibles:
            self.carte.remove(self.amont)
            self.carte.remove(self.aval)
            self._reperes_visibles = False

    def _rectangle(self, _controle, action, geo_json):
        if action != "created":
            return
        coords = np.asarray(geo_json["geometry"]["coordinates"][0])
        x, y = VERS_L93.transform(coords[:, 0], coords[:, 1])
        self.dessin.clear()
        try:
            amont, aval = reperes_du_rectangle(self.eau, box(min(x), min(y), max(x), max(y)), self.distance_mer)
        except ValueError as erreur:
            self.message.value = f"<i>{erreur}</i>"
            return
        self.message.value = ""
        self._placer_reperes(amont, aval)
        self._signaler()

    # ---------------------------------------------------------------- marqueur
    def _clic(self, **evenement):
        if evenement.get("type") != "click":
            return
        lat, lon = evenement["coordinates"]
        x, y = VERS_L93.transform(lon, lat)
        if not self.eau.contains(Point(x, y)):
            self.message.value = "<i>Hors de l'eau : cliquer sur le fleuve pour poser le marqueur.</i>"
            return
        self.marqueur.location = (lat, lon)
        if not self._marqueur_visible:
            self.carte.add(self.marqueur)
            self._marqueur_visible = True
        self.autour.disabled = False
        self.message.value = "<i>Marqueur posé (un clic dessus le retire).</i>"

    def _retirer_marqueur(self):
        if self._marqueur_visible:
            self.carte.remove(self.marqueur)
            self._marqueur_visible = False
        self.autour.disabled = True
        self.message.value = "<i>Cliquer sur le fleuve pour poser un marqueur.</i>"

    def _autour(self, _=None):
        lat, lon = self.marqueur.location
        x, y = VERS_L93.transform(lon, lat)
        a, b = self._xy(self.amont), self._xy(self.aval)
        longueur = float(np.hypot(*np.subtract(b, a))) if self._reperes_visibles else LONGUEUR_PUNAISE_M
        longueur = min(max(longueur, 600.0), 4000.0)
        try:
            amont, aval = reperes_autour(self.eau, x, y, longueur, self.distance_mer)
        except ValueError as erreur:
            self.message.value = f"<i>{erreur}</i>"
            return
        self._placer_reperes(amont, aval)
        self._retirer_marqueur()
        self.carte.center = (lat, lon)              # la vue reste centrée sur le marqueur, au même zoom
        self.message.value = f"<i>Repères placés de part et d'autre du marqueur ({longueur:.0f} m).</i>"
        self._signaler()

    # ---------------------------------------------------------------- dessin
    def _apercu_zone(self, zone):
        """La zone d'intérêt et les deux sections ouvertes, sur toute la largeur du fleuve (comme le domaine qui
        sera découpé), avant « Valider la zone ». À défaut, une bande de 3 km et des traits de 5 km."""
        try:
            from garonne.maillage import domaines
            domaine = domaines.decouper(zone, self.eau)
            interet = domaine.polygone.intersection(zone.bande(zone.s_min, zone.s_max))
            return interet, [domaine.section_amont, domaine.section_aval]
        except (ValueError, Exception):
            x, y = zone.vers_xy([zone.s_min, zone.s_max, zone.s_max, zone.s_min], [-1500, -1500, 1500, 1500])
            sections = []
            for s in (zone.s_amont, zone.s_aval):
                xs, ys = zone.vers_xy([s, s], [-2500, 2500])
                sections.append(LineString(np.c_[xs, ys]))
            return Polygon(np.c_[x, y]).intersection(self.eau), sections

    def dessiner(self, zone, domaine=None, recentrer: bool = False):
        """Repères, zone d'intérêt et sections d'une zone ; domaine et frontières ouvertes s'ils sont donnés."""
        from ipyleaflet import LayerGroup
        for calque in self._calques:
            self.carte.remove(calque)
        self._calques = []
        groupe = LayerGroup(name="Zone")
        complet = getattr(zone, "complet", False)
        if complet:
            self._cacher_reperes()
        else:
            xr, yr = zone.vers_xy([zone.s_min, zone.s_max], [0, 0])
            self._placer_reperes((xr[0], yr[0]), (xr[1], yr[1]))
            interet, sections = self._apercu_zone(zone)
            groupe.add(_geojson(interet, {"color": "#f39c12", "weight": 1, "fillColor": "#f39c12",
                                          "fillOpacity": 0.2}, "zone d'intérêt"))
            for ligne, couleur in zip(sections, COULEURS_OUVERTES):
                groupe.add(_geojson(ligne, {"color": couleur, "weight": 3, "dashArray": "6 6"}, "section"))
        if domaine is not None:
            groupe.add(_geojson(domaine.polygone.simplify(5), {"color": "#000", "weight": 2, "fillOpacity": 0.05},
                                "domaine"))
            for (nom, ligne), couleur in zip(domaine.ouvertes, COULEURS_OUVERTES):
                groupe.add(_geojson(ligne, {"color": couleur, "weight": 5}, f"frontière {nom}"))
        self.carte.add(groupe)
        self._calques.append(groupe)
        if recentrer:
            if domaine is not None:
                xmin, ymin, xmax, ymax = domaine.polygone.bounds
            elif complet:
                xmin, ymin, xmax, ymax = self.eau.bounds
            else:
                x, y = zone.vers_xy([zone.s_amont, zone.s_aval], [0, 0])
                xmin, xmax, ymin, ymax = min(x) - 500, max(x) + 500, min(y) - 500, max(y) + 500
            (la0, lo0), (la1, lo1) = _latlon(xmin, ymin), _latlon(xmax, ymax)
            self.carte.fit_bounds([[la0, lo0], [la1, lo1]])


class CarteApercu:
    """Petite carte du domaine pour l'aperçu local du notebook 2 : un carré qu'on déplace (en faisant glisser son
    centre) et dont on règle la taille avec un curseur vertical (tout en haut : toute la zone, dans la limite de
    cote_max). on_change(centre_xy, cote_m) est appelé après chaque déplacement ou changement de taille."""

    def __init__(self, on_change=None, hauteur="320px", cote_max=5000.0):
        import ipywidgets as w
        from ipyleaflet import AwesomeIcon, Marker
        self.on_change, self.cote_max = on_change, cote_max
        self.carte = _carte(hauteur, 13)
        self.centre = Marker(location=(0, 0), draggable=True, title="Faire glisser pour déplacer le carré",
                             icon=AwesomeIcon(name="arrows", marker_color="green", icon_color="white"))
        self.centre.observe(self._deplace, names="location")
        self.taille = w.IntSlider(value=600, min=200, max=int(cote_max), step=100, orientation="vertical",
                                  continuous_update=False, readout=True, layout=w.Layout(height=hauteur))
        self.taille.observe(self._deplace, names="value")
        self.legende = w.HTML()
        self._calques, self._interne, self.domaine = [], False, None
        self.vide = w.HTML("<i style='color:#777'>Valider d'abord la zone (①) : la petite carte et l'aperçu "
                           "apparaîtront ici.</i>")
        self.contenu = w.VBox([self.legende, w.HBox([
            w.Box([self.carte], layout=w.Layout(width="420px")),
            w.VBox([w.HTML("<small>taille</small>"), self.taille], layout=w.Layout(align_items="center"))])],
            layout=w.Layout(display="none"))
        self.widget = w.VBox([self.vide, self.contenu])

    @property
    def centre_xy(self) -> tuple[float, float]:
        lat, lon = self.centre.location
        return VERS_L93.transform(lon, lat)

    @property
    def cote(self) -> float:
        return float(self.taille.value)

    def montrer(self, polygone, centre_xy):
        """Affiche le domaine et place le carré au milieu de la zone (centre_xy). Le curseur va jusqu'à la taille
        de toute la zone, dans la limite de cote_max."""
        self.domaine = polygone
        xmin, ymin, xmax, ymax = polygone.bounds
        etendue = max(xmax - xmin, ymax - ymin)
        maximum = int(min(etendue, self.cote_max) // 100 * 100) or 200
        self._interne = True
        self.taille.max = max(maximum, 300)
        self.taille.value = min(self.taille.value, self.taille.max)
        self.centre.location = _latlon(*centre_xy)
        self._interne = False
        self.legende.value = ("<small>Faire glisser le repère vert pour déplacer le carré ; le curseur règle sa "
                              f"taille (tout en haut : {'toute la zone' if etendue <= self.cote_max else f'{self.taille.max} m, limite de l’aperçu'}).</small>")
        if self.centre not in self.carte.layers:
            self.carte.add(self.centre)
        self.vide.layout.display, self.contenu.layout.display = "none", "flex"
        (la0, lo0), (la1, lo1) = _latlon(xmin, ymin), _latlon(xmax, ymax)
        self.carte.fit_bounds([[la0, lo0], [la1, lo1]])
        self._dessiner()

    def cacher(self):
        self.domaine = None
        self.vide.layout.display, self.contenu.layout.display = "flex", "none"

    def _dessiner(self):
        for calque in self._calques:
            self.carte.remove(calque)
        self._calques = []
        if self.domaine is None:
            return
        x, y = self.centre_xy
        h = self.cote / 2
        for geometrie, style, nom in ((self.domaine.simplify(5), {"color": "#000", "weight": 1, "fillColor": "#9cc3e6",
                                                                  "fillOpacity": 0.35}, "domaine"),
                                      (box(x - h, y - h, x + h, y + h), {"color": "#2e7d5b", "weight": 3,
                                                                         "fillOpacity": 0.08}, "carré d'aperçu")):
            calque = _geojson(geometrie, style, nom)
            self.carte.add(calque)
            self._calques.append(calque)

    def _deplace(self, _changement=None):
        if self._interne or self.domaine is None:
            return
        self._dessiner()
        if self.on_change:
            self.on_change(self.centre_xy, self.cote)


class CarteMaregraphes:
    """Carte du notebook 3 : domaine du maillage choisi, ses frontières ouvertes, et les marégraphes du
    SHOM (celui qui sert au recalage en rouge). Le nom s'affiche au survol ; un clic choisit le
    marégraphe (on_choix(nom))."""

    def __init__(self, maregraphes: dict, on_choix=None, hauteur="560px"):
        self.maregraphes, self.on_choix = maregraphes, on_choix
        self.carte = _carte(hauteur, 10)
        self._calques = []
        self.widget = self.carte

    @staticmethod
    def _rond(rouge: bool):
        from ipyleaflet import DivIcon
        taille = 18 if rouge else 14
        couleur, fond = ("#c0392b", "#c0392b") if rouge else ("#1f6fb2", "#ffffff")
        # le style retire le carré blanc que Leaflet met par défaut autour des icônes HTML
        return DivIcon(html=f"<style>.leaflet-div-icon:has(> .gn-rond){{background:none;border:none}}</style>"
                            f"<div class='gn-rond' style='width:{taille - 4}px;height:{taille - 4}px;border-radius:50%;"
                            f"border:2px solid {couleur};background:{fond};cursor:pointer'></div>",
                       icon_size=[taille, taille], icon_anchor=[taille // 2, taille // 2])

    def dessiner(self, geojson_domaine: dict | None, choisi: str | None, recentrer: bool = True):
        """geojson_domaine : le domaine.geojson d'un maillage exporté (Lambert-93)."""
        from ipyleaflet import LayerGroup, Marker
        from shapely.geometry import shape
        for calque in self._calques:
            self.carte.remove(calque)
        self._calques = []
        domaine = LayerGroup(name="Maillage")
        bornes = None
        couleurs = iter(COULEURS_OUVERTES)
        for f in (geojson_domaine or {}).get("features", []):
            geom, nom = shape(f["geometry"]), f["properties"].get("nom", "")
            if nom == "domaine":
                domaine.add(_geojson(geom.simplify(5), {"color": "#000", "weight": 2, "fillOpacity": 0.1}, nom))
                bornes = geom.bounds
            elif nom.startswith("section"):
                domaine.add(_geojson(geom, {"color": next(couleurs, "#555"), "weight": 5}, nom))
        points = LayerGroup(name="Marégraphes du SHOM")
        for nom, m in self.maregraphes.items():
            rouge = nom == choisi
            point = Marker(location=_latlon(*m["xy"]), icon=self._rond(rouge), draggable=False,
                           title=nom + (" (recalage)" if rouge else ""), name=nom)   # title : bulle au survol
            if self.on_choix:
                point.on_click(lambda nom=nom, **_: self.on_choix(nom))
            points.add(point)
        for groupe in (domaine, points):
            self.carte.add(groupe)
            self._calques.append(groupe)
        if recentrer and bornes is not None:
            xmin, ymin, xmax, ymax = bornes
            if choisi in self.maregraphes:          # le domaine et le marégraphe dans la vue
                mx, my = self.maregraphes[choisi]["xy"]
                xmin, xmax, ymin, ymax = min(xmin, mx), max(xmax, mx), min(ymin, my), max(ymax, my)
            (la0, lo0), (la1, lo1) = _latlon(xmin - 1000, ymin - 1000), _latlon(xmax + 1000, ymax + 1000)
            self.carte.fit_bounds([[la0, lo0], [la1, lo1]])
