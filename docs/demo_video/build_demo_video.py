"""Builds the SmartBike AI demo video (fallback for the defense) from real screenshots + French TTS narration.

    python docs/demo_video/build_demo_video.py      # -> docs/demo_video/SmartBike_AI_demo.mp4

Each scene = one screenshot (taken live in Fabric on 19/12/2026, or a deployment capture from docs/screenshots),
a title bar, a short on-screen message and a spoken narration (Windows voice "Microsoft Hortense", fr-FR).
Needs: Pillow, imageio-ffmpeg (ffmpeg binary), Windows System.Speech.
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import wave

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHOTS = ROOT / "docs" / "screenshots"
LIVE = SHOTS / "demo_live"            # screenshots taken live for this video
BUILD = HERE / "_build"
OUT = HERE / "SmartBike_AI_demo.mp4"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
W, H, TOP, BOTTOM = 1920, 1080, 96, 170
NAVY, SKY, WHITE, GREY = (11, 16, 32), (56, 189, 248), (255, 255, 255), (170, 180, 195)
F = "C:/Windows/Fonts/segoeui.ttf"
FB = "C:/Windows/Fonts/segoeuib.ttf"

TEAM = "Rania BOUAROUA · Salma BENMOUMA · Oumaima GASSI · Leonce Pharell Sandy THEUREAU MENDOME"

# (image or None for a title card, title, on-screen message, narration)
SCENES = [
    (None, "SmartBike AI", "Anticiper le manque de vélos et de places dans les stations Citi Bike de New York",
     "SmartBike AI. Démonstration de bout en bout de notre plateforme de données sur Microsoft Azure et Microsoft "
     "Fabric, pour le cours Design of Cloud Data-Driven Applications."),
    (ROOT / "docs" / "architecture.png", "1. Problème et architecture",
     "Deux problèmes : station vide (impossible de louer) · station pleine (impossible de rendre)",
     "Chaque jour, des usagers trouvent une station vide et ne peuvent pas louer de vélo, ou une station pleine et ne "
     "peuvent pas le rendre. Notre chaîne collecte trois sources, les ingère, les stocke en couches Bronze, Silver et "
     "Gold, les traite avec Spark, les analyse en temps réel avec KQL, prévoit la demande et restitue le tout dans "
     "Power BI, avec une sécurité transverse."),
    (LIVE / "01_workspace.jpg", "2. L'espace de travail Fabric",
     "ws-smartbike-dev : Lakehouse, 6 notebooks, pipeline, Eventhouse, Eventstream, rapports",
     "Tout est déployé dans l'espace de travail Fabric ws-smartbike-dev : le Lakehouse, l'environnement Spark, les six "
     "notebooks, le pipeline, l'Eventhouse et sa base KQL, l'Eventstream, le modèle sémantique et les rapports."),
    (SHOTS / "10b_shortcut_preview.png", "3. Les sources de données",
     "CSV Citi Bike (15 M trajets) · API JSON GBFS temps réel · API météo · raccourci OneLake vers ADLS",
     "Trois sources hétérogènes : les archives CSV de Citi Bike, quinze millions de trajets d'août à octobre 2026, "
     "l'API JSON temps réel GBFS, et l'API météo Open-Meteo. Les fichiers bruts arrivent dans un compte ADLS Gen2, "
     "relié au Lakehouse par un raccourci OneLake, sans aucune copie."),
    (LIVE / "02_pipeline.jpg", "4. Ingestion batch : le pipeline",
     "pl_smartbike_batch : 12 activités · pauses de 90 s · paramètre retrain_model",
     "Le pipeline pl_smartbike_batch enchaîne douze activités : la copie du référentiel GBFS, puis les six notebooks. "
     "Une pause de quatre-vingt-dix secondes sépare deux notebooks, car la capacité d'essai n'accepte qu'une session "
     "Spark à la fois. Le réentraînement du modèle est déclenché par un paramètre."),
    (LIVE / "03_pipeline_runs.jpg", "4. Ingestion batch : exécutions réussies",
     "Exécutions du 30/11/2026 : Succeeded",
     "Voici l'historique : les exécutions complètes du pipeline se sont terminées avec succès."),
    (SHOTS / "pipeline_04_run_gantt.png", "4. Ingestion batch : durée de chaque étape",
     "Diagramme de Gantt de l'exécution",
     "Le diagramme de Gantt montre la durée de chaque notebook. Les notebooks écrivent en mode overwrite : relancer le "
     "pipeline donne le même résultat."),
    (LIVE / "04_data_quality.jpg", "5. Spark : contrôles qualité",
     "15 264 865 trajets valides (99,66 %) · 2 458 stations rapprochées (99,1 %)",
     "Le notebook Bronze vers Silver applique des contrôles qualité motivés. Sur les données brutes, quinze millions "
     "deux cent soixante-quatre mille trajets sont valides, soit quatre-vingt-dix-neuf virgule sept pour cent. Les "
     "rejets sont comptés : quarante-deux mille trajets sans station d'arrivée, quatre-vingt-un de plus de vingt-quatre "
     "heures. Et quatre-vingt-dix-neuf pour cent des stations sont rapprochées avec le référentiel GBFS."),
    (LIVE / "05_fact_table.jpg", "5. Spark : schéma en étoile",
     "36 tables Delta · 4 dimensions · 5 tables de faits (ici : disponibilité des stations toutes les 5 min)",
     "Le notebook six réorganise la couche Gold en schéma en étoile : quatre dimensions, station, date, heure et météo, "
     "et cinq tables de faits. Ici, la disponibilité de chaque station toutes les cinq minutes : vélos et places "
     "libres. Au total, trente-six tables Delta."),
    (LIVE / "06_eventstream.jpg", "6. Temps réel : Eventstream",
     "Collecteur Python → Eventstream → Eventhouse · ~300 événements / minute",
     "Passons au temps réel. Un collecteur Python interroge l'API GBFS chaque minute et n'envoie que les stations qui "
     "ont changé, environ trois cents événements par minute. L'Eventstream les reçoit, comme on le voit ici en "
     "direct, et les route vers l'Eventhouse."),
    (LIVE / "07_kql_q1.jpg", "6. Temps réel : requête KQL Q1",
     "En direct : 254 stations vides · 407 presque vides · 158 pleines",
     "Dans la base KQL, la requête Q1 donne l'état du réseau à cet instant : deux cent cinquante-quatre stations "
     "vides, quatre cent sept presque vides et cent cinquante-huit pleines. Elle lit une vue matérialisée qui garde "
     "le dernier relevé de chaque station."),
    (LIVE / "08_rtd_live.jpg", "6. Temps réel : tableau de bord en direct",
     "rtd_smartbike_live : KPI, carte des stations à surveiller · rafraîchi toutes les 30 s",
     "Le tableau de bord temps réel se rafraîchit toutes les trente secondes : stations vides, presque vides, "
     "saturées, vélos disponibles, fraîcheur des données, et la carte des stations à surveiller dans New York."),
    (LIVE / "09_rtd_analyses.jpg", "6. Temps réel : analyses temporelles",
     "Moyenne glissante 1 h · fenêtre glissante 30 min · détection d'anomalies",
     "La deuxième page montre les analyses temporelles en KQL : moyenne glissante sur une heure, fenêtre glissante "
     "de trente minutes, détection d'anomalies d'activité et contrôle qualité du flux."),
    (LIVE / "10_pbi_overview.jpg", "7. Power BI : vue d'ensemble",
     "Modèle Direct Lake · 2 482 stations · 7,4 % du temps vide · 6,3 % du temps pleine",
     "Le rapport Power BI repose sur un modèle Direct Lake qui lit directement les tables Delta. Vue d'ensemble : "
     "deux mille quatre cent quatre-vingt-deux stations suivies, vides sept virgule quatre pour cent du temps, "
     "pleines six virgule trois pour cent du temps."),
    (LIVE / "11_pbi_shortage.jpg", "7. Question 1 : où et quand manque-t-il des vélos ?",
     "Pic de pénurie à midi · Audubon Ave & W 192 St vide 95,6 % du temps",
     "Première question métier : où et quand les stations manquent-elles de vélos ? La pénurie culmine vers midi, "
     "et certaines stations du nord de Manhattan, comme Audubon Avenue et 192e rue, sont vides plus de quatre-vingt-"
     "quinze pour cent du temps : ce sont elles qu'il faut réapprovisionner en priorité."),
    (LIVE / "12_pbi_docking.jpg", "7. Capacité de réception",
     "Saturation en soirée · 15,8 % du temps avec 2 places ou moins",
     "Le problème inverse, la capacité de réception : les stations se remplissent surtout en soirée, et quinze virgule "
     "huit pour cent du temps il reste deux places ou moins."),
    (LIVE / "13_pbi_demand.jpg", "7. Demande et prévision ML",
     "Départs réels 1,18 M vs prévus 1,18 M sur la période de test",
     "La page Demande compare les départs réels et prévus par notre modèle sur la période de test : un million cent "
     "quatre-vingt mille dans les deux cas, avec le même profil horaire."),
    (LIVE / "14_pbi_actions.jpg", "7. Question 2 : où intervenir dans les 2 prochaines heures ?",
     "586 stations à risque · 7 536 vélos à déplacer · liste priorisée pour le camion",
     "Deuxième question métier : où intervenir dans les deux prochaines heures ? Cinq cent quatre-vingt-six stations "
     "sont à risque et sept mille cinq cents vélos sont à déplacer. La liste est triée par priorité, avec la "
     "probabilité d'être vide ou pleine et le nombre de vélos à retirer ou à apporter."),
    (LIVE / "15_mlflow.jpg", "8. Machine learning : MLflow",
     "32 exécutions · 7 algorithmes comparés · Extra Trees champion (déviance de Poisson)",
     "Les prévisions viennent d'un modèle suivi dans MLflow : trente-deux exécutions, sept algorithmes comparés sur "
     "un découpage chronologique. Extra Trees a été promu champion sur la déviance de Poisson, et il n'est promu que "
     "s'il bat le champion actuel et la baseline."),
    (SHOTS / "06_iam.png", "9. Sécurité : identités et rôles",
     "RBAC en moindre privilège · Data Engineer sur le stockage et le coffre · Analyst en lecture",
     "Côté sécurité, les rôles suivent le moindre privilège : l'administrateur est propriétaire, la data engineer a "
     "des rôles posés uniquement sur le compte de stockage et sur le Key Vault, l'analyste est en lecture seule. "
     "Aucun secret n'est dans le code."),
    (SHOTS / "11_policy_deny_demo.png", "9. Sécurité : Azure Policy",
     "3 demandes non conformes refusées · 1 demande conforme acceptée",
     "Trois Azure Policies sont appliquées : régions autorisées, tag projet obligatoire et interdiction de l'accès "
     "public aux blobs. La démonstration le prouve : trois demandes non conformes sont refusées, la demande conforme "
     "est acceptée."),
    (None, "10. Limites, coûts et suite",
     "Demande perdue non observable · 3 mois de données · coût Azure ≈ 0 $ · Fabric en essai",
     "Pour conclure : nos limites sont la demande perdue quand une station est vide, qui n'est pas observable, trois "
     "mois de données et une météo d'un seul point. Le coût Azure est négligeable et Fabric tourne sur une capacité "
     "d'essai. Prochaines étapes : plus d'historique de stocks, et le calcul du score directement dans l'Eventhouse. "
     "Merci de votre attention."),
]


def font(size: int, bold: bool = False):
    return ImageFont.truetype(FB if bold else F, size)


def wrap(draw, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + [cur]


def frame(i: int, n: int, img, title: str, msg: str) -> Image.Image:
    c = Image.new("RGB", (W, H), NAVY)
    d = ImageDraw.Draw(c)
    if img is None:  # title card
        d.text((W // 2, 380), title, font=font(96, True), fill=WHITE, anchor="mm")
        y = 500
        for ln in wrap(d, msg, font(40), 1500):
            d.text((W // 2, y), ln, font=font(40), fill=SKY, anchor="mm")
            y += 56
        if i == 0:
            d.text((W // 2, 700), TEAM, font=font(30), fill=GREY, anchor="mm")
            d.text((W // 2, 750), "Design of Cloud Data-Driven Applications · 2026/2027 · Pr. Ibrahim RAHHAL",
                   font=font(28), fill=GREY, anchor="mm")
        return c
    d.rectangle([0, 0, W, TOP], fill=(17, 26, 48))
    d.text((40, TOP // 2), title, font=font(42, True), fill=WHITE, anchor="lm")
    d.text((W - 40, TOP // 2), f"SmartBike AI · {i}/{n - 1}", font=font(28), fill=GREY, anchor="rm")
    shot = Image.open(img).convert("RGB")
    box_w, box_h = W - 80, H - TOP - BOTTOM - 30
    r = min(box_w / shot.width, box_h / shot.height)
    shot = shot.resize((int(shot.width * r), int(shot.height * r)), Image.LANCZOS)
    c.paste(shot, ((W - shot.width) // 2, TOP + 15 + (box_h - shot.height) // 2))
    d.rectangle([0, H - BOTTOM, W, H], fill=(17, 26, 48))
    d.rectangle([0, H - BOTTOM, 8, H], fill=SKY)
    y = H - BOTTOM + 30
    for ln in wrap(d, msg, font(38, True), W - 120)[:3]:
        d.text((60, y), ln, font=font(38, True), fill=SKY)
        y += 50
    return c


def tts(texts: list[str]) -> None:
    """All narrations in one PowerShell call (System.Speech, voice Hortense)."""
    spec = BUILD / "tts.json"
    spec.write_text(json.dumps([{"text": t, "out": str(BUILD / f"s{k:02d}.wav")} for k, t in enumerate(texts)],
                               ensure_ascii=False), encoding="utf-8")
    ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          "$s.SelectVoice('Microsoft Hortense Desktop'); $s.Rate = 0; "
          f"$items = Get-Content -Raw -Encoding UTF8 '{spec}' | ConvertFrom-Json; "
          "foreach ($it in $items) { $s.SetOutputToWaveFile($it.out); $s.Speak($it.text) }; $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    tts([s[3] for s in SCENES])
    parts = []
    for k, (img, title, msg, _) in enumerate(SCENES):
        png, wav, mp4 = BUILD / f"s{k:02d}.png", BUILD / f"s{k:02d}.wav", BUILD / f"s{k:02d}.mp4"
        frame(k, len(SCENES), img, title, msg).save(png)
        with wave.open(str(wav)) as w:
            dur = w.getnframes() / w.getframerate() + 1.2  # short pause after each sentence
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-i", str(png), "-i", str(wav),
                        "-filter_complex", "[1:a]apad[a]", "-map", "0:v", "-map", "[a]", "-t", f"{dur:.2f}",
                        "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p", "-r", "25",
                        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", str(mp4)], check=True)
        parts.append(mp4)
        print(f"scene {k:2d} {dur:5.1f} s  {title}")
    lst = BUILD / "list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", "-movflags", "+faststart", str(OUT)], check=True)
    print("written", OUT)


if __name__ == "__main__":
    main()
