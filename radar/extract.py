"""IA del radar con Gemini (plan gratuito de Google AI Studio).

Dos pasos:
  1. clasificar_titulares(): por lotes de 25 titulares → relevancia, importancia, países, temas,
     opinión y titular en español. Muy barato en peticiones.
  2. analizar_articulo(): para las noticias más importantes, lee el texto completo y devuelve
     un resumen en español y las cifras, que se validan contra el texto con validar_cifras().

La clave va en el secret GEMINI_API_KEY. Si falta o se agota el cupo diario, el radar sigue
funcionando con palabras clave y lo pendiente se procesa en la siguiente ejecución.
"""
import json
import os
import re
import time
import unicodedata

import requests

API = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"


class CupoAgotado(Exception):
    pass


class Gemini:
    """Cliente mínimo con pausa entre peticiones (límite gratuito ~10/min) y reintento."""

    def __init__(self, modelos, pausa=6.5, clave=None):
        self.clave = clave or os.environ.get("GEMINI_API_KEY", "")
        self.modelos = [m for m in modelos if m]
        self.pausa = pausa
        self._ultima = 0.0
        self.peticiones = 0
        self.errores = []

    @property
    def activo(self):
        return bool(self.clave)

    def json(self, prompt, max_tokens=4096, buscar=False):
        """Devuelve el JSON que responde el modelo. Si un modelo falla (retirado, sin cupo,
        no admite búsqueda...) prueba el siguiente de la lista; CupoAgotado solo si fallan todos.
        buscar=True deja que Gemini consulte Google (para noticias cuyo enlace no se pudo abrir)."""
        for modelo in list(self.modelos):
            motivo = None
            for intento in range(4):
                espera = self.pausa - (time.time() - self._ultima)
                if espera > 0:
                    time.sleep(espera)
                self._ultima = time.time()
                self.peticiones += 1
                r = requests.post(
                    API.format(m=modelo),
                    headers={"x-goog-api-key": self.clave, "Content-Type": "application/json"},
                    json=self._cuerpo(prompt, max_tokens, buscar),
                    timeout=90,
                )
                if r.status_code == 200:
                    try:
                        partes = r.json()["candidates"][0]["content"]["parts"]
                        return _parse_json("".join(p.get("text", "") for p in partes))
                    except (KeyError, IndexError, ValueError) as e:
                        raise ValueError(f"respuesta no válida de {modelo}: {e}") from e
                if r.status_code == 400 and "API key" in r.text:
                    raise CupoAgotado("la clave de Gemini no es válida: revisa el secret GEMINI_API_KEY")
                if r.status_code == 429 and not ("PerDay" in r.text or "per day" in r.text.lower()
                                                 or "limit: 0" in r.text) and intento < 3:
                    m = re.search(r'"retryDelay":\s*"(\d+)', r.text)
                    time.sleep((int(m.group(1)) if m else 60) + 3)
                    continue  # límite por minuto: esperar y reintentar
                motivo = f"HTTP {r.status_code}: {r.text[:180]}"
                break
            # este modelo no sirve ahora (retirado, sin cupo diario, no admite la petición): siguiente
            self.errores.append(f"{modelo} → {motivo}")
            print(f"  ! {modelo} no disponible ({motivo}); pruebo el siguiente")
            self.modelos.remove(modelo)
        raise CupoAgotado("ningún modelo disponible: " + " | ".join(self.errores[-3:]))

    @staticmethod
    def _cuerpo(prompt, max_tokens, buscar):
        conf = {"temperature": 0.1, "maxOutputTokens": max_tokens}
        cuerpo = {"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": conf}
        if buscar:
            cuerpo["tools"] = [{"google_search": {}}]  # con herramientas no se admite el modo JSON
        else:
            conf["responseMimeType"] = "application/json"
        return cuerpo


# ---------------------------------------------------------------- 1. titulares

PROMPT_TITULARES = """Eres analista de inteligencia económica sobre el CCG (SA=Arabia Saudí, AE=EAU, QA=Qatar, KW=Kuwait, OM=Omán, BH=Baréin).
Para cada titular (en inglés o árabe) decide:
- relevante: true SOLO si la noticia trata directamente de economía, finanzas, mercados, inversión, empresas, regulación, políticas públicas o informes de un país del CCG (o del CCG en conjunto).
  Es false si: el protagonista es otro país o región aunque la publique un medio del Golfo (p. ej. el Banco de Inglaterra, la BCE, Egipto, Indonesia, el Líbano, elecciones de EE. UU.); es deporte, sucesos, cultura, religión, nombramientos de jueces o embajadores, protocolo o visitas sin contenido económico; o es una noticia antigua reciclada (hechos claramente anteriores a 2025, p. ej. encuestas Clinton-Trump).
- importancia 1-5: 5 = decisión o dato de primer nivel (previsión del FMI, rating soberano, gran decreto o ley, megaproyecto o contrato > 1.000 M$, emisión soberana grande, cambio de tipos); 3 = noticia económica normal; 1 = ruido. La opinión rara vez pasa de 3.
- paises: códigos afectados.
- temas: claves de esta lista que apliquen (puede ser ninguna): {temas}
- opinion: true si es columna, editorial o análisis firmado.
- titular_es: el titular traducido al español, natural y breve.

Devuelve SOLO JSON: {{"r": [{{"i": 0, "relevante": true, "importancia": 3, "paises": ["SA"], "temas": ["energia"], "opinion": false, "titular_es": "..."}}]}}

TITULARES:
{lista}
"""


def clasificar_titulares(items, gemini, temas, lote=25):
    """Rellena relevante/importancia/paises_ia/temas_ia/opinion_ia/titular_es. Devuelve nº clasificados."""
    if not gemini.activo or not items:
        return 0
    lista_temas = ", ".join(f"{k} ({v})" for k, v in temas.items()) or "(ninguno)"
    hechos = 0
    for k in range(0, len(items), lote):
        grupo = items[k:k + lote]
        lista = "\n".join(f"{i}. {it['titulo']} ({it['fuente']})" for i, it in enumerate(grupo))
        try:
            datos = gemini.json(PROMPT_TITULARES.format(lista=lista, temas=lista_temas), 6000).get("r", [])
        except CupoAgotado:
            raise
        except Exception as e:  # noqa: BLE001
            print("  ! fallo al clasificar un lote:", e)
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
        "gdp", "interest rate", "budget", "صندوق النقد", "مرسوم", "التصنيف الائتماني", "الناتج المحلي"],
    3: ["inflation", "deficit", "central bank", "pif", "adia", "qia", "mubadala", "aramco", "ipo", "bond",
        "التضخم", "البنك المركزي", "الميزانية", "طرح"],
}


def puntuar_sin_ia(item):
    t = item["titulo"].lower()
    imp = 2
    for nivel, palabras in PALABRAS_CLAVE.items():
        if any(p in t for p in palabras):
            imp = max(imp, nivel)
    item["importancia"] = imp


# ---------------------------------------------------------------- 2. artículo completo

PROMPT_ARTICULO = """Eres analista de inteligencia económica sobre los países del CCG (SA=Arabia Saudí, AE=EAU, QA=Qatar, KW=Kuwait, OM=Omán, BH=Baréin).
El artículo puede estar en inglés o en árabe. Devuelve SOLO un objeto JSON:
{{
  "titular_es": "titular en español, natural y breve",
  "resumen": "2 frases en español, con tus propias palabras: qué ha pasado y por qué importa",
  "importancia": 1-5,
  "cifras": [
    {{"indicador": "nombre corto en español", "categoria": "macro | mercados | inversion | sectorial",
      "pais": "SA", "valor": 3.1, "unidad": "% | USD bn | USD mn | SAR bn | AED bn | USD/barril | ...",
      "periodo": "2027 | T3 2026 | ...", "prevision": true,
      "cita": "frase LITERAL del texto, en su idioma original (máx. 30 palabras), que contiene el número"}}
  ]
}}
Reglas: solo cifras que aparezcan literalmente en el texto; nunca calcules ni completes. "cita" se copia exacta.
Máximo 6 cifras, las más útiles para seguir la economía del país. Si no hay, "cifras": [].

TÍTULO: {titulo}
FUENTE: {fuente}

TEXTO:
{texto}
"""


def descargar(url):
    """Devuelve (texto, imagen) del artículo. Vacío si no se puede (muro de pago, bloqueo...)."""
    if not url:
        return "", ""
    try:
        import trafilatura
        html = trafilatura.fetch_url(url)
        if not html:
            return "", ""
        texto = trafilatura.extract(html, include_tables=True) or ""
        meta = trafilatura.extract_metadata(html)
        imagen = (getattr(meta, "image", None) or "") if meta else ""
        return texto[:12000], imagen if str(imagen).startswith("http") else ""
    except Exception:  # noqa: BLE001
        return "", ""


PROMPT_BUSQUEDA = """Busca en Google esta noticia publicada por {fuente} el {fecha} y léela:
"{titulo}"
Devuelve SOLO un objeto JSON (sin texto alrededor):
{{"encontrada": true, "titular_es": "titular en español", "resumen": "2 frases en español: qué ha pasado y por qué importa, con los datos clave (cifras, fechas, quién decide)"}}
Si no encuentras esa noticia concreta, devuelve {{"encontrada": false}}. No inventes nada.
"""


def resumir_por_busqueda(item, gemini):
    """Plan B cuando no se puede abrir el artículo: Gemini lo busca en Google y lo resume.
    No extrae cifras (no hay texto con el que verificarlas)."""
    d = gemini.json(PROMPT_BUSQUEDA.format(titulo=item["titulo"], fuente=item["fuente"],
                                           fecha=item["fecha"][:10]), 1500, buscar=True)
    item["analizado"] = True
    if not d.get("encontrada"):
        return False
    item["titular_es"] = str(d.get("titular_es") or item.get("titular_es") or "").strip()
    item["resumen"] = str(d.get("resumen") or "").strip()
    item["resumen_por_busqueda"] = True
    return bool(item["resumen"])


def analizar_articulo(item, gemini):
    """Añade titular_es, resumen, cifras validadas e imagen. True si se analizó."""
    texto, imagen = descargar(item.get("url"))
    if imagen:
        item["imagen"] = imagen
    if len(texto) < 300 and len(item.get("entradilla", "")) > 80:
        # muro de pago o web que bloquea: se usa la entradilla de Bing (las cifras se validan contra ella)
        texto = f"{item['titulo']}\n{item['entradilla']}"
        item["solo_entradilla"] = True
    item["analizado"] = True
    if len(texto) < 120:  # sin texto no se extraen cifras, para no inventarlas
        item["sin_texto"] = True
        return resumir_por_busqueda(item, gemini)
    d = gemini.json(PROMPT_ARTICULO.format(titulo=item["titulo"], fuente=item["fuente"], texto=texto), 3000)
    item["titular_es"] = str(d.get("titular_es") or item.get("titular_es") or "").strip()
    item["resumen"] = str(d.get("resumen") or "").strip()
    try:
        item["importancia"] = max(1, min(5, int(d.get("importancia") or item["importancia"])))
    except (TypeError, ValueError):
        pass
    item["cifras"] = validar_cifras(d.get("cifras"), texto)
    return True


# ---------------------------------------------------------------- validación de cifras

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
        if not isinstance(c, dict):
            continue
        cita = _norm(c.get("cita", ""))
        if len(cita) < 8 or cita not in t:
            continue
        try:
            v = float(c.get("valor"))
        except (TypeError, ValueError):
            continue
        num = _digits(f"{abs(v):f}".rstrip("0").rstrip("."))
        if not num or num not in _digits(cita):
            continue
        c["valor"] = v
        buenas.append(c)
    return buenas


def _parse_json(raw: str):
    raw = raw.strip()
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0) if m else raw)
