# 0_socle : socle des levés Giros

| Fichier | Rôle |
|---|---|
| `0_socle.ipynb` | range les archives téléchargées de Giros, explique les choix faits sur les fichiers, analyse puis construit le socle (rapport affiché) |
| `corrections_giros.csv` | les corrections faites à la main (zone, date, famille, exclusion), une ligne par fichier, toujours avec le motif |

Code : `garonne/fond/socle_giros.py` (rangement, lecture des noms, décisions, construction, rapport),
`garonne/fond/sources/giros.py` (lecture des `.xyz`). Tests : `tests/test_socle_giros.py`.

À lancer une fois à l'installation du projet (pas à pas : `DEMARRAGE.md`, étape 5). Les levés suivants
arrivent par Vigie.

*Félix Besançon*
