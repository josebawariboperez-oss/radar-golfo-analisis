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

GN = {
    "en": "https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en",
    "ar": "https://news.google.com/rss/search?q={q}&hl=ar&gl=AE&ceid=AE:ar",
}

# Para asignar país cuando la búsqueda es de todo el CCG (si la IA no lo hace)
PALABRAS_PAIS = {
    "SA": ["saudi", "riyadh", "jeddah", "neom", "aramco", "سعودي", "سعودية", "الرياض", "المملكة", "جدة", "أرامكو"],
    "AE": ["uae", "emirates", "dubai", "abu dhabi", "sharjah", "adnoc", "الإمارات", "إمارات", "دبي", "أبوظبي", "الشارقة", "أدنوك"],
    "QA": ["qatar", "doha", "qatarenergy", "قطر", "الدوحة"],
    "KW": ["kuwait", "الكويت", "كويتي"],
    "OM": ["oman", "muscat", "سلطنة عمان", "عماني", "مسقط"],
    "BH": ["bahrain", "manama", "البحرين", "بحريني", "المنامة"],
}


def detectar_paises(texto):
    t = texto.lower()
    return [c for c, ps in PALABRAS_PAIS.items() if any(p in t for p in ps)]


def cargar_json(p, defecto):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return defecto


def guardar_json(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def construir_feeds(cfg):
    """Todas las búsquedas: por país (inglés y árabe), fuentes fijas, temas y opinión."""
    feeds = []

    def add(q, idioma, **meta):
        feeds.append({"url": GN[idioma].format(q=quote_plus(q)), "idioma": idioma,
                      "pais": None, "categoria": "noticias", "tema": None, "fija": None, "opinion": False, **meta})

    for p in cfg["paises"]:
        for cat, c in cfg["categorias"].items():
            add(c["plantilla"].format(q=p["q"], bc=p.get("banco_central", ""), ag=p.get("agencia", "")),
                "en", pais=p["codigo"], categoria=cat)
            if c.get("plantilla_ar") and p.get("q_ar"):
                add(c["plantilla_ar"].format(q_ar=p["q_ar"]), "ar", pais=p["codigo"], categoria=cat)

    for f in cfg.get("fuentes_fijas") or []:
        sitios = " OR ".join(f"site:{s}" for s in f["sitios"])
        if len(f["sitios"]) > 1:
            sitios = f"({sitios})"
        add(f"{sitios} {cfg['ccg_en']} when:2d", "en", fija=f["nombre"])
        add(f"{sitios} {cfg['ccg_ar']} when:2d", "ar", fija=f["nombre"])
        for url in f.get("rss") or []:
            feeds.append({"url": url, "idioma": "en", "pais": None, "categoria": "noticias",
                          "tema": None, "fija": f["nombre"], "opinion": False})

    for t in cfg.get("temas") or []:
        add(f"{cfg['ccg_en']} {t['en']} when:2d", "en", tema=t["clave"])
        if t.get("ar"):
            add(f"{cfg['ccg_ar']} {t['ar']} when:2d", "ar", tema=t["clave"])

    op = cfg.get("opinion") or {}
    if op.get("en"):
        add(op["en"].format(ccg=cfg["ccg_en"]), "en", categoria="opinion", opinion=True)
    if op.get("ar"):
        add(op["ar"].format(ccg=cfg["ccg_ar"]), "ar", categoria="opinion", opinion=True)

    for f in cfg.get("feeds_directos") or []:
        feeds.append({"idioma": "en", "tema": None, "fija": None, "opinion": False, **f})
    return feeds


ES_OPINION = re.compile(r"/(opinion|opinions|op-ed|oped|comment|commentary|columns?|views|blogs?|analysis|مقالات|رأي)/", re.I)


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
    for f in cfg.get("fuentes_fijas") or []:
        for d in f["sitios"]:
            m.setdefault(d.lower(), "regionales")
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
    pa = set(re.findall(r"[^\W\d_]{4,}", a.lower()))
    pb = set(re.findall(r"[^\W\d_]{4,}", b.lower()))
    return len(pa & pb) / max(1, min(len(pa), len(pb)))


def limpiar_titulo(t):
    return re.sub(r"\s+-\s+[^-]+$", "", t).strip()


def item_id(titulo, link):
    clave = re.sub(r"[\W_]", "", limpiar_titulo(titulo).lower())[:90]  # vale también para árabe
    return hashlib.sha1((clave or link).encode()).hexdigest()[:12]


def fecha(entry):
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    return datetime(*st[:6], tzinfo=timezone.utc) if st else datetime.now(timezone.utc)


def buscar_en_bing(item):
    """Busca el titular en Bing Noticias (RSS) y devuelve (url_real, imagen, entradilla) del mismo medio.
    Bing da el enlace real directamente, sin los bloqueos de Google."""
    import html as _html
    from urllib.parse import parse_qs, unquote
    import requests
    q = re.sub(r"\s+", " ", item["titulo"])[:150]
    try:
        r = requests.get(f"https://www.bing.com/news/search?q={quote_plus(q)}&format=rss",
                         headers={"User-Agent": "Mozilla/5.0 (RadarGolfo)"}, timeout=20)
        xml = r.text if r.ok else ""
    except Exception as e:  # noqa: BLE001
        print("  ! Bing no responde:", e)
        return "", "", ""
    mejor, nota = None, 0.0
    for bloque in re.findall(r"<item>(.*?)</item>", xml, re.S):
        tit = _html.unescape((re.search(r"<title>(.*?)</title>", bloque, re.S) or [None, ""])[1])
        link = _html.unescape((re.search(r"<link>(.*?)</link>", bloque, re.S) or [None, ""])[1])
        url = unquote(parse_qs(urlparse(link).query).get("url", [""])[0]) or link
        if not url.startswith("http"):
            continue
        p = parecido(item["titulo"], tit)
        if item.get("dominio") and dominio(url).endswith(item["dominio"]):
            p += 0.5  # mismo medio: casi seguro que es la misma noticia
        if p > nota:
            img = _html.unescape((re.search(r"<News:Image>(.*?)</News:Image>", bloque, re.S) or [None, ""])[1])
            desc = _html.unescape((re.search(r"<description>(.*?)</description>", bloque, re.S) or [None, ""])[1])
            img = img.replace("http://", "https://")
            mejor, nota = (url, img + "&w=700" if img else "", re.sub(r"<[^>]+>", "", desc)), p
    return mejor if mejor and nota >= 0.75 else ("", "", "")


def resolver_url(link, pausa=4):
    """Convierte el enlace de Google News en la URL real del medio (2 intentos, con pausa)."""
    if "news.google.com" not in link:
        return link
    from googlenewsdecoder import gnewsdecoder
    for intento in range(2):
        try:
            r = gnewsdecoder(link, interval=pausa)
            if r.get("status"):
                return r["decoded_url"]
            print("  ! Google News no devolvió la URL:", str(r.get("message", ""))[:120])
        except Exception as e:  # noqa: BLE001
            print("  ! no se pudo resolver URL:", e)
        time.sleep(pausa * (intento + 2))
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
    etiquetas["opinion"] = "Opinión"
    temas = {t["clave"]: t["etiqueta"] for t in cfg.get("temas") or []}
    fijas_dom = {d: f["nombre"] for f in cfg.get("fuentes_fijas") or [] for d in f["sitios"]}

    items = cargar_json(DATA / "items.json", [])
    por_id = {i["id"]: i for i in items}
    limite = datetime.now(timezone.utc) - timedelta(days=cfg.get("dias_atras", 3))
    ahora = datetime.now(timezone.utc).isoformat()

    feeds = ([{"url": args.feed, "pais": None, "categoria": "noticias", "idioma": "en", "tema": "energia",
               "fija": None, "opinion": False}] if args.feed else construir_feeds(cfg))

    # 1-2. Entradas nuevas
    nuevos = []
    for f in feeds:
        d = feedparser.parse(f["url"])
        for e in d.entries[: cfg.get("max_por_feed", 15)]:
            titulo = e.get("title", "").strip()
            iid = item_id(titulo, e.get("link", ""))
            if iid in por_id:  # ya visto en otra búsqueda: suma país, tema y marcas
                old = por_id[iid]
                if f["pais"] and f["pais"] not in old["paises"]:
                    old["paises"].append(f["pais"])
                if f["tema"] and f["tema"] not in old.setdefault("temas", []):
                    old["temas"].append(f["tema"])
                old["opinion"] = old.get("opinion") or f["opinion"]
                continue
            if fecha(e) < limite and not args.feed:
                continue
            src = e.get("source") or {}
            dom = dominio(src.get("href") or e.get("link", ""))
            fuente = src.get("title") or f.get("fija") or dom
            tipo_f = tipo_fuente(dom, fuentes)
            if solo_calidad and not tipo_f:
                descartadas += 1
                continue
            it = {
                "id": iid, "titulo": limpiar_titulo(titulo), "fuente": fuente, "idioma": f["idioma"],
                "fecha": fecha(e).isoformat(), "visto": ahora,
                "link_rss": e.get("link", ""), "url": "",
                "paises": [f["pais"]] if f["pais"] else detectar_paises(titulo),
                "categoria": f["categoria"], "temas": [f["tema"]] if f["tema"] else [],
                "opinion": f["opinion"], "fija": f["fija"] or next((n for d, n in fijas_dom.items()
                                                                    if dom == d or dom.endswith("." + d)), None),
                "categoria_etiqueta": etiquetas.get(f["categoria"], f.get("categoria", "")),
                "dominio": dom, "tipo_fuente": tipo_f,
                "importancia": 2, "relevante": True, "puntuado": False, "alertado": False,
            }
            por_id[iid] = it
            nuevos.append(it)
        if not args.feed:
            time.sleep(1.2)
    print(f"{len(nuevos)} entradas nuevas de {len(feeds)} feeds ({descartadas} descartadas por fuente)")

    # 3. La URL real del artículo se resuelve más abajo, solo para lo que se va a leer a fondo:
    #    Google limita mucho estas consultas desde GitHub, así que se hacen pocas y despacio.

    # 4. IA con Gemini (gratis): 4a clasificar titulares por lotes, 4b leer los artículos importantes
    ia = cfg.get("ia") or {}
    rapido = extract.Gemini(ia.get("modelos_rapidos") or ["gemini-flash-lite-latest", "gemini-2.5-flash-lite"])
    profundo = extract.Gemini(ia.get("modelos_analisis") or ["gemini-flash-latest", "gemini-2.5-flash"])
    buscador = extract.Gemini(ia.get("modelos_analisis") or ["gemini-2.5-flash"])  # cupo aparte para búsquedas
    usar_ia = rapido.activo and not args.sin_red
    if not rapido.activo:
        print("  ! falta el secret GEMINI_API_KEY: clasifico solo con palabras clave")

    diag = {"nuevas": len(nuevos)}
    pendientes = [i for i in por_id.values() if not i.get("ia_ok") and i.get("intentos_ia", 0) < 3]
    pendientes.sort(key=lambda i: i["fecha"], reverse=True)
    pendientes = pendientes[: ia.get("max_clasificar_por_ejecucion", 300)]
    cupo_ok = True
    if usar_ia:
        for it in pendientes:
            it["puntuado"] = False
        try:
            n = extract.clasificar_titulares(pendientes, rapido, temas)
            diag["clasificados"] = n
            print(f"{n} titulares clasificados con Gemini ({rapido.peticiones} peticiones)")
        except extract.CupoAgotado as e:
            cupo_ok = False
            print("  ! Gemini (titulares) sin cupo o clave no válida:", e)
    for it in pendientes:
        if it.get("puntuado") and usar_ia:
            it["ia_ok"] = True
        else:
            it["intentos_ia"] = it.get("intentos_ia", 0) + (1 if usar_ia else 0)
            extract.puntuar_sin_ia(it)
        for p in it.pop("paises_ia", []):
            if p in nombres and p not in it["paises"]:
                it["paises"].append(p)
        for t in it.pop("temas_ia", []):
            if t in temas and t not in it.setdefault("temas", []):
                it["temas"].append(t)
        if it.pop("opinion_ia", False):
            it["opinion"] = True
        it["puntuado"] = True

    # 4b. Análisis profundo (resumen + cifras) de lo más importante, con tope por cupo diario
    if usar_ia:  # el modelo de análisis tiene su propio cupo, aunque el rápido se haya agotado
        minimo = ia.get("importancia_min_analisis", 3)
        cand = [i for i in por_id.values()
                if i.get("relevante", True) and i.get("ia_ok") and not i.get("analizado")
                and i.get("intentos_url", 0) < 3
                and (i["importancia"] >= minimo or i.get("fija")) and i["fecha"] >= limite.isoformat()]
        cand.sort(key=lambda i: (i["importancia"], i["fecha"]), reverse=True)
        hechos = 0
        diag["enlaces_ok"] = diag["enlaces_fallidos"] = 0
        for it in cand[: ia.get("max_analisis_por_ejecucion", 15)]:
            if not it.get("url"):
                url, img, desc = buscar_en_bing(it)  # 1º Bing (rápido, sin bloqueos)
                if url:
                    it["url"] = url
                    it["imagen"] = it.get("imagen") or img
                    it["entradilla"] = desc
                else:                                # 2º Google News (a menudo bloqueado)
                    it["url"] = resolver_url(it["link_rss"])
                it["intentos_url"] = it.get("intentos_url", 0) + 1
                diag["enlaces_ok" if it["url"] else "enlaces_fallidos"] += 1
                if it["url"] and ES_OPINION.search(it["url"]):
                    it["opinion"] = True
            try:
                if it["url"]:
                    hechos += extract.analizar_articulo(it, profundo)
                elif buscador.activo:  # sin enlace real: Gemini busca la noticia en Google y la resume
                    try:
                        hechos += extract.resumir_por_busqueda(it, buscador)
                    except extract.CupoAgotado as e:
                        print("  ! la búsqueda con Gemini no está disponible:", e)
                        buscador.clave = ""  # no volver a intentarlo en esta ejecución
            except extract.CupoAgotado as e:
                print("  ! Gemini sin cupo para análisis:", e)
                break
            except Exception as e:  # noqa: BLE001
                print("  ! error analizando:", e)
        print(f"{hechos} artículos analizados a fondo ({profundo.peticiones} peticiones)")
        diag["analizados"] = hechos
        diag["candidatos"] = len(cand)
    diag["errores_ia"] = rapido.errores + profundo.errores + [f"(búsqueda) {e}" for e in buscador.errores]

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
        hace_12h = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()
        recientes = [i["titulo"] for i in items if i.get("alertado") and i.get("visto", "") >= hace_24h]
        for it in items:
            if enviadas >= cfg.get("max_alertas_por_ejecucion", 5):
                break
            if it.get("opinion") and not cfg.get("alertas_opinion", False):
                continue
            if it.get("visto", "") < hace_12h or (rapido.activo and not args.sin_red and not it.get("ia_ok")):
                continue  # nada de avisos de noticias viejas ni sin clasificar por la IA
            if usar_ia and not it.get("analizado"):
                continue  # esperar a que se lea a fondo (resumen y foto); se avisa en la próxima ejecución
            if (it["alertado"] or not it["relevante"] or not it.get("tipo_fuente")
                    or it["importancia"] < cfg.get("umbral_alerta", 4)):
                continue
            it["alertado"] = True
            if any(parecido(it["titulo"], t) >= 0.6 for t in recientes):
                continue  # la misma noticia ya llegó desde otro medio
            it["banderas"] = "".join(banderas.get(p, "") for p in it["paises"])
            it["temas_nombres"] = [temas.get(t, t) for t in it.get("temas", [])]
            if notify.enviar_alerta(it, dash):
                enviadas += 1
                recientes.append(it["titulo"])

    guardar_json(DATA / "items.json", items)
    guardar_json(DATA / "meta.json", {"actualizado": ahora, "paises": nombres, "categorias": etiquetas,
                                      "temas": temas, "banderas": banderas})
    print(f"Guardados {len(items)} items, {enviadas} alertas")
    diag["alertas"] = enviadas
    resumen_ejecucion(diag, items)


def resumen_ejecucion(diag, items):
    """Escribe un resumen legible en la página de la ejecución de GitHub Actions."""
    rel = [i for i in items if i.get("relevante", True)]
    lineas = [
        "## Radar Golfo · resumen de la ejecución",
        f"- Noticias nuevas: **{diag.get('nuevas', 0)}** · titulares clasificados por Gemini: **{diag.get('clasificados', 0)}**",
        f"- Artículos leídos a fondo: **{diag.get('analizados', 0)}** de {diag.get('candidatos', 0)} pendientes "
        f"(enlaces reales conseguidos: {diag.get('enlaces_ok', 0)}, fallidos: {diag.get('enlaces_fallidos', 0)})",
        f"- Alertas enviadas: **{diag.get('alertas', 0)}**",
        f"- Total guardado: {len(rel)} noticias relevantes · {sum(bool(i.get('resumen')) for i in rel)} con resumen · "
        f"{sum(len(i.get('cifras') or []) for i in rel)} cifras",
    ]
    if diag.get("errores_ia"):
        lineas.append("\n### Avisos de Gemini")
        lineas += [f"- `{e[:300]}`" for e in diag["errores_ia"]]
    texto = "\n".join(lineas)
    print(texto)
    destino = os.environ.get("GITHUB_STEP_SUMMARY")
    if destino:
        with open(destino, "a", encoding="utf-8") as f:
            f.write(texto + "\n")


if __name__ == "__main__":
    main()
