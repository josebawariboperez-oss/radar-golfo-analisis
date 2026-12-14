"""IA del lado de GitHub (gratis): puntuación rápida de titulares por lotes con GitHub Models.

El análisis profundo (resumen + cifras) lo hace n8n en tu ordenador con Gemini.
Aquí también vive validar_cifras(), la misma regla que aplica n8n.
"""
import json
import os
import re
import unicodedata

import requests

GH_MODELS_URL = "https://models.github.ai/inference/chat/completions"
GH_MODEL = os.environ.get("RADAR_GH_MODEL", "openai/gpt-4.1-mini")

PROMPT_TITULARES = """Eres analista de inteligencia económica sobre el CCG (SA=Arabia Saudí, AE=EAU, QA=Qatar, KW=Kuwait, OM=Omán, BH=Baréin).
Para cada titular (en inglés o árabe) decide:
- relevante: true si trata de economía, finanzas, mercados, inversión, empresas, regulación, políticas públicas o informes sobre algún país del CCG; false si es deporte, sucesos, farándula, religión o no afecta al CCG.
- importancia 1-5: 5 = decisión o dato de primer nivel (cambio de previsión del FMI, rating soberano, gran decreto o ley, megaproyecto o contrato > 1.000 M$, emisión soberana grande, cambio de tipos); 3 = noticia económica normal; 1 = ruido. Los artículos de opinión rara vez pasan de 3.
- paises: códigos afectados.
- temas: claves de esta lista que apliquen (puede ser ninguna): {temas}
- opinion: true si es columna, artículo de opinión, editorial o análisis firmado; false si es noticia.
- titular_es: el titular traducido al español, breve y claro.

Devuelve SOLO JSON: {{"r": [{{"i": 0, "relevante": true, "importancia": 3, "paises": ["SA"], "temas": ["energia"], "opinion": false, "titular_es": "..."}}, ...]}}

TITULARES:
{lista}
"""


def puntuar_titulares(items, temas=None, token=None, lote=25):
    """Añade relevante/importancia/paises/temas/opinión/titular_es. Devuelve nº de items puntuados."""
    token = token or os.environ.get("GITHUB_TOKEN")
    if not token or not items:
        return 0
    lista_temas = ", ".join(f"{k} ({v})" for k, v in (temas or {}).items()) or "(ninguno)"
    hechos = 0
    for k in range(0, len(items), lote):
        grupo = items[k:k + lote]
        lista = "\n".join(f"{i}. {it['titulo']} ({it['fuente']})" for i, it in enumerate(grupo))
        try:
            r = requests.post(
                GH_MODELS_URL,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"model": GH_MODEL, "temperature": 0.1,
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "user", "content": PROMPT_TITULARES.format(lista=lista, temas=lista_temas)}]},
                timeout=90,
            )
            r.raise_for_status()
            datos = _parse_json(r.json()["choices"][0]["message"]["content"]).get("r", [])
        except Exception as e:  # noqa: BLE001
            print("  ! GitHub Models falló, uso palabras clave:", e)
            continue
        for d in datos:
            try:
                it = grupo[int(d["i"])]
            except (KeyError, ValueError, IndexError, TypeError):
                continue
            it["relevante"] = bool(d.get("relevante", True))
            it["importancia"] = max(1, min(5, int(d.get("importancia", 2) or 2)))
            it["paises_ia"] = [p for p in d.get("paises") or [] if isinstance(p, str)]
            it["temas_ia"] = [t for t in d.get("temas") or [] if isinstance(t, str)]
            it["opinion_ia"] = bool(d.get("opinion", False))
            if d.get("titular_es"):
                it["titular_es"] = str(d["titular_es"]).strip()
            it["puntuado"] = True
            hechos += 1
    return hechos


PALABRAS_CLAVE = {
    4: ["imf", "world bank", "royal decree", "sovereign", "credit rating", "downgrade", "upgrade",
        "gdp", "interest rate", "budget"],
    3: ["inflation", "deficit", "central bank", "pif", "adia", "qia", "mubadala", "aramco", "ipo", "bond"],
}


def puntuar_sin_ia(item):
    t = item["titulo"].lower()
    imp = 2
    for nivel, palabras in PALABRAS_CLAVE.items():
        if any(p in t for p in palabras):
            imp = max(imp, nivel)
    item["importancia"] = imp


# ---------- validación de cifras (misma lógica que el nodo "Unir y validar" de n8n) ----------

ARABE_A_ASCII = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬", "01234567890123456789.,")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").translate(ARABE_A_ASCII).lower()
    s = s.replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", s).strip()


def _digits(x) -> str:
    return re.sub(r"[^0-9]", "", str(x).translate(ARABE_A_ASCII))


def validar_cifras(cifras, texto):
    """Descarta cifras cuya cita no esté en el texto o cuyo número no esté en la cita."""
    t = _norm(texto)
    buenas = []
    for c in cifras or []:
        cita = _norm(c.get("cita", ""))
        if len(cita) < 8 or cita not in t:
            continue
        try:
            v = float(c.get("valor"))
        except (TypeError, ValueError):
            continue
        num = _digits(("%g" % v).replace("-", ""))
        if not num or num not in _digits(cita):
            continue
        c["valor"] = v
        buenas.append(c)
    return buenas


def _parse_json(raw: str):
    raw = raw.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0) if m else raw)


# ---------- resumen para las alertas (solo los pocos artículos que generan notificación) ----------

PROMPT_ALERTA = """Eres analista económico del CCG. A partir del artículo, devuelve SOLO JSON:
{{"titular_es": "titular traducido al español (el original puede estar en inglés o árabe), claro y breve (máx. 14 palabras)",
  "resumen": "2 frases en español con lo esencial y, si los hay, los datos clave (cifras, fechas, quién decide)"}}
No inventes nada que no esté en el texto.

TÍTULO: {titulo}
FUENTE: {fuente}
TEXTO:
{texto}
"""


def texto_articulo(url):
    if not url:
        return ""
    try:
        import trafilatura
        html = trafilatura.fetch_url(url)
        return (trafilatura.extract(html) or "")[:6000] if html else ""
    except Exception:  # noqa: BLE001
        return ""


def resumir_para_alerta(item, token=None):
    """Rellena item['titular_es'] e item['resumen'] con GitHub Models. Si falla, deja lo que haya."""
    token = token or os.environ.get("GITHUB_TOKEN")
    if not token:
        return
    texto = texto_articulo(item.get("url")) or "(solo disponible el titular)"
    try:
        r = requests.post(
            GH_MODELS_URL,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"model": GH_MODEL, "temperature": 0.2, "response_format": {"type": "json_object"},
                  "messages": [{"role": "user", "content": PROMPT_ALERTA.format(
                      titulo=item["titulo"], fuente=item["fuente"], texto=texto)}]},
            timeout=60,
        )
        r.raise_for_status()
        d = _parse_json(r.json()["choices"][0]["message"]["content"])
        item["titular_es"] = str(d.get("titular_es", "")).strip() or item.get("titular_es", "")
        item["resumen"] = str(d.get("resumen", "")).strip()
    except Exception as e:  # noqa: BLE001
        print("  ! no se pudo resumir para la alerta:", e)
