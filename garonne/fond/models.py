"""
models.py – Le vocabulaire du projet bathymétrie.

Définit les objets manipulés partout dans la chaîne :
- SeuilChenal : la liste officielle des passes du chenal (et leurs alias)
- Point       : un sondage (x, y en Lambert 93, z = profondeur en mètres)
- DateRange   : une période de mesure (début → fin)
- Zone        : où a été fait un levé (feuille de généraux, passe du chenal ou souille)
- DataFile    : un levé complet = des points + une zone + une date + une source

Aucune lecture ni écriture de fichier ici : ce module ne fait que décrire les données.
"""

import re
import unicodedata
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from enum import StrEnum, auto


def normaliser_texte(texte: str) -> str:
    """Met un nom au format du projet : minuscules, sans accents, mots séparés par '_'.

    Exemples : "Île Verte - Île du Nord" -> "ile_verte_ile_du_nord"
               "Bec aval / Pétroliers"   -> "bec_aval_petroliers"
    """
    sans_accents = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", sans_accents.lower()).strip("_")


class SeuilChenal(StrEnum):
    """Les passes (seuils) du chenal de navigation.

    La VALEUR (à droite du '=') est le nom officiel, utilisé dans la base.
    Plusieurs membres peuvent avoir la même valeur : ce sont des ALIAS
    (ex. CAILLOU et PACHAN désignent tous deux 'caillou_pachan').
    auto() = la valeur est le nom du membre en minuscules.

    Pour retrouver une passe à partir d'un texte quelconque : SeuilChenal.depuis_texte(...)
    """

    BACALAN = "bacalan"
    BACALAN_PASSE = "bacalan"
    BACALAN_EVITAGE = "bacalan"

    BASSENS = "bassens"
    BASSENS_AMONT = "bassens"
    BASSENS_AVAL = "bassens"

    GRATTEQUINA = auto()

    CAILLOU_PACHAN = "caillou_pachan"
    CAILLOU = "caillou_pachan"
    PACHAN = "caillou_pachan"

    BELLERIVE = auto()
    BEC_AMONT = auto()

    BEC_AVAL_PETROLIERS = "bec_aval_petroliers"
    BEC_AVAL = "bec_aval_petroliers"
    PETROLIERS = "bec_aval_petroliers"

    ILE_VERTE_ILE_DU_NORD = "ile_verte_ile_du_nord"
    ILE_DU_NORD = "ile_verte_ile_du_nord"
    ILE_VERTE = "ile_verte_ile_du_nord"

    PLASSAC_ROQUE_DE_THAU = "plassac_roque_de_thau"
    PLASSAC = "plassac_roque_de_thau"
    ROQUE_DE_THAU = "plassac_roque_de_thau"

    CUSSAC = auto()
    BEYCHEVELLE = auto()

    SAINT_JULIEN = "saint_julien"
    ST_JULIEN = "saint_julien"

    PAUILLAC = auto()
    TROMPELOUP = auto()

    SAINT_ESTEPHE = "saint_estephe"
    ST_ESTEPHE = "saint_estephe"

    LA_MARECHALE = auto()
    LAMENA = auto()
    BY = auto()
    GOULEE = auto()
    RICHARD = auto()
    CHAMBRETTE = auto()

    ACCES_805_806 = "acces_805_806"
    A805_806 = "acces_805_806"
    EVITAGE_805_806 = "acces_805_806"

    PONTAILLAC = auto()
    PASSE_OUEST = auto()

    @classmethod
    def depuis_texte(cls, texte: str) -> "SeuilChenal | None":
        """Retrouve une passe à partir d'un nom écrit librement.

        Accepte les accents, majuscules, espaces et alias :
        "Goulée", "St Julien", "Île Verte" -> la passe correspondante.
        Renvoie None si le texte ne correspond à aucune passe connue.
        """
        cle = normaliser_texte(texte)
        if cle.upper() in cls.__members__:   # par nom de membre (alias compris)
            return cls[cle.upper()]
        try:                                  # par valeur officielle
            return cls(cle)
        except ValueError:
            return None


@dataclass
class Point:
    """Un sondage bathymétrique.

    x, y : coordonnées en Lambert 93 (EPSG:2154), en mètres
    z    : profondeur en mètres (positive vers le bas)
    """
    x: float
    y: float
    z: float


@dataclass
class DateRange:
    """Une période de mesure, quand un levé s'étale sur plusieurs jours."""
    start: date
    end: date


@dataclass
class Zone(ABC):
    """Classe de base : l'endroit où a été réalisé un levé.

    Toute zone doit fournir :
    - name : son identifiant dans la base (ex. 'GXF03', 'bacalan', 'P501')
    - type : sa famille, qui est aussi le nom du dossier ('generaux', 'chenal', 'souilles')
    """

    @property
    @abstractmethod
    def name(self) -> str: ...

    @property
    @abstractmethod
    def type(self) -> str: ...


@dataclass
class ZoneFeuilleGeneraux(Zone):
    """Une feuille des levés généraux, numérotée de 0 à 12 (GXF00 à GXF12)."""
    numero: int

    def __post_init__(self):
        if not 0 <= self.numero <= 12:
            raise ValueError(f"Numéro de feuille de généraux invalide : {self.numero} (attendu : 0 à 12)")

    @property
    def name(self) -> str:
        return f"GXF{self.numero:02d}"

    @property
    def type(self) -> str:
        return "generaux"


@dataclass
class ZoneChenal(Zone):
    """Une passe du chenal (voir SeuilChenal)."""
    nom: SeuilChenal

    @property
    def name(self) -> str:
        return self.nom.value

    @property
    def type(self) -> str:
        return "chenal"


@dataclass
class ZoneSouille(Zone):
    """Une souille ou un poste à quai (ex. 'P501')."""
    nom: str

    @property
    def name(self) -> str:
        return self.nom

    @property
    def type(self) -> str:
        return "souilles"


@dataclass
class DataFile:
    """Un levé complet, prêt à être rangé dans la base.

    points : les sondages du levé
    zone   : où il a été fait
    date   : un jour (date) ou une période (DateRange)
    source : d'où il vient (nom du fichier d'origine), pour la traçabilité
    """
    points: list[Point]
    zone: Zone
    date: date | DateRange
    source: str
