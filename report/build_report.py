"""Builds the technical report (deliverable 4) from the repository documentation and the real results.

    python docs/make_results.py          # refresh numbers + figures first
    python report/build_report.py        # -> report/SmartBike_AI_Rapport_Technique.docx (+ .pdf if Word is installed)

The report follows the structure suggested in the course brief (11 sections). Its content is assembled from the same
Markdown files as the repository (single source of truth): editing a doc and re-running this script updates the report.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import subprocess
import sys

from docx import Document
from docx.enum.section import WD_ORIENT  # noqa: F401
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "report" / "SmartBike_AI_Rapport_Technique.docx"
NAVY, BLUE, GREY = RGBColor(0x16, 0x32, 0x4F), RGBColor(0x2A, 0x78, 0xD6), RGBColor(0x52, 0x51, 0x4E)

doc = Document()
for s in doc.sections:
    s.left_margin = s.right_margin = Cm(2.0)
    s.top_margin = s.bottom_margin = Cm(1.8)
st = doc.styles["Normal"]
st.font.name, st.font.size = "Calibri", Pt(10)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
for lvl, size in [(1, 16), (2, 13), (3, 11.5), (4, 10.5)]:
    h = doc.styles[f"Heading {lvl}"]
    h.font.name, h.font.size, h.font.color.rgb, h.font.bold = "Calibri", Pt(size), NAVY if lvl < 3 else BLUE, True


# ------------------------------------------------------------------ inline Markdown -> runs
INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\))")


def add_inline(par, text: str, size: float | None = None) -> None:
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            r = par.add_run(part[2:-2])
            r.bold = True
        elif part.startswith("`") and part.endswith("`"):
            r = par.add_run(part[1:-1])
            r.font.name = "Consolas"
            r.font.size = Pt((size or 10) - 1)
            r.font.color.rgb = RGBColor(0x18, 0x4F, 0x95)
        elif part.startswith("[") and "](" in part:
            r = par.add_run(part[1:part.index("](")])
            r.font.color.rgb = BLUE
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            r = par.add_run(part[1:-1])
            r.italic = True
        else:
            r = par.add_run(part)
        if size:
            r.font.size = Pt(size)


def shade(cell, hex_color: str) -> None:
    tc = cell._tc.get_or_add_tcPr()
    sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear")
    sh.set(qn("w:color"), "auto")
    sh.set(qn("w:fill"), hex_color)
    tc.append(sh)


def add_table(rows: list[list[str]]) -> None:
    ncol = max(len(r) for r in rows)
    t = doc.add_table(rows=len(rows), cols=ncol)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    size = 8 if ncol >= 5 else 8.5
    for i, row in enumerate(rows):
        for j in range(ncol):
            cell = t.cell(i, j)
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            add_inline(p, row[j] if j < len(row) else "", size)
            if i == 0:
                shade(cell, "16324F")
                for r in p.runs:
                    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                    r.bold = True
            elif i % 2 == 0:
                shade(cell, "EEF3F9")
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def add_image(path: pathlib.Path, width_cm: float = 16.5, caption: str | None = None) -> None:
    if not path.exists():
        doc.add_paragraph(f"[figure manquante : {path.name}]")
        return
    doc.add_picture(str(path), width=Cm(width_cm))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    if caption:
        c = doc.add_paragraph(caption)
        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
        c.runs[0].italic = True
        c.runs[0].font.size = Pt(8.5)
        c.runs[0].font.color.rgb = GREY


SHOTS = ROOT / "docs" / "screenshots"
FIG = [1]


def fig(name: str, caption: str, width_cm: float = 16.5) -> None:
    """A deployment screenshot (evidence), numbered caption."""
    FIG[0] += 1
    add_image(SHOTS / name, width_cm, f"Figure {FIG[0]} — {caption}")


def figs_row(items: list[tuple[str, str]], width_cm: float = 5.4) -> None:
    """Narrow screenshots side by side (e.g. Lakehouse explorer panes), one caption per image."""
    t = doc.add_table(rows=2, cols=len(items))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for k, (name, caption) in enumerate(items):
        FIG[0] += 1
        c = t.cell(0, k).paragraphs[0]
        c.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if (SHOTS / name).exists():
            c.add_run().add_picture(str(SHOTS / name), width=Cm(width_cm))
        cp = t.cell(1, k).paragraphs[0]
        cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = cp.add_run(f"Figure {FIG[0]} — {caption}")
        r.italic, r.font.size, r.font.color.rgb = True, Pt(8.5), GREY
    doc.add_paragraph()


# ------------------------------------------------------------------ block Markdown renderer
def render_md(path: pathlib.Path, shift: int = 1, skip_title: bool = True, drop_sections: tuple[str, ...] = ()) -> None:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    # with drop_sections, only the kept "##" sections are wanted: skip the file preamble too
    i, table, code, skipping = 0, [], None, bool(drop_sections)
    base = path.parent

    def flush_table():
        nonlocal table
        if table:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table
                    if not re.match(r"^\s*\|?\s*:?-{2,}", r)]
            add_table(rows)
            table = []

    while i < len(lines):
        ln = lines[i]
        i += 1
        if code is not None:
            if ln.strip().startswith("```"):
                p = doc.add_paragraph()
                r = p.add_run("\n".join(code))
                r.font.name, r.font.size = "Consolas", Pt(8)
                p.paragraph_format.left_indent = Cm(0.5)
                code = None
            else:
                code.append(ln)
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", ln)
        if m:
            flush_table()
            level, title = len(m.group(1)), m.group(2).strip()
            if skip_title and level == 1:      # document title: keep the preamble state unchanged
                continue
            skipping = any(title.lower().startswith(d.lower()) for d in drop_sections)
            if skipping:
                continue
            doc.add_heading(re.sub(r"[*`]", "", title), level=min(level + shift - 1, 4))
            continue
        if skipping:
            continue
        if ln.strip().startswith("```"):
            flush_table()
            code = []
            continue
        if ln.strip().startswith("|"):
            table.append(ln)
            continue
        flush_table()
        img = re.match(r"^!\[[^\]]*\]\(([^)]+)\)", ln.strip())
        if img:
            add_image((base / img.group(1)).resolve())
            continue
        if not ln.strip() or ln.strip().startswith("<!--"):
            continue
        if ln.strip().startswith(">"):
            p = doc.add_paragraph()
            add_inline(p, ln.strip().lstrip("> "))
            p.paragraph_format.left_indent = Cm(0.6)
            for r in p.runs:
                r.font.color.rgb = GREY
            continue
        b = re.match(r"^(\s*)[*-]\s+(.*)", ln)
        n = re.match(r"^(\s*)\d+\.\s+(.*)", ln)
        if b or n:
            mm = b or n
            body = mm.group(2)
            while i < len(lines) and lines[i].startswith("  ") and not re.match(r"^\s*([*-]|\d+\.)\s", lines[i]) \
                    and not lines[i].strip().startswith("```"):
                body += " " + lines[i].strip()
                i += 1
            p = doc.add_paragraph(style="List Bullet" if b else "List Number")
            if len(mm.group(1)) >= 2:
                p.paragraph_format.left_indent = Cm(1.2)
            add_inline(p, body)
            p.paragraph_format.space_after = Pt(1)
            continue
        body = ln.strip()
        while i < len(lines) and lines[i].strip() and not re.match(r"^\s*(#|\||[*-]\s|\d+\.\s|```|!\[|>)", lines[i]):
            body += " " + lines[i].strip()
            i += 1
        p = doc.add_paragraph()
        add_inline(p, body)
    flush_table()


def para(text: str, italic: bool = False) -> None:
    p = doc.add_paragraph()
    add_inline(p, text)
    if italic:
        for r in p.runs:
            r.italic = True


def page_break() -> None:
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)


# ------------------------------------------------------------------ cover
for _ in range(2):
    doc.add_paragraph()
LOGO = ROOT / "assets" / "logo_full.png"
if LOGO.exists():
    doc.add_picture(str(LOGO), width=Cm(11))
    doc.add_paragraph()
p = doc.add_paragraph("DESIGN OF CLOUD DATA-DRIVEN APPLICATIONS · 2026/2027 · Pr. Ibrahim RAHHAL")
p.runs[0].font.size, p.runs[0].font.color.rgb, p.runs[0].bold = Pt(10), BLUE, True
p = doc.add_paragraph("SmartBike AI")
p.runs[0].font.size, p.runs[0].font.color.rgb, p.runs[0].bold = Pt(36), NAVY, True
p = doc.add_paragraph("Anticiper le manque de vélos et de places dans les stations de vélos partagés")
p.runs[0].font.size, p.runs[0].font.color.rgb = Pt(15), NAVY
p = doc.add_paragraph("Rapport technique — plateforme cloud de bout en bout sur Microsoft Azure et Microsoft Fabric, "
                      "à partir des données réelles de Citi Bike New York (août → octobre 2026)")
p.runs[0].font.size, p.runs[0].font.color.rgb = Pt(11), GREY
doc.add_paragraph()
add_table([["Élément", "Valeur"],
           ["Équipe", "Rania BOUAROUA · Salma BENMOUMA · Oumaima GASSI · Leonce Pharell Sandy THEUREAU MENDOME"],
           ["Plateforme", "Azure (ADLS Gen2, Key Vault, Policy, Log Analytics) · Fabric (Data Factory, Lakehouse, Spark, "
                          "Eventstream, Eventhouse/KQL, MLflow, Power BI)"],
           ["Dépôt", "SmartBike-AI (Git) — notebooks, scripts, KQL, pipeline, sécurité, application, tests, CI"],
           ["Date", dt.date.today().strftime("%d/%m/%Y")]])
page_break()

# ------------------------------------------------------------------ table of contents (Word field)
p = doc.add_paragraph("Sommaire")
p.runs[0].font.size, p.runs[0].font.color.rgb, p.runs[0].bold = Pt(16), NAVY, True
p = doc.add_paragraph()
r = p.add_run()
for tag, txt in [("begin", None), (None, 'TOC \\o "1-2" \\h \\z \\u'), ("separate", None)]:
    if tag:
        f = OxmlElement("w:fldChar")
        f.set(qn("w:fldCharType"), tag)
        r._r.append(f)
    else:
        it = OxmlElement("w:instrText")
        it.set(qn("xml:space"), "preserve")
        it.text = txt
        r._r.append(it)
r2 = p.add_run("(clic droit → Mettre à jour les champs pour afficher le sommaire)")
r2.italic = True
f = OxmlElement("w:fldChar")
f.set(qn("w:fldCharType"), "end")
r2._r.append(f)
page_break()

D = ROOT / "docs"
# 1 ------------------------------------------------------------------
doc.add_heading("1. Résumé exécutif et problème", level=1)
render_md(D / "proposition.md", shift=2, drop_sections=("2. Utilisateurs", "3. Sources", "4. Architecture",
                                                         "5. Choix", "6. Critères", "7. Risques", "8. Planning"))
results = (D / "results.md").read_text(encoding="utf-8")
first = re.search(r"Trajets bruts : \*\*([\d  ]+)\*\*.*?valides après contrôles : \*\*([\d  ]+)\*\*", results)
para("**Ce qui a été réalisé.** Une chaîne complète *Collecter → Ingérer → Stocker → Traiter → Analyser → Prévoir → "
     "Visualiser → Sécuriser*, **déployée et exécutée sur un vrai tenant Azure / Microsoft Fabric** : 3 sources "
     "hétérogènes (archives CSV, API JSON temps réel, API météo), une zone d'atterrissage ADLS Gen2 reliée au Lakehouse "
     "par un raccourci OneLake, 6 notebooks Spark (médaillon Bronze/Silver/Gold puis schéma en étoile, 36 tables Delta), "
     "un pipeline Data Factory de 12 activités exécuté avec succès, un flux temps réel Eventstream → Eventhouse avec "
     "11 requêtes KQL et un tableau de bord temps réel de 16 tuiles, un modèle de prévision suivi dans MLflow avec "
     "promotion champion/challenger, un modèle sémantique Direct Lake (26 mesures DAX) et un rapport Power BI de 5 pages, "
     "une API REST et une application opérateur, des contrôles de sécurité (RBAC 3 personas, Key Vault, 3 Azure "
     "Policies dont le refus est démontré, classification des données documentée), une CI GitHub Actions et des tests. "
     "Les captures d'écran de chaque section sont les preuves du déploiement réel."
     + (f" Le traitement porte sur **{first.group(1)}** trajets réels, dont **{first.group(2)}** valides." if first else ""))
# 2 ------------------------------------------------------------------
doc.add_heading("2. Exigences fonctionnelles et utilisateurs", level=1)
render_md(D / "proposition.md", shift=2, drop_sections=("1. Problème", "3. Sources", "4. Architecture", "5. Choix",
                                                         "7. Risques", "8. Planning"))
doc.add_heading("Questions auxquelles le tableau de bord répond", level=2)
for q in ["Quelles stations sont vides, presque vides ou proches de la saturation en ce moment ?",
          "Quelles stations et quels horaires concentrent le plus de trajets ?",
          "Où la demande prévue justifie-t-elle une intervention prioritaire, et combien de vélos déplacer ?",
          "La météo et le jour de la semaine modifient-ils les volumes observés ?",
          "Combien de vélos les camions doivent-ils déplacer chaque jour, et dans quelles stations ?"]:
    doc.add_paragraph(q, style="List Number")
# 3 ------------------------------------------------------------------
page_break()
doc.add_heading("3. Sources de données, qualité et dictionnaire", level=1)
render_md(D / "proposition.md", shift=2, drop_sections=("1. Problème", "2. Utilisateurs", "4. Architecture", "5. Choix",
                                                         "6. Critères", "7. Risques", "8. Planning"))
render_md(D / "data_dictionary.md", shift=2)
doc.add_heading("Résultats des contrôles qualité", level=2)
sec = results.split("## 1.")[1].split("## 2.")[0]
tmp = D / "_tmp_report.md"  # in docs/ so that relative image links (figures/...) resolve
tmp.write_text("# x\n" + sec.split("\n", 1)[1], encoding="utf-8")
render_md(tmp, shift=2)
# 4 ------------------------------------------------------------------
page_break()
doc.add_heading("4. Architecture et choix technologiques", level=1)
add_image(D / "architecture.png", 17, "Figure 1 — Architecture de bout en bout (sources, ingestion, stockage, traitement, "
                                      "temps réel, restitution, sécurité transverse)")
render_md(D / "proposition.md", shift=2, drop_sections=("1. Problème", "2. Utilisateurs", "3. Sources", "6. Critères",
                                                         "7. Risques", "8. Planning"))
doc.add_heading("Ressources réellement déployées", level=2)
para("Abonnement *Azure for Students* (tenant de l'université) : seules 5 régions sont autorisées, d'où **Germany West "
     "Central** pour Azure ; l'espace Fabric `ws-smartbike-dev` tourne sur une capacité d'essai. Inventaire complet : "
     "section 10.")
fig("01_rg_ressources.png", "Groupe de ressources rg-smartbike-dev : stockage, Key Vault, Log Analytics (Germany West Central)")
fig("09b_fabric_workspace_items.png", "Espace de travail Fabric ws-smartbike-dev : Lakehouse, environnement Spark, notebooks")
doc.add_heading("Pourquoi ce service et pas un autre ?", level=2)
demo = (D / "demo_script.md").read_text(encoding="utf-8")
qa = demo.split("## Questions probables du jury")[1]
tmp.write_text("# x\n" + qa.split("\n", 1)[1], encoding="utf-8")
render_md(tmp, shift=2)
render_md(D / "cost_and_inventory.md", shift=2, drop_sections=("Inventaire", "Principaux postes", "Si les exigences"))
# 5 ------------------------------------------------------------------
page_break()
doc.add_heading("5. Ingestion batch et traitement Spark", level=1)
render_md(ROOT / "pipeline" / "README.md", shift=2)
doc.add_heading("Mise en œuvre dans Fabric", level=2)
para("**Zone d'atterrissage → Lakehouse sans copie.** Les fichiers bruts (167 archives et fichiers JSON, puis 180 "
     "instantanés GBFS) sont déposés dans le conteneur `landing` du compte ADLS Gen2. Un **raccourci OneLake** "
     "`Files/bronze` les rend visibles dans `lh_smartbike` sans les dupliquer.")
fig("10b_shortcut_preview.png", "Création du raccourci OneLake Files/bronze vers le conteneur ADLS landing")
fig("03_container_landing.png", "Conteneur landing du compte ADLS Gen2 (couche Bronze physique)")
para("**Environnement Spark.** L'environnement `env_smartbike` ajoute `pandera` (contrats de données) aux notebooks. "
     "`ortools` en a été retiré : sa version de protobuf cassait le MLflow intégré de Fabric (voir limites).")
fig("12_env_libraries.png", "Environnement env_smartbike : bibliothèques publiées depuis PyPI")
fig("13_nb01_notebook.png", "Notebook nb_01_bronze_to_silver dans Fabric, attaché au Lakehouse lh_smartbike")
para("**Pipeline `pl_smartbike_batch`** (généré par `infra/deploy_pipeline.py`) : copie du référentiel GBFS vers "
     "ADLS, puis les 6 notebooks enchaînés. Une pause de 90 s sépare deux notebooks : la capacité d'essai n'accepte "
     "qu'une session Spark à la fois (sinon HTTP 430). Le réentraînement du modèle est conditionné par le paramètre "
     "`retrain_model`.")
fig("pipeline_01_design.png", "Pipeline pl_smartbike_batch : 12 activités (Copy, notebooks, Wait, If Condition)")
fig("pipeline_02_run_succeeded.png", "Exécution réussie du pipeline : toutes les activités au vert")
fig("pipeline_04_run_gantt.png", "Diagramme de Gantt de l'exécution (durée de chaque notebook)")
para("**Résultat : 36 tables Delta** dans `lh_smartbike`, construites étape par étape :")
figs_row([("14a_lakehouse_after_nb02.png", "Après nb_01-02 : Silver + Gold"),
          ("14b_lakehouse_after_nb04.png", "Après nb_03-04 : ML, priorités, tournées"),
          ("14c_lakehouse_star_schema.png", "Après nb_06 : dimensions et faits")])
doc.add_heading("Notebooks Spark (médaillon)", level=2)
add_table([["Notebook", "Entrée → sortie", "Traitements principaux"],
           ["01 Bronze → Silver", "CSV, JSON GBFS, JSON météo → silver_trips, silver_stations, silver_weather_hourly, "
                                  "gold_data_quality", "schéma explicite (ID en texte), typage, dédoublonnage par "
                                                       "ride_id (fenêtre), 7 contrôles qualité motivés, réconciliation des "
                                                       "ID stations (short_name GBFS), explosion des tableaux météo"],
           ["02 Silver → Gold", "Silver → gold_station_hourly, gold_daily_kpis, gold_station_profile, "
                                "gold_hourly_pattern, gold_weather_effect",
            "grille complète station × heure (zéros explicites), jointure météo, KPI journaliers, rôle source/puits "
            "au pic du matin, heatmap, effet météo"],
           ["03 ML", "gold_station_hourly → gold_demand_forecast, gold_ml_metrics, encodages, journal de promotion",
            "split chronologique, encodages calculés sur l'entraînement seul, régression Poisson, MLflow, registre, "
            "champion/challenger"],
           ["04 Priorités", "GBFS live + prévision météo + modèle champion → gold_station_priority",
            "projection du stock à 2 h, risque, vélos à déplacer, score de priorité"],
           ["05 Agrégations avancées", "Silver/Gold → 9 tables Gold",
            "fenêtres glissantes 7 j, lag J-1/S-1, rangs, somme cumulée (rééquilibrage), CUBE + grouping_id, "
            "percentiles p50/p90/p99, ntile, matrice O-D + haversine, grille spatiale ~1 km, histogrammes cumulés"],
           ["06 Schéma en étoile", "Silver/Gold + historique GBFS → dim_station, dim_date, dim_time, dim_weather, "
                                   "5 tables fact_*",
            "clés entières, grain explicite par table de faits, disponibilité des stations (relevés 5 min), "
            "stress journalier, risque à 2 h — modèle des deux problèmes : pénurie de vélos et capacité"]])
for title, a, b in [("Usage", "## 2.", "## 3."), ("Stations", "## 3.", "## 4."), ("Effet de la météo", "## 4.", "## 5."),
                    ("Agrégations avancées (notebook 05)", "## 7.", "## 8.")]:
    if a in results:
        doc.add_heading(title, level=2)
        body = results.split(a, 1)[1]
        body = body.split(b, 1)[0] if b in body else body
        tmp.write_text("# x\n" + body.split("\n", 1)[1], encoding="utf-8")
        render_md(tmp, shift=2)
# 6 ------------------------------------------------------------------
page_break()
doc.add_heading("6. Architecture temps réel et analyse KQL", level=1)
para("Un collecteur Python (`scripts/gbfs_collector.py`) interroge l'API GBFS toutes les 60 secondes, n'envoie que les "
     "stations dont l'état a changé (÷8 événements) plus un instantané complet toutes les 15 minutes, et publie des "
     "événements JSON vers le *custom endpoint* d'un **Eventstream** (protocole Event Hub). La chaîne de connexion est lue "
     "dans **Azure Key Vault** avec `DefaultAzureCredential` — jamais dans le code. L'Eventstream route les événements vers "
     "la table `StationStatus` d'un **Eventhouse** (mapping JSON, rétention 30 jours, cache chaud 7 jours). Deux vues "
     "matérialisées (`LatestStationStatus`, `StationHourly`) servent le tableau de bord temps réel à faible coût.")
add_table([["Requête", "Question", "Technique KQL"],
           ["Q1 / Q1b", "Stations vides, presque vides, saturées maintenant", "vue matérialisée arg_max, case()"],
           ["Q2", "Santé du réseau par fenêtre de 15 min", "**fenêtre temporelle** bin(15m) + arg_max par fenêtre"],
           ["Q3", "Stations qui se vident le plus vite (minutes avant rupture)", "arg_min / arg_max, taux de vidage"],
           ["Q4", "Pics / creux anormaux d'activité", "make-series + series_decompose_anomalies"],
           ["Q5", "Taux de remplissage moyen, moyenne glissante 1 h", "prev() sur fenêtres de 15 min"],
           ["Q6", "Qualité du flux (stations muettes, hors service)", "datetime_diff, countif"],
           ["Q8", "Stations restées le plus longtemps indisponibles aujourd'hui", "fonction stockée, next()"],
           ["Q9", "Stations vides sur fenêtre glissante 30 min (pas 5 min)", "**fenêtre glissante** range + mv-expand"],
           ["Q10", "Prévision du nombre de stations vides à 6 h", "series_decompose_forecast"],
           ["Q11", "Départs live vs historique de la même heure", "prev() + lien avec la table Gold"],
           ["ALERT-1/2/3", "Station très utilisée vide ≥ 10 min · > 8 % du réseau en rupture · collecteur arrêté",
            "règles Activator → Teams / e-mail"]])
para("Fichiers : `kql/01_create_tables.kql` (table, mapping, politiques, vue matérialisée), `kql/02_queries.kql` "
     "(Q1-Q7), `kql/03_alerts.kql` (vue horaire, fonctions, Q8-Q11, alertes).")
doc.add_heading("Mise en œuvre dans Fabric", level=2)
para("Eventhouse, Eventstream et tableau de bord sont créés par API REST (`infra/deploy_realtime.py`, "
     "`infra/deploy_rt_dashboard.py`). Le réseau du campus bloque le port AMQP 5671 : le collecteur publie donc en "
     "**AMQP sur WebSocket (port 443)**. Le tableau de bord `rtd_smartbike_live` (16 tuiles, rafraîchi toutes les "
     "30 s) a deux pages : *En direct* (KPI, carte, fenêtres de 15 min, stations à visiter) et *Analyses* (moyenne "
     "glissante 1 h, fenêtre glissante 30 min, anomalies, indisponibilités, qualité du flux).")
fig("realtime/es_01_eventstream_topologie.png", "Eventstream es_smartbike_status : custom endpoint → Eventhouse (table "
                                                "StationStatus)")
fig("realtime/rtd_01_en_direct_haut.png", "Tableau de bord temps réel, page En direct : KPI, carte des stations à surveiller")
fig("realtime/rtd_02_en_direct_bas.png", "Page En direct (suite) : fenêtres de 15 min, stations qui se vident, stations "
                                         "à visiter")
fig("realtime/rtd_03_analyses_temporelles.png", "Page Analyses : moyenne glissante, fenêtre glissante 30 min, anomalies")
# 7 ------------------------------------------------------------------
page_break()
doc.add_heading("7. Modèle Power BI, KPI et enseignements", level=1)
para("Le modèle sémantique **`sm_smartbike_star`** (mode **Direct Lake** : lecture directe des fichiers Delta de "
     "OneLake, sans import ni rafraîchissement planifié) et le rapport **`rpt_smartbike`** sont déployés par API REST "
     "(`powerbi/deploy_semantic_model.py`, définition TMDL ; `powerbi/deploy_report.py`, format PBIR). Le modèle suit "
     "le schéma en étoile du notebook 06 et contient **26 mesures DAX**, rangées par problème.")
fig("powerbi/pbi_00a_new_semantic_model.png", "Choix des tables du modèle Direct Lake (dimensions et faits du schéma en "
                                              "étoile)", 9)
fig("powerbi/pbi_00b_model_view.png", "Vue modèle de sm_smartbike_star : 4 dimensions, 5 tables de faits, relations 1 → *")
fig("powerbi/pbi_00c_measures.png", "Mesures DAX organisées par dossier : pénurie de vélos, capacité de réception, général", 7)
doc.add_heading("Les 5 pages du rapport rpt_smartbike", level=2)
para("Chaque page répond à une question métier. Les filtres de station sont synchronisés entre les pages.")
for name, q, cap in [
        ("pbi_01_p1_overview.png", "Quel est l'état global du réseau ?",
         "Page 1 — Vue d'ensemble : 2 481 stations, relevés GBFS toutes les 5 min, 15 M trajets"),
        ("pbi_02_p2_shortage.png", "Où et quand les stations manquent-elles de vélos ?",
         "Page 2 — Pénurie de vélos : % du temps vide, stations et heures les plus touchées"),
        ("pbi_03_p3_docking.png", "Où et quand ne peut-on plus rendre un vélo ?",
         "Page 3 — Capacité de réception : % du temps pleine, places à prévoir"),
        ("pbi_04_p4_demand.png", "Quelle demande attendre et le modèle est-il fiable ?",
         "Page 4 — Demande & prévision ML : départs et arrivées prévus par le champion Extra Trees"),
        ("pbi_05_p5_actions.png", "Où intervenir dans les 2 prochaines heures ?",
         "Page 5 — Plan d'action 2 h : stations à risque et vélos à déplacer par camion")]:
    para(f"**{q}**")
    doc.paragraphs[-1].paragraph_format.keep_with_next = True  # question stays on the page of its screenshot
    fig("powerbi/" + name, cap)
doc.add_heading("Conception du modèle", level=2)
render_md(ROOT / "powerbi" / "README_powerbi.md", shift=2,
          drop_sections=("2. Pages", "Page ", "Tables Gold", "3. Tableau"))
# 8 ------------------------------------------------------------------
page_break()
doc.add_heading("8. Sécurité et gouvernance", level=1)
render_md(ROOT / "security" / "README_security.md", shift=2, drop_sections=("7. Coûts",))
doc.add_heading("Preuves dans le portail Azure", level=2)
para("**Attributions de rôles réellement en place** (vérifiées avec `az role assignment list`, 19/12/2026) : les rôles du "
     "Data Engineer sont posés sur les **ressources** et non sur le groupe, ce qui limite encore la portée.")
add_table([["Membre (persona)", "Rôle Azure", "Portée"],
           ["Rania BOUAROUA (Admin)", "Owner", "abonnement (hérité sur rg-smartbike-dev)"],
           ["Rania BOUAROUA (Admin)", "Storage Blob Data Owner · Key Vault Secrets Officer",
            "stsmartbikedevrb26 · kv-smartbike-dev-rb26"],
           ["Salma BENMOUMA (Data Engineer)", "Storage Blob Data Contributor", "compte de stockage stsmartbikedevrb26"],
           ["Salma BENMOUMA (Data Engineer)", "Key Vault Secrets User", "coffre kv-smartbike-dev-rb26"],
           ["Oumaima GASSI (Analyst)", "Reader", "groupe de ressources rg-smartbike-dev (métadonnées uniquement)"]])
fig("06_iam.png", "Contrôle d'accès (IAM) de rg-smartbike-dev : Owner (admin) et Reader (Analyst) ; les rôles du Data "
                  "Engineer, posés sur le stockage et le coffre, n'apparaissent pas à ce niveau")
fig("04_keyvault.png", "Key Vault kv-smartbike-dev-rb26 : modèle de permissions Azure RBAC (pas de stratégies d'accès "
                       "par coffre)")
fig("02_storage_config.png", "Compte de stockage : transfert sécurisé obligatoire, accès anonyme aux blobs et accès par "
                             "clé de compte désactivés")
fig("02b_storage_tls.png", "Compte de stockage : version TLS minimale 1.2")
fig("05_policies.png", "Azure Policy : 3 définitions personnalisées assignées, 100 % des ressources conformes")
fig("11_policy_deny_demo.png", "Démonstration Azure Policy (validation seule) : 3 demandes non conformes refusées, 1 "
                               "demande conforme acceptée")
fig("07_log_analytics.png", "Espace Log Analytics log-smartbike-dev (Germany West Central) avec les tags obligatoires du projet")
doc.add_heading("Rôles dans l'espace de travail Fabric", level=2)
para("Les mêmes personas sont appliquées dans l'espace de travail **ws-smartbike-dev** (attributions ajoutées le 20/12/2026 "
     "via l'API REST Fabric `roleAssignments`, puis vérifiées en se connectant avec chaque compte). Tous les membres voient les "
     "mêmes éléments ; ce sont les **actions disponibles** qui changent.")
add_table([["Action", "Rania (Admin)", "Salma (Contributor)", "Oumaima (Viewer)"],
           ["Gérer l'accès (ajouter / retirer des membres)", "oui", "non", "non"],
           ["Créer un élément, importer", "oui", "oui", "non"],
           ["Exécuter un notebook (Run all), se connecter à Spark", "oui", "oui", "non (grisé)"],
           ["Partager un élément", "oui", "non (grisé)", "non (grisé)"]])
fig("14_fabric_workspace_roles.png", "Le même espace Fabric vu par les 3 comptes : barre d'outils de l'espace de travail puis "
                                     "d'un notebook ; les commandes disponibles suivent le rôle (moindre privilège)")
# 9 ------------------------------------------------------------------
page_break()
doc.add_heading("9. Machine Learning et extensions avancées", level=1)
for a, b in [("## 5.", "## 6."), ("## 6.", "## 7."), ("## 8.", "## 99.")]:
    if a in results:
        body = results.split(a, 1)[1]
        body = body.split(b, 1)[0] if b in body else body
        title, rest = body.split("\n", 1)
        doc.add_heading(title.strip(), level=2)
        tmp.write_text("# x\n" + rest, encoding="utf-8")
        render_md(tmp, shift=2)
doc.add_heading("Extensions (bonus)", level=2)
add_table([["Extension", "Réalisation", "Preuve"],
           ["Sélection de modèle", "7 algorithmes (linéaires, réseau de neurones, forêts, gradient boosting) comparés sur "
                                 "une semaine de validation, test utilisé une seule fois", "notebook 03 §3, résultats §5.1"],
           ["MLOps", "registre MLflow, alias challenger → champion seulement s'il bat le champion et la baseline, "
                     "tags de validation, journal gold_model_promotion_log", "notebook 03 §5, onglet Modèle de l'app"],
           ["CI/CD", "GitHub Actions : lint (ruff), tests (pytest), validation JSON, détection de secrets, "
                     "notebooks Fabric synchronisés", ".github/workflows/ci.yml"],
           ["Application / API", "API REST FastAPI (KPI, priorités, station, live, prédiction, flux O-D, modèle) protégée "
                                 "par clé ; application opérateur Streamlit (carte des risques, tournée, rééquilibrage, "
                                 "flux, prévision « et si » météo)", "app/api.py, app/dashboard.py"],
           ["Surveillance / alertes", "6 règles (qualité, flux, opérationnel, dérive du modèle) → journal + webhook Teams, "
                                      "code retour pour les pipelines ; 3 règles Activator sur l'Eventhouse",
            "scripts/alert_monitor.py, kql/03_alerts.kql"],
           ["Gouvernance avancée", "policy-as-code (3 Azure Policies déployées, refus démontré) ; classification "
                                   "des données et lignage conçus (Purview non déployé : licence indisponible), "
                                   "rétention", "security/, figures de la section 8"],
           ["Agrégations avancées", "fenêtres, CUBE, percentiles, O-D, spatial, rééquilibrage", "notebook 05"],
           ["Risque probabiliste", "Monte Carlo sur demande de Poisson, capacité utilisable, P(vide/pleine)",
            "smartbike/risk.py"],
           ["Tournées camion", "collecte-livraison avec capacité, OR-Tools, +59 % de vélos déplacés vs liste (exécution "
                                "locale ; dans Fabric, liste de priorités sans OR-Tools)", "smartbike/routing.py"],
           ["Fiabilité des alertes", "backtest walk-forward sur l'historique GBFS réel, calibration",
            "scripts/backtest_alerts.py"],
           ["Ingénierie", "package testé, contrats de données, API durcie, Docker non-root, benchmark, CI",
            "Dockerfile, tests/, docs/benchmark.md"]])
doc.add_heading("Décisions d'architecture (ADR)", level=2)
render_md(D / "decisions.md", shift=2)
# 10 -----------------------------------------------------------------
page_break()
doc.add_heading("10. Coûts, limites, passage à l'échelle et suite", level=1)
render_md(D / "cost_and_inventory.md", shift=2, drop_sections=("Convention de nommage",))
para("**Coût constaté.** L'abonnement *Azure for Students* est partagé avec d'autres projets de cours. Les deux postes "
     "facturés (48,25 $ et 3,62 $) sont des ressources du groupe `RSS` (autre projet) ; les trois ressources de "
     "`rg-smartbike-dev` (stockage, Log Analytics, Key Vault) figurent bien dans le relevé de consommation mais sont "
     "regroupées dans « Others : 0,00 $ ». Le coût Azure de SmartBike est donc **négligeable (< 0,01 $)** ; Fabric tourne "
     "sur une capacité d'essai gratuite.")
fig("08_subscription_costs.png", "Coûts de l'abonnement : 48,25 $ et 3,62 $ proviennent d'un autre projet (groupe RSS) ; "
                                 "les ressources SmartBike sont dans « Others » (0,00 $)")
doc.add_heading("Limites assumées", level=2)
readme = (ROOT / "README.md").read_text(encoding="utf-8")
lim = readme.split("## Limites assumées")[1].split("\n## ")[0]
tmp.write_text("# x\n" + lim, encoding="utf-8")
render_md(tmp, shift=2)
para("**Contraintes rencontrées pendant le déploiement Fabric** (capacité d'essai) : une seule session Spark à la "
     "fois (HTTP 430, d'où les pauses du pipeline) ; limitation de capacité (*Capacity is throttled*, HTTP 429) qui a "
     "imposé de déployer le modèle et le rapport Power BI par API ; conflit de protobuf entre `ortools` et le MLflow "
     "intégré (OR-Tools retiré de l'environnement Fabric) ; pas d'alias dans le registre MLflow de Fabric (rôle "
     "champion porté par un tag).")
doc.add_heading("Améliorations envisagées", level=2)
for s_ in ["Collecter l'historique GBFS plusieurs mois pour modéliser directement le stock (et non plus les flux).",
           "Corriger la demande censurée : estimer la demande perdue quand une station est vide.",
           "Météo par zone (plusieurs points) et calendrier d'événements (concerts, matchs, jours fériés).",
           "Tournées camion : fenêtres horaires par station et replanification en continu pendant la tournée.",
           "Déplacer le score dans l'Eventhouse (modèle ONNX) pour une latence inférieure à la minute."]:
    doc.add_paragraph(s_, style="List Bullet")
# 11 -----------------------------------------------------------------
page_break()
doc.add_heading("11. Reproductibilité et nettoyage", level=1)
render_md(D / "reproducibility.md", shift=2)
tmp.unlink(missing_ok=True)

# footer with page numbers
for s in doc.sections:
    fp = s.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = fp.add_run("SmartBike AI — rapport technique · page ")
    run.font.size, run.font.color.rgb = Pt(8), GREY
    r = fp.add_run()
    for tag, txt in [("begin", None), (None, "PAGE"), ("end", None)]:
        if tag:
            f = OxmlElement("w:fldChar")
            f.set(qn("w:fldCharType"), tag)
            r._r.append(f)
        else:
            it = OxmlElement("w:instrText")
            it.text = txt
            r._r.append(it)
    r.font.size = Pt(8)

doc.save(OUT)
print(f"written {OUT}")

# ------------------------------------------------------------------ PDF through Microsoft Word (Windows), TOC refreshed
if sys.platform == "win32" and "--no-pdf" not in sys.argv:
    pdf = OUT.with_suffix(".pdf")
    ps = (f"$w = New-Object -ComObject Word.Application; $w.Visible = $false; "
          f"$d = $w.Documents.Open('{OUT}'); $d.TablesOfContents | ForEach-Object {{ $_.Update() }}; "
          f"$d.Fields.Update() | Out-Null; $d.Save(); $d.SaveAs([ref]'{pdf}', [ref]17); $d.Close(); $w.Quit()")
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=300)
    print(f"written {pdf}" if pdf.exists() else f"[warn] PDF export failed: {res.stderr[-400:]}")
