# Radar Golfo

Radar automático de noticias, regulación e informes sobre los países del CCG (Arabia Saudí, EAU, Qatar, Kuwait, Omán y Baréin). Extrae cifras económicas con IA y te las hace llegar al móvil. **Todo con servicios gratuitos.**

## Cómo funciona (modo híbrido)

```
┌──────────── GitHub (24/7, gratis) ────────────┐        ┌──── Tu ordenador (cuando está encendido) ────┐
│ cada 3 h:                                      │        │ n8n, cada 20 min:                            │
│  • lee 24 búsquedas de Google News             │        │  • coge los artículos aún sin analizar       │
│  • quita duplicados y saca el enlace real      │  ───►  │  • descarga el texto                         │
│  • GitHub Models puntúa los titulares (1-5)    │ items  │  • Gemini (gratis) resume y extrae cifras    │
│  • alerta al móvil si importancia ≥ 4 (ntfy)   │ .json  │  • valida cada cifra contra el texto         │
│  • email resumen cada mañana                   │  ◄───  │  • guarda analisis.json en GitHub            │
└────────────────────────────────────────────────┘analisis└──────────────────────────────────────────────┘
                     │                            .json
                     ▼
        Dashboard móvil (GitHub Pages): une las dos cosas
```

- Si tu ordenador está apagado, **no se pierde nada**: GitHub sigue recogiendo y avisándote, y lo que no tenga análisis se queda en cola hasta la próxima vez que enciendas el ordenador.
- **Validación de cifras**: Gemini tiene que copiar la frase literal de donde sale cada número. Si esa frase no aparece en el artículo, o el número no aparece en la frase, la cifra se descarta.

```
config/sources.yaml            ← países, búsquedas y umbrales
radar/run.py                   ← recogida (GitHub Actions)
radar/extract.py               ← puntuación de titulares + validación de cifras
radar/notify.py / digest.py    ← alertas push / email diario
n8n/radar-golfo-analisis.json  ← flujo para importar en tu n8n
n8n/js/                        ← el código de los nodos, por si quieres leerlo
docs/                          ← dashboard (GitHub Pages) y datos en docs/data/
.github/workflows/             ← programación automática
```

---

## Parte 1 — GitHub (unos 15 min)

### 1. Repositorio
Crea en GitHub un repo llamado `radar-golfo` y sube todos los archivos.

> GitHub Pages es gratis solo en repos **públicos**. El repo no contiene claves, pero los titulares y resúmenes se verán en la web. Para uso personal está bien.

### 2. Notificaciones al móvil (ntfy)
1. Instala la app **ntfy** (gratuita en iOS y Android).
2. Pulsa **+** y suscríbete a un tema con un nombre difícil de adivinar, por ejemplo `radar-golfo-jose-7k2x9`.
3. En el repo: **Settings → Secrets and variables → Actions → New repository secret** → `NTFY_TOPIC` = ese nombre.

### 3. Email diario (Gmail)
1. Ten activada la verificación en dos pasos y crea una **contraseña de aplicación**: https://myaccount.google.com/apppasswords
2. Crea los secrets `SMTP_USER` (tu Gmail), `SMTP_PASS` (la contraseña de aplicación) y `DIGEST_TO` (dónde recibirlo).

### 4. Dashboard
1. **Settings → Pages** → *Deploy from a branch* → `main` / carpeta `/docs`.
2. Copia la URL que te da (`https://TU-USUARIO.github.io/radar-golfo/`) y créala como **variable** (pestaña *Variables*, no Secrets) con el nombre `DASHBOARD_URL`.
3. En el móvil: abre la URL y elige **Compartir → Añadir a pantalla de inicio**.

### 5. Primera ejecución
**Actions → "Radar - actualizar" → Run workflow**. No necesitas ninguna clave de IA: GitHub Models usa el token automático de la ejecución.

---

## Parte 2 — n8n en tu ordenador (unos 10 min)

### 1. Clave gratuita de Gemini
https://aistudio.google.com/apikey → *Create API key*. No pide tarjeta.

### 2. Token de GitHub para que n8n lea y escriba en el repo
https://github.com/settings/personal-access-tokens/new (fine-grained):
- *Repository access* → solo `radar-golfo`
- *Permissions → Repository → Contents* → **Read and write**

### 3. Credenciales en n8n
En n8n: **Credentials → Add credential → Header Auth**, dos veces:

| Nombre de la credencial | Name | Value |
|---|---|---|
| `GitHub radar` | `Authorization` | `Bearer github_pat_xxx…` (tu token) |
| `Gemini API` | `x-goog-api-key` | tu clave de Gemini |

### 4. Importar el flujo
1. **Workflows → Import from file** → `n8n/radar-golfo-analisis.json`.
2. Abre el nodo **Config** y cambia `TU-USUARIO-DE-GITHUB` por tu usuario.
3. En los nodos **Leer items**, **Leer análisis**, **Leer sha** y **Guardar en GitHub**, elige la credencial *GitHub radar*. En el nodo **Gemini**, elige *Gemini API*.
4. Pulsa **Test workflow**. Si todo va bien, en el último nodo verás `nuevos: N`. Después **activa** el flujo con el interruptor de arriba a la derecha.

> Si Gemini responde con un error de modelo no encontrado, cambia `modelo` en **Config** por el Flash que aparezca en AI Studio.

---

## Ajustes habituales

| Quiero… | Dónde |
|---|---|
| Añadir o quitar países o búsquedas | `config/sources.yaml` |
| Menos o más alertas | `umbral_alerta` en `config/sources.yaml` |
| Analizar más o menos por ejecución | `max_por_ejecucion` en el nodo **Config** de n8n |
| Cambiar la frecuencia | `cron` en `.github/workflows/radar.yml` / nodo **Cada 20 minutos** |
| Cambiar qué cifras se extraen | el prompt en el nodo **Extraer texto** |
| Usar un modelo local (Ollama) en el futuro | sustituir el nodo **Gemini** |

## Probar en local
```bash
pip install -r requirements.txt
python -m pytest tests
python -m radar.run --feed tests/sample_feed.xml --sin-red --sin-alertas
cd docs && python -m http.server     # http://localhost:8000
```

## Limitaciones conocidas
- **Límites gratuitos**: Gemini y GitHub Models tienen cupos diarios. Si se agotan, no se rompe nada: lo pendiente se analiza más tarde. Los límites los cambian los proveedores sin aviso.
- **Muros de pago y webs que bloquean descargas**: sin texto completo, Gemini resume solo a partir del titular y **no extrae cifras**, para no inventarlas.
- **Informes en PDF**: todavía no se leen. Es la siguiente mejora natural, con el nodo *Extract from File* de n8n.
- **Google News** limita su feed a uso personal y no comercial. Si el dashboard va a ser público, por ejemplo como portfolio, conviene añadir feeds directos de las fuentes.
