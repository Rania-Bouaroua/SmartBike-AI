# Script de démonstration (12 min) — SmartBike AI

> **Avant la soutenance (J-1)**
> * Collecteur temps réel lancé **au moins 24 h avant** (historique pour les fenêtres KQL et les anomalies) ; vérifier
>   `data/raw/stream/collector.log` (une ligne « poll N: sent X events » par minute).
> * Ouvrir à l'avance, dans des onglets : `docs/architecture.png`, l'espace `ws-smartbike-dev`, le Lakehouse
>   `lh_smartbike`, le pipeline `pl_smartbike_batch` (onglet *Monitor*), l'Eventstream, `rtd_smartbike_live`, un
>   *KQL queryset* avec Q1/Q2/Q3/Q9 de `kql/02_queries.kql` et `kql/03_alerts.kql`, le rapport `rpt_smartbike`,
>   l'expérience MLflow, et le terminal pour l'application locale.
> * **Secours** : le rapport technique contient une capture de chaque étape ; enregistrer aussi une vidéo de chaque
>   étape (exigence « fallback »).
> * Répartir la parole : chaque membre présente la partie qu'il a implémentée (notation individuelle).
>
> **État au 19/12/2026** : l'abonnement *Azure for Students* est **désactivé** (stockage ADLS et Key Vault
> inaccessibles). Ce qui marche encore en direct : tables Delta du Lakehouse (OneLake), historique du pipeline,
> notebooks (lecture), temps réel (Eventstream → Eventhouse → KQL → tableau de bord), Power BI, MLflow, application.
> Ce qui ne marche plus : nouvelle exécution du pipeline (copie vers ADLS), aperçu de `Files/bronze` (raccourci vers
> ADLS), démo 403 et démo Azure Policy en direct → montrer les **captures** du rapport (figures 26 à 31).
> Le collecteur lit alors la chaîne de connexion depuis l'API Fabric au lieu du Key Vault (secret jamais affiché).

| # | Min | Qui | Écran | Ce qu'on dit / montre |
|---|---|---|---|---|
| 0 | 0:00 | Membre 1 | `docs/architecture.png` | **Problème** : station vide (impossible de louer) / pleine (impossible de rendre). 2 problèmes, 3 publics (opérateur, analyste, usager). Chaîne Collecter → Ingérer → Stocker → Traiter → Analyser → Prévoir → Visualiser → Sécuriser. |
| 1 | 1:30 | Membre 1 | Lakehouse `lh_smartbike` (Explorer) + capture du raccourci (fig. 4-5) | **Sources** : 3 sources hétérogènes — archives CSV Citi Bike (15 M trajets, août-oct. 2026), API JSON GBFS temps réel, API météo Open-Meteo. Zone d'atterrissage ADLS reliée par **raccourci OneLake** (zéro copie). Piège : `start_station_id` = `short_name` GBFS, lu en texte. |
| 2 | 3:00 | Membre 2 | Pipeline `pl_smartbike_batch` → onglet *Monitor* → run réussi + Gantt | **Ingestion batch** : 12 activités (Copy GBFS → ADLS, 6 notebooks, pauses de 90 s), paramètre `retrain_model`, idempotent (overwrite). Expliquer la pause : la capacité d'essai n'accepte qu'une session Spark (HTTP 430). Montrer un run terminé (pas de nouveau run : stockage désactivé). |
| 3 | 4:30 | Membre 2 | `nb_01`, `nb_06` ouverts ; tables `gold_data_quality`, `gold_station_hourly`, `fact_station_availability` | **Spark** : contrôles qualité motivés (rejets comptés), dédoublonnage par fenêtre, 99,7 % de réconciliation des stations, grille station × heure en Delta, puis **schéma en étoile** (4 dimensions, 5 faits) demandé par le professeur. 36 tables au total. |
| 4 | 6:00 | Membre 3 | Terminal (`collector.log`) → Eventstream (graphe des événements) → KQL queryset → `rtd_smartbike_live` | **Temps réel** : ~2 500 événements au premier passage puis ~300/min (seulement les changements). Exécuter **Q1** (stations vides maintenant), **Q2** (fenêtres de 15 min), **Q3** (stations qui se vident le plus vite), **Q9** (fenêtre glissante 30 min). Ouvrir le tableau de bord (16 tuiles, rafraîchi 30 s). Réseau du campus : AMQP 5671 bloqué → WebSocket 443. |
| 5 | 8:00 | Membre 4 | Rapport `rpt_smartbike` | **Question 1** : « Où et quand les stations manquent-elles de vélos ? » → page *Pénurie de vélos* (% du temps vide, heures critiques). **Question 2** : « Où intervenir dans les 2 prochaines heures ? » → page *Plan d'action 2 h* (stations à risque, vélos à déplacer). Bonus : page *Capacité de réception* (stations pleines). Modèle Direct Lake, 26 mesures DAX. |
| 6 | 10:00 | Membre 3 | Expérience MLflow (Fabric) | 7 algorithmes comparés, **Extra Trees** champion sur la déviance de Poisson, découpage chronologique, comparaison à la baseline. Promotion champion/challenger : dans Fabric le registre n'a pas d'alias → rôle porté par un tag `role` (`gold_model_promotion_log`). |
| 6b | 10:30 | Membre 4 | `streamlit run app/dashboard.py` + `http://localhost:8000/docs` | **Bonus** : panneau opérateur, carte avec P(rupture), tournée camion (OR-Tools, +59 % de vélos déplacés vs la liste — en local), fiabilité des alertes (backtest). API : `/v1/status`, `/v1/rebalancing-plan`. |
| 7 | 10:45 | Membre 1 | Captures : IAM + tableau des rôles (§8), démo Azure Policy (fig. 31) | **Sécurité** : RBAC en moindre privilège (rôles du Data Engineer posés sur le stockage et le coffre, Analyst en Reader), aucun secret dans le code, 3 Azure Policies (3 refus, 1 acceptation). **Compromis d'architecture** : raccourci OneLake vers ADLS (zéro copie, données sous notre contrôle) vs copie dans OneLake — illustré en direct : l'abonnement désactivé coupe le raccourci, mais les tables Delta de OneLake restent servies. |
| 8 | 11:30 | Tous | `docs/cost_and_inventory.md` | Limites (demande perdue non observable, 3 mois, météo d'un seul point), coût (Azure ≈ 0 $, Fabric en essai), nettoyage `cleanup.ps1`, améliorations. |

## Questions probables du jury et éléments de réponse
* **Pourquoi Eventhouse et pas seulement le Lakehouse ?** Requêtes temporelles sur des données qui arrivent chaque minute (ingestion en continu, `bin()`, `arg_max`, détection d'anomalies natives) ; le Lakehouse/Delta est optimisé pour le batch.
* **Pourquoi ADLS + raccourci plutôt qu'un upload direct ?** Stockage opérationnel sous notre contrôle (RBAC, Policy, cycle de vie, logs), indépendant de la capacité Fabric ; zéro duplication.
* **Pourquoi pas Azure SQL / Cosmos DB ?** Données en fichiers (CSV) et documents JSON volumineux, accès analytique par scans → data lake ; pas de transactions ni de lectures par clé à faible latence. Cosmos DB aurait du sens pour servir l'état live à une appli mobile.
* **Pourquoi pas de lags dans le modèle ?** Les archives de trajets sont publiées mensuellement : un lag « trajets de l'heure précédente » ne serait pas disponible en production.
* **Le modèle mesure-t-il la demande réelle ?** Non : seulement les locations réalisées ; une station vide ne génère pas de trajet (demande censurée) → prévisions prudentes, documenté.
* **Si la latence doit passer sous la minute ?** Déplacer le score dans KQL (fonction + modèle ONNX) et déclencher Activator.
* **Comment calculez-vous le besoin de rééquilibrage ?** Somme cumulée (fenêtre `unboundedPreceding → currentRow`) de arrivées − départs heure par heure depuis minuit ; l'amplitude max − min de ce stock est le nombre de places nécessaires ; au-delà de la capacité, un camion doit intervenir (`gold_rebalancing_need`).
* **À quoi sert le CUBE ?** Une seule passe Spark calcule tous les sous-totaux (type de jour × moment × usager × vélo) ; `grouping_id` indique le niveau d'agrégation, Power BI filtre dessus.
* **Comment savez-vous que vos alertes sont justes ?** Backtest sur l'historique réel du flux GBFS (`scripts/backtest_alerts.py`) : à chaque instant on recalcule l'alerte comme en production et on la compare à ce qui s'est passé ; précision, rappel, PR-AUC, calibration ; trois méthodes comparées (sans prévision, ancienne règle, probabiliste). Voir `docs/decisions.md` ADR-02/03/08.
* **Pourquoi une probabilité plutôt qu'un stock prévu ?** Une station active mais équilibrée a un stock attendu stable, mais elle oscille et tombe à zéro ; seule la variance le révèle. Les modèles prédisent un taux de Poisson : on simule le chemin du stock.
* **Qu'avez-vous appris du backtest ?** Que la capacité nominale ment : 5 724 vélos en panne bloquent des bornes ; en simulant avec la capacité utilisable, la qualité de l'alerte « pleine » passe de 0,48 à 0,64 de PR-AUC.
* **Pourquoi OR-Tools pour les camions ?** Problème de collecte-livraison avec capacité : un camion doit d'abord charger avant de livrer ; suivre la liste dans l'ordre fait traverser la ville. Résolu en 15 s, toujours au moins aussi bon que la liste (testé).
* **Comment éviter de mettre en production un modèle moins bon ?** Rôle `champion` (alias MLflow en local, tag `role` dans Fabric) attribué seulement si la MAE bat celle du champion et la baseline ; sinon la version reste `challenger` avec le tag `validation_status = rejected`, et l'alerte ML-1 se déclenche.
