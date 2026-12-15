"""Lecture et écriture des fichiers Sélafin (format SERAFIN / SERAFIND de TELEMAC), sans dépendance.

Structure d'un fichier (enregistrements Fortran big-endian) :
titre (80 c.), nombre de variables, noms et unités, IPARAM (10 entiers), date si IPARAM(10) = 1,
NELEM / NPOIN / NDP / 1, IKLE, IPOBO, X, Y, puis pour chaque pas de temps : le temps et les variables.

IPARAM(3) et IPARAM(4) donnent l'origine des coordonnées (x = X lu + IPARAM(3)),
IPARAM(7) le nombre de plans d'un fichier 3D.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

_E = ">"


def _lire_enreg(f) -> bytes:
    (n,) = struct.unpack(_E + "i", f.read(4))
    donnees = f.read(n)
    f.read(4)
    return donnees


def _enreg(octets: bytes) -> bytes:
    return struct.pack(_E + "i", len(octets)) + octets + struct.pack(_E + "i", len(octets))


@dataclass
class Selafin:
    """Fichier Sélafin ouvert en lecture. Les valeurs des variables sont lues à la demande."""

    chemin: Path
    titre: str
    variables: list[str]
    unites: list[str]
    iparam: list[int]
    date_origine: datetime | None
    nelem: int
    npoin: int
    ndp: int
    ikle: np.ndarray          # (nelem, ndp), indices à partir de 0
    ipobo: np.ndarray
    x: np.ndarray
    y: np.ndarray
    temps: np.ndarray         # secondes depuis la date d'origine
    double: bool
    _debut_donnees: int
    _taille_pas: int

    @classmethod
    def ouvrir(cls, chemin) -> "Selafin":
        chemin = Path(chemin)
        with open(chemin, "rb") as f:
            titre = _lire_enreg(f).decode("latin-1")
            nbv1, nbv2 = struct.unpack(_E + "2i", _lire_enreg(f))
            noms, unites = [], []
            for _ in range(nbv1 + nbv2):
                t = _lire_enreg(f).decode("latin-1")
                noms.append(t[:16].strip())
                unites.append(t[16:].strip())
            iparam = list(struct.unpack(_E + "10i", _lire_enreg(f)))
            date = None
            if iparam[9] == 1:
                a, mo, j, h, mi, s = struct.unpack(_E + "6i", _lire_enreg(f))
                if a > 0:
                    date = datetime(a, mo, j, h, mi, s, tzinfo=timezone.utc)
            nelem, npoin, ndp, _ = struct.unpack(_E + "4i", _lire_enreg(f))
            ikle = np.frombuffer(_lire_enreg(f), _E + "i4").reshape(nelem, ndp).astype(np.int64) - 1
            ipobo = np.frombuffer(_lire_enreg(f), _E + "i4").astype(np.int64)
            brut_x = _lire_enreg(f)
            double = len(brut_x) == 8 * npoin
            dt = np.dtype(_E + ("f8" if double else "f4"))
            x = np.frombuffer(brut_x, dt).astype(float) + iparam[2]
            y = np.frombuffer(_lire_enreg(f), dt).astype(float) + iparam[3]
            debut = f.tell()
            taille_pas = (4 + dt.itemsize + 4) + (nbv1 + nbv2) * (4 + npoin * dt.itemsize + 4)
            taille = chemin.stat().st_size
            nb_pas = (taille - debut) // taille_pas
            temps = []
            for k in range(nb_pas):
                f.seek(debut + k * taille_pas + 4)
                temps.append(struct.unpack(_E + ("d" if double else "f"), f.read(dt.itemsize))[0])
        return cls(chemin, titre.strip(), noms, unites, iparam, date, nelem, npoin, ndp, ikle, ipobo, x, y,
                   np.array(temps, dtype=float), double, debut, taille_pas)

    # ---------------------------------------------------------------- propriétés
    @property
    def nplan(self) -> int:
        return max(1, self.iparam[6])

    @property
    def npoin2(self) -> int:
        return self.npoin // self.nplan

    @property
    def dates(self) -> list[datetime] | None:
        if self.date_origine is None:
            return None
        return [self.date_origine + timedelta(seconds=float(t)) for t in self.temps]

    def triangles_2d(self) -> np.ndarray:
        """Triangles du maillage horizontal (plan du bas pour un fichier 3D)."""
        ik = self.ikle[:, :3]
        return ik[(ik < self.npoin2).all(axis=1)]

    def indice(self, nom: str) -> int:
        noms = [v.upper() for v in self.variables]
        if nom.upper() not in noms:
            raise KeyError(f"Variable {nom!r} absente de {self.chemin.name} : {self.variables}")
        return noms.index(nom.upper())

    def lire(self, nom: str, pas: int) -> np.ndarray:
        """Valeurs d'une variable à un pas de temps (tous les points, tous les plans)."""
        dt = np.dtype(_E + ("f8" if self.double else "f4"))
        iv = self.indice(nom)
        with open(self.chemin, "rb") as f:
            f.seek(self._debut_donnees + pas * self._taille_pas + (4 + dt.itemsize + 4)
                   + iv * (4 + self.npoin * dt.itemsize + 4) + 4)
            return np.frombuffer(f.read(self.npoin * dt.itemsize), dt).astype(float)


def ascii_telemac(texte: str) -> str:
    """Texte sans accents ni caractère hors ASCII : TELEMAC affiche les titres des fichiers qu'il lit, et son
    script Python (process.py, print_twice) les décode en UTF-8 ; un « è » écrit en latin-1 (octet 0xE8) le fait
    planter (UnicodeDecodeError), et le calcul s'arrête."""
    import unicodedata
    sans = unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode("ascii")
    return "".join(c if 32 <= ord(c) < 127 else " " for c in sans)


def rendre_ascii(chemin) -> bool:
    """Réécrit sur place, sans rien changer d'autre, le titre et les noms de variables d'un fichier Sélafin en
    ASCII (même longueur). Pour les fichiers déjà écrits avec des accents. Renvoie True s'il a fallu changer."""
    chemin = Path(chemin)
    change = False
    with open(chemin, "r+b") as f:
        def corriger(position, longueur):
            nonlocal change
            f.seek(position)
            brut = f.read(longueur)
            propre = ascii_telemac(brut.decode("latin-1")).ljust(longueur)[:longueur].encode("ascii")
            if propre != brut:
                f.seek(position)
                f.write(propre)
                change = True
        corriger(4, 72)                                       # titre (les 8 derniers caractères : SERAFIN)
        f.seek(4 + 80 + 4)
        nbv = int(np.frombuffer(f.read(4 + 8 + 4)[4:8], _E + "i4")[0])
        position = 4 + 80 + 4 + 4 + 8 + 4
        for _ in range(nbv):
            corriger(position + 4, 32)
            position += 4 + 32 + 4
    return change


def ecrire(chemin, x, y, ikle, variables, temps, valeurs, *, titre: str = "Garonne numerique",
           date_origine: datetime | None = None, nplan: int = 1, ipobo=None, double: bool = False,
           origine: tuple[int, int] | None = None) -> Path:
    """Écrit un fichier Sélafin.

    ikle      : (nelem, ndp) indices à partir de 0
    variables : liste de (nom, unité)
    valeurs   : liste (un élément par pas de temps) de listes de tableaux (un par variable),
                ou fonction valeurs(pas) renvoyant cette liste pour un pas
    origine   : origine des coordonnées écrite dans IPARAM(3:4) ; par défaut, partie entière du
                minimum des coordonnées en simple précision (conserve la précision en Lambert-93)
    """
    chemin = Path(chemin)
    x, y = np.asarray(x, float), np.asarray(y, float)
    ikle = np.asarray(ikle, np.int64)
    npoin, (nelem, ndp) = len(x), ikle.shape
    if origine is None:
        origine = (0, 0) if double else (int(np.floor(x.min())), int(np.floor(y.min())))
    ipobo = np.zeros(npoin, np.int64) if ipobo is None else np.asarray(ipobo, np.int64)
    dt = _E + ("f8" if double else "f4")
    ints = lambda a: _enreg(np.asarray(a, _E + "i4").tobytes())
    reels = lambda a: _enreg(np.asarray(a, dt).tobytes())
    titre = ascii_telemac(titre)
    entete = _enreg(f"{titre[:72]:<72}{'SERAFIND' if double else 'SERAFIN '}".encode("ascii"))
    entete += ints([len(variables), 0])
    for nom, unite in variables:
        entete += _enreg(f"{ascii_telemac(nom)[:16]:<16}{ascii_telemac(unite)[:16]:<16}".encode("ascii"))
    iparam = [1, 0, origine[0], origine[1], 0, 0, nplan if nplan > 1 else 0, 0, 0, 1 if date_origine else 0]
    entete += ints(iparam)
    if date_origine:
        d = date_origine
        entete += ints([d.year, d.month, d.day, d.hour, d.minute, d.second])
    entete += ints([nelem, npoin, ndp, 1]) + ints(ikle.ravel() + 1) + ints(ipobo)
    entete += reels(x - origine[0]) + reels(y - origine[1])
    with open(chemin, "wb") as f:
        f.write(entete)
        for k, t in enumerate(temps):
            pas = valeurs(k) if callable(valeurs) else valeurs[k]
            f.write(reels([t]))
            for v in pas:
                v = np.asarray(v, float)
                if v.shape != (npoin,):
                    raise ValueError(f"Pas {k} : {v.shape} au lieu de ({npoin},)")
                f.write(reels(v))
    return chemin
