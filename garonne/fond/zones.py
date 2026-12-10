"""
zones.py – Reconnaître une zone, quelle que soit la façon dont elle est écrite.

S'appuie sur le référentiel referentiels/zones.json (voir referentiels/README.md) :
chaque zone y a un identifiant unique (zone_projet) et ses différentes écritures.

    identifier_zone("St-Estèphe")        -> ("chenal", "saint_estephe", "referentiel")
    identifier_zone("Bassin_a_Flot_N1")  -> ("souilles", "baf1", "referentiel")
    identifier_zone("P999")              -> ("souilles", "p999", "regle")        # pas encore dans le référentiel
    identifier_zone("n'importe quoi")    -> (None, None, None)                   # inconnue

Si une zone n'est pas dans le référentiel, une règle de secours prend le relais
(passes connues du chenal, puis motif de souille), et la source « regle » permet de la signaler.
"""

import json
import re
from functools import lru_cache

from garonne.fond import config
from garonne.fond.models import SeuilChenal, normaliser_texte

FICHIER_ZONES = config.DOSSIER_REFERENTIELS / "zones.json"

# Règle de secours pour les souilles : numéro de poste (P + 3 chiffres) ou ouvrage portuaire.
# Correction du 10/12/2026 : le numéro de poste est reconnu quel que soit le séparateur qui le précède
# (« quai P501 », « Quai-P501 », « _P501 »), et plus seulement en début de texte ou après « _ ».
_MOTIF_POSTE = re.compile(r"(?<![A-Za-z0-9])P(\d{3})(?!\d)", re.IGNORECASE)
_MOTIF_SOUILLE = re.compile(r"(?<![A-Za-z0-9])P\d{3}(?!\d)|slipway|bassin|forme", re.IGNORECASE)


@lru_cache(maxsize=1)
def _index() -> dict[str, tuple[str, str]]:
    """Toutes les écritures connues (normalisées) -> (famille, zone_projet). Lu une seule fois."""
    zones = json.loads(FICHIER_ZONES.read_text(encoding="utf-8"))["zones"]
    index = {}
    for zone in zones:
        for nom in [zone["vigie"], zone["zone_projet"], *zone.get("autres_noms", [])]:
            index[normaliser_texte(nom)] = (zone["famille"], zone["zone_projet"])
    return index


def recharger() -> None:
    """À appeler après avoir modifié zones.json sans redémarrer le kernel."""
    _index.cache_clear()


def identifier_zone(texte: str) -> tuple[str | None, str | None, str | None]:
    """Renvoie (famille, zone_projet, comment) – comment = "referentiel", "regle" ou None si inconnue."""
    trouve = _index().get(normaliser_texte(texte))
    if trouve:
        return (*trouve, "referentiel")
    passe = SeuilChenal.depuis_texte(texte)
    if passe is not None:
        return "chenal", passe.value, "regle"
    poste = _MOTIF_POSTE.search(texte)
    if poste:
        # Un numéro de poste déjà connu du référentiel (« quai P501 » -> p501) : on rattache le levé à
        # cette souille, en le signalant (« regle ») pour qu'on ajoute cette écriture à zones.json.
        connu = _index().get(f"p{poste.group(1)}")
        if connu and connu[0] == "souilles":
            return (*connu, "regle")
    if _MOTIF_SOUILLE.search(texte):
        return "souilles", normaliser_texte(texte), "regle"
    return None, None, None
