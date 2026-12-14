// ⚙️ CAMBIA AQUÍ tu usuario de GitHub y, si quieres, el modelo o los límites.
return [{
  json: {
    owner: 'TU-USUARIO-DE-GITHUB',
    repo: 'radar-golfo',
    rama: 'main',
    modelo: 'gemini-2.5-flash',   // o el Flash más reciente que veas en aistudio.google.com
    max_por_ejecucion: 12,        // artículos por ejecución (cuida el límite diario gratuito)
    dias_retencion: 30,           // días de análisis que se guardan
  }
}];
