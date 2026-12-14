"""Resumen diario por email: lo de las últimas 24 h, agrupado por país, con las cifras."""
import html
import json
import os
import re
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"


def construir_html(items, dashboard_url=""):
    meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
    hoy = datetime.now(timezone(timedelta(hours=4))).strftime("%d/%m/%Y")
    partes = [f"<div style='font-family:-apple-system,Segoe UI,Arial,sans-serif;max-width:640px;margin:auto;color:#1a1a1a'>"
              f"<h2 style='margin-bottom:4px'>Radar Golfo · {hoy}</h2>"
              f"<p style='color:#666;margin-top:0'>{len(items)} novedades en las últimas 24 h"
              + (f" · <a href='{dashboard_url}'>abrir dashboard</a>" if dashboard_url else "") + "</p>"]
    for cod, nombre in meta["paises"].items():
        del_pais = [i for i in items if cod in i["paises"]]
        if not del_pais:
            continue
        del_pais.sort(key=lambda i: (-i["importancia"], i["fecha"]))
        partes.append(f"<h3 style='border-bottom:2px solid #0a6;padding-bottom:4px'>{html.escape(nombre)}</h3>")
        for i in del_pais[:10]:
            estrella = "🔴 " if i["importancia"] >= 4 else ""
            url = i.get("url") or i.get("link_rss")
            partes.append(
                f"<p style='margin:10px 0'>{estrella}<a href='{html.escape(url)}' style='color:#0a58ca;font-weight:600;text-decoration:none'>"
                f"{html.escape(i.get('titular_es') or i['titulo'])}</a>"
                + (f"<br><span style='color:#999;font-size:12px' dir='auto'>{html.escape(i['titulo'])}</span>"
                   if i.get('titular_es') and i['titular_es'] != i['titulo'] else "")
                + f"<br><span style='color:#777;font-size:12px'>{html.escape(i['fuente'])} · "
                f"{'Opinión' if i.get('opinion') else html.escape(i['categoria_etiqueta'])}</span>"
                + (f"<br><span style='font-size:14px'>{html.escape(i['resumen'])}</span>" if i.get("resumen") else ""))
            for c in i.get("cifras", [])[:4]:
                prev = " (prev.)" if c.get("prevision") else ""
                partes.append(f"<br><span style='font-size:13px;background:#eef7f1;padding:1px 6px;border-radius:4px'>📊 "
                              f"{html.escape(c['indicador'])}: <b>{c['valor']:g} {html.escape(str(c['unidad']))}</b> "
                              f"{html.escape(str(c['periodo']))}{prev}</span>")
            partes.append("</p>")
    partes.append("</div>")
    return "".join(partes)


def cargar_items():
    """items.json (GitHub) + analisis.json (n8n) unidos."""
    items = json.loads((DATA / "items.json").read_text(encoding="utf-8"))
    try:
        analisis = json.loads((DATA / "analisis.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        analisis = {}
    for i in items:
        a = analisis.get(i["id"])
        i.setdefault("cifras", [])
        if a:
            i.update(resumen=a.get("resumen", ""), importancia=a.get("imp", i["importancia"]),
                     relevante=a.get("r", True), cifras=a.get("cifras", []))
    return items


def main():
    items = cargar_items()
    desde = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    cfg = (Path(__file__).resolve().parent.parent / "config" / "sources.yaml").read_text(encoding="utf-8")
    m = re.search(r"^importancia_min_email:\s*(\d)", cfg, re.M)
    minimo = int(m.group(1)) if m else 3
    recientes = [i for i in items if i.get("visto", i["fecha"]) >= desde and i.get("relevante", True)
                 and i.get("importancia", 0) >= minimo and not i.get("opinion")]
    if any(i.get("ia_ok") for i in recientes):  # si la IA ha funcionado, solo lo revisado por ella
        recientes = [i for i in recientes if i.get("ia_ok")]
    if not recientes:
        print("Nada nuevo; no se envía email")
        return
    cuerpo = construir_html(recientes, os.environ.get("DASHBOARD_URL", ""))
    msg = MIMEText(cuerpo, "html", "utf-8")
    msg["Subject"] = f"Radar Golfo · {len(recientes)} novedades"
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = os.environ.get("DIGEST_TO", os.environ["SMTP_USER"])
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    with smtplib.SMTP_SSL(host, int(os.environ.get("SMTP_PORT", "465"))) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
        s.send_message(msg)
    print(f"Email enviado con {len(recientes)} novedades")


if __name__ == "__main__":
    main()
