# Diagnostic AI — Conveyor 2 Drive

FastAPI backend for Conveyor 2 Drive telemetry ingestion, data-quality checks, feature engineering, deterministic diagnosis, RAG-assisted maintenance recommendations, and Ollama integration.

## Requirements

- Python 3.11 or 3.12
- InfluxDB reachable from this machine
- Ollama running with `qwen2.5:7b-instruct` available
- The configured RAG service/index, when RAG retrieval is enabled

## Setup (Windows PowerShell)

```powershell
cd diagnostic_ai
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set your actual InfluxDB URL, token, organization and any deployment-specific RAG settings. Do not commit `.env`.

Ensure Ollama is running and the model is available:

```powershell
ollama pull qwen2.5:7b-instruct
```

## Run the API

From the `diagnostic_ai` directory, with the virtual environment activated:

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open Swagger UI at `http://127.0.0.1:8000/docs`.

## Endpoints

- `GET /api/v1/health` — service health.
- `POST /api/v1/diagnostics` — request a diagnostic for `conveyor2_drive`.

Example request:

```json
{
  "asset_id": "conveyor2_drive",
  "window_minutes": 5
}
```

## Tests

```powershell
python -m pytest tests -v
```

The API reads telemetry directly from InfluxDB; clients do not send sensor measurements in the diagnostic request.
