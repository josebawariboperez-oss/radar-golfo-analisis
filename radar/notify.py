"""Alertas al móvil. Canales (se usan todos los que tengan sus secrets configurados):
  - Telegram (TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID): tarjeta con foto, formato y botones.
  - ntfy (NTFY_TOPIC): notificación sencilla.
"""
import html
import os
from datetime import datetime, timedelta, timezone

import requests

NTFY_SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
DUBAI = timezone(timedelta(hours=4))
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
TIPO = {"oficiales": "Fuente oficial", "internacionales": "Prensa internacional",
        "regionales": "Prensa regional", "arabe": "Prensa árabe", "analisis": "Análisis"}


def fecha_corta(iso):
    d = datetime.fromisoformat(iso).astimezone(DUBAI)
    return f"{d.day} {MESES[d.month - 1]}, {d:%H:%M}"


def estrellas(n):
    n = max(1, min(5, int(n or 3)))
    return "★" * n + "☆" * (5 - n)


def num(c):
    v = f"{c['valor']:,.2f}".rstrip("0").rstrip(".")
    v = v.replace(",", " ").replace(".", ",").replace(" ", ".")  # formato español
    u = str(c.get("unidad", ""))
    return f"{v}{u}" if u == "%" else f"{v} {u}"


def enlace(item):
    return item.get("url") or item.get("link_rss") or ""


# ------------------------------------------------------------------ Telegram

LRM = "\u200e"  # marca invisible: fuerza izquierda-a-derecha en líneas con nombres en árabe


def telegram_html(item):
    e = html.escape
    titular = item.get("titular_es") or item["titulo"]
    partes = [f"<b>{e(item.get('banderas', ''))} {e(titular)}</b>".replace("<b> ", "<b>"),
              f"{LRM}🕒 {fecha_corta(item['fecha'])} · 📰 {LRM}{e(item.get('fuente') or item.get('dominio', ''))}{LRM}"]
    if item.get("resumen"):
        partes.append(f"\n{e(item['resumen'])}")
    cifras = item.get("cifras") or []
    if cifras:
        partes.append("")
        for c in cifras[:3]:
            prev = " (prev.)" if c.get("prevision") else ""
            partes.append(f"📊 {e(c['indicador'])}: <b>{e(num(c))}</b> {e(str(c.get('periodo', '')))}{prev}")
    pie = " · ".join(x for x in [", ".join(item.get("temas_nombres") or []),
                                 TIPO.get(item.get("tipo_fuente"), ""), estrellas(item.get("importancia"))] if x)
    if item.get("titular_es") and item["titular_es"] != item["titulo"]:
        partes.append(f"\n<i>{e(item['titulo'])}</i>")
    partes.append(f"\n{LRM}🏷 {e(pie)}")
    return "\n".join(partes)


def enviar_telegram(item, dashboard_url=""):
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    texto = telegram_html(item)
    botones = [[{"text": "📖 Leer artículo", "url": enlace(item)}]]
    if dashboard_url:
        botones[0].append({"text": "📡 Abrir radar", "url": dashboard_url})
    base = f"https://api.telegram.org/bot{token}"
    if item.get("imagen") and len(texto) <= 1024:
        r = requests.post(f"{base}/sendPhoto", json={
            "chat_id": chat, "photo": item["imagen"], "caption": texto, "parse_mode": "HTML",
            "reply_markup": {"inline_keyboard": botones}}, timeout=20)
        if r.ok:
            return True
    r = requests.post(f"{base}/sendMessage", json={
        "chat_id": chat, "text": texto[:4000], "parse_mode": "HTML",
        "link_preview_options": {"url": enlace(item), "prefer_large_media": True, "show_above_text": True},
        "reply_markup": {"inline_keyboard": botones}}, timeout=20)
    if not r.ok:
        print("  ! Telegram:", r.text[:200])
    return r.ok


# ------------------------------------------------------------------ ntfy

def componer_ntfy(item):
    titulo = f"{item.get('banderas', '')} {item.get('titular_es') or item['titulo']}".strip()
    lineas = [f"📰 {item.get('fuente') or item.get('dominio', '')} · {fecha_corta(item['fecha'])}"]
    if item.get("resumen"):
        lineas += ["", item["resumen"]]
    for c in (item.get("cifras") or [])[:2]:
        lineas.append(f"📊 {c['indicador']}: {num(c)} {c.get('periodo', '')}")
    lineas += ["", " · ".join(x for x in [", ".join(item.get("temas_nombres") or []),
                                         estrellas(item.get("importancia"))] if x)]
    return titulo[:250], "\n".join(lineas)


def enviar_ntfy(item, dashboard_url=""):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        return False
    titulo, cuerpo = componer_ntfy(item)
    payload = {"topic": topic, "title": titulo, "message": cuerpo,
               "priority": 4 if item.get("importancia", 0) >= 5 else 3,
               "click": enlace(item) or dashboard_url,
               "actions": [{"action": "view", "label": "Leer artículo", "url": enlace(item)}]}
    if item.get("imagen"):
        payload["attach"] = item["imagen"]
    if dashboard_url:
        payload["actions"].append({"action": "view", "label": "Abrir radar", "url": dashboard_url})
    return requests.post(NTFY_SERVER, json=payload, timeout=15).ok


def enviar_alerta(item, dashboard_url=""):
    ok_tg = enviar_telegram(item, dashboard_url)
    ok_nt = enviar_ntfy(item, dashboard_url)
    return ok_tg or ok_nt
