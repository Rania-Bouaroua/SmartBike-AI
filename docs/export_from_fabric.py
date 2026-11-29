"""Downloads the star-schema tables (dim_*, fact_*) of the Fabric Lakehouse lh_smartbike to data/powerbi_fabric/
(one Parquet file per table) for Power BI Desktop, when the Fabric capacity cannot serve a Direct Lake model.

Timestamps are converted to New York wall-clock time so they match date_key / hour_key.
fact_trips (15 M rows) is skipped: not needed for the two business problems and too heavy for a laptop.

    pip install deltalake azure-identity
    az login
    python docs/export_from_fabric.py --workspace-id <guid> --lakehouse-id <guid>
"""
import argparse
import pathlib

import pandas as pd
import pyarrow as pa
from azure.identity import AzureCliCredential
from deltalake import DeltaTable

TABLES = ["dim_date", "dim_station", "dim_time", "dim_weather", "fact_station_availability",
          "fact_station_daily_stress", "fact_station_hourly", "fact_station_risk"]
OUT = pathlib.Path(__file__).resolve().parents[1] / "data" / "powerbi_fabric"

ap = argparse.ArgumentParser()
ap.add_argument("--workspace-id", required=True)
ap.add_argument("--lakehouse-id", required=True)
args = ap.parse_args()

token = AzureCliCredential().get_token("https://storage.azure.com/.default").token
opts = {"bearer_token": token, "use_fabric_endpoint": "true"}
base = f"abfss://{args.workspace_id}@onelake.dfs.fabric.microsoft.com/{args.lakehouse_id}/Tables"
OUT.mkdir(parents=True, exist_ok=True)
for name in TABLES:
    tbl = DeltaTable(f"{base}/{name}", storage_options=opts).to_pyarrow_table(engine="datafusion")
    if isinstance(tbl, pa.RecordBatchReader):
        tbl = tbl.read_all()
    df = tbl.to_pandas()
    for col in df.columns:
        if isinstance(df[col].dtype, pd.DatetimeTZDtype) or pd.api.types.is_datetime64_any_dtype(df[col]):
            s = df[col] if isinstance(df[col].dtype, pd.DatetimeTZDtype) else df[col].dt.tz_localize("UTC")
            df[col] = s.dt.tz_convert("America/New_York").dt.tz_localize(None).astype("datetime64[us]")
    df.to_parquet(OUT / f"{name}.parquet", index=False)
    print(f"{name}: {len(df):,} rows")
