# Étape 5 : validation

Le notebook `5_validation/5_validation.ipynb` compare un **essai** de l'étape 4 aux **marégraphes du
SHOM** et rend un **verdict**. Le résultat est une page HTML unique (`rapport.html`, figures intégrées),
accompagnée de son `manifeste.json`.

## Ce qui est comparé

- **L'essai** : la surface libre de `r2d_essai.slf`, interpolée à la position de chaque marégraphe
  **compris dans le domaine** (à Ambès : Le Marquis), puis passée de l'IGN69 au zéro hydrographique
  du marégraphe.
- **Le SHOM** : les observations au pas de la minute, en m ZH, téléchargées une fois puis gardées dans
  `~/data/garonne_numerique/entrees/shom/`.
- **Gironde XL brut** (option, cochée par défaut) : la simulation du parent qui a servi aux forçages,
  au même point, sans recalage. Elle montre ce que le recalage et le maillage fin apportent.

La comparaison porte sur la **période d'intérêt** des forçages : la chauffe du début est écartée. Pour un
essai court, elle s'arrête à la fin du calcul.

## Indicateurs

| Indicateur | Définition |
|---|---|
| Biais | moyenne de essai - SHOM (positif : l'essai est trop haut) |
| RMSE | racine de la moyenne des carrés de essai - SHOM |
| Corrélation | entre les deux séries, aux sorties de l'essai (toutes les 10 min par défaut) |
| Écart de cote | à chaque pleine et basse mer, cote de l'essai - cote observée |
| Écart d'heure | à chaque pleine et basse mer, heure SHOM - heure de l'essai (positif : l'essai est en avance) |

Les pleines et basses mers sont repérées sur les séries ramenées à la minute (même méthode que le
recalage de l'étape 3), puis appariées à 3 h près.

## Verdict

| Verdict | Condition (seuils réglables) |
|---|---|
| 🟢 favorable | à chaque marégraphe observé : RMSE ≤ 0,15 m, au moins une pleine et une basse mer, et à chacune un écart de cote ≤ 0,20 m et un écart d'heure ≤ 15 min |
| 🟠 à revoir | un seuil est dépassé à au moins un marégraphe (le rapport dit lequel) |
| ⚪ non évaluable | aucune observation SHOM sur la période |

Un verdict **favorable** est enregistré avec l'**empreinte du modèle** de l'essai (maillage, forçages,
frottement, pas de temps, couches). Le dépôt Lisos fait avec la même empreinte a alors un voyant vert à
l'étape 4.

## Contrôles

| Contrôle | Bloquant si |
|---|---|
| Résultats de l'essai | (attention si le calcul n'a pas couvert toute la durée prévue) |
| Date des résultats | (attention si la date du fichier diffère du départ prévu) |
| Marégraphes dans le domaine | aucun marégraphe SHOM n'est dans le maillage |
| Observations SHOM | (attention s'il en manque à un marégraphe) |
| Gironde XL brut | (attention si la simulation du parent n'est plus dans les entrées) |

## Envoyer vers Tension d'amarres

Après l'export, le bouton « Envoyer vers Tension d'amarres » copie les résultats de l'essai et leur fiche
(verdict compris) dans `~/data/echanges/simulations/`. Détail et flow conseillé : [echanges.md](echanges.md).

## Limites

- Les niveaux seulement : les courants ne sont pas validés (pas d'observation courante dans la chaîne).
- Un seul marégraphe dans un domaine court comme Ambès : le verdict vaut pour ce point.
- Les seuils proposés sont un point de départ, à ajuster avec l'expérience des essais.

Félix Besançon
