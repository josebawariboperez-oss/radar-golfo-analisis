"""Alertas push al móvil con ntfy (https://ntfy.sh). Se publica en JSON para admitir acentos."""
import os

import requests

NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")


def enviar_alerta(item, dashboard_url=""):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return False
    paises = ", ".join(item.get("paises_nombres") or []) or "CCG"
    cuerpo = item.get("resumen") or item["titulo"]
    if item.get("cifras"):
        c = item["cifras"][0]
        cuerpo += f"\n📊 {c['indicador']}: {c['valor']:g} {c['unidad']} ({c['periodo']})"
    payload = {
        "topic": topic,
        "title": f"[{paises}] {item['titulo']}"[:250],
        "message": cuerpo,
        "priority": 4 if item.get("importancia", 0) >= 5 else 3,
        "tags": ["chart_with_upwards_trend"],
        "click": item.get("url") or item.get("link_rss") or dashboard_url,
    }
    if dashboard_url:
        payload["actions"] = [{"action": "view", "label": "Abrir radar", "url": dashboard_url}]
    r = requests.post(NTFY_SERVER, json=payload, timeout=15)
    return r.ok
