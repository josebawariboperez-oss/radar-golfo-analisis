"""Envía ahora una alerta de prueba con la noticia más importante guardada (para comprobar Telegram/ntfy)."""
import json
import os
from pathlib import Path

from radar import notify

DATA = Path(__file__).resolve().parent.parent / "docs" / "data"
items = [i for i in json.loads((DATA / "items.json").read_text(encoding="utf-8")) if i.get("relevante", True)]
meta = json.loads((DATA / "meta.json").read_text(encoding="utf-8"))
if not items:
    raise SystemExit("No hay noticias guardadas todavía: ejecuta antes 'Radar - actualizar'.")
it = max(items, key=lambda i: (i.get("importancia", 0), bool(i.get("resumen")), i["fecha"]))
it["banderas"] = "".join(meta.get("banderas", {}).get(p, "") for p in it["paises"])
it["temas_nombres"] = [meta.get("temas", {}).get(t, t) for t in it.get("temas", [])]
print("Telegram:", notify.enviar_telegram(it, os.environ.get("DASHBOARD_URL", "")))
print("ntfy:", notify.enviar_ntfy(it, os.environ.get("DASHBOARD_URL", "")))
