# Bloc A - Sim & Data (Conveyor 2 drive)

Conforme a la "Fiche de reference commune v0.1" et a l'addendum "Conveyor2_Diagnostic_AI_Contracts_V1".

## Lancement en une commande
    pip install -r requirements.txt
    copy .env.example .env          (Mac : cp .env.example .env)
    python start.py --scenario-id S1

Options : --scenario-id S0|S1|S2|S3  --onset 30  --ramp 180  --seed 42

## Lancement manuel
    docker compose up -d
    python bridge_influx.py                      # terminal 1
    python simulator.py --scenario-id S2         # terminal 2

## Scenarios (fiche section 4)
S0 normal | S1 bearing_wear | S2 temp_sensor_drift | S3 combined (optionnel)
Delai 30 s, derive 180 s, puis plateau. Meme seed = memes donnees.

## Commandes MQTT (topic plant/line1/conveyor2/drive/control)
    mosquitto_pub -t plant/line1/conveyor2/drive/control -m '{"command":"start","scenario_id":"S1","onset_delay_s":30,"ramp_s":180,"seed":42}'
    {"command":"stop"}    arrete le scenario (plus de telemetrie)
    {"command":"reset"}   retour a S0 (etat sain)

## Fichiers de rejeu fixes (dossier replays/)
S0, S1, S2, S3 : 600 messages, seed 42. Identiques a chaque generation :
    python simulator.py --scenario-id S1 --seed 42 --dry-run 600 --out replays/S1_seed42.jsonl
Rejouer sur MQTT : python simulator.py --replay replays/S1_seed42.jsonl

## InfluxDB
http://localhost:8086 - org twin - bucket digital_twin - token dans .env
measurement conveyor_telemetry, tags asset_id et scenario_id, champs motor_temp, vibration_rms, motor_current, belt_speed, throughput.
Le .env n'est jamais commite (voir .gitignore).

## Mesures pour le rapport
    python measure.py --scenario-id S1 --duration 300
