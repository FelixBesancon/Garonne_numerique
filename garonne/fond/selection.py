"""
selection.py – Pour une date cible, choisir le bon levé de chaque zone.

Reprend la logique du notebook 01_selecteur_date de l'ancien projet.

Trois modes de sélection :
- STRICT_ANTE : le levé le plus récent AVANT ou À la date cible. Jamais de levé « du futur ».
                → navigation, dragage : on n'utilise pas une mesure qui n'existait pas encore.
- PROCHE      : le levé le plus proche de la date, avant OU après (alerte s'il est après).
                → maximiser la couverture quand les données sont rares.
- ANTE_DEFAUT : antérieur si possible, sinon le premier postérieur (avec alerte).
                → compromis entre les deux.

Statut de chaque zone :
- OK     : levé retenu, antérieur ou égal à la date cible
- ALERTE : levé retenu, mais postérieur à la date cible
- ABSENT : aucun levé utilisable pour cette zone avec ce mode
"""

from datetime import date

import pandas as pd

from garonne.fond import config

MODES = ("STRICT_ANTE", "PROCHE", "ANTE_DEFAUT")

OK, ALERTE, ABSENT = "OK", "ALERTE", "ABSENT"


def choisir_leve(leves_zone: pd.DataFrame, mode: str) -> tuple[pd.Series | None, str]:
    """Choisit un levé parmi ceux d'UNE zone. Renvoie (levé retenu ou None, statut).

    leves_zone doit contenir la colonne ecart_jours (date du levé - date cible) :
    négatif ou nul = antérieur, positif = postérieur.
    """
    anterieurs = leves_zone[leves_zone["ecart_jours"] <= 0]
    posterieurs = leves_zone[leves_zone["ecart_jours"] > 0]

    if mode == "STRICT_ANTE":
        if anterieurs.empty:
            return None, ABSENT
        return anterieurs.loc[anterieurs["ecart_jours"].idxmax()], OK

    if mode == "PROCHE":
        leve = leves_zone.loc[leves_zone["ecart_jours"].abs().idxmin()]
        return leve, (OK if leve["ecart_jours"] <= 0 else ALERTE)

    if mode == "ANTE_DEFAUT":
        if not anterieurs.empty:
            return anterieurs.loc[anterieurs["ecart_jours"].idxmax()], OK
        return posterieurs.loc[posterieurs["ecart_jours"].idxmin()], ALERTE

    raise ValueError(f"Mode inconnu : {mode!r}. Modes possibles : {MODES}")


def selectionner(
    catalogue: pd.DataFrame,
    date_cible: date | str,
    mode: str = "STRICT_ANTE",
    familles: tuple[str, ...] = config.FAMILLES,
) -> pd.DataFrame:
    """La sélection : une ligne par zone, avec le levé retenu et son statut.

    catalogue  : le résultat de catalogue.construire_catalogue() (avec ou sans emprises)
    date_cible : une date, ou un texte 'AAAA-MM-JJ'
    Colonnes ajoutées : statut, ecart_jours (négatif = avant la date cible), nb_leves_dispo.
    Pour une zone ABSENT, les colonnes du levé sont vides.
    """
    if mode not in MODES:
        raise ValueError(f"Mode inconnu : {mode!r}. Modes possibles : {MODES}")
    date_cible = pd.Timestamp(date_cible).date()

    leves = catalogue[catalogue["famille"].isin(familles)].copy()
    leves["ecart_jours"] = (pd.to_datetime(leves["date_mesure"]) - pd.Timestamp(date_cible)).dt.days

    lignes = []
    for (famille, zone), leves_zone in leves.groupby(["famille", "zone_projet"]):
        leve, statut = choisir_leve(leves_zone, mode)
        ligne = leve.to_dict() if leve is not None else {"famille": famille, "zone_projet": zone}
        ligne.update(statut=statut, nb_leves_dispo=len(leves_zone))
        lignes.append(ligne)

    selection = pd.DataFrame(lignes)
    selection.attrs.update(date_cible=date_cible, mode=mode)   # mémorise les paramètres
    return selection.sort_values(["famille", "zone_projet"]).reset_index(drop=True)


def resumer(selection: pd.DataFrame) -> None:
    """Affiche le bilan de la sélection : nombre de zones OK / ALERTE / ABSENT."""
    comptes = selection["statut"].value_counts()
    print(f"Sélection au {selection.attrs.get('date_cible')} (mode {selection.attrs.get('mode')}) : "
          f"✓ {comptes.get(OK, 0)} OK | ⚠ {comptes.get(ALERTE, 0)} ALERTE | "
          f"✗ {comptes.get(ABSENT, 0)} ABSENT | {len(selection)} zones")
