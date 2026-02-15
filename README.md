# 🎯 Job Hunter

Sistema automatizado de búsqueda de empleo con IA local.

## Características

- 🔍 Scraping de Computrabajo y LinkedIn
- 🤖 Evaluación con IA local (Ollama + Mistral/Llama)
- 👥 Multi-perfil: cada persona recibe ofertas en su Telegram
- 📄 Análisis basado en CV real
- 🐳 Docker ready con soporte GPU

## Setup Rápido (Mac - Desarrollo)

```bash
# Instalar Ollama
brew install ollama
ollama pull mistral:7b-instruct-q4_K_M

# Clonar y configurar
git clone <repo>
cd job-hunter
cp .env.example .env
# Editar .env con tokens de Telegram

# Instalar dependencias
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
playwright install chromium

# Correr
python -m app.main
```

## Deploy en Ubuntu (Servidor con GPU)

```bash
# Instalar drivers NVIDIA
sudo apt install nvidia-driver-535
sudo reboot

# Instalar Docker + NVIDIA Container Toolkit
sudo apt install docker.io docker-compose-v2
# (ver docs para nvidia-container-toolkit)

# Clonar y configurar
git clone <repo>
cd job-hunter
cp .env.example .env
nano .env

# Levantar
docker compose up -d
docker compose logs -f
```

## Comandos del Bot

- `/nuevo_perfil` - Crear perfil con CV
- `/buscar_ahora` - Forzar búsqueda
- `/mis_ofertas` - Ver ofertas pendientes
- `/pausar` / `/reanudar` - Notificaciones
- `/perfiles` - Ver todos (admin)

## Variables de Entorno

| Variable | Default | Descripción |
|----------|---------|-------------|
| TELEGRAM_BOT_TOKEN | - | Token de @BotFather |
| TELEGRAM_ADMIN_CHAT_ID | - | Tu chat ID |
| OLLAMA_MODEL | mistral:7b-instruct-q4_K_M | Modelo de IA |
| SEARCH_INTERVAL_HOURS | 2 | Frecuencia de búsqueda |
| MIN_SCORE_TO_NOTIFY | 6 | Score mínimo para notificar |
| MAX_JOBS_PER_SOURCE | 10 | Ofertas por fuente |
