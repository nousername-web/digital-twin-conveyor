# Cockpit Conveyor 2 drive (rôle D)

Cockpit Streamlit du jumeau numérique : courbes live, boutons de scénario, diagnostic de C, journal.
Toutes les données sont **synthétiques**.

## Lancer en 2 minutes (sans A ni C)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # Windows : copy .env.example .env
streamlit run app.py
```

Par défaut le cockpit tourne en **mode mock** : une télémétrie simulée localement et un diagnostic simulé.
Dans la barre latérale : choisis S1, clique sur « Démarrer », attends environ 1 minute (délai de 30 s,
puis dérive de 180 s), clique sur « Lancer le diagnostic ».

## Les deux interrupteurs de `.env`

| Variable | `mock` | autre valeur |
|---|---|---|
| `TELEMETRY_MODE` | Générateur local qui suit la fiche (baselines, bruit, S1/S2) | `mqtt` : vrai simulateur de A (topics de la fiche) |
| `API_MODE` | Réponses simulées qui analysent les mesures | `real` : API de C (`POST /api/v1/diagnostics`) |

On peut les basculer **indépendamment** : par exemple `TELEMETRY_MODE=mqtt` dès que A est prêt,
tout en gardant `API_MODE=mock` tant que C n'a pas livré. Redémarre Streamlit après chaque changement.

## Passer au réel

1. **A est prêt** : mets `TELEMETRY_MODE=mqtt`, `MQTT_HOST`, `MQTT_PORT`. Les courbes viennent du simulateur et les
   boutons publient sur `plant/line1/conveyor2/drive/control`.
2. **C est prêt** : mets `API_MODE=real` et `API_BASE_URL`. Le schéma de réponse est celui de l'addendum (section 6) :
   rien d'autre à changer.

## Ce que contient le cockpit

- Bandeau « données synthétiques » permanent.
- État des connexions (télémétrie, API de C, scénario lancé).
- Cinq courbes sur 5 minutes avec leur baseline ; une valeur manquante (`null`) fait un trou, jamais un zéro.
- Panneau scénario : S0, S1, S2 (S3 masqué tant que `ENABLE_S3=false`), délai, durée de dérive, graine.
- Diagnostic : statut, cause, confiance qualitative, preuves (avec écart à la baseline), actions, sources, fenêtre
  analysée, qualité des données. L'appel se fait **en arrière-plan** : les courbes continuent de vivre pendant l'analyse.
- Diagnostic automatique optionnel (toutes les 30, 60 ou 120 s).
- Erreurs 400 / 404 / 422 / 503 / 500, délai dépassé, service injoignable, réponse non conforme : message clair,
  jamais de faux succès.
- Résultat **obsolète** signalé si la requête suivante échoue ou si un scénario a changé depuis.
- Journal horodaté, exportable en CSV (utile pour le rapport).
- Outils de test (mode mock) : perte d'un signal, réponses d'erreur forcées.

## Règles du contrat respectées (et testées)

- `scenario_id` n'est jamais envoyé à l'API de diagnostic : la requête ne contient que `asset_id` et `window_minutes`.
  Le client simulé reçoit aussi uniquement des mesures et déduit son verdict des données.
- Statuts v1 : `NORMAL`, `WARNING`, `UNKNOWN` (pas de CRITICAL). Aucune recommandation d'arrêt.
- Le statut vient du champ `status`, jamais d'un texte libre.
- `seq` : les doublons QoS 1 sont ignorés et les pertes sont comptées (barre latérale, mode MQTT).

## Tests

```bash
pytest -q          # 50 tests : schéma, télémétrie, client API, client simulé, démarrage de l'app
```

## Structure

```
app.py          page Streamlit (état, boutons, diagnostic en arrière-plan, journal)
ui.py           carte de statut, tableau de preuves, courbes
telemetry.py    message de télémétrie, générateur mock, abonné MQTT, commandes
api_client.py   client de l'API de C, résultat normalisé, classification des erreurs
mock_api.py     client simulé (règles de test, PAS la logique de C)
models.py       schéma Pydantic du diagnostic
config.py       lecture de .env
mocks/          réponses types (diagnostics, erreurs, exemple de télémétrie)
tests/          tests automatiques
```

## Limites connues (à régler avec l'équipe)

| Sujet | Hypothèse du cockpit |
|---|---|
| Source de la télémétrie live | MQTT direct, sans passer par InfluxDB (le contrat ne le précise pas) |
| ACK des commandes | Non défini : en MQTT le cockpit affiche « commande publiée » et on vérifie sur les courbes |
| Sémantique de `stop` et `reset` | Le mock traite les deux comme « retour à S0 » ; `reset` remet en plus la graine par défaut |
| Corps des erreurs HTTP | Non défini (seulement HTTP + code) : lu de façon tolérante (`code`, `message`, `request_id` ou `correlation_id`, `data_quality.warnings`) |
| `procedure_id` | Affiché s'il est présent dans une référence ; pas encore dans le contrat |
| Chat avec l'assistant | Absent des contrats : non implémenté |
| Timeout | 40 s côté D (valeur du contrat) ; C annonce 30 s + 1 retry, soit jusqu'à environ 60 s : à harmoniser |
| Test sur un vrai broker MQTT | Non fait ici : l'ingestion est testée sans broker, pas la connexion réseau |
