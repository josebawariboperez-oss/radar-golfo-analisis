"""Alertas push al móvil con ntfy (https://ntfy.sh). Se publica en JSON para admitir acentos y emojis."""
import os
from datetime import datetime, timedelta, timezone

import requests

NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
DUBAI = timezone(timedelta(hours=4))
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
TIPO = {"oficiales": "Fuente oficial", "internacionales": "Prensa internacional",
        "regionales": "Prensa regional", "analisis": "Análisis"}


def fecha_corta(iso):
    d = datetime.fromisoformat(iso).astimezone(DUBAI)
    return f"{d.day} {MESES[d.month - 1]}, {d:%H:%M}"


def componer(item):
    """Devuelve (título, cuerpo) de la notificación."""
    estrellas = "★" * item.get("importancia", 3) + "☆" * (5 - item.get("importancia", 3))
    titulo = f"{item.get('banderas', '')} {item.get('titular_es') or item['titulo']}".strip()
    lineas = [f"📰 {item.get('fuente') or item.get('dominio', '')} · {fecha_corta(item['fecha'])}"]
    if item.get("resumen"):
        lineas.append("")
        lineas.append(item["resumen"])
    if item.get("titular_es") and item["titular_es"] != item["titulo"]:
        lineas.append("")
        lineas.append(f"🔤 {item['titulo']}")
    lineas.append("")
    extra = TIPO.get(item.get("tipo_fuente"), "")
    lineas.append(" · ".join(x for x in [item.get("categoria_etiqueta", ""), extra, estrellas] if x))
    return titulo[:250], "\n".join(lineas)


def enviar_alerta(item, dashboard_url=""):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return False
    titulo, cuerpo = componer(item)
    payload = {
        "topic": topic,
        "title": titulo,
        "message": cuerpo,
        "priority": 4 if item.get("importancia", 0) >= 5 else 3,
        "click": item.get("url") or item.get("link_rss") or dashboard_url,
        "actions": [{"action": "view", "label": "Leer artículo", "url": item.get("url") or item.get("link_rss")}],
    }
    if dashboard_url:
        payload["actions"].append({"action": "view", "label": "Abrir radar", "url": dashboard_url})
    r = requests.post(NTFY_SERVER, json=payload, timeout=15)
    return r.ok
