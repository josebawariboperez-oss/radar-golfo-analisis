// Elige los artículos que aún no tienen análisis profundo.
const cfg = $('Config').first().json;

let items;
try {
  items = JSON.parse($('Leer items').first().json.data);
} catch (e) {
  throw new Error('No pude leer items.json del repo. Revisa owner/repo en Config y la credencial de GitHub. ' + e.message);
}

let analisis = {};
try {
  const raw = String($('Leer análisis').first().json.data || '');
  const p = raw.trim().startsWith('{') ? JSON.parse(raw) : {};
  analisis = p.documentation_url ? {} : p; // 404 de GitHub = aún no existe
} catch (e) { analisis = {}; }

const pendientes = items
  .filter(i => i.relevante !== false && i.url && !i.url.includes('news.google.com') && !analisis[i.id])
  .sort((a, b) => (b.importancia - a.importancia) || b.fecha.localeCompare(a.fecha))
  .slice(0, cfg.max_por_ejecucion);

return pendientes.map(i => ({ json: { id: i.id, titulo: i.titulo, fuente: i.fuente, url: i.url } }));
