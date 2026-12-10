# Référentiels

## `zones.json` – la liste des zones bathymétriques

**Version 1 – 18/11/2026 – 75 zones (25 passes du chenal, 50 souilles et ouvrages portuaires).**

### À quoi il sert
Une même zone peut être écrite de plusieurs façons selon la source : `St-Estèphe` dans Vigie,
`saint_estephe` dans l'ancien projet, `Bassin_a_Flot_N1` dans l'ancien consolidé pour `BAF1` dans Vigie…
Le référentiel donne à chaque zone **un identifiant unique (`zone_projet`)** et la liste de ses
autres écritures, pour qu'un même levé ne soit jamais compté sous deux noms différents.

| Champ | Contenu |
|---|---|
| `vigie` | Nom officiel, tel que choisi par les hydrographes dans les listes déroulantes de Vigie |
| `famille` | `chenal` ou `souilles` (les généraux GXF ne sont pas encore gérés par Vigie) |
| `zone_projet` | Identifiant utilisé dans tout le projet (chenal : noms historiques de l'ancien projet ; souilles : nom Vigie simplifié, ex. `P261` → `p261`) |
| `autres_noms` | Autres écritures déjà rencontrées (ancien consolidé, socle, alias de `SeuilChenal` dans `garonne/fond/models.py`) |
| `a_confirmer` | Hypothèse à faire valider par les hydrographes (absent si rien à confirmer) |

### Comment il a été construit
1. Lecture des métadonnées des fichiers de `landing/` dans le bucket Vigie (76 fichiers au 18/11/2026).
   Ces fichiers n'ont pas encore été traités : leur métadonnée `zone` est la valeur saisie dans Vigie,
   sans le « nettoyage » du nom de fichier qui a produit les noms bruités du consolidé actuel
   (ex. `Acces_805_806_RTK`, `et_27_Bassin_a_Flot_N1_`).
2. Exclusion des fichiers de test d'après l'inventaire du bucket du 12/11/2026 : `P520`
   (`empty-collection.geojson`, uniquement des fichiers de test).
3. Rattachement automatique des passes du chenal aux noms de l'ancien projet, puis correction manuelle :
   `Iles du Nord et Verte` → `ile_verte_ile_du_nord` (non reconnu automatiquement).
4. Ajout des anciennes écritures du consolidé pour les souilles : `Bassin_a_Flot_N1` → `BAF1`,
   `Entree_Forme3_P418_P429` → `Entrée FORM3`, `P261_Grattequina` → `P261`, `P430_RORO` → `P430`,
   `P600_601_602` → `P600`, `P805_806` → `P800` (confirmé par les données : le fichier
   `HYD359_2026_09_30_P805_806_RTK.json` a été déposé dans Vigie avec la zone `P800`).
5. Ajout des écritures rencontrées dans les fichiers de Giros (19/11/2026) : `Ile_Verte_Ile_Nord` et
   `Ile_Nord_Ile_Verte` → `ile_verte_ile_du_nord`, `Bec_Aval_et_Petroliers` → `bec_aval_petroliers`.
   Les cas propres à un seul fichier (faute de frappe, levé hors zone…) ne vont pas ici mais dans
   `preparation/corrections_giros.csv`.

### Points à confirmer avec les hydrographes
| Zone Vigie | Hypothèse retenue |
|---|---|
| `Passe Sud` | Passe du chenal (absente de l'ancien projet) |
| `Port Bloc`, `Queyries`, `EBAF`, `ECLU` | Classées en souilles (port, quai, entrée du bassin à flot, écluse) |

### Mise à jour
- Une nouvelle zone apparaît dans Vigie → ajouter une ligne (le projet signale les zones inconnues).
- Une hypothèse est confirmée ou infirmée → corriger la ligne et retirer `a_confirmer`.
- Ne jamais modifier un `zone_projet` existant sans vérifier le socle : c'est la clé qui relie les sources.

### État
**Branché depuis le 18/11/2026** : `garonne/fond/zones.py` lit ce fichier et sert aux deux sources
(Vigie et socle), qui donnent donc le même identifiant à une même zone. Une zone absente du référentiel
est encore reconnue par une règle de secours (passes connues, motif `P` + chiffres) et **signalée** au
lancement (« absente du référentiel – à ajouter »). Une zone que rien ne reconnaît est signalée et ignorée.

Après une modification de `zones.json` : redémarrer le kernel (ou appeler `zones.recharger()`).

### Entrées temporaires
Le champ `temporaire` signale une entrée à retirer plus tard :
- `Pontaillac` ← `au_06_23_Pontaillac` : nom erroné produit par l'ancien parsing de Vigie (levé du 07/05
  au 23/06/2026). À retirer quand le consolidé aura été reconstruit avec la lecture des métadonnées.

## `vigie-jupyter-storage.exemple.json`
Modèle (fausses valeurs) de la clé d'accès au bucket Vigie. La vraie clé se range dans `~/.secrets/`,
jamais dans le projet : voir la section « Accès à Vigie » de `docs/fond_a_date.md`.
