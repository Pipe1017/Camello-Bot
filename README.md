# Job Hunter v2 — Refactor con DeepSeek + Scraping Mejorado

## Cambios principales vs v1

### 🤖 IA: Ollama → DeepSeek API
- **Antes**: Mistral 7B local via Ollama (lento en GTX 1050, respuestas inconsistentes)
- **Ahora**: DeepSeek V3.2 via API (OpenAI-compatible, ~$0.28/M tokens, respuestas precisas)
- Ya no necesitas GPU ni Ollama corriendo
- El costo es mínimo: ~100 evaluaciones/día ≈ $0.05 USD/día

### 🔍 Scraping mejorado
- **Nueva fuente**: ElEmpleo.com (uno de los más grandes de Colombia)
- **Reintentos automáticos** con backoff exponencial
- **Rotación de User-Agent** para evitar bloqueos
- **Bloqueo de imágenes/fonts** para acelerar carga
- **Fetch de descripciones**: ahora visita cada oferta para obtener la descripción completa
- **Múltiples selectores CSS** por sitio (fallback si cambian el HTML)
- **Scroll progresivo** para cargar contenido lazy

### 📊 Evaluación más precisa
- Con descripción completa, DeepSeek puede evaluar skills reales vs requeridos
- Filtro rápido mejorado: descarta por keywords del título antes de gastar API
- Mejor parsing de JSON (limpieza de markdown, backticks, etc.)

### 🐳 Docker simplificado
- Eliminado servicio Ollama del docker-compose
- Solo 1 contenedor en vez de 2
- Menos RAM necesaria (~500MB vs 6GB+)

## Setup

### 1. Obtener API key de DeepSeek
```bash
# Registrarse en https://platform.deepseek.com
# Crear API key en: https://platform.deepseek.com/api_keys
# Nuevos usuarios reciben 5M tokens gratis
```

### 2. Configurar .env
```bash
cp .env.example .env
# Editar con tus valores:
# - TELEGRAM_BOT_TOKEN
# - TELEGRAM_ADMIN_CHAT_ID  
# - DEEPSEEK_API_KEY
```

### 3. Ejecutar
```bash
# Con Docker
docker compose up -d

# Sin Docker (desarrollo)
pip install -r requirements.txt
playwright install chromium
python create_profile.py
python test_local.py scrapers  # probar scrapers
python test_local.py ai        # probar DeepSeek
python test_local.py full      # flujo completo
python -m app.main             # iniciar servicio
```

## Fuentes de empleo (8 scrapers)
| Fuente | Tipo | Notas |
|--------|------|-------|
| LinkedIn | General | Colombia, últimos 7 días |
| Computrabajo | General | Por rol y ciudad |
| ElEmpleo | General | **NUEVO** - Portal grande de Colombia |
| Magneto | General | Empresas colombianas |
| ISA | Corporativo | Empresa de energía |
| Grupo Argos | Corporativo | Conglomerado industrial |
| Hatch | Corporativo | Consultoría de ingeniería |
| Siemens | Corporativo | Tecnología/ingeniería |

## Costos estimados DeepSeek API
- ~500 tokens input + ~200 output por evaluación
- 50 evaluaciones/día ≈ $0.02 USD/día
- 200 evaluaciones/día ≈ $0.08 USD/día
- Presupuesto mensual: ~$1-3 USD
