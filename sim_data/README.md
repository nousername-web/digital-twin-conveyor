# Bloc A - Sim & Data

## Lancement en une commande
    pip install -r requirements.txt
    python start.py --scenario scenarios/misalignment_demo.json

## Lancement manuel
    docker compose up -d
    python bridge_influx.py            # terminal 1
    python simulator.py --scenario scenarios/overheat_demo.json   # terminal 2

Test sans broker : `python simulator.py --scenario scenarios/quick_test.json --dry-run 150`

## Scenarios (dossier scenarios/)
Fichier JSON : une graine + une liste d'evenements {at_s, fault, ramp_s}.
Meme fichier = memes donnees a chaque fois (rejouable).

## Configuration
Copier `.env.example` en `.env`. Le fichier `.env` n'est jamais commite (voir .gitignore).

## Injection manuelle
    mosquitto_pub -t factory/line1/control/fault -m '{"fault":"overheat","ramp_s":240}'
    mosquitto_pub -t factory/line1/control/fault -m '{"fault":"none"}'
