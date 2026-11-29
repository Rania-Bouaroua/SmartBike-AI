"""Generates the Power BI project powerbi/SmartBike_Star/ (PBIP: TMDL semantic model + empty report) on the star
schema of notebook 06: 8 tables imported from Parquet, 12 relationships, DAX measures for the two business problems
(bike shortage = station empty, docking capacity = station full).

    python docs/export_from_fabric.py ...      # or python docs/export_for_powerbi.py (local run)
    python powerbi/build_pbip.py [--data data/powerbi_fabric]
    -> open powerbi/SmartBike_Star/SmartBike_Star.pbip in Power BI Desktop, Refresh, then File > Save as .pbix
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import uuid

import pyarrow as pa
import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME = "SmartBike_Star"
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
         "VAR last_ts = MAX ( fact_station_availability[snapshot_ts] )\n"
         "RETURN CALCULATE ( SUM ( fact_station_availability[is_empty] ), "
         "fact_station_availability[snapshot_ts] = last_ts )", NUM0, "1. Pénurie de vélos"),
        ("% temps station pleine", f"CALCULATE ( AVERAGE ( fact_station_availability[is_full] ), {IN_SERVICE} )",
         PCT, "2. Capacité de réception"),
        ("% temps peu de places (<= 2)",
         f"CALCULATE ( AVERAGE ( fact_station_availability[is_low_docks] ), {IN_SERVICE} )", PCT,
         "2. Capacité de réception"),
        ("Places libres (moy.)", "AVERAGE ( fact_station_availability[docks_available] )", NUM1,
         "2. Capacité de réception"),
        ("Stations pleines (dernier relevé)",
         "VAR last_ts = MAX ( fact_station_availability[snapshot_ts] )\n"
         "RETURN CALCULATE ( SUM ( fact_station_availability[is_full] ), "
         "fact_station_availability[snapshot_ts] = last_ts )", NUM0, "2. Capacité de réception"),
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
        ("Départs prévus", "SUM ( fact_station_hourly[pred_departures] )", NUM0, "4. Demande"),
        ("Arrivées prévues", "SUM ( fact_station_hourly[pred_arrivals] )", NUM0, "4. Demande"),
    ],
    "fact_station_risk": [
        ("Risque vide sous 2 h (moy.)", "AVERAGE ( fact_station_risk[p_empty] )", PCT, "5. Prévision 2 h"),
        ("Risque plein sous 2 h (moy.)", "AVERAGE ( fact_station_risk[p_full] )", PCT, "5. Prévision 2 h"),
        ("Vélos à déplacer", "SUM ( fact_station_risk[bikes_to_move] )", NUM0, "5. Prévision 2 h"),
        ("Stations à risque", 'CALCULATE ( COUNTROWS ( fact_station_risk ), fact_station_risk[risk] <> "ok" )',
         NUM0, "5. Prévision 2 h"),
    ],
}
SORT_BY = {("dim_date", "month_name"): "month", ("dim_date", "day_name"): "day_of_week"}
CATEGORY = {("dim_station", "lat"): "Latitude", ("dim_station", "lon"): "Longitude"}


def q(name: str) -> str:
    """TMDL object name: quoted when it has spaces or special characters."""
    return name if name.replace("_", "").isalnum() and name.isascii() else "'" + name.replace("'", "''") + "'"


def dtype(t: pa.DataType) -> str:
    if pa.types.is_boolean(t):
        return "boolean"
    if pa.types.is_integer(t):
        return "int64"
    if pa.types.is_floating(t) or pa.types.is_decimal(t):
        return "double"
    if pa.types.is_timestamp(t) or pa.types.is_date(t):
        return "dateTime"
    return "string"


def table_tmdl(name: str, schema: pa.Schema) -> str:
    keys = {"station_key", "date_key", "hour_key", "weather_key"}
    out = [f"table {name}", f"\tlineageTag: {uuid.uuid4()}"]
    if name == "dim_date":
        out.append("\tdataCategory: Time")
    out.append("")
    for f in schema:
        dt = dtype(f.type)
        out += [f"\tcolumn {q(f.name)}", f"\t\tdataType: {dt}"]
        if name == "dim_date" and f.name == "date":
            out += ["\t\tisKey", "\t\tformatString: dd/mm/yyyy"]
        elif dt == "dateTime":
            out.append("\t\tformatString: dd/mm/yyyy hh:nn")
        if name.startswith("fact_") and f.name in keys:
            out.append("\t\tisHidden")
        if dt in ("int64", "double") and (f.name in keys or f.name.endswith(("_id", "_rank")) or name.startswith("dim_")):
            out.append("\t\tsummarizeBy: none")
        elif dt in ("int64", "double"):
            out.append("\t\tsummarizeBy: sum")
        if (name, f.name) in SORT_BY:
            out.append(f"\t\tsortByColumn: {SORT_BY[(name, f.name)]}")
        if (name, f.name) in CATEGORY:
            out.append(f"\t\tdataCategory: {CATEGORY[(name, f.name)]}")
        out += [f"\t\tlineageTag: {uuid.uuid4()}", f"\t\tsourceColumn: {f.name}", ""]
    for m_name, dax, fmt, folder in MEASURES.get(name, []):
        lines = dax.split("\n")
        if len(lines) == 1:
            out.append(f"\tmeasure {q(m_name)} = {dax}")
        else:
            out.append(f"\tmeasure {q(m_name)} =")
            out += [f"\t\t\t{line}" for line in lines]
        out += [f"\t\tformatString: {fmt}", f"\t\tdisplayFolder: {folder}", f"\t\tlineageTag: {uuid.uuid4()}", ""]
    out += [f"\tpartition {name} = m", "\t\tmode: import", "\t\tsource =", "\t\t\t\tlet",
            f'\t\t\t\t    Source = Parquet.Document(File.Contents(DataFolder & "{name}.parquet"))',
            "\t\t\t\tin", "\t\t\t\t    Source", ""]
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "powerbi_fabric"))
    args = ap.parse_args()
    data = pathlib.Path(args.data).resolve()
    proj = ROOT / "powerbi" / NAME
    if proj.exists():
        shutil.rmtree(proj)
    sm, rp = proj / f"{NAME}.SemanticModel", proj / f"{NAME}.Report"
    (sm / "definition" / "tables").mkdir(parents=True)
    rp.mkdir(parents=True)

    (proj / f"{NAME}.pbip").write_text(json.dumps({
        "version": "1.0", "artifacts": [{"report": {"path": f"{NAME}.Report"}}],
        "settings": {"enableAutoRecovery": True}}, indent=2), encoding="utf-8")
    (sm / "definition.pbism").write_text(json.dumps({"version": "4.0", "settings": {}}, indent=2), encoding="utf-8")
    d = sm / "definition"
    (d / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1567\n", encoding="utf-8")
    (d / "model.tmdl").write_text(
        "model Model\n\tculture: fr-FR\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
        "\tsourceQueryCulture: fr-FR\n\tdataAccessOptions\n\t\tlegacyRedirects\n\t\treturnErrorValuesAsNull\n\n"
        + "".join(f"ref table {t}\n" for t in TABLES), encoding="utf-8")
    folder = str(data).rstrip("\\/") + "\\"
    (d / "expressions.tmdl").write_text(
        f'expression DataFolder = "{folder}" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
        f"\n\tlineageTag: {uuid.uuid4()}\n", encoding="utf-8")
    for t in TABLES:
        (d / "tables" / f"{t}.tmdl").write_text(table_tmdl(t, pq.read_schema(data / f"{t}.parquet")),
                                                encoding="utf-8")
    rel = []
    for fact, key, dim in RELATIONSHIPS:
        rel += [f"relationship {uuid.uuid4()}", f"\tfromColumn: {fact}.{key}", f"\ttoColumn: {dim}.{key}", ""]
    (d / "relationships.tmdl").write_text("\n".join(rel), encoding="utf-8")

    (rp / "definition.pbir").write_text(json.dumps({
        "version": "4.0", "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}}, indent=2),
        encoding="utf-8")
    pages = ["1. Pénurie de vélos", "2. Capacité de réception", "3. Où et quand ?", "4. Prévision 2 h"]
    (rp / "report.json").write_text(json.dumps({
        "config": json.dumps({"version": "5.43"}), "layoutOptimization": 0,
        "sections": [{"config": "{}", "displayName": p, "displayOption": 1, "filters": "[]", "height": 720.0,
                      "name": f"Section{i}", "ordinal": i, "visualContainers": [], "width": 1280.0}
                     for i, p in enumerate(pages)]}, indent=2), encoding="utf-8")
    (proj / ".gitignore").write_text("**/.pbi/localSettings.json\n**/.pbi/cache.abf\n", encoding="utf-8")
    n_measures = sum(len(v) for v in MEASURES.values())
    print(f"{proj / (NAME + '.pbip')}\n  {len(TABLES)} tables, {len(RELATIONSHIPS)} relationships, "
          f"{n_measures} measures, data folder {folder}")


if __name__ == "__main__":
    main()
