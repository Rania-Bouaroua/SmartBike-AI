"""Deploys the real-time path in Microsoft Fabric with the REST APIs (idempotent):

    Eventhouse eh_smartbike  +  KQL database kqldb_smartbike
        -> kql/01_create_tables.kql (table StationStatus, JSON mapping, retention/caching, LatestStationStatus view)
        -> kql/03_alerts.kql section A (hourly materialized view StationHourly + stored functions)
    Eventstream es_smartbike_status : Custom endpoint source -> Eventhouse destination (table StationStatus)
    Custom endpoint connection string -> Azure Key Vault secret 'eventstream-conn' (never printed, never in git)

Then run the collector:  python scripts/gbfs_collector.py --keyvault <kv> --only-changes

    az login
    python infra/deploy_realtime.py --workspace-id <guid> --keyvault kv-smartbike-dev-<suffix>
"""
from __future__ import annotations

import argparse
import base64
import json
import pathlib
import re
import subprocess
import time

import requests

API = "https://api.fabric.microsoft.com/v1"
ROOT = pathlib.Path(__file__).resolve().parents[1]
EH, DB, ES = "eh_smartbike", "kqldb_smartbike", "es_smartbike_status"
SOURCE, DEST, STREAM = "src_gbfs_collector", "dst_kqldb_stationstatus", "es_smartbike_status-stream"


def token(resource: str) -> str:
    return json.loads(subprocess.check_output(
        f"az account get-access-token --resource {resource} -o json", shell=True))["accessToken"]


def session() -> requests.Session:
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + token("https://api.fabric.microsoft.com")
    return s


def wait(s: requests.Session, r: requests.Response) -> requests.Response:
    while r.status_code == 202 and "Location" in r.headers:
        time.sleep(int(r.headers.get("Retry-After", 3)))
        loc = r.headers["Location"]
        r = s.get(loc)
        status = r.json().get("status")
        if status == "Failed":
            raise SystemExit(json.dumps(r.json(), indent=1))
        if status not in (None, "Succeeded"):
            r.status_code, r.headers["Location"] = 202, loc
    if r.status_code >= 400:
        raise SystemExit(f"{r.status_code}: {r.text[:2000]}")
    return r


def ensure_item(s, base: str, kind: str, name: str, body: dict) -> str:
    found = next((i["id"] for i in s.get(f"{base}/{kind}").json()["value"] if i["displayName"] == name), None)
    if found:
        print(f"exists  {kind[:-1]} {name} ({found})")
        return found
    wait(s, s.post(f"{base}/{kind}", json={"displayName": name, **body}))
    found = next(i["id"] for i in s.get(f"{base}/{kind}").json()["value"] if i["displayName"] == name)
    print(f"created {kind[:-1]} {name} ({found})")
    return found


def kql_commands(path: pathlib.Path, stop_at: str | None = None) -> list[str]:
    """Management commands (lines starting with '.') of a .kql file, full-line and trailing comments removed."""
    text = path.read_text(encoding="utf-8")
    if stop_at:
        text = text.split(stop_at)[0]
    cmds, cur = [], None
    for line in text.splitlines():
        if line.startswith("."):
            if cur:
                cmds.append("\n".join(cur).strip())
            cur = [line]
        elif line.startswith("// ----") or line.startswith("// ===="):
            if cur:
                cmds.append("\n".join(cur).strip())
            cur = None
        elif cur is not None and not line.lstrip().startswith("//"):
            cur.append(re.sub(r"\s+//.*$", "", line))
    if cur:
        cmds.append("\n".join(cur).strip())
    return [c for c in cmds if c]


def run_kql(query_uri: str, db: str, cmds: list[str]) -> None:
    h = {"Authorization": "Bearer " + token("https://kusto.kusto.windows.net"), "Content-Type": "application/json"}
    for c in cmds:
        r = requests.post(f"{query_uri}/v1/rest/mgmt", headers=h, json={"db": db, "csl": c}, timeout=300)
        first = c.splitlines()[0][:90]
        if r.status_code >= 400:
            raise SystemExit(f"KQL failed: {first}\n{r.text[:1500]}")
        print(f"  kql ok  {first}")


def eventstream_definition(ws: str, db_id: str) -> dict:
    topology = {
        "sources": [{"name": SOURCE, "type": "CustomEndpoint", "properties": {}}],
        "destinations": [{
            "name": DEST, "type": "Eventhouse",
            "properties": {"dataIngestionMode": "ProcessedIngestion", "workspaceId": ws, "itemId": db_id,
                           "databaseName": DB, "tableName": "StationStatus",
                           "inputSerialization": {"type": "Json", "properties": {"encoding": "UTF8"}}},
            "inputNodes": [{"name": STREAM}]}],
        "streams": [{"name": STREAM, "type": "DefaultStream", "properties": {}, "inputNodes": [{"name": SOURCE}]}],
        "operators": [],
        "compatibilityLevel": "1.0"}
    props = {"retentionTimeInDays": 1, "eventThroughputLevel": "Low"}
    b64 = lambda o: base64.b64encode(json.dumps(o).encode()).decode()  # noqa: E731
    return {"parts": [{"path": "eventstream.json", "payloadType": "InlineBase64", "payload": b64(topology)},
                      {"path": "eventstreamProperties.json", "payloadType": "InlineBase64", "payload": b64(props)}]}


def store_secret(vault: str, name: str, value: str) -> None:
    from azure.identity import AzureCliCredential
    from azure.keyvault.secrets import SecretClient

    SecretClient(f"https://{vault}.vault.azure.net", AzureCliCredential()).set_secret(
        name, value, content_type="Eventstream custom endpoint connection string")
    print(f"secret  {name} stored in {vault} (value not displayed)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", required=True)
    ap.add_argument("--keyvault", required=True)
    ap.add_argument("--secret", default="eventstream-conn")
    a = ap.parse_args()
    s, ws = session(), a.workspace_id
    base = f"{API}/workspaces/{ws}"

    eh_id = ensure_item(s, base, "eventhouses", EH, {"description": "SmartBike AI real-time store (GBFS live)."})
    db_id = ensure_item(s, base, "kqlDatabases", DB, {
        "description": "Live station status events (Eventstream) + KQL views, functions, alerts.",
        "creationPayload": {"databaseType": "ReadWrite", "parentEventhouseItemId": eh_id}})
    query_uri = s.get(f"{base}/kqlDatabases/{db_id}").json()["properties"]["queryServiceUri"]
    print("query uri", query_uri)

    run_kql(query_uri, DB, kql_commands(ROOT / "kql" / "01_create_tables.kql"))
    run_kql(query_uri, DB, kql_commands(ROOT / "kql" / "03_alerts.kql", stop_at="// ---------- Q8"))

    definition = eventstream_definition(ws, db_id)
    es_id = next((i["id"] for i in s.get(f"{base}/eventstreams").json()["value"] if i["displayName"] == ES), None)
    if es_id:
        wait(s, s.post(f"{base}/eventstreams/{es_id}/updateDefinition", json={"definition": definition}))
        print(f"updated eventstream {ES} ({es_id})")
    else:
        es_id = ensure_item(s, base, "eventstreams", ES, {
            "description": "GBFS collector (custom endpoint) -> Eventhouse StationStatus.", "definition": definition})

    topo = s.get(f"{base}/eventstreams/{es_id}/topology").json()
    src = next(x for x in topo["sources"] if x["name"] == SOURCE)
    print("source", src.get("status"), "| destination",
          [d.get("status") for d in topo["destinations"]], "| errors", [d.get("error") for d in topo["destinations"]])
    for _ in range(20):
        r = s.get(f"{base}/eventstreams/{es_id}/sources/{src['id']}/connection")
        if r.ok:
            break
        time.sleep(15)
    conn = r.json()
    cs = conn["accessKeys"]["primaryConnectionString"]
    print("event hub", conn.get("eventHubName"), "| EntityPath in connection string:", "EntityPath=" in cs)
    store_secret(a.keyvault, a.secret, cs)


if __name__ == "__main__":
    main()
