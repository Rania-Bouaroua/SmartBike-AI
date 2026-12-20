"""Creates / updates the Fabric Real-Time Dashboard rtd_smartbike_live on the Eventhouse database kqldb_smartbike.

Page 1 "En direct"  : KPI cards (empty / almost empty / full / almost full / bikes / freshness), live map,
                      state distribution, 15-min windows (Q2), stations emptying fastest (Q3), stations to visit (Q1b)
Page 2 "Analyses"   : 1-hour rolling fill (Q5), 30-min hopping window (Q9), activity anomalies (Q4),
                      outage minutes today (function StationOutageMinutes, Q8), data quality (Q6)
Auto-refresh 30 s. Colors follow the app: rose/red = empty, gold/yellow = almost empty, blue = full.

    az login
    python infra/deploy_rt_dashboard.py --workspace-id <guid>
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import time
import uuid

import requests

API = "https://api.fabric.microsoft.com/v1"
NAME, DB = "rtd_smartbike_live", "kqldb_smartbike"
NS = uuid.UUID("5b1c0a9e-3f43-4d1e-9a51-6c1c3c0f2b7a")
uid = lambda key: str(uuid.uuid5(NS, key))  # noqa: E731  stable ids -> idempotent updates

STATE = """LatestStationStatus
| where is_installed == 1 and capacity > 0 and event_time > ago(30m)
| where bikes_available + docks_available > 0          // 0 bike and 0 dock = station out of order, not "empty"
| extend threshold = max_of(2, toint(capacity * 0.10))
| extend state = case(bikes_available == 0, "Vide", bikes_available <= threshold, "Presque vide",
                      docks_available == 0, "Saturée", docks_available <= threshold, "Presque saturée", "OK")
"""


def card(state: str) -> str:
    return STATE + f'| summarize Stations = countif(state == "{state}")'


QUERIES = {
    "k_empty": card("Vide"),
    "k_low": card("Presque vide"),
    "k_full": card("Saturée"),
    "k_high": card("Presque saturée"),
    "k_bikes": """LatestStationStatus
| where is_installed == 1 and event_time > ago(30m)
| summarize ['Vélos disponibles'] = sum(bikes_available)""",
    "k_fresh": """StationStatus
| summarize Minutes = datetime_diff('minute', now(), max(event_time))""",
    "map": STATE + """| where state != "OK"
| project lat, lon, station_name, state, bikes_available, docks_available, capacity""",
    "dist": STATE + """| summarize Stations = count() by state
| extend o = case(state == "Vide", 1, state == "Presque vide", 2, state == "Saturée", 3, state == "Presque saturée", 4, 5)
| order by o asc | project ['État'] = state, Stations""",
    "q2": """StationStatus
| where event_time > ago(6h) and poll_type == "full" and is_installed == 1 and capacity > 0   // full snapshots only
| summarize arg_max(event_time, bikes_available, docks_available) by station_id, window = bin(event_time, 15m)
| summarize ['Stations vides'] = countif(bikes_available == 0), ['Stations saturées'] = countif(docks_available == 0)
          by window
| extend Heure = datetime_utc_to_local(window, "America/New_York")
| project Heure, ['Stations vides'], ['Stations saturées']
| order by Heure asc""",
    "q3": """StationStatus
| where event_time > ago(30m) and is_installed == 1
| summarize (t0, b0) = arg_min(event_time, bikes_available),
            (t1, b1, station_name, capacity) = arg_max(event_time, bikes_available, station_name, capacity)
          by station_id
| extend minutes = datetime_diff('minute', t1, t0), delta = b1 - b0
| where minutes >= 10 and delta < 0
| extend per_min = -todouble(delta) / minutes
| project Station = station_name, ['Vélos il y a 30 min'] = b0, ['Vélos maintenant'] = b1,
          ['Vidée dans (min)'] = round(b1 / per_min, 0)
| order by ['Vidée dans (min)'] asc
| take 15""",
    "q1b": STATE + """| where state != "OK"
| extend o = case(state == "Vide", 1, state == "Saturée", 2, state == "Presque vide", 3, 4)
| order by o asc, fill_ratio asc
| project ['État'] = state, Station = station_name, ['Vélos'] = bikes_available, Places = docks_available,
          ['Capacité'] = capacity, ['Remplissage'] = round(fill_ratio * 100, 0),
          ['Heure NY'] = format_datetime(datetime_utc_to_local(event_time, "America/New_York"), "HH:mm")
| take 200""",
    "q5": """StationStatus
| where event_time > ago(12h) and poll_type == "full" and is_installed == 1 and capacity > 0
| summarize arg_max(event_time, fill_ratio) by station_id, window = bin(event_time, 15m)
| summarize avg_fill = avg(fill_ratio) by window
| order by window asc
| extend ['Moyenne glissante 1 h'] = round(100 * (avg_fill + prev(avg_fill, 1) + prev(avg_fill, 2) + prev(avg_fill, 3)) / 4.0, 1),
         ['Remplissage moyen'] = round(100 * avg_fill, 1)
| project Heure = datetime_utc_to_local(window, "America/New_York"), ['Remplissage moyen'], ['Moyenne glissante 1 h']""",
    "q9": """let window_size = 30m;
let step = 5m;
StationStatus
| where event_time > ago(6h) and is_installed == 1 and bikes_available == 0
| extend window_end = range(bin(event_time, step) + step, bin(event_time, step) + window_size, step)
| mv-expand window_end to typeof(datetime)
| where window_end <= now()
| summarize ['Stations vides (fenêtre 30 min)'] = dcount(station_id) by window_end
| project Heure = datetime_utc_to_local(window_end, "America/New_York"), ['Stations vides (fenêtre 30 min)']
| order by Heure asc""",
    "q4": """let start = max_of(ago(6h), toscalar(StationStatus | summarize min(event_time)));
StationStatus
| where event_time > start and poll_type == "delta"
// "to bin(now(), 5m)" drops the current, partial 5-min bin
| make-series Changements = count() default = 0 on event_time from bin(start, 5m) to bin(now(), 5m) step 5m
| extend (Anomalie, score, baseline) = series_decompose_anomalies(Changements, 2.5)
| project event_time, Changements, Anomalie""",
    "q8": """StationOutageMinutes(ago(24h), now())
| where observed_minutes > 10
| top 15 by minutes_empty + minutes_full
| project Station = station_name, ['Minutes vide'] = round(minutes_empty, 0), ['Minutes saturée'] = round(minutes_full, 0),
          ['% temps vide'] = pct_time_empty, ['% temps saturée'] = pct_time_full""",
    "q6": """LatestStationStatus
| extend minutes_since_report = datetime_diff('minute', now(), last_reported)
| summarize ['Stations'] = count(), ['Non installées'] = countif(is_installed == 0),
            ['Hors service (location)'] = countif(is_installed == 1 and is_renting == 0),
            ['Sans signal > 60 min'] = countif(is_installed == 1 and minutes_since_report > 60)""",
}


def rule(color: str, op: str = ">", value: str = "0") -> dict:
    return {"id": uid(f"rule-{color}-{op}-{value}"), "ruleType": "colorByCondition", "applyToColumn": None,
            "hideText": False, "applyTo": "cells", "conditions": [{"operator": op, "column": None, "values": [value]}],
            "chainingOperator": "and", "colorStyle": "bold", "color": color, "tag": "", "ruleName": "",
            "icon": {"red": "critical", "yellow": "warning", "green": "completed"}.get(color, "circleFill"),
            "visualType": "card"}


def card_opts(color: str | None) -> dict:
    o = {"multiStat__textSize": "large", "multiStat__valueColumn": None, "colorRulesDisabled": color is None,
         "colorStyle": "light", "colorRules": [rule(color)] if color else []}
    return o


CHART = {"hideLegend": False, "xColumnTitle": "", "yColumnTitle": "", "xColumn": None, "yColumns": None,
         "seriesColumns": None, "xAxisScale": "linear", "verticalLine": "", "crossFilterDisabled": False,
         "drillthroughDisabled": False, "crossFilter": [], "drillthrough": [], "hideTileTitle": False}

PAGE1, PAGE2 = uid("page-live"), uid("page-analysis")
# (query key, title, visualType, page, x, y, w, h, visualOptions)
TILES = [
    ("k_empty", "Stations vides", "card", PAGE1, 0, 0, 4, 4, card_opts("red")),
    ("k_low", "Presque vides (≤ 10 %)", "card", PAGE1, 4, 0, 4, 4, card_opts("yellow")),
    ("k_full", "Stations saturées", "card", PAGE1, 8, 0, 4, 4, card_opts("blue")),
    ("k_high", "Presque saturées (≤ 10 % places)", "card", PAGE1, 12, 0, 4, 4, card_opts("blue")),
    ("k_bikes", "Vélos disponibles (réseau)", "card", PAGE1, 16, 0, 4, 4, card_opts(None)),
    ("k_fresh", "Fraîcheur des données (min)", "card", PAGE1, 20, 0, 4, 4,
     {**card_opts("green"), "colorRules": [rule("green", "<=", "5"), rule("red", ">", "5")]}),
    ("map", "Carte : stations à surveiller (vides / saturées)", "map", PAGE1, 0, 4, 14, 11,
     {"map__type": "bubble", "map__latitudeColumn": "lat", "map__longitudeColumn": "lon",
      "map__labelColumn": "state", "map__sizeColumn": None, "map__sizeDisabled": True, "map__geoType": "infer",
      "map__geoPointColumn": None}),
    ("dist", "Répartition des stations par état", "bar", PAGE1, 14, 4, 10, 11, dict(CHART, hideLegend=True)),
    ("q2", "Fenêtres de 15 min : stations vides et saturées (6 h, heure NY)", "timechart", PAGE1, 0, 15, 14, 9,
     CHART),
    ("q3", "Stations qui se vident le plus vite (30 min)", "table", PAGE1, 14, 15, 10, 9, {}),
    ("q1b", "Stations à visiter maintenant (rééquilibrage)", "table", PAGE1, 0, 24, 24, 10, {}),
    ("q5", "Remplissage moyen du réseau et moyenne glissante 1 h (%)", "timechart", PAGE2, 0, 0, 12, 9, CHART),
    ("q9", "Fenêtre glissante 30 min (pas 5 min) : stations vides", "timechart", PAGE2, 12, 0, 12, 9, CHART),
    ("q4", "Activité par 5 min et détection d'anomalies", "anomalychart", PAGE2, 0, 9, 14, 9, CHART),
    ("q6", "Qualité des données", "table", PAGE2, 14, 9, 10, 4, {}),
    ("q8", "Stations les plus longtemps indisponibles (24 h)", "table", PAGE2, 14, 13, 10, 11, {}),
]


def dashboard(ws: str, db_id: str, cluster: str) -> dict:
    ds = uid("ds-kqldb")
    return {
        "schema_version": "52",
        "title": NAME,
        "autoRefresh": {"enabled": True, "defaultInterval": "30s", "minInterval": "30s"},
        "dataSources": [{"id": ds, "name": DB, "clusterUri": cluster, "database": db_id, "kind": "kusto-trident",
                         "scopeId": "kusto-trident", "workspace": ws}],
        "pages": [{"id": PAGE1, "name": "En direct"}, {"id": PAGE2, "name": "Analyses temporelles"}],
        "parameters": [],
        "baseQueries": [],
        "queries": [{"id": uid("q-" + k), "dataSource": {"kind": "inline", "dataSourceId": ds}, "text": q,
                     "usedVariables": []} for k, q in QUERIES.items()],
        "tiles": [{"id": uid("t-" + k), "title": title, "visualType": vt, "pageId": page,
                   "layout": {"x": x, "y": y, "width": w, "height": h},
                   "queryRef": {"kind": "query", "queryId": uid("q-" + k)}, "visualOptions": vo}
                  for k, title, vt, page, x, y, w, h, vo in TILES],
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", required=True)
    a = ap.parse_args()
    tok = json.loads(subprocess.check_output(
        "az account get-access-token --resource https://api.fabric.microsoft.com -o json", shell=True))["accessToken"]
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + tok
    base = f"{API}/workspaces/{a.workspace_id}"
    db = next(i for i in s.get(f"{base}/kqlDatabases").json()["value"] if i["displayName"] == DB)
    cluster = s.get(f"{base}/kqlDatabases/{db['id']}").json()["properties"]["queryServiceUri"]
    content = dashboard(a.workspace_id, db["id"], cluster)
    definition = {"parts": [{"path": "RealTimeDashboard.json", "payloadType": "InlineBase64",
                             "payload": base64.b64encode(json.dumps(content, ensure_ascii=False).encode()).decode()}]}
    existing = next((i["id"] for i in s.get(f"{base}/kqlDashboards").json()["value"] if i["displayName"] == NAME), None)
    if existing:
        r = s.post(f"{base}/kqlDashboards/{existing}/updateDefinition", json={"definition": definition})
    else:
        r = s.post(f"{base}/kqlDashboards", json={"displayName": NAME, "definition": definition})
    while r.status_code == 202 and "Location" in r.headers:
        time.sleep(3)
        r = s.get(r.headers["Location"])
        if r.json().get("status") in ("Running", "NotStarted"):
            r.status_code = 202
    if r.status_code >= 400 or (r.content and r.json().get("status") == "Failed"):
        raise SystemExit(f"{r.status_code}: {r.text[:2000]}")
    print(f"{'updated' if existing else 'created'} {NAME}: {len(content['tiles'])} tiles, "
          f"{len(content['pages'])} pages")


if __name__ == "__main__":
    main()
