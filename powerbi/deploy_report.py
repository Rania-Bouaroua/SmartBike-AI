"""Creates (or updates) the Power BI report rpt_smartbike in Fabric (PBIR format, via the REST API), live-connected to
the Direct Lake semantic model sm_smartbike_star (powerbi/deploy_semantic_model.py).

5 pages: Vue d'ensemble, Pénurie de vélos, Capacité de réception, Demande & prévision ML, Plan d'action 2 h.
Colors = the SmartBike app palette (app/dashboard.py): ink #0B1020, red #E5484D = station empty, gold #C9A54A = risk of
empty, blue #2563EB = station full / risk of full, sky #8DDCFF, surfaces #F8FAFC / #FFFFFF / #E2E8F0.

    az login
    python powerbi/deploy_report.py --workspace-id <guid>
"""
from __future__ import annotations

import argparse
import base64
import json
import subprocess
import time

import requests

API = "https://api.fabric.microsoft.com/v1"
REPORT, MODEL, WS_NAME = "rpt_smartbike", "sm_smartbike_star", "ws-smartbike-dev"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
W, H, HEADER = 1280, 720, 76

# app palette (light theme of app/dashboard.py)
ROSE, GOLD, BLUE, SKY, CYAN, DEEP = "#E5484D", "#C9A54A", "#2563EB", "#8DDCFF", "#38BDF8", "#1D3FA8"
NAVY, PAGE_BG, CARD_BG, BORDER, INK, MUTED, GRID = "#0B1020", "#F8FAFC", "#FFFFFF", "#E2E8F0", "#0B1020", "#526174", "#EEF2F7"
SUBTLE = "#B8C4D6"
BG_BORDER = {NAVY: NAVY}  # featured (dark) tile: border = fill

AV, HR, RK, ST = "fact_station_availability", "fact_station_hourly", "fact_station_risk", "fact_station_daily_stress"


# ---------- expression helpers -------------------------------------------------------------------------------------
def lit(v) -> dict:
    if isinstance(v, bool):
        s = "true" if v else "false"
    elif isinstance(v, (int, float)):
        s = f"{v}D"
    else:
        s = "'" + str(v).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": s}}}


def color(hex_: str) -> dict:
    return {"solid": {"color": lit(hex_)}}


def col(table: str, name: str) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def mea(table: str, name: str) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def proj(field: dict, label: str | None = None) -> dict:
    kind = "Column" if "Column" in field else "Measure"
    table, name = field[kind]["Expression"]["SourceRef"]["Entity"], field[kind]["Property"]
    p = {"field": field, "queryRef": f"{table}.{name}", "nativeQueryRef": name}
    if label:
        p["displayName"] = label
    return p


def ref(field: dict) -> str:
    kind = "Column" if "Column" in field else "Measure"
    return f'{field[kind]["Expression"]["SourceRef"]["Entity"]}.{field[kind]["Property"]}'


def top_n(category: dict, measure: dict, n: int) -> dict:
    """Visual filter: keep the n categories with the highest measure."""
    c_tab, c_name = category["Column"]["Expression"]["SourceRef"]["Entity"], category["Column"]["Property"]
    m_tab, m_name = measure["Measure"]["Expression"]["SourceRef"]["Entity"], measure["Measure"]["Property"]
    return {"name": f"top{n}", "field": category, "type": "TopN", "howCreated": "User", "filter": {
        "Version": 2,
        "From": [{"Name": "subquery", "Type": 2, "Expression": {"Subquery": {"Query": {
            "Version": 2,
            "From": [{"Name": "c", "Entity": c_tab, "Type": 0}, {"Name": "m", "Entity": m_tab, "Type": 0}],
            "Select": [{"Column": {"Expression": {"SourceRef": {"Source": "c"}}, "Property": c_name},
                        "Name": "field"}],
            "OrderBy": [{"Direction": 2, "Expression": {"Measure": {"Expression": {"SourceRef": {"Source": "m"}},
                                                                    "Property": m_name}}}],
            "Top": n}}}},
                 {"Name": "c", "Entity": c_tab, "Type": 0}],
        "Where": [{"Condition": {"In": {
            "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "c"}}, "Property": c_name}}],
            "Table": {"SourceRef": {"Source": "subquery"}}}}}]}}


def not_equal(field: dict, value: str) -> dict:
    tab, name = field["Column"]["Expression"]["SourceRef"]["Entity"], field["Column"]["Property"]
    return {"name": f"not_{name}", "field": field, "type": "Categorical", "howCreated": "User", "filter": {
        "Version": 2, "From": [{"Name": "t", "Entity": tab, "Type": 0}],
        "Where": [{"Condition": {"Not": {"Expression": {"In": {
            "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "t"}}, "Property": name}}],
            "Values": [[{"Literal": {"Value": f"'{value}'"}}]]}}}}}]}}


# ---------- visual builders ----------------------------------------------------------------------------------------
class Page:
    def __init__(self, name: str, title: str, subtitle: str, accent: str):
        self.name, self.title, self.visuals, self.z = name, title, {}, 0
        self.header(title, subtitle, accent)

    def add(self, x, y, w, h, visual: dict, frame: bool = True, title: str | None = None, filters=None,
            bg: str = CARD_BG):
        self.z += 1
        vco = {}
        if frame:
            vco = {"background": [{"properties": {"show": lit(True), "color": color(bg),
                                                  "transparency": lit(0)}}],
                   "border": [{"properties": {"show": lit(True), "color": color(BG_BORDER.get(bg, BORDER)), "radius": lit(14)}}],
                   "dropShadow": [{"properties": {"show": lit(True), "color": color(NAVY),
                                                  "transparency": lit(90), "preset": lit("Custom"),
                                                  "shadowBlur": lit(8), "shadowDistance": lit(2)}}],
                   "padding": [{"properties": {"top": lit(8), "bottom": lit(8), "left": lit(10),
                                               "right": lit(10)}}]}
        if title:
            vco["title"] = [{"properties": {"show": lit(True), "text": lit(title), "fontColor": color(INK),
                                            "fontSize": lit(12), "bold": lit(True)}}]
        elif frame:
            vco["title"] = [{"properties": {"show": lit(False)}}]
        if vco:
            visual["visualContainerObjects"] = vco
        name = f"{self.name}_v{self.z:02d}"
        body = {"$schema": f"{SCHEMA}/visualContainer/1.0.0/schema.json", "name": name,
                "position": {"x": x, "y": y, "z": self.z * 1000, "width": w, "height": h, "tabOrder": self.z * 1000},
                "visual": visual}
        if filters:
            body["filterConfig"] = {"filters": filters}
        self.visuals[name] = body

    def header(self, title, subtitle, accent):
        for y, h, fill in ((0, HEADER, NAVY), (HEADER, 5, accent)):
            self.add(0, y, W, h, {"visualType": "textbox",
                                  "objects": {"general": [{"properties": {"paragraphs": [
                                      {"textRuns": [{"value": " ", "textStyle": {"fontSize": "8pt"}}]}]}}]},
                                  "visualContainerObjects": {
                                      "background": [{"properties": {"show": lit(True), "color": color(fill),
                                                                     "transparency": lit(0)}}],
                                      "border": [{"properties": {"show": lit(False)}}],
                                      "padding": [{"properties": {"top": lit(0), "bottom": lit(0), "left": lit(0),
                                                                  "right": lit(0)}}]}}, frame=False)
        self.add(16, 8, 624, HEADER - 12, {"visualType": "textbox", "objects": {"general": [{"properties": {"paragraphs": [
            {"textRuns": [{"value": "SmartBike AI  ·  ", "textStyle": {"fontWeight": "bold", "fontSize": "18pt",
                                                                       "color": SKY}},
                          {"value": title, "textStyle": {"fontWeight": "bold", "fontSize": "18pt",
                                                         "color": "#FFFFFF"}}]},
            {"textRuns": [{"value": subtitle, "textStyle": {"fontSize": "10pt", "color": SUBTLE}}]}]}}]}},
                 frame=False)
        self.nav()

    def nav(self):
        """Page navigation buttons in the header; the current page is highlighted (sky fill, ink text)."""
        n, gap, w, h = len(NAV), 6, 116, 34
        x0 = W - 16 - n * w - (n - 1) * gap
        for i, (page, label) in enumerate(NAV):
            on = page == self.name
            sel = {"id": "default"}
            self.add(x0 + i * (w + gap), (HEADER - h) / 2, w, h, {
                "visualType": "actionButton",
                "objects": {
                    "icon": [{"properties": {"shapeType": lit("blank")}, "selector": sel}],
                    "text": [{"properties": {"show": lit(True)}},
                             {"properties": {"text": lit(label), "fontColor": color(NAVY if on else "#E4EAF1"),
                                             "fontSize": lit(10), "bold": lit(on),
                                             "horizontalAlignment": lit("center")}, "selector": sel},
                             {"properties": {"fontColor": color(NAVY if on else "#FFFFFF")},
                              "selector": {"id": "hover"}}],
                    "fill": [{"properties": {"show": lit(True)}},
                             {"properties": {"fillColor": color(SKY if on else NAVY), "transparency": lit(0)},
                              "selector": sel},
                             {"properties": {"fillColor": color(SKY if on else DEEP), "transparency": lit(0)},
                              "selector": {"id": "hover"}}],
                    "outline": [{"properties": {"show": lit(True)}},
                                {"properties": {"lineColor": color(SKY if on else "#334155"), "weight": lit(1),
                                                "roundEdge": lit(8)}, "selector": sel}]},
                "visualContainerObjects": {
                    "visualLink": [{"properties": {"show": lit(True), "type": lit("PageNavigation"),
                                                   "navigationSection": lit(page)}}],
                    "title": [{"properties": {"show": lit(False)}}],
                    "background": [{"properties": {"show": lit(False)}}],
                    "border": [{"properties": {"show": lit(False)}}]}}, frame=False)

    def card(self, x, y, w, h, measure: dict, label: str, accent: str = INK, featured: bool = False,
             precision: int | None = None):
        """KPI tile; the featured one is dark like the first KPI of the app (white value, sky label)."""
        self.add(x, y, w, h, {"visualType": "card",
                              "query": {"queryState": {"Values": {"projections": [proj(measure, label)]}}},
                              "objects": {
                                  "labels": [{"properties": {"color": color("#FFFFFF" if featured else accent),
                                                             "fontSize": lit(26),
                                                             **({"labelPrecision": {"expr": {"Literal": {
                                                                 "Value": f"{precision}L"}}}} if precision else {}),
                                                             "fontFamily": lit("Segoe UI Semibold")}}],
                                  "categoryLabels": [{"properties": {"show": lit(True),
                                                                     "color": color(SKY if featured else MUTED),
                                                                     "fontSize": lit(10)}}]}},
                 bg=NAVY if featured else CARD_BG)

    def chart(self, x, y, w, h, vtype: str, category: dict, measures: list[tuple[dict, str, str]], title: str,
              sort: tuple[dict, str] | None = None, filters=None, legend: bool | None = None, labels=False):
        series = [{"properties": {"fill": color(c)}, "selector": {"metadata": ref(m)}} for m, _, c in measures]
        default = [{"properties": {"fill": color(measures[0][2])}}] if len(measures) == 1 else []
        objects = {"dataPoint": default + series,
                   "categoryAxis": [{"properties": {"showAxisTitle": lit(False), "labelColor": color(MUTED),
                                                    "maxMarginFactor": lit(45)}}],
                   "valueAxis": [{"properties": {"showAxisTitle": lit(False), "labelColor": color(MUTED),
                                                 "gridlineColor": color(GRID)}}],
                   "legend": [{"properties": {"show": lit(len(measures) > 1 if legend is None else legend),
                                              "position": lit("Top"), "labelColor": color(INK)}}]}
        if labels:
            objects["labels"] = [{"properties": {"show": lit(True), "color": color(INK), "fontSize": lit(9)}}]
        if vtype == "lineChart":
            objects["lineStyles"] = [{"properties": {"strokeWidth": lit(2)}}]
        query = {"queryState": {"Category": {"projections": [proj(category)]},
                                "Y": {"projections": [proj(m, lbl) for m, lbl, _ in measures]}}}
        if sort:
            query["sortDefinition"] = {"sort": [{"field": sort[0], "direction": sort[1]}], "isDefaultSort": True}
        self.add(x, y, w, h, {"visualType": vtype, "query": query, "objects": objects}, title=title,
                 filters=filters)

    def slicer(self, x, y, w, h, field: dict, title: str, sync: str | None = None):
        self.add(x, y, w, h, {"visualType": "slicer",
                              **({"syncGroup": {"groupName": sync, "fieldChanges": True, "filterChanges": True}}
                                 if sync else {}),
                              "query": {"queryState": {"Values": {"projections": [proj(field)]}}},
                              "objects": {"data": [{"properties": {"mode": lit("Dropdown")}}],
                                          "header": [{"properties": {"show": lit(True), "text": lit(title),
                                                                     "fontColor": color(MUTED),
                                                                     "textSize": lit(9)}}],
                                          "items": [{"properties": {"fontColor": color(INK)}}]}})

    def matrix(self, x, y, w, h, rows: dict, cols: dict, value: tuple[dict, str], title: str, accent: str):
        self.add(x, y, w, h, {"visualType": "pivotTable", "query": {"queryState": {
            "Rows": {"projections": [proj(rows, "Heure")]}, "Columns": {"projections": [proj(cols, "Jour")]},
            "Values": {"projections": [proj(value[0], value[1])]}}},
            "objects": {
                "values": [{"properties": {"fontSize": lit(11), "backColor": {"solid": {"color": {"expr": {"FillRule": {
                    "Input": value[0], "FillRule": {"linearGradient2": {
                        "min": {"color": {"Literal": {"Value": "'#FFFFFF'"}}},
                        "max": {"color": {"Literal": {"Value": f"'{accent}'"}}},
                        "nullColoringStrategy": {"strategy": {"Literal": {"Value": "'asZero'"}}}}}}}}}}},
                    "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}],
                                 "metadata": ref(value[0])}}],
                "columnHeaders": [{"properties": {"fontColor": color("#FFFFFF"), "backColor": color(NAVY),
                                                  "bold": lit(True), "fontSize": lit(11), "alignment": lit("Center")}}],
                "rowHeaders": [{"properties": {"fontColor": color(INK), "fontSize": lit(11)}}],
                "grid": [{"properties": {"rowPadding": lit(3), "gridHorizontalColor": color(BORDER)}}],
                "subTotals": [{"properties": {"rowSubtotals": lit(False), "columnSubtotals": lit(False)}}]}},
            title=title)

    def table(self, x, y, w, h, fields: list[tuple[dict, str]], title: str, sort: tuple[dict, str], filters=None):
        self.add(x, y, w, h, {"visualType": "tableEx", "query": {
            "queryState": {"Values": {"projections": [proj(f, lbl) for f, lbl in fields]}},
            "sortDefinition": {"sort": [{"field": sort[0], "direction": sort[1]}], "isDefaultSort": True}},
            "objects": {"columnHeaders": [{"properties": {"fontColor": color("#FFFFFF"), "backColor": color(NAVY),
                                                          "bold": lit(True), "fontSize": lit(10)}}],
                        "values": [{"properties": {"fontColor": color(INK), "backColorPrimary": color(CARD_BG),
                                                   "backColorSecondary": color(PAGE_BG), "fontSize": lit(10)}}],
                        "grid": [{"properties": {"gridHorizontalColor": color(BORDER)}}]}},
                 title=title, filters=filters)

    def files(self) -> dict:
        out = {f"definition/pages/{self.name}/page.json": {
            "$schema": f"{SCHEMA}/page/1.0.0/schema.json", "name": self.name, "displayName": self.title,
            "displayOption": "FitToPage", "width": W, "height": H,
            "objects": {"background": [{"properties": {"color": color(PAGE_BG), "transparency": lit(0)}}],
                        "outspace": [{"properties": {"color": color(PAGE_BG)}}]}}}
        for name, body in self.visuals.items():
            out[f"definition/pages/{self.name}/visuals/{name}/visual.json"] = body
        return out


# ---------- pages --------------------------------------------------------------------------------------------------
def kpi_row(p: Page, cards: list[tuple[dict, str, str]], y=90, h=92):
    """KPI tiles + the two station filters, synced on every page (a choice on one page applies to all)."""
    n, gap, sw = len(cards), 12, 110
    p.slicer(W - 16 - 2 * sw - 8, y, sw, h, ROLE, "Profil", sync="station_role")
    p.slicer(W - 16 - sw, y, sw, h, BAND, "Taille", sync="capacity_band")
    w = (W - 32 - 2 * sw - 8 - gap - gap * (n - 1)) / n
    for i, (m, label, accent) in enumerate(cards):
        big = m["Measure"]["Expression"]["SourceRef"]["Entity"] == HR
        p.card(16 + i * (w + gap), y, w, h, m, label, accent, featured=i == 0, precision=2 if big else None)


HOUR, DAY, STATION = col("dim_time", "hour_label"), col("dim_date", "day_name"), col("dim_station", "station_name")
ROLE, BAND, PERIOD = col("dim_station", "station_role"), col("dim_station", "capacity_band"), col("dim_time", "period")
EMPTY, FULL = mea(AV, "% temps station vide"), mea(AV, "% temps station pleine")


def build_pages() -> list[Page]:
    pages = []

    p = Page("p1_overview", "Vue d'ensemble", "Citi Bike NYC · 2 481 stations · relevés GBFS toutes les 5 min "
             "(17–23 nov. 2026) · 15 M trajets (août–oct. 2026)", BLUE)
    kpi_row(p, [(mea(AV, "Stations suivies"), "Stations suivies", INK),
                (EMPTY, "% du temps station vide", ROSE), (FULL, "% du temps station pleine", BLUE),
                (mea(RK, "Stations à risque"), "Stations à risque (2 h)", INK),
                (mea(HR, "Départs"), "Trajets (août–oct.)", INK)])
    p.chart(16, 194, 618, 254, "clusteredColumnChart", HOUR,
            [(EMPTY, "Station vide", ROSE), (FULL, "Station pleine", BLUE)],
            "Quand les stations sont-elles vides ou pleines ? (par heure)", sort=(HOUR, "Ascending"))
    p.chart(646, 194, 618, 254, "clusteredColumnChart", DAY,
            [(EMPTY, "Station vide", ROSE), (FULL, "Station pleine", BLUE)],
            "Par jour de la semaine", sort=(DAY, "Ascending"))
    p.chart(16, 460, 618, 248, "clusteredBarChart", STATION, [(EMPTY, "% temps vide", ROSE)],
            "Top 10 stations le plus souvent VIDES", sort=(EMPTY, "Descending"),
            filters=[top_n(STATION, EMPTY, 10)], labels=True)
    p.chart(646, 460, 618, 248, "clusteredBarChart", STATION, [(FULL, "% temps pleine", BLUE)],
            "Top 10 stations le plus souvent PLEINES", sort=(FULL, "Descending"),
            filters=[top_n(STATION, FULL, 10)], labels=True)
    pages.append(p)

    for key, title, sub, accent, word, m_pct, m_low, m_avg, m_last, m_open, low_lbl, avg_lbl, last_lbl, open_lbl in [
        ("p2_shortage", "Pénurie de vélos", "Problème 1 · la station est VIDE : impossible de louer un vélo",
         ROSE, "vide", EMPTY, mea(AV, "% temps peu de vélos (<= 2)"), mea(AV, "Vélos disponibles (moy.)"),
         mea(AV, "Stations vides (dernier relevé)"), mea(ST, "Vélos à prévoir à l'ouverture (moy.)"),
         "% du temps ≤ 2 vélos", "Vélos disponibles (moy.)", "Stations vides (dernier relevé)",
         "Vélos à prévoir à l'ouverture (moy.)"),
        ("p3_docking", "Capacité de réception", "Problème 2 · la station est PLEINE : impossible de rendre un vélo",
         BLUE, "pleine", FULL, mea(AV, "% temps peu de places (<= 2)"), mea(AV, "Places libres (moy.)"),
         mea(AV, "Stations pleines (dernier relevé)"), mea(ST, "Places à prévoir à l'ouverture (moy.)"),
         "% du temps ≤ 2 places", "Places libres (moy.)", "Stations pleines (dernier relevé)",
         "Places à prévoir à l'ouverture (moy.)"),
    ]:
        p = Page(key, title, sub, accent)
        kpi_row(p, [(m_last, last_lbl, INK), (m_pct, f"% du temps station {word}", accent),
                    (m_low, low_lbl, accent), (m_avg, avg_lbl, INK), (m_open, open_lbl, INK)])
        p.chart(16, 194, 760, 254, "clusteredColumnChart", HOUR, [(m_pct, f"% du temps {word}", accent)],
                f"{title} : profil horaire (% du temps station {word})", sort=(HOUR, "Ascending"))
        p.chart(788, 194, 476, 254, "clusteredBarChart", ROLE, [(m_pct, f"% du temps {word}", accent)],
                "Selon le profil de la station", sort=(m_pct, "Descending"), labels=True)
        p.chart(16, 460, 618, 248, "clusteredBarChart", STATION, [(m_pct, f"% du temps {word}", accent)],
                "Top 15 stations à surveiller", sort=(m_pct, "Descending"),
                filters=[top_n(STATION, m_pct, 15)], labels=True)
        p.matrix(646, 460, 618, 248, HOUR, DAY, (m_pct, f"% du temps {word}"),
                 "Carte de chaleur : heure × jour (% du temps station " + word + ")", accent)
        pages.append(p)

    p = Page("p4_demand", "Demande & prévision ML",
             "15 M trajets Citi Bike · modèle Extra Trees (champion MLflow) · prévision des départs et arrivées",
             CYAN)
    test = mea(HR, "Départs réels (période de test)")
    kpi_row(p, [(mea(HR, "Départs"), "Départs (août–oct.)", INK), (mea(HR, "Arrivées"), "Arrivées (août–oct.)", INK),
                (test, "Départs réels · période de test", INK),
                (mea(HR, "Départs prévus"), "Départs prévus par le modèle (ML)", BLUE)])
    p.chart(16, 194, 1248, 244, "lineChart", col("dim_date", "date"), [(mea(HR, "Départs"), "Départs", BLUE)],
            "Départs par jour", sort=(col("dim_date", "date"), "Ascending"))
    p.chart(16, 450, 618, 258, "clusteredColumnChart", HOUR,
            [(test, "Réel", NAVY), (mea(HR, "Départs prévus"), "Prévu (ML)", CYAN)],
            "Départs réels vs prévus (ML) par heure · période de test", sort=(HOUR, "Ascending"))
    p.chart(646, 450, 618, 258, "clusteredColumnChart", col("dim_date", "month_name"),
            [(mea(HR, "Départs"), "Départs", NAVY), (mea(HR, "Arrivées"), "Arrivées", BLUE)],
            "Départs et arrivées par mois", sort=(col("dim_date", "month_name"), "Ascending"), labels=True)
    pages.append(p)

    p = Page("p5_actions", "Plan d'action 2 h", "Prévision du risque de station vide / pleine dans les 2 prochaines "
             "heures et vélos à déplacer par camion", GOLD)
    kpi_row(p, [(mea(RK, "Stations à risque"), "Stations à risque", INK),
                (mea(RK, "Vélos à déplacer"), "Vélos à déplacer (camion)", INK),
                (mea(RK, "Risque vide sous 2 h (moy.)"), "Risque vide sous 2 h (moy.)", ROSE),
                (mea(RK, "Risque plein sous 2 h (moy.)"), "Risque plein sous 2 h (moy.)", BLUE)])
    risk = col(RK, "risk")
    n_risk = mea(RK, "Stations à risque")
    p.add(16, 194, 400, 514, {"visualType": "clusteredBarChart", "query": {
        "queryState": {"Category": {"projections": [proj(risk, "Risque")]},
                       "Y": {"projections": [proj(n_risk, "Stations")]}},
        "sortDefinition": {"sort": [{"field": n_risk, "direction": "Descending"}], "isDefaultSort": True}},
        "objects": {
            "dataPoint": [{"properties": {"fill": color(c)}, "selector": {"data": [{"scopeId": {"Comparison": {
                "ComparisonKind": 0, "Left": risk, "Right": {"Literal": {"Value": f"'{v}'"}}}}}]}}
                for v, c in RISK_COLORS.items()],
            "categoryAxis": [{"properties": {"showAxisTitle": lit(False), "labelColor": color(INK),
                                             "fontSize": lit(11), "maxMarginFactor": lit(45)}}],
            "valueAxis": [{"properties": {"show": lit(False)}}],
            "legend": [{"properties": {"show": lit(False)}}],
            "labels": [{"properties": {"show": lit(True), "color": color(INK), "fontSize": lit(12)}}]}},
        title="Stations à risque par type", filters=[not_equal(risk, "ok")])
    p.table(428, 194, 836, 514, [
        (col(RK, "priority_rank"), "Priorité"), (STATION, "Station"), (risk, "Risque"),
        (col(RK, "num_bikes_available"), "Vélos"), (col(RK, "num_docks_available"), "Places"),
        (col(RK, "p_empty"), "P(vide 2 h)"), (col(RK, "p_full"), "P(pleine 2 h)"),
        (col(RK, "bikes_to_move"), "À déplacer")],
        "Stations prioritaires pour le camion de rééquilibrage", sort=(col(RK, "priority_rank"), "Ascending"),
        filters=[not_equal(risk, "ok")])
    pages.append(p)
    return pages


NAV = [("p1_overview", "Vue d'ensemble"), ("p2_shortage", "Pénurie"), ("p3_docking", "Capacité"),
       ("p4_demand", "Demande & ML"), ("p5_actions", "Plan d'action")]
# same colors as RISK in app/dashboard.py
RISK_COLORS = {"vide maintenant": ROSE, "risque vide": GOLD, "saturee maintenant": NAVY, "risque saturee": BLUE}
THEME = {"name": "SmartBike AI", "dataColors": [BLUE, ROSE, GOLD, NAVY, CYAN, DEEP, SKY, MUTED],
         "background": CARD_BG, "foreground": INK, "tableAccent": BLUE,
         "good": "#22C55E", "neutral": GOLD, "bad": ROSE,
         "textClasses": {"title": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 12},
                         "label": {"fontFace": "Segoe UI", "color": MUTED, "fontSize": 10},
                         "callout": {"fontFace": "Segoe UI Semibold", "color": INK, "fontSize": 26}}}


def definition(model_id: str) -> dict:
    pages = build_pages()
    files = {
        "definition.pbir": {"version": "4.0", "datasetReference": {"byConnection": {"connectionString":
            f'Data Source="powerbi://api.powerbi.com/v1.0/myorg/{WS_NAME}";initial catalog={MODEL};'
            f"integrated security=ClaimsToken;semanticmodelid={model_id}",
            "pbiServiceModelId": None, "pbiModelVirtualServerName": "sobe_wowvirtualserver",
            "pbiModelDatabaseName": model_id, "name": "EntityDataSource",
            "connectionType": "pbiServiceXmlaStyleLive"}}},
        "definition/version.json": {"$schema": f"{SCHEMA}/versionMetadata/1.0.0/schema.json", "version": "2.0.0"},
        "definition/report.json": {
            "$schema": f"{SCHEMA}/report/1.0.0/schema.json", "layoutOptimization": "None",
            "themeCollection": {"customTheme": {"name": "SmartBikeTheme.json", "reportVersionAtImport": "5.59",
                                                "type": "RegisteredResources"}},
            "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources", "items": [
                {"name": "SmartBikeTheme.json", "path": "SmartBikeTheme.json", "type": "CustomTheme"}]}],
            "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True}},
        "definition/pages/pages.json": {"$schema": f"{SCHEMA}/pagesMetadata/1.0.0/schema.json",
                                        "pageOrder": [p.name for p in pages], "activePageName": pages[0].name},
        "StaticResources/RegisteredResources/SmartBikeTheme.json": THEME,
    }
    for p in pages:
        files.update(p.files())
    return {"parts": [{"path": k, "payload": base64.b64encode(json.dumps(v, ensure_ascii=False).encode()).decode(),
                       "payloadType": "InlineBase64"} for k, v in files.items()]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace-id", required=True)
    args = ap.parse_args()
    tok = json.loads(subprocess.check_output(
        "az account get-access-token --resource https://api.fabric.microsoft.com -o json", shell=True))["accessToken"]
    s = requests.Session()
    s.headers["Authorization"] = "Bearer " + tok
    ws = f"{API}/workspaces/{args.workspace_id}"
    model_id = next(i["id"] for i in s.get(f"{ws}/semanticModels").json()["value"] if i["displayName"] == MODEL)
    existing = next((i["id"] for i in s.get(f"{ws}/reports").json().get("value", []) if i["displayName"] == REPORT),
                    None)
    d = definition(model_id)
    r = (s.post(f"{ws}/reports/{existing}/updateDefinition", json={"definition": d}) if existing else
         s.post(f"{ws}/reports", json={"displayName": REPORT, "definition": d}))
    while r.status_code == 202:
        time.sleep(3)
        loc = r.headers["Location"]
        r = s.get(loc)
        st = r.json().get("status")
        if st == "Failed":
            raise SystemExit(json.dumps(r.json(), indent=1, ensure_ascii=False))
        if st != "Succeeded":
            r.status_code, r.headers["Location"] = 202, loc
    if r.status_code >= 400:
        raise SystemExit(f"{r.status_code}: {r.text[:3000]}")
    rid = existing or next(i["id"] for i in s.get(f"{ws}/reports").json()["value"] if i["displayName"] == REPORT)
    print(f"{'updated' if existing else 'created'} {REPORT}: https://app.powerbi.com/groups/{args.workspace_id}"
          f"/reports/{rid}")


if __name__ == "__main__":
    main()
