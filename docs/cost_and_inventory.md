# Inventaire des ressources, coûts et nettoyage

## Convention de nommage
`<type>-smartbike-<env>[-suffixe]` — préfixes : `rg` groupe de ressources, `st` stockage, `kv` Key Vault, `log` Log Analytics,
`ws` espace Fabric, `lh` Lakehouse, `pl` pipeline, `nb` notebook, `es` Eventstream, `eh` Eventhouse, `kqldb` base KQL,
`rtd` Real-Time dashboard, `sm` modèle sémantique, `rpt` rapport. Tags obligatoires : `project`, `env`, `owner`, `course`, `cost-center`.

## Inventaire (état réel au 18/12/2026 — mettre à jour la colonne « Après la soutenance » le jour J)

| Ressource | Nom | Service / SKU | Région | Rôle | État actuel | Après la soutenance |
|---|---|---|---|---|---|---|
| Groupe de ressources | `rg-smartbike-dev` | — | Germany West Central | conteneur, tags | actif | supprimé (`cleanup.ps1`) |
| Stockage ADLS Gen2 | `stsmartbikedevrb26` | StorageV2 Standard LRS, HNS | Germany West Central | zone d'atterrissage `landing` (Bronze) | actif | supprimé |
| Key Vault | `kv-smartbike-dev-rb26` | Standard, RBAC | Germany West Central | secret `eventstream-conn` | actif | supprimé (purge J+7) |
| Log Analytics | `log-smartbike-dev` | PerGB2018, rétention 30 j | Germany West Central | audit | actif | supprimé |
| Budget | — | Cost Management | — | alerte de coût | **non disponible** sur l'offre *Azure for Students* (API Budget refusée) ; suivi manuel des coûts | — |
| Azure Policy ×3 | `smartbike-*` | définitions personnalisées | RG | gouvernance (refus testé) | actives, 100 % conformes | supprimées |
| Capacité Fabric | essai (Trial, FTL4) | — | North Europe | calcul Fabric | active | expirée / en pause |
| Espace Fabric | `ws-smartbike-dev` | — | North Europe | tous les items Fabric | actif | conservé (lecture seule) |
| Lakehouse | `lh_smartbike` | OneLake / Delta | — | Silver + Gold + schéma en étoile (36 tables) | actif | conservé |
| Environnement | `env_smartbike` | Spark (pandera) | — | dépendances du notebook 04 | actif | conservé |
| Pipeline | `pl_smartbike_batch` | Data Factory, 12 activités | — | ingestion + orchestration | exécuté avec succès, sans planification | planification désactivée |
| Notebooks | `nb_01` … `nb_06` | Spark (pool de démarrage) | — | traitement + ML + étoile | exécutés avec succès | conservés |
| Eventstream | `es_smartbike_status` | custom endpoint | — | ingestion temps réel | actif | **supprimé** |
| Eventhouse | `eh_smartbike` / `kqldb_smartbike` | KQL | — | analyse temps réel | actif | supprimé |
| Real-Time dashboard | `rtd_smartbike_live` | 16 tuiles, 2 pages | — | supervision | actif | supprimé |
| Modèles ML | `smartbike_demand_model_*` | MLflow (Fabric) | — | prévision | enregistrés | conservés |
| Modèle sémantique | `sm_smartbike_star` | Power BI Direct Lake, 26 mesures | — | modèle en étoile | actif | conservé |
| Rapport | `rpt_smartbike` | Power BI (PBIR), 5 pages | — | restitution | actif | conservé |
| Collecteur | `gbfs_collector.py` | poste local | — | producteur d'événements | arrêté (relancé pour la démo) | arrêté |

## Principaux postes de coût (estimation)

| Poste | Ordre de grandeur | Levier de maîtrise |
|---|---|---|
| **Capacité Fabric** | 0 € pendant l'essai ; une F2 payante ≈ 0,36 $/h (≈ 260 $/mois si allumée 24/7) | utiliser l'essai ; **mettre en pause** hors séances ; F2 suffit pour 3 mois de données |
| Eventstream + Eventhouse | consomment des CU en continu tant que le flux tourne | `--only-changes` (÷8 événements), snapshot complet 1×/15 min, rétention 30 j, cache chaud 7 j ; supprimer après la démo |
| Stockage ADLS | ~3 Go × ~0,02 €/Go/mois ≈ **< 0,10 €/mois** | tier Cool après 30 j, suppression à 365 j |
| Log Analytics | ingestion ~quelques Mo/jour → < 1 € | rétention 30 j, seulement 2 sources de logs |
| Key Vault | ~0,03 € / 10 000 opérations | négligeable |
| Spark | inclus dans les CU de la capacité | 3 mois au lieu de l'historique complet (2013→) ; *starter pool* ; arrêt de session |

**Budget** : prévu à 20 €/mois avec alerte à 80 % (`deploy.ps1` §7), mais l'API Budget n'est pas disponible sur l'offre *Azure for Students* : suivi manuel dans *Cost Management* (capture « coûts de l'abonnement »). Coût réel attendu pendant le projet : **≈ 0-2 €** (hors capacité Fabric payante).

## Si les exigences changent (question type du jury)
* **Volume ×100** (tout l'historique Citi Bike, ~200 M trajets) : partitionner `silver_trips` par `trip_date`, *OPTIMIZE / V-Order*, capacité ≥ F8, ingestion incrémentale (un mois par run, déjà paramétrée).
* **Latence < 1 min sur les priorités** : calculer le score dans l'Eventhouse (fonction KQL + modèle exporté ONNX) au lieu du notebook 04 planifié.
* **Sécurité renforcée** : *private endpoints*, *trusted workspace access*, CMK, étiquettes de sensibilité Purview propagées au rapport.
* **Coût minimal** : remplacer Eventstream/Eventhouse par un snapshot toutes les 5 min dans le Lakehouse (perte du vrai temps réel).
