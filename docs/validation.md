# Validation contre le SHOM (étapes 4 et 5)

La validation compare un calcul TELEMAC aux **marégraphes du SHOM** : l'**essai** dans
`4_essai/4_essai.ipynb` (section 5), le **calcul complet** dans `5_modelisation/5_modelisation.ipynb`
(section 5). Elle rend un **verdict**. Le résultat est une page HTML unique (`rapport.html`, figures intégrées),
accompagnée de son `manifeste.json`.

## Ce qui est comparé

- **Le calcul** (essai ou complet) : la surface libre de `r2d_essai.slf`, interpolée à la position de chaque marégraphe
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
| RMSE | racine de la moyenne des carrés de essai - SHOM : l'écart « typique », toujours positif ; un retard du flot de quelques minutes, sur une montée de 2 m/h, suffit à le faire monter |
| Corrélation | entre les deux séries, aux sorties de l'essai (toutes les 10 min par défaut) |
| Écart de cote | à chaque pleine et basse mer, cote de l'essai - cote observée |
| Écart d'heure | à chaque pleine et basse mer, heure SHOM - heure de l'essai (positif : l'essai est en avance) |

Les pleines et basses mers sont repérées sur les séries ramenées à la minute (même méthode que le
recalage de l'étape 3), puis appariées à 3 h près.

## Verdict

| Verdict | Condition (seuils réglables) |
|---|---|
| 🟢 favorable | à chaque marégraphe observé : RMSE ≤ 0,20 m (ou ≤ RMSE des forçages + 0,05 m, si elle est plus grande), au moins une pleine et une basse mer, et à chacune un écart de cote ≤ 0,20 m et un écart d'heure ≤ 15 min |
| 🟠 à revoir | un seuil est dépassé à au moins un marégraphe (le rapport dit lequel) |
| ⚪ non évaluable | aucune observation SHOM sur la période |

**Pourquoi un seuil qui suit les forçages.** Le calcul reçoit à ses sections la marée de Gironde XL recalée
sur le SHOM (étape 3), qui a déjà son propre écart au marégraphe. Il ne peut pas faire mieux que cette marée :
si elle dépasse déjà 0,20 m, un seuil fixe reprocherait au modèle local un défaut du recalage. Le seuil devient
alors « RMSE des forçages + 0,05 m » : on vérifie que le modèle local ne dégrade pas la marée qu'on lui donne.
Le tableau du rapport donne les deux RMSE et le seuil appliqué ; si elles sont proches, les pistes renvoient
vers l'étape 3. La RMSE des forçages est calculée sur la même période, au marégraphe du recalage (fichier
`maregraphe.csv` des forçages) ; pour un autre marégraphe, seul le seuil de principe s'applique.

Un verdict **favorable** est enregistré avec l'**empreinte du modèle** de l'essai (maillage, forçages,
frottement, pas de temps, couches). Le calcul complet du même modèle (étape 5) a alors un voyant « Essai
validé » vert. La validation d'un essai est rangée dans `exports/4_essai/validations/`, celle d'un calcul
complet dans `exports/5_modelisation/validations/`. Après l'export, l'**essai est allégé** : seuls son
rapport, son manifeste, son fichier de calcul et son journal restent (ses résultats ont servi).

## Réglages à revoir

Quand le verdict est « à revoir », la validation propose des pistes d'après la forme des écarts (dans le
notebook, sous le verdict, et dans le rapport). C'est un diagnostic simple, à confirmer en regardant les
courbes :

| Ce qui ressort | Piste |
|---|---|
| plus de la moitié de l'écart dans les 2 h 30 après les basses mers | début du flot en retard (ou en avance) : vérifier d'abord la courbe « recalé - SHOM » du rapport des forçages ; sinon, frottement plus faible (ou plus fort) |
| biais de plus de 5 cm qui fait l'essentiel de la RMSE | recalage des niveaux (étape 3) et référence verticale du marégraphe |
| toutes les pleines et basses mers décalées dans le même sens, au-delà du seuil | recalage en heure (étape 3) ou frottement |
| basses mers trop hautes ou trop basses, au-delà du seuil | fond près du marégraphe (étape 1), maillage des bancs (étape 2), puis frottement |
| pas de pleine ou de basse mer | essai plus long |
| RMSE à moins de 30 % au-dessus du seuil | le calcul complet peut aussi être lancé (voyant orange), après lecture des courbes |

## Contrôles

| Contrôle | Bloquant si |
|---|---|
| Résultats de l'essai | (attention si le calcul n'a pas couvert toute la durée prévue) |
| Date des résultats | (attention si la date du fichier diffère du départ prévu) |
| Marégraphes dans le domaine | aucun marégraphe SHOM n'est dans le maillage |
| Observations SHOM | (attention s'il en manque à un marégraphe) |
| Gironde XL brut | (attention si la simulation du parent n'est plus dans les entrées) |

## Envoyer vers Tension d'amarres

Après l'export, le bouton « Envoyer vers Tension d'amarres » (étape 5, calcul complet avec des forçages « Tension d'amarres ») copie les résultats du calcul et leur fiche
(verdict compris) dans `~/data/echanges/simulations/`. Détail et flow conseillé : [echanges.md](echanges.md).

## Limites

- Les niveaux seulement : les courants ne sont pas validés (pas d'observation courante dans la chaîne).
- Un seul marégraphe dans un domaine court comme Ambès : le verdict vaut pour ce point.
- Les seuils proposés sont un point de départ, à ajuster avec l'expérience des essais.

Félix Besançon
