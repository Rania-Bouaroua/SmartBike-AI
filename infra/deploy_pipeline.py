"""Creates (or updates) the Fabric Data pipeline pl_smartbike_batch with the REST API, and its schedule.

    Copy_GBFS_StationInfo_to_Landing  (HTTP GBFS -> ADLS landing/gbfs, exposed in lh_smartbike as Files/bronze)
      -> NB_01_Bronze_to_Silver -> NB_02_Silver_to_Gold -> If_Retrain_Model { NB_03_ML_Demand_Forecast }
      -> NB_04_Station_Priority -> NB_05_Advanced_Aggregations -> NB_06_Star_Schema
The Direct Lake model sm_smartbike_star picks up the new Delta versions by itself (automatic framing).

Sequential on purpose: the Fabric trial capacity refuses a second Spark session (HTTP 430).
The ADLS connection is the one created with the OneLake shortcut; the anonymous HTTP connection to GBFS is created here.

    az login
    python infra/deploy_pipeline.py --workspace-id <guid> [--schedule]      # --schedule: weekly, Monday 06:00 (Paris)
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import time

import requests

API = "https://api.fabric.microsoft.com/v1"
NAME = "pl_smartbike_batch"
WAIT_S = 90  # pause between two notebooks (trial capacity releases a Spark session slowly)
GBFS_URL = "https://gbfs.citibikenyc.com/"
NOTEBOOKS = [("NB_01_Bronze_to_Silver", "nb_01_bronze_to_silver", "1:00:00", 1),
             ("NB_02_Silver_to_Gold", "nb_02_silver_to_gold", "1:00:00", 1),
             ("NB_03_ML_Demand_Forecast", "nb_03_ml_demand_forecast", "1:30:00", 1),
             ("NB_04_Station_Priority", "nb_04_station_priority", "0:45:00", 1),
             ("NB_05_Advanced_Aggregations", "nb_05_advanced_aggregations", "1:00:00", 1),
             ("NB_06_Star_Schema", "nb_06_star_schema", "0:45:00", 1)]


def session() -> requests.Session:
    tok = json.loads(subprocess.check_output(
        "az account get-access-token --resource https://api.fabric.microsoft.com -o json", shell=True))["accessToken"]
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + tok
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


def http_connection(s: requests.Session) -> str:
    conns = s.get(f"{API}/connections").json()["value"]
    found = next((c["id"] for c in conns if c["displayName"] == "conn_http_gbfs_citibike"), None)
    if found:
        return found
    r = s.post(f"{API}/connections", json={
        "connectivityType": "ShareableCloud", "displayName": "conn_http_gbfs_citibike", "privacyLevel": "Public",
        "connectionDetails": {"type": "HttpServer", "creationMethod": "HttpServer.Contents",
                              "parameters": [{"dataType": "Text", "name": "url", "value": GBFS_URL}]},
        "credentialDetails": {"singleSignOnType": "None", "connectionEncryption": "NotEncrypted",
                              "skipTestConnection": False, "credentials": {"credentialType": "Anonymous"}}})
    return wait(s, r).json()["id"]


def notebook(name: str, nb_id: str, ws: str, timeout: str, retry: int, after: str | None) -> dict:
    act = {"name": name, "type": "TridentNotebook",
           "policy": {"timeout": f"0.{int(timeout.split(':')[0]):02d}:{timeout.split(':', 1)[1]}", "retry": retry,
                      "retryIntervalInSeconds": 120, "secureInput": False, "secureOutput": False},
           "typeProperties": {"notebookId": nb_id, "workspaceId": ws}}
    if after:
        act["dependsOn"] = [{"activity": after, "dependencyConditions": ["Succeeded"]}]
    return act


def pipeline(ws: str, nb_ids: dict, http_id: str, adls_id: str) -> dict:
    copy = {
        "name": "Copy_GBFS_StationInfo_to_Landing", "type": "Copy",
        "description": "Live GBFS station reference -> ADLS landing/gbfs (timestamped, read by nb_01 from Files/bronze).",
        "policy": {"timeout": "0.00:10:00", "retry": 3, "retryIntervalInSeconds": 60},
        "typeProperties": {
            "source": {"type": "BinarySource",
                       "storeSettings": {"type": "HttpReadSettings", "requestMethod": "GET"},
                       "formatSettings": {"type": "BinaryReadSettings"},
                       "datasetSettings": {"type": "Binary", "typeProperties": {"location": {
                           "type": "HttpServerLocation", "relativeUrl": "gbfs/en/station_information.json"}},
                           "externalReferences": {"connection": http_id}}},
            "sink": {"type": "BinarySink", "storeSettings": {"type": "AzureBlobFSWriteSettings"},
                     "datasetSettings": {"type": "Binary", "typeProperties": {"location": {
                         "type": "AzureBlobFSLocation", "fileSystem": "landing", "folderPath": "gbfs",
                         "fileName": {"value": "@concat('station_information_', "
                                               "formatDateTime(utcNow(), 'yyyyMMddTHHmmss'), 'Z.json')",
                                      "type": "Expression"}}},
                         "externalReferences": {"connection": adls_id}}},
            "enableStaging": False}}
    acts = [copy]
    prev = copy["name"]
    for i, (name, nb, timeout, retry) in enumerate(NOTEBOOKS):
        if i > 0:  # let the trial capacity release the previous Spark session (otherwise HTTP 430 + retry)
            wait_act = {"name": f"Wait_Spark_Release_{i}", "type": "Wait",
                        "description": "Trial capacity: one Spark session at a time; the previous one needs ~1 min "
                                       "to be released.",
                        "dependsOn": [{"activity": prev, "dependencyConditions": ["Succeeded"]}],
                        "typeProperties": {"waitTimeInSeconds": WAIT_S}}
            acts.append(wait_act)
            prev = wait_act["name"]
        act = notebook(name, nb_ids[nb], ws, timeout, retry, prev)
        if nb == "nb_03_ml_demand_forecast":
            act.pop("dependsOn")
            act = {"name": "If_Retrain_Model", "type": "IfCondition",
                   "description": "Retrain only when asked: MLflow champion/challenger promotion in nb_03.",
                   "dependsOn": [{"activity": prev, "dependencyConditions": ["Succeeded"]}],
                   "typeProperties": {"expression": {"value": "@pipeline().parameters.retrain_model",
                                                     "type": "Expression"},
                                      "ifTrueActivities": [act], "ifFalseActivities": []}}
        acts.append(act)
        prev = act["name"]
    return {"properties": {
        "description": "SmartBike AI batch: GBFS reference ingestion, Bronze -> Silver -> Gold, ML, priorities, "
                       "aggregations, star schema for Power BI (Direct Lake).",
        "parameters": {"retrain_model": {"type": "bool", "defaultValue": False}},
        "activities": acts}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", required=True)
    ap.add_argument("--schedule", action="store_true", help="weekly run, Monday 06:00 Paris time")
    args = ap.parse_args()
    s, ws = session(), args.workspace_id
    base = f"{API}/workspaces/{ws}"
    nb_ids = {i["displayName"]: i["id"] for i in s.get(f"{base}/notebooks").json()["value"]}
    adls_id = next(c["id"] for c in s.get(f"{API}/connections").json()["value"]
                   if c["connectionDetails"]["type"] == "AzureDataLakeStorage"
                   and "stsmartbikedev" in c["connectionDetails"]["path"])
    http_id = http_connection(s)
    content = pipeline(ws, nb_ids, http_id, adls_id)
    definition = {"parts": [{"path": "pipeline-content.json", "payloadType": "InlineBase64",
                             "payload": base64.b64encode(json.dumps(content).encode()).decode()}]}
    existing = next((i["id"] for i in s.get(f"{base}/dataPipelines").json()["value"] if i["displayName"] == NAME),
                    None)
    if existing:
        wait(s, s.post(f"{base}/dataPipelines/{existing}/updateDefinition", json={"definition": definition}))
        pid = existing
    else:
        wait(s, s.post(f"{base}/dataPipelines", json={"displayName": NAME, "definition": definition,
                                                      "description": content["properties"]["description"]}))
        pid = next(i["id"] for i in s.get(f"{base}/dataPipelines").json()["value"] if i["displayName"] == NAME)
    print(f"{'updated' if existing else 'created'} {NAME} ({pid}): {len(content['properties']['activities'])} "
          f"activities")
    if args.schedule:
        url = f"{base}/items/{pid}/jobs/Pipeline/schedules"
        if not s.get(url).json().get("value"):
            r = s.post(url, json={"enabled": True, "configuration": {
                "type": "Weekly", "weekdays": ["Monday"], "times": ["06:00"],
                "startDateTime": "2026-12-01T00:00:00", "endDateTime": "2027-06-30T23:59:00",
                "localTimeZoneId": "Romance Standard Time"}})
            print("schedule:", r.status_code, r.text[:300])
        else:
            print("schedule already exists")


if __name__ == "__main__":
    main()
