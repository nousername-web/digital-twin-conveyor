# Jumeau numérique intelligent — Conveyor 2 drive

Projet d'expertise — ENSAM Casablanca, Département Génie Électrique (MSEI 3e année, option SIC).

## Structure du dépôt

| Dossier | Sous-système | Responsable |
|---|---|---|
| `sim_data/` | Simulateur `Conveyor 2 drive` (S0/S1/S2/S3), MQTT, Docker (Mosquitto, InfluxDB, Grafana), bridge InfluxDB, rejeux | Ferdaous LABIAD |
| `rag_docs/` | Base documentaire de maintenance & RAG (ChromaDB) | Hafsa LAHRECH |
| `diagnostic_ai/` | Service d'IA de diagnostic FastAPI + RAG + Ollama (`qwen2.5:7b-instruct`) | Maria HADRI |
| `cockpit/` | Cockpit de supervision Streamlit & intégration | Manal EL BADOURI |

## Lancement de la chaîne complète (démo)

### 1. Simulation & données (`sim_data/`, Docker Desktop requis)
```powershell
cd sim_data
copy .env.example .env
pip install -r requirements.txt
python start.py --scenario-id S1
```

### 2. Service d'IA de diagnostic (`diagnostic_ai/`, port 8000)
```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Swagger UI : `http://127.0.0.1:8000/docs`

### 3. Cockpit de supervision (`cockpit/`, port 8501)
```powershell
cd cockpit
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Pour brancher la chaîne réelle, mettre dans .env :
# TELEMETRY_MODE=mqtt
# API_MODE=real
# SIMULATOR_PROFILE=standard
# API_TIMEOUT_S=180
streamlit run app.py
```

### Tests automatiques du cockpit
```powershell
cd cockpit
pytest -q
```
