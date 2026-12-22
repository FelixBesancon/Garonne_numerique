"""Regénère docs/guide_reglages.html, le guide général des réglages de l'étape 1 (versionné dans le dépôt).

À relancer après une modification de garonne/fond/guide.py ou garonne/fond/illustrations.py :

    python outils/generer_guide_reglages.py

Les cartes sont faites sur des sondages fabriqués (aucune donnée du Port : le dépôt est public).

Félix Besançon
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")

from garonne.fond import guide, rapports  # noqa: E402

if __name__ == "__main__":
    print("✓", guide.ecrire_guide_general(style=rapports._STYLE))
