// Saca el texto del artículo y prepara la petición a Gemini. (Modo: una vez por item)
const meta = $('Seleccionar pendientes').item.json;
let html = String($input.item.json.data || '');
let texto = '';

const limpiar = s => s
  .replace(/<[^>]+>/g, ' ')
  .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&')
  .replace(/&#39;|&rsquo;|&lsquo;|&#8217;|&#8216;/g, "'")
  .replace(/&quot;|&ldquo;|&rdquo;|&#8220;|&#8221;/g, '"')
  .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(+n))
  .replace(/\s+/g, ' ').trim();

if (!html.startsWith('%PDF')) {
  html = html.replace(/<(script|style|noscript|svg|header|footer|nav|aside|form)\b[\s\S]*?<\/\1>/gi, ' ');
  const trozos = [...html.matchAll(/<(p|li|h2|h3|td)\b[^>]*>([\s\S]*?)<\/\1>/gi)]
    .map(m => limpiar(m[2]))
    .filter(t => t.length > 40);
  texto = [...new Set(trozos)].join('\n').slice(0, 12000);
}
const conTexto = texto.length > 300;

const prompt = `Eres analista de inteligencia económica sobre los países del CCG (SA=Arabia Saudí, AE=EAU, QA=Qatar, KW=Kuwait, OM=Omán, BH=Baréin).
Analiza el artículo y devuelve SOLO un objeto JSON con esta forma:
{
  "relevante": true,
  "resumen": "2 frases en español, con tus propias palabras",
  "importancia": 3,
  "paises": ["SA"],
  "tipo": "noticia | informe | regulacion | dato_oficial",
  "cifras": [
    {"indicador": "nombre corto en español", "categoria": "macro | mercados | inversion | sectorial",
     "pais": "SA", "valor": 3.1, "unidad": "% | USD bn | USD mn | SAR bn | AED bn | USD/barril | ...",
     "periodo": "2027 | T3 2026 | ...", "prevision": true,
     "cita": "frase LITERAL del texto (máx. 30 palabras) que contiene el número"}
  ]
}
El artículo puede estar en inglés o en árabe: el resumen y los indicadores van SIEMPRE en español, pero "cita" se copia en el idioma original, tal cual.
Reglas: importancia 5 = dato o decisión de primer nivel (previsión del FMI, rating, gran decreto, megaproyecto, emisión soberana); 1 = ruido.
Solo cifras que aparezcan literalmente en el texto; nunca calcules. "cita" debe copiarse exacta. Máximo 8 cifras.
${conTexto ? '' : 'No hay texto completo: resume a partir del título y deja "cifras": [].'}

TÍTULO: ${meta.titulo}
FUENTE: ${meta.fuente}

TEXTO:
${conTexto ? texto : '(no disponible)'}`;

return { json: { ...meta, texto, conTexto, prompt } };
