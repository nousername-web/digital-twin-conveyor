# Jumeau numérique intelligent — Maintenance prédictive d'un convoyeur

Projet d'expertise — ENSAM Casablanca, Département Génie Électrique (MSEI 3e année, option SIC).

## Structure du dépôt

| Dossier | Rôle | Membre |
|---|---|---|
| `sim_data/` | **Bloc A** — Simulateur MQTT, Docker (Mosquitto, InfluxDB, Grafana), bridge InfluxDB | Ferdaous LABIAD |
| `rag_docs/` | **Bloc B** — Base documentaire de maintenance & RAG (ChromaDB) | Hafsa LAHRECH |
| `diagnostic_ai/` | **Bloc C** — API de diagnostic FastAPI + Ollama (Qwen 2.5 7B) + RAG | Maria HADRI |
| `cockpit/` | **Bloc D** — Cockpit de supervision Streamlit & intégration | Manal EL BADOURI |

## Lancement de la chaîne complète (démo)

### 1. Bloc A — Simulateur & InfluxDB (Docker Desktop requis)
```powershell
cd sim_data
copy .env.example .env
pip install -r requirements.txt
python start.py --scenario scenarios/misalignment_demo.json
```

### 2. Bloc C — API de diagnostic (port 8000)
Lancer le serveur FastAPI dans `diagnostic_ai/` (Swagger : `http://127.0.0.1:8000/docs`).

### 3. Bloc D — Cockpit de supervision (port 8501)
```powershell
cd cockpit
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Dans .env : TELEMETRY_MODE=mqtt, API_MODE=real, SIMULATOR_PROFILE=bloc_a
streamlit run app.py
```

### Tests automatiques du cockpit
```powershell
cd cockpit
pytest -q
```
