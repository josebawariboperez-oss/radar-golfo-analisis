// Valida las cifras contra el texto original y prepara analisis.json para guardarlo en GitHub.
const cfg = $('Config').first().json;
const respuestas = $input.all();
const metas = $('Extraer texto').all();

let analisis = {};
try {
  const raw = String($('Leer análisis').first().json.data || '');
  const p = raw.trim().startsWith('{') ? JSON.parse(raw) : {};
  analisis = p.documentation_url ? {} : p;
} catch (e) { analisis = {}; }

// convierte dígitos árabes (٣٫١) a occidentales (3.1) para poder comparar
const ascii = s => String(s || '').replace(/[٠-٩]/g, d => '٠١٢٣٤٥٦٧٨٩'.indexOf(d))
  .replace(/[۰-۹]/g, d => '۰۱۲۳۴۵۶۷۸۹'.indexOf(d)).replace(/٫/g, '.').replace(/٬/g, ',');
const norm = s => ascii(String(s || '').normalize('NFKC')).toLowerCase()
  .replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, ' ').trim();
const digitos = x => ascii(String(x)).replace(/[^0-9]/g, '');

function validar(cifras, texto) {
  const t = norm(texto);
  return (Array.isArray(cifras) ? cifras : []).filter(c => {
    const cita = norm(c.cita);
    if (cita.length < 8 || !t.includes(cita)) return false;
    const v = parseFloat(c.valor);
    if (!isFinite(v)) return false;
    const num = digitos(String(Math.abs(v)));
    if (!num || !digitos(cita).includes(num)) return false;
    c.valor = v;
    return true;
  });
}

let nuevos = 0, fallos = 0;
respuestas.forEach((r, idx) => {
  const m = metas[idx].json;
  let out;
  try {
    const txt = r.json.candidates[0].content.parts[0].text;
    out = JSON.parse(txt.match(/\{[\s\S]*\}/)[0]);
  } catch (e) { fallos++; return; } // error o límite de Gemini: se reintenta en la próxima ejecución
  analisis[m.id] = {
    r: out.relevante !== false,
    resumen: String(out.resumen || ''),
    imp: Math.max(1, Math.min(5, parseInt(out.importancia) || 2)),
    tipo: out.tipo || 'noticia',
    paises: Array.isArray(out.paises) ? out.paises : [],
    cifras: m.conTexto ? validar(out.cifras, m.texto) : [],
    txt: m.conTexto,
    t: new Date().toISOString(),
  };
  nuevos++;
});

if (nuevos === 0) return []; // nada que guardar

// Solo se guardan los análisis de artículos que siguen en items.json y son recientes
const corte = new Date(Date.now() - cfg.dias_retencion * 864e5).toISOString();
const vivos = new Set(JSON.parse($('Leer items').first().json.data).filter(i => i.fecha >= corte).map(i => i.id));
for (const id of Object.keys(analisis)) if (!vivos.has(id)) delete analisis[id];

const sha = $('Leer sha').first().json.sha;
return [{
  json: {
    nuevos, fallos,
    body: {
      message: `análisis n8n: ${nuevos} artículos`,
      content: Buffer.from(JSON.stringify(analisis)).toString('base64'),
      branch: cfg.rama,
      ...(sha ? { sha } : {}),
    },
  },
}];
