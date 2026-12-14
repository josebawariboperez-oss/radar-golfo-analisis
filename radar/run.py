"""Radar Golfo — recogida 24/7 en GitHub Actions (todo gratis).

1. Lee los feeds (Google News por país y categoría + feeds directos).
2. Descarta lo ya visto y los duplicados.
3. Obtiene la URL real de cada artículo (para que n8n pueda abrirlo).
4. Puntúa los titulares por lotes con GitHub Models (gratis): relevancia, importancia, países.
5. Guarda docs/data/items.json (lo leen el dashboard y n8n).
6. Manda alertas al móvil (ntfy) para lo importante.

El análisis profundo (resumen en español + cifras) lo hace n8n en tu ordenador
y lo escribe en docs/data/analisis.json. Este script NUNCA toca ese archivo.

Uso:  python -m radar.run
      python -m radar.run --feed tests/sample_feed.xml --sin-red   (prueba local)
"""
import argparse
import hashlib
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus, urlparse

import feedparser
import yaml

from radar import extract, notify

RAIZ = Path(__file__).resolve().parent.parent
DATA = RAIZ / "docs" / "data"
CONFIG = RAIZ / "config" / "sources.yaml"
RETENCION_DIAS = 120

GN = "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"


def cargar_json(p, defecto):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return defecto


def guardar_json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def construir_feeds(cfg):
    feeds = []
    for p in cfg["paises"]:
        for cat, c in cfg["categorias"].items():
            q = c["plantilla"].format(q=p["q"], bc=p.get("banco_central", ""), ag=p.get("agencia", ""))
            feeds.append({"url": GN.format(q=quote_plus(q)), "pais": p["codigo"], "categoria": cat})
    feeds.extend(cfg.get("feeds_directos") or [])
    return feeds


def mapa_fuentes(cfg):
    """dominio -> tipo de fuente (oficiales, internacionales, regionales, analisis)."""
    m = {}
    for tipo, doms in (cfg.get("fuentes") or {}).items():
        for d in doms or []:
            m[d.lower().removeprefix("www.")] = tipo
    for p in cfg["paises"]:
        for d in (p.get("banco_central"), p.get("agencia")):
            if d:
                m[d.lower()] = "oficiales"
    return m


def dominio(url):
    host = urlparse(url or "").netloc.lower().split(":")[0]
    return host.removeprefix("www.")


def tipo_fuente(dom, mapa):
    """Acepta subdominios: news.reuters.com -> reuters.com."""
    partes = dom.split(".")
    for k in range(len(partes) - 1):
        cand = ".".join(partes[k:])
        if cand in mapa:
            return mapa[cand]
    return None


def parecido(a, b):
    pa = set(re.findall(r"[a-z]{4,}", a.lower()))
    pb = set(re.findall(r"[a-z]{4,}", b.lower()))
    return len(pa & pb) / max(1, min(len(pa), len(pb)))


def limpiar_titulo(t):
    return re.sub(r"\s+-\s+[^-]+$", "", t).strip()


def item_id(titulo, link):
    clave = re.sub(r"[^a-z0-9]", "", limpiar_titulo(titulo).lower())[:90]
    return hashlib.sha1((clave or link).encode()).hexdigest()[:12]


def fecha(entry):
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    return datetime(*st[:6], tzinfo=timezone.utc) if st else datetime.now(timezone.utc)


def resolver_url(link):
    if "news.google.com" not in link:
        return link
    try:
        from googlenewsdecoder import gnewsdecoder
        r = gnewsdecoder(link, interval=1)
        if r.get("status"):
            return r["decoded_url"]
    except Exception as e:  # noqa: BLE001
        print("  ! no se pudo resolver URL:", e)
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", help="usar un XML local en lugar de los feeds reales (pruebas)")
    ap.add_argument("--sin-red", action="store_true", help="no resolver URLs ni llamar a la IA")
    ap.add_argument("--sin-alertas", action="store_true")
    args = ap.parse_args()

    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    nombres = {p["codigo"]: p["nombre"] for p in cfg["paises"]}
    banderas = {p["codigo"]: p.get("bandera", "") for p in cfg["paises"]}
    fuentes = mapa_fuentes(cfg)
    solo_calidad = cfg.get("solo_fuentes_calidad", True)
    descartadas = 0
    etiquetas = {k: v["etiqueta"] for k, v in cfg["categorias"].items()}

    items = cargar_json(DATA / "items.json", [])
    por_id = {i["id"]: i for i in items}
    limite = datetime.now(timezone.utc) - timedelta(days=cfg.get("dias_atras", 3))
    ahora = datetime.now(timezone.utc).isoformat()

    feeds = [{"url": args.feed, "pais": "SA", "categoria": "noticias"}] if args.feed else construir_feeds(cfg)

    # 1-2. Entradas nuevas
    nuevos = []
    for f in feeds:
        d = feedparser.parse(f["url"])
        for e in d.entries[: cfg.get("max_por_feed", 15)]:
            titulo = e.get("title", "").strip()
            iid = item_id(titulo, e.get("link", ""))
            if iid in por_id:
                if f["pais"] not in por_id[iid]["paises"]:
                    por_id[iid]["paises"].append(f["pais"])
                continue
            if fecha(e) < limite:
                continue
            src = e.get("source") or {}
            fuente = src.get("title") or ""
            dom = dominio(src.get("href") or e.get("link", ""))
            tipo_f = tipo_fuente(dom, fuentes)
            if solo_calidad and not tipo_f:
                descartadas += 1
                continue
            it = {
                "id": iid, "titulo": limpiar_titulo(titulo), "fuente": fuente,
                "fecha": fecha(e).isoformat(), "visto": ahora,
                "link_rss": e.get("link", ""), "url": "",
                "paises": [f["pais"]], "categoria": f["categoria"],
                "categoria_etiqueta": etiquetas.get(f["categoria"], f.get("categoria", "")),
                "dominio": dom, "tipo_fuente": tipo_f,
                "importancia": 2, "relevante": True, "puntuado": False, "alertado": False,
            }
            por_id[iid] = it
            nuevos.append(it)
        if not args.feed:
            time.sleep(1)
    print(f"{len(nuevos)} entradas nuevas de {len(feeds)} feeds ({descartadas} descartadas por fuente)")

    # 3. URL real (tope por ejecución; lo que quede se resuelve en la siguiente)
    sin_url = [i for i in por_id.values() if not i["url"] and i.get("intentos_url", 0) < 3]
    sin_url.sort(key=lambda i: i["fecha"], reverse=True)
    if not args.sin_red:
        for it in sin_url[: cfg.get("max_urls_por_ejecucion", 80)]:
            it["url"] = resolver_url(it["link_rss"])
            it["intentos_url"] = it.get("intentos_url", 0) + 1

    # 4. Puntuar titulares nuevos (GitHub Models, gratis); si falla, palabras clave
    sin_puntuar = [i for i in por_id.values() if not i.get("puntuado")]
    if not args.sin_red:
        n = extract.puntuar_titulares(sin_puntuar)
        print(f"{n} titulares puntuados con IA")
    for it in sin_puntuar:
        if not it.get("puntuado"):
            extract.puntuar_sin_ia(it)
        for p in it.pop("paises_ia", []):
            if p in nombres and p not in it["paises"]:
                it["paises"].append(p)
        it["puntuado"] = True

    # 5. Guardar
    corte = (datetime.now(timezone.utc) - timedelta(days=RETENCION_DIAS)).isoformat()
    items = sorted((i for i in por_id.values() if i["fecha"] >= corte), key=lambda i: i["fecha"], reverse=True)
    if solo_calidad:  # limpia también lo guardado antes de activar el filtro
        items = [i for i in items if i.get("tipo_fuente")]
    for i in items:
        i["paises_nombres"] = [nombres.get(p, p) for p in i["paises"]]

    # 6. Alertas: solo fuentes de la lista, sin repetir la misma historia, con resumen
    dash = os.environ.get("DASHBOARD_URL", "")
    enviadas = 0
    if not args.sin_alertas:
        hace_24h = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        recientes = [i["titulo"] for i in items if i.get("alertado") and i.get("visto", "") >= hace_24h]
        for it in items:
            if enviadas >= cfg.get("max_alertas_por_ejecucion", 5):
                break
            if (it["alertado"] or not it["relevante"] or not it.get("tipo_fuente")
                    or it["importancia"] < cfg.get("umbral_alerta", 4)):
                continue
            it["alertado"] = True
            if any(parecido(it["titulo"], t) >= 0.6 for t in recientes):
                continue  # la misma noticia ya llegó desde otro medio
            if not args.sin_red and not it.get("resumen"):
                extract.resumir_para_alerta(it)
            it["banderas"] = "".join(banderas.get(p, "") for p in it["paises"])
            if notify.enviar_alerta(it, dash):
                enviadas += 1
                recientes.append(it["titulo"])

    guardar_json(DATA / "items.json", items)
    guardar_json(DATA / "meta.json", {"actualizado": ahora, "paises": nombres, "categorias": etiquetas})
    print(f"Guardados {len(items)} items, {enviadas} alertas")


if __name__ == "__main__":
    main()
