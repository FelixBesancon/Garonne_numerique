# Échanges avec Tension d'amarres

Garonne numérique et Tension d'amarres (dépôt `bpif33-lang/tension-d-amarres`) partagent un dossier :

```
~/data/echanges/                (GARONNE_ECHANGES ici, AMARRAGE_ECHANGES dans Tension d'amarres)
  simulations/   Garonne numérique -> Tension d'amarres
  navires/       Tension d'amarres -> Garonne numérique, étape 6 (à venir)
```

## Envoyer une simulation (étape 5)

Le flow conseillé pour une étude au poste :

1. **Maillage** (étape 2) de la zone, en préréglage Fin si la souille doit être bien décrite (vérifier
   avec l'aperçu local) ; **forçages** (étape 3) sur la période étudiée, avec l'**objectif « Tension
   d'amarres »** (il fixe les réglages dont Tension d'amarres a besoin).
2. **Essai** et sa **validation** (étape 4, environ 10 min de calcul à Ambès) : le modèle tient-il la marée ?
3. Si le verdict est favorable : **calcul complet** de la période sur le hub (étape 5), puis **validation**
   de ce calcul.
4. Bouton **« Envoyer vers Tension d'amarres »** (notebook 5, après l'export de la validation). Il n'est
   actif que pour un calcul complet fait avec des forçages « Tension d'amarres » ; sinon il dit pourquoi.

L'envoi écrit dans `simulations/` :

| Fichier | Contenu |
|---|---|
| `gn2d_<zone>_<AAAAMMJJ>_<essai>.slf` | résultats 2D du calcul (surface libre, vitesses, hauteur, fond ; cotes en IGN69) |
| `gn3d_<zone>_<AAAAMMJJ>_<essai>.slf` | résultats 3D, s'ils existent |
| `gn2d_<zone>_<AAAAMMJJ>_<essai>.json` | la fiche : zone, exports d'origine (fond et sa méthode, maillage, forçages), empreinte du modèle, départ, chauffe, durée, recalage, verdict et indicateurs de la validation |

Un nouvel envoi du même essai remplace le précédent. Le notebook 5 liste les envois (section 6).

Dans Tension d'amarres, la simulation apparaît dans « Fichier de simulation » avec sa source et son
verdict (« Garonne numérique 🟢 favorable »). Le niveau est converti au zéro hydrographique à la lecture,
comme pour Gironde XL ; le recalage de la marée y reste à 0 (déjà fait à l'étape 3) ; les heures de
chauffe sont marquées « démarrage ». Pas de vent dans nos résultats pour l'instant (`WIND = NO`).

Félix Besançon
