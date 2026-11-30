"""Creates (or updates) the Direct Lake semantic model sm_smartbike_star in the Fabric workspace, on the star schema of
notebook 06 in lh_smartbike: 8 tables, 12 relationships, DAX measures for the two business problems
(bike shortage = station empty, docking capacity = station full). Column types are read from the Delta tables in OneLake.

    pip install deltalake requests
    az login
    python powerbi/deploy_semantic_model.py --workspace-id <guid> --lakehouse-id <guid>
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import time
import uuid

import requests
from deltalake import DeltaTable

API = "https://api.fabric.microsoft.com/v1"
NAME = "sm_smartbike_star"
TABLES = ["dim_date", "dim_station", "dim_time", "dim_weather", "fact_station_availability",
          "fact_station_daily_stress", "fact_station_hourly", "fact_station_risk"]
RELATIONSHIPS = [  # (fact, key, dimension)
    *[(f, "station_key", "dim_station") for f in ("fact_station_availability", "fact_station_hourly",
                                                   "fact_station_daily_stress", "fact_station_risk")],
    *[(f, "date_key", "dim_date") for f in ("fact_station_availability", "fact_station_hourly",
                                             "fact_station_daily_stress", "fact_station_risk")],
    *[(f, "hour_key", "dim_time") for f in ("fact_station_availability", "fact_station_hourly", "fact_station_risk")],
    ("fact_station_hourly", "weather_key", "dim_weather"),
]
PCT, NUM0, NUM1 = "0.0%", "#,0", "#,0.0"
IN_SERVICE = "fact_station_availability[in_service] = TRUE ()"
MEASURES = {  # table -> [(name, DAX, format, folder)]
    "fact_station_availability": [
        ("% temps station vide", f"CALCULATE ( AVERAGE ( fact_station_availability[is_empty] ), {IN_SERVICE} )",
         PCT, "1. Pénurie de vélos"),
        ("% temps peu de vélos (<= 2)",
         f"CALCULATE ( AVERAGE ( fact_station_availability[is_low_bikes] ), {IN_SERVICE} )", PCT, "1. Pénurie de vélos"),
        ("Vélos disponibles (moy.)", "AVERAGE ( fact_station_availability[bikes_available] )", NUM1,
         "1. Pénurie de vélos"),
        ("Stations vides (dernier relevé)",
         "CALCULATE ( SUM ( fact_station_availability[is_empty] ), "
         "fact_station_availability[snapshot_ts] = MAX ( fact_station_availability[snapshot_ts] ) )",
         NUM0, "1. Pénurie de vélos"),
        ("% temps station pleine", f"CALCULATE ( AVERAGE ( fact_station_availability[is_full] ), {IN_SERVICE} )",
         PCT, "2. Capacité de réception"),
        ("% temps peu de places (<= 2)",
         f"CALCULATE ( AVERAGE ( fact_station_availability[is_low_docks] ), {IN_SERVICE} )", PCT,
         "2. Capacité de réception"),
        ("Places libres (moy.)", "AVERAGE ( fact_station_availability[docks_available] )", NUM1,
         "2. Capacité de réception"),
        ("Stations pleines (dernier relevé)",
         "CALCULATE ( SUM ( fact_station_availability[is_full] ), "
         "fact_station_availability[snapshot_ts] = MAX ( fact_station_availability[snapshot_ts] ) )",
         NUM0, "2. Capacité de réception"),
        ("Taux de remplissage (moy.)", "AVERAGE ( fact_station_availability[fill_ratio] )", PCT, "3. Général"),
        ("Stations suivies", "DISTINCTCOUNT ( fact_station_availability[station_key] )", NUM0, "3. Général"),
        ("Relevés", "COUNTROWS ( fact_station_availability )", NUM0, "3. Général"),
    ],
    "fact_station_daily_stress": [
        ("Vélos à prévoir à l'ouverture (moy.)", "AVERAGE ( fact_station_daily_stress[bikes_needed_at_open] )",
         NUM1, "1. Pénurie de vélos"),
        ("Jours où la demande dépasse la capacité",
         "SUM ( fact_station_daily_stress[shortage_exceeds_capacity] )", NUM0, "1. Pénurie de vélos"),
        ("Places à prévoir à l'ouverture (moy.)", "AVERAGE ( fact_station_daily_stress[docks_needed_at_open] )",
         NUM1, "2. Capacité de réception"),
        ("Jours où les retours dépassent la capacité",
         "SUM ( fact_station_daily_stress[docking_exceeds_capacity] )", NUM0, "2. Capacité de réception"),
        ("Déplacements forcés", "SUM ( fact_station_daily_stress[forced_moves] )", NUM0, "3. Général"),
    ],
    "fact_station_hourly": [
        ("Départs", "SUM ( fact_station_hourly[departures] )", NUM0, "4. Demande"),
        ("Arrivées", "SUM ( fact_station_hourly[arrivals] )", NUM0, "4. Demande"),
        ("Flux net (arrivées - départs)", "[Arrivées] - [Départs]", NUM0, "4. Demande"),
        ("Départs réels (période de test)", "CALCULATE ( [Départs], NOT ISBLANK ( fact_station_hourly[pred_departures] ) )",
         NUM0, "4. Demande"),
        ("Départs prévus", "SUM ( fact_station_hourly[pred_departures] )", NUM0, "4. Demande"),
        ("Arrivées prévues", "SUM ( fact_station_hourly[pred_arrivals] )", NUM0, "4. Demande"),
    ],
    "fact_station_risk": [
        ("Risque vide sous 2 h (moy.)", "AVERAGE ( fact_station_risk[p_empty] )", PCT, "5. Prévision 2 h"),
        ("Risque plein sous 2 h (moy.)", "AVERAGE ( fact_station_risk[p_full] )", PCT, "5. Prévision 2 h"),
        ("Vélos à déplacer", "SUMX ( fact_station_risk, ABS ( fact_station_risk[bikes_to_move] ) )", NUM0, "5. Prévision 2 h"),
        ("Stations à risque", 'CALCULATE ( COUNTROWS ( fact_station_risk ), KEEPFILTERS ( fact_station_risk[risk] <> "ok" ) )',
         NUM0, "5. Prévision 2 h"),
    ],
}
SORT_BY = {("dim_date", "month_name"): "month", ("dim_date", "day_name"): "day_of_week"}
FORMATS = {("fact_station_risk", "p_empty"): "0%", ("fact_station_risk", "p_full"): "0%",
           ("fact_station_availability", "fill_ratio"): "0%"}
CATEGORY = {("dim_station", "lat"): "Latitude", ("dim_station", "lon"): "Longitude"}
KEYS = {"station_key", "date_key", "hour_key", "weather_key"}


def q(name: str) -> str:
    return name if name.replace("_", "").isalnum() and name.isascii() else "'" + name.replace("'", "''") + "'"


def dtype(delta_type: str) -> str:
    t = delta_type.lower()
    if "boolean" in t:
        return "boolean"
    if any(k in t for k in ("integer", "long", "short", "byte")):
        return "int64"
    if any(k in t for k in ("double", "float", "decimal")):
        return "double"
    if "timestamp" in t or '"date"' in t:
        return "dateTime"
    return "string"


def table_tmdl(name: str, columns: list[tuple[str, str]]) -> str:
    out = [f"table {name}", f"\tlineageTag: {uuid.uuid4()}"]
    if name == "dim_date":
        out.append("\tdataCategory: Time")
    out.append("")
    for col, delta_type in columns:
        dt = dtype(delta_type)
        out += [f"\tcolumn {q(col)}", f"\t\tdataType: {dt}"]
        if name == "dim_date" and col == "date":
            out += ["\t\tisKey", "\t\tformatString: dd/mm/yyyy"]
        elif dt == "dateTime":
            out.append("\t\tformatString: dd/mm/yyyy hh:nn")
        elif (name, col) in FORMATS:
            out.append(f"\t\tformatString: {FORMATS[(name, col)]}")
        if name.startswith("fact_") and col in KEYS:
            out.append("\t\tisHidden")
        if dt in ("int64", "double"):
            dim_like = col in KEYS or col.endswith(("_id", "_rank")) or name.startswith("dim_")
            out.append(f"\t\tsummarizeBy: {'none' if dim_like else 'sum'}")
        if (name, col) in SORT_BY:
            out.append(f"\t\tsortByColumn: {SORT_BY[(name, col)]}")
        if (name, col) in CATEGORY:
            out.append(f"\t\tdataCategory: {CATEGORY[(name, col)]}")
        out += [f"\t\tlineageTag: {uuid.uuid4()}", f"\t\tsourceColumn: {col}", ""]
    for m_name, dax, fmt, folder in MEASURES.get(name, []):
        out += [f"\tmeasure {q(m_name)} = {dax}", f"\t\tformatString: {fmt}", f"\t\tdisplayFolder: {folder}",
                f"\t\tlineageTag: {uuid.uuid4()}", ""]
    out += [f"\tpartition {name} = entity", "\t\tmode: directLake", "\t\tsource",
            f"\t\t\tentityName: {name}", "\t\t\tschemaName: dbo", "\t\t\texpressionSource: DatabaseQuery", ""]
    return "\n".join(out)


def token(resource: str) -> str:
    out = subprocess.check_output(f"az account get-access-token --resource {resource} -o json", shell=True)
    return json.loads(out)["accessToken"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", required=True)
    ap.add_argument("--lakehouse-id", required=True)
    args = ap.parse_args()
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + token("https://api.fabric.microsoft.com")
    ws = f"{API}/workspaces/{args.workspace_id}"

    sql = s.get(f"{ws}/lakehouses/{args.lakehouse_id}").json()["properties"]["sqlEndpointProperties"]
    opts = {"bearer_token": token("https://storage.azure.com"), "use_fabric_endpoint": "true"}
    base = f"abfss://{args.workspace_id}@onelake.dfs.fabric.microsoft.com/{args.lakehouse_id}/Tables"
    schemas = {t: [(f.name, str(f.type)) for f in DeltaTable(f"{base}/{t}", storage_options=opts).schema().fields]
               for t in TABLES}

    files = {
        "definition.pbism": json.dumps({"version": "4.0", "settings": {}}),
        "definition/database.tmdl": "database\n\tcompatibilityLevel: 1604\n",
        "definition/model.tmdl": "model Model\n\tculture: fr-FR\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
                                 "\tsourceQueryCulture: fr-FR\n\n" + "".join(f"ref table {t}\n" for t in TABLES),
        "definition/expressions.tmdl": (
            "expression DatabaseQuery =\n\t\tlet\n"
            f'\t\t    database = Sql.Database("{sql["connectionString"]}", "{sql["id"]}")\n'
            f"\t\tin\n\t\t    database\n\tlineageTag: {uuid.uuid4()}\n"),
        "definition/relationships.tmdl": "\n".join(
            f"relationship {uuid.uuid4()}\n\tfromColumn: {f}.{k}\n\ttoColumn: {d}.{k}\n" for f, k, d in RELATIONSHIPS),
        **{f"definition/tables/{t}.tmdl": table_tmdl(t, schemas[t]) for t in TABLES},
    }
    definition = {"parts": [{"path": p, "payload": base64.b64encode(c.encode()).decode(),
                             "payloadType": "InlineBase64"} for p, c in files.items()]}

    existing = next((i["id"] for i in s.get(f"{ws}/semanticModels").json().get("value", [])
                     if i["displayName"] == NAME), None)
    if existing:
        r = s.post(f"{ws}/semanticModels/{existing}/updateDefinition", json={"definition": definition})
    else:
        r = s.post(f"{ws}/semanticModels", json={"displayName": NAME, "definition": definition})
    while r.status_code == 202:
        time.sleep(int(r.headers.get("Retry-After", 5)))
        r = s.get(r.headers["Location"])
        status = r.json().get("status")
        if status in ("Succeeded", "Failed"):
            if status == "Failed":
                raise SystemExit(json.dumps(r.json(), indent=1))
            break
        r.status_code = 202 if status else r.status_code
    if r.status_code >= 400:
        raise SystemExit(f"{r.status_code}: {r.text[:1500]}")
    n = sum(len(v) for v in MEASURES.values())
    print(f"{'updated' if existing else 'created'} {NAME}: {len(TABLES)} tables, {len(RELATIONSHIPS)} relationships, "
          f"{n} measures")


if __name__ == "__main__":
    main()
