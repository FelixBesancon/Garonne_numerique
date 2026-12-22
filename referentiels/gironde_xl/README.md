# Gironde XL : géométrie et frontières ouvertes

Les deux fichiers du modèle global **Gironde XL 3D** dont l'étape 2 (maillage) a besoin. Ils sont versionnés ici, comme
dans le dépôt d'origine, pour qu'il n'y ait rien à déposer à la main.

| Fichier | Contenu | Utilisé pour |
|---|---|---|
| `girxl_GC_MOR1808tm_93V5.slf` | le maillage de Gironde XL et son fond (Sélafin, Lambert 93, environ 3,6 Mo) | les rives du fleuve, pour toutes les zones ; le fond loin des sondages |
| `girgc93.cli` | les conditions aux limites de Gironde XL : ses frontières ouvertes (la mer, la Garonne, la Dordogne) | la zone « Estuaire complet » |

## D'où ils viennent

Dépôt GitLab du modèle Gironde XL 3D (public, téléchargeable sans compte) : groupe `jumeauxnumeriques-group`,
projet `gpmb/modeles/gironde-xl3d`.
Lien : LIEN_GITLAB_A_COMPLETER

Téléchargés le 22/12/2026, depuis la branche principale du dépôt, sans modification.

## Les mettre à jour

Si le modèle Gironde XL change (nouveau maillage, nouvelles frontières) :

1. télécharger les deux fichiers depuis le dépôt GitLab ci-dessus (ou son archive `.zip`) ;
2. les remplacer ici, **sous le même nom** (sans suffixe `_1` ajouté par le navigateur) ;
3. noter la date ci-dessus, puis faire une Pull Request.

Les maillages déjà exportés ne changent pas (leur `geometrie.slf` est déjà calculé) : seuls les nouveaux maillages
utilisent la nouvelle géométrie.

Pour essayer une autre géométrie sans toucher au dépôt : `GARONNE_GEOMETRIE_PARENT=/chemin/vers/fichier.slf` dans le
fichier `.env` (les frontières ouvertes sont alors lues à côté, ou dans `GARONNE_CLI_PARENT`).

*Félix Besançon*
