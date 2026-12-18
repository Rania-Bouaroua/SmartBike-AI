<p align="center"><img src="assets/logo_full.png" alt="SmartBike AI" width="560"/></p>

# SmartBike AI

**Anticiper le manque de vélos et de places dans les stations de vélos partagés** — projet du cours
*Design of Cloud Data-Driven Applications* (CDDA 2026-2027, Pr. Ibrahim RAHHAL).

Plateforme cloud de bout en bout sur **Microsoft Azure + Microsoft Fabric** à partir de données publiques réelles de
**Citi Bike New York**, enrichies par la météo : *Collecter → Ingérer → Stocker → Traiter → Analyser → Prévoir → Visualiser*,
sécurisée et gouvernée.

![Architecture](docs/architecture.png)

| Public | Décision rendue possible |
|---|---|
| Usager | voir l'état actuel des stations et choisir une alternative |
| Exploitant | savoir quelles stations vont être vides/saturées dans les 2 h et combien de vélos déplacer |
| Analyste mobilité | étudier la demande par lieu, heure, jour et météo |

## Couverture du cahier des charges

| Exigence minimale | Réalisation | Où |
|---|---|---|
| ≥ 2 sources hétérogènes | **3** : archives CSV Citi Bike, API JSON GBFS (live), API REST Open-Meteo | `scripts/01-03`, `gbfs_collector.py` |
| 1 pipeline batch | `pl_smartbike_batch` (Fabric, **12 activités**) : Copy GBFS HTTP→ADLS, notebooks 01→02→(03 si `retrain_model`)→04→05→06, pauses de 90 s entre notebooks (capacité d'essai) ; exécuté **100 % vert** | `infra/deploy_pipeline.py` |
| Lakehouse raw/curated | ADLS `landing` → raccourci `Files/bronze` · tables `silver_*` · `gold_*` (médaillon) · schéma en étoile `fact_*` / `dim_*` | `notebooks/01-02`, `06` |
| Notebook Spark → Delta | nettoyage, dédup, contrôles qualité, réconciliation des IDs, jointure météo, agrégats | `notebooks/01-02` |
| Streaming Eventstream → Eventhouse | collecteur GBFS 60 s (AMQP sur WebSocket 443) → `es_smartbike_status` (custom endpoint) → `eh_smartbike` / `kqldb_smartbike`, table `StationStatus` ; connection string dans Key Vault | `scripts/gbfs_collector.py`, `infra/deploy_realtime.py`, `kql/01` |
| ≥ 2 KQL dont fenêtre temporelle | **7** requêtes (état actuel, fenêtres 15 min, vitesse de vidage, anomalies, moyenne glissante, qualité) + Real-Time Dashboard `rtd_smartbike_live` (16 tuiles, 2 pages, rafraîchi toutes les 30 s) | `kql/02_queries.kql`, `infra/deploy_rt_dashboard.py` |
| Power BI ≥ 4 visuels, 2 KPI, 1 slicer | modèle **Direct Lake** `sm_smartbike_star` (8 tables, 12 relations, 26 mesures) + rapport `rpt_smartbike` : **5 pages** reliées par une navigation, segments synchronisés, couleurs de l'application | `powerbi/deploy_semantic_model.py`, `deploy_report.py` |
| ≥ 3 contrôles sécurité, 1 démontré | RBAC 3 personas, Key Vault, 3 Azure Policies, Purview, rétention, audit, budget | `security/`, `infra/` |
| ML | régression Poisson départs/arrivées, split chronologique, baseline, MLflow, modèle enregistré, inférence | `notebooks/03-04` |
| **Agrégations avancées** | fenêtres glissantes 7 j, `lag` J-1/S-1, somme cumulée (besoin de rééquilibrage), `CUBE`, percentiles, matrice O-D, grille spatiale | `notebooks/05` |
| **Bonus MLOps** | promotion champion / challenger dans le registre MLflow, journal de décision | `notebooks/03` §5 |
| **Bonus application** | API REST FastAPI (clé API) + application opérateur Streamlit (carte, tournée, prévision « et si ») | `app/` |
| **Bonus alertes** | alertes qualité / opérationnelles / modèle (script + webhook Teams), règles Activator, vue matérialisée KQL, fonctions, fenêtres glissantes, prévision KQL | `scripts/alert_monitor.py`, `kql/03` |
| Extensions | score de priorité opérationnel (live + prévision), CI GitHub Actions, policy-as-code, tests | `notebooks/04`, `.github/` |
| Architecture + README + preuves | ce fichier, `docs/` | |

## Déploiement Microsoft Fabric (état réel)

Tout est créé par les **API REST** Fabric / Power BI (scripts idempotents, relançables), après `az login` :

| Élément Fabric | Nom | Script |
|---|---|---|
| Espace de travail | `ws-smartbike-dev` | — |
| Lakehouse + notebooks 01-06 | `lh_smartbike`, `nb_01` … `nb_06` | `infra/deploy_fabric.py` |
| Pipeline batch | `pl_smartbike_batch` | `infra/deploy_pipeline.py --workspace-id <id>` |
| Modèle sémantique Direct Lake | `sm_smartbike_star` | `powerbi/deploy_semantic_model.py --workspace-id <id> --lakehouse-id <id>` |
| Rapport Power BI | `rpt_smartbike` | `powerbi/deploy_report.py` |
| Eventhouse, base KQL, Eventstream | `eh_smartbike`, `kqldb_smartbike`, `es_smartbike_status` | `infra/deploy_realtime.py --workspace-id <id> --keyvault <kv>` |
| Real-Time Dashboard | `rtd_smartbike_live` | `infra/deploy_rt_dashboard.py --workspace-id <id>` |

Collecteur temps réel : `python scripts/gbfs_collector.py --keyvault <kv> --only-changes` (la connection string est lue
dans Key Vault, jamais dans le code). Captures d'écran des exécutions : `docs/screenshots/` (non versionnées).

## Résultats obtenus (exécution locale sur les vraies données, août-octobre 2026)

> Voir [`docs/results.md`](docs/results.md) — chiffres régénérés par `python docs/make_results.py`.

## Structure du dépôt

```
SmartBike-AI/
├── scripts/            acquisition (01-03), collecteur temps réel, conversion .py → .ipynb
├── notebooks/          01 Bronze→Silver · 02 Silver→Gold · 03 ML (MLflow) · 04 priorités · 05 agrégations avancées
│                       · 06 schéma en étoile (faits / dimensions pour Power BI)
│   └── fabric/         mêmes notebooks au format .ipynb à importer dans Fabric
├── pipeline/           modèle de référence du pipeline (la version déployée est générée par infra/deploy_pipeline.py)
├── kql/                tables, mapping, politiques, vue matérialisée, requêtes
├── powerbi/            déploiement du modèle Direct Lake et du rapport (API REST) + mesures DAX + thème
├── security/           doc sécurité/gouvernance + Azure Policies (JSON)
├── infra/              Azure (deploy.ps1 / cleanup.ps1, cycle de vie) + Fabric par API REST : notebooks,
│                       pipeline, Eventhouse/Eventstream, Real-Time Dashboard
├── docs/               architecture, dictionnaire, reproductibilité, coûts, démo, résultats
├── smartbike/          logique métier testable (package) : features, risque probabiliste, tournées camion,
│                       métriques de backtest, contrats de données — partagée par notebooks, API, app
├── app/                API FastAPI + application opérateur Streamlit (bonus)
├── requirements/       dépendances figées du service (image Docker)
├── report/             rapport technique (DOCX + PDF) et son générateur
├── tests/              tests unitaires, contrats, API, intégration sur données réelles (pytest)
├── Dockerfile, docker-compose.yml   service API + application (non-root, healthchecks)
└── .github/workflows/  CI : lint, tests, wheel Fabric, image Docker, JSON, détection de secrets
```

## Démarrage rapide (local, sans cloud)

```bash
pip install -r requirements.txt
python scripts/01_download_trips.py --months 202608 202609 202610
python scripts/02_download_weather.py --start 2026-08-01 --end 2026-10-31
python scripts/03_gbfs_snapshot.py
python notebooks/01_bronze_to_silver.py && python notebooks/02_silver_to_gold.py
python notebooks/03_ml_demand_forecast.py && python notebooks/04_station_priority.py
python notebooks/05_advanced_aggregations.py
python scripts/alert_monitor.py --live
python scripts/validate_contracts.py          # contrôle qualité des tables servies
pytest -q                                     # unitaires + contrats + API + intégration
uvicorn app.api:app --port 8000      # API  -> http://localhost:8000/docs
streamlit run app/dashboard.py       # app  -> http://localhost:8501
```

### Fiabilité des alertes (vérité terrain)
```bash
python scripts/gbfs_history.py --interval 300 --iterations 144   # enregistre le flux GBFS (12 h)
python scripts/backtest_alerts.py                               # précision / rappel des alertes vs réalité
```

### Mode « production » (Docker)
```bash
python scripts/export_models.py      # modèles champion -> models/serving/ (+ manifest), indépendant du registre
docker compose up --build            # API :8000 + application :8501, données montées en lecture seule
python scripts/benchmark_api.py      # latences p50/p95/p99 -> docs/benchmark.md
```
Déploiement Azure/Fabric complet : [`docs/reproducibility.md`](docs/reproducibility.md).
Sécurité : [`security/README_security.md`](security/README_security.md) · Coûts et nettoyage : [`docs/cost_and_inventory.md`](docs/cost_and_inventory.md) ·
Démo : [`docs/demo_script.md`](docs/demo_script.md).

> **Note d'exécution locale** : sous Windows, Spark n'a pas les bibliothèques natives Hadoop (`winutils.exe`) ; les notebooks
> lisent/écrivent alors les fichiers via PyArrow et Spark fait uniquement les calculs. Dans Fabric, les lecteurs Spark natifs
> et des tables **Delta** sont utilisés — le code de transformation est identique.

## Limites assumées
* Les trajets mesurent les **locations réalisées**, pas la demande perdue quand une station est vide (demande censurée).
* Historique de stocks des stations : uniquement celui collecté pendant le projet (pas d'archive publique GBFS).
* Météo d'un seul point (Manhattan) pour toute la ville ; 3 mois de données (peu d'heures de forte pluie).
* Données de New York (publiques, reproductibles) — pas de données marocaines.

## Données et licences
Citi Bike System Data (Lyft Bikes and Scooters, LLC — licence d'utilisation des données Citi Bike), GBFS Citi Bike,
Open-Meteo (CC BY 4.0). Les données ne sont pas versionnées dans Git (`.gitignore`) ; les scripts les re-téléchargent.
