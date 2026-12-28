# Conveyor 2 Drive --- Diagnostic API Integration Guide

**Version:** 1.0\
**Last verified:** 28 December 2026\
**Audience:** Role D / frontend and system integration

## 1. Purpose

This API provides a diagnostic result for the `conveyor2_drive` asset.
It retrieves recent telemetry directly from InfluxDB, validates and
preprocesses the data, calculates diagnostic features, classifies the
observed signal pattern, retrieves relevant technical references through
RAG, and uses the configured LLM to formulate recommendations when
required.

**Important:** The client does not send raw sensor readings. The backend
fetches telemetry from InfluxDB.

## 2. Components

The backend workflow is:

1.  Receive a diagnostic request.
2.  Fetch recent telemetry from InfluxDB.
3.  Preprocess the telemetry and evaluate data quality.
4.  Calculate signal features.
5.  Run deterministic fault classification.
6.  For a `WARNING`, retrieve relevant technical knowledge and request
    LLM recommendations.
7.  Validate the LLM output against the deterministic classification and
    ground references in retrieved documents.
8.  Return the diagnostic result.

The deterministic classifier remains authoritative for status, likely
cause, explanation, confidence and evidence. The LLM is used for
recommendations, which are validated and filtered. If expected LLM
availability or response-format errors occur, the service has a
deterministic recommendation fallback.

## 3. Run the API locally

From the project root, activate the project's virtual environment and
run:

``` powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Local URLs:

-   Swagger UI: `http://127.0.0.1:8000/docs`
-   OpenAPI schema: `http://127.0.0.1:8000/openapi.json`
-   Health endpoint: `GET http://127.0.0.1:8000/api/v1/health`

Keep the server terminal open while using the API. Stop the server with
`Ctrl+C`.

For access from another machine on the same network, the host binding
and firewall/network configuration may need to be adjusted by the
backend owner. Do not expose the development server publicly without an
appropriate deployment setup.

## 4. Diagnostic endpoint

### Request

`POST /api/v1/diagnostics`

Example JSON body:

``` json
{
  "asset_id": "conveyor2_drive",
  "window_minutes": 5
}
```

-   `asset_id`: asset identifier. Use `conveyor2_drive` for this
    integration.
-   `window_minutes`: recent telemetry window in minutes. The
    demonstrated integration uses `5`.

The backend reads telemetry from its configured InfluxDB instance. The
frontend should not send sensor values in this request.

### Example cURL

``` bash
curl -X POST "http://127.0.0.1:8000/api/v1/diagnostics" \
  -H "Content-Type: application/json" \
  -d '{"asset_id":"conveyor2_drive","window_minutes":5}'
```

In PowerShell, Swagger UI is also a convenient way to execute the
request.

## 5. Successful response structure

A successful response includes:

-   `asset_id`: diagnosed asset.
-   `generated_at`: UTC timestamp when the result was generated.
-   `status`: deterministic diagnostic status, such as `WARNING` or
    `NORMAL`.
-   `diagnosis`: likely cause, explanation and confidence.
-   `evidence`: signal observations with latest values, units and
    configured baselines.
-   `recommended_actions`: maintenance recommendations.
-   `references`: retrieved technical document references.
-   `data_window`: start, end and duration of the telemetry window.
-   `data_quality`: coverage, missing/interpolated/residual counts,
    freshness, warnings and sufficiency.

Illustrative WARNING response (values are an example from a
synthetic-data integration test):

``` json
{
  "asset_id": "conveyor2_drive",
  "generated_at": "2026-12-28T15:01:52.688252Z",
  "status": "WARNING",
  "diagnosis": {
    "likely_cause": "Possible bearing deterioration",
    "explanation": "Motor temperature and vibration are both significantly above their baselines. Although temperature did not rise further during this window, the sustained abnormal pattern is consistent with possible bearing deterioration.",
    "confidence": "MEDIUM"
  },
  "evidence": [
    {
      "signal": "vibration_rms",
      "observation": "Vibration is significantly above its baseline.",
      "latest_value": 5.437,
      "unit": "mm/s RMS",
      "baseline": 1.8
    },
    {
      "signal": "motor_temp",
      "observation": "Motor temperature remains significantly above its baseline.",
      "latest_value": 67.41,
      "unit": "°C",
      "baseline": 55
    }
  ],
  "recommended_actions": [
    "Inspect the bearing condition during a planned maintenance check."
  ],
  "references": [
    {
      "source_title": "Bearing Wear Inspection Procedure - Conveyor 2 Drive",
      "source_section": "2. Symptoms and signal signature",
      "page": null,
      "chunk_id": "DOC-001-s2-c1"
    },
    {
      "source_title": "Baseline Data and Operating Reference - Conveyor 2 Drive",
      "source_section": "4. Severity levels (baseline-relative)",
      "page": null,
      "chunk_id": "DOC-004-s4-c1"
    }
  ],
  "data_window": {
    "start": "2026-12-28T14:55:19Z",
    "end": "2026-12-28T15:00:18Z",
    "duration_minutes": 5
  },
  "data_quality": {
    "coverage_percent": {
      "motor_temp": 100,
      "vibration_rms": 100,
      "motor_current": 100,
      "belt_speed": 100,
      "throughput": 100
    },
    "overall_coverage_pct": 100,
    "missing_count": {
      "motor_temp": 0,
      "vibration_rms": 0,
      "motor_current": 0,
      "belt_speed": 0,
      "throughput": 0
    },
    "interpolated_count": {
      "motor_temp": 0,
      "vibration_rms": 0,
      "motor_current": 0,
      "belt_speed": 0,
      "throughput": 0
    },
    "residual_missing_count": {
      "motor_temp": 0,
      "vibration_rms": 0,
      "motor_current": 0,
      "belt_speed": 0,
      "throughput": 0
    },
    "unavailable_signals": [],
    "data_age_seconds": 0.44,
    "data_is_fresh": true,
    "warnings": [],
    "sufficient_for_diagnosis": true
  }
}
```

The numeric values and timestamps above are illustrative test output,
not fixed API values. Actual results depend on current telemetry.

## 6. Status interpretation

-   `NORMAL`: monitored signals are within the configured
    baseline-relative stability criteria.
-   `WARNING`: a recognized abnormal signal pattern has been detected.
    The `diagnosis` and `evidence` fields explain the classification.
-   `UNKNOWN`: data is insufficient, stale, or the observed deviation
    does not match a recognized diagnostic signature. Check the
    response's explanation and data-quality information.

A `WARNING` indicates a pattern consistent with a possible fault; it is
not proof of a physical component failure. The current test data is
synthetic.

## 7. Data quality

The `data_quality` object should be checked by the consuming
application. Useful fields include:

-   `overall_coverage_pct`
-   `coverage_percent`
-   `missing_count`
-   `interpolated_count`
-   `residual_missing_count`
-   `unavailable_signals`
-   `data_age_seconds`
-   `data_is_fresh`
-   `warnings`
-   `sufficient_for_diagnosis`

The backend may reject a request when telemetry is insufficient. A
previous integration test returned HTTP `422` with error code
`INSUFFICIENT_DATA` when residual missing values remained after allowed
interpolation.

Do not present a diagnosis as fully reliable when
`sufficient_for_diagnosis` is false.

## 8. Error handling

Known response behavior observed in the current API implementation:

  --------------------------------------------------------------------------
  HTTP status             Error code                 Meaning
  ----------------------- -------------------------- -----------------------
  `200`                   ---                        Diagnostic result
                                                     returned

  `400`                   `INVALID_REQUEST`          Request payload
                                                     validation failed

  `422`                   `INSUFFICIENT_DATA`        Telemetry quality is
                                                     insufficient for
                                                     diagnosis

  `503`                   `DEPENDENCY_UNAVAILABLE`   An LLM dependency error
                                                     escaped the diagnostic
                                                     service

  `500`                   `DIAGNOSTIC_ERROR`         Unexpected
                                                     diagnostic-generation
                                                     error
  --------------------------------------------------------------------------

The diagnostic service now has a deterministic fallback for expected LLM
availability and response-format errors. If the fallback is activated,
it preserves the deterministic classification and adds a warning to
`data_quality.warnings`. The API route's `503` handling remains a
defensive path for LLM availability errors that are not handled inside
the service.

For all non-200 responses, inspect the returned `error_code` and
`message`. Do not assume every error response has the same body as a
successful diagnostic response.

## 9. Integration recommendations for Role D

1.  Send `POST /api/v1/diagnostics` with the asset ID and requested time
    window.
2.  Handle the HTTP status before attempting to render the
    success-response fields.
3.  On HTTP `200`, display the status, likely cause, confidence,
    explanation, evidence, recommended actions and references.
4.  Display data-quality warnings where present, especially when the
    deterministic fallback was used.
5.  On `422`, show that telemetry is insufficient and avoid presenting
    it as a confirmed fault.
6.  On `503` or `500`, show a service error and allow a retry rather
    than displaying an old result as current.
7.  Treat `generated_at` and `data_window` as dynamic values.
8.  Do not hardcode example sensor values, references, recommendations
    or timestamps.

## 10. Backend configuration and dependencies

The backend depends on its local configuration (including InfluxDB
connection settings and LLM provider settings), the InfluxDB telemetry
source, the RAG knowledge base and the configured LLM provider.

The currently verified local LLM configuration uses Ollama with model
`qwen2.5:7b-instruct`. The model must be available to the backend
environment for LLM-assisted recommendations.

Do not share `.env` contents, API tokens, passwords or other credentials
with the frontend. Keep secrets in the backend environment.

## 11. Verification notes and known limitation

The full automated test suite passed after the deterministic fallback
change. A live diagnostic request also successfully returned a `WARNING`
response with evidence, recommendations and RAG references. The Ollama
success log confirmed a successful generation using
`qwen2.5:7b-instruct`.

One measured LLM generation took approximately 131 seconds. This is a
performance concern to investigate separately; it does not change the
API request/response contract. Frontend integration should allow for a
potentially long-running request and show a loading state.

The integration test used synthetic telemetry. A possible bearing
deterioration diagnosis is a diagnostic signature from the synthetic
test scenario, not a real-world maintenance confirmation.

## 12. Handoff checklist

-   [ ] Role D can reach the backend host and port.
-   [ ] `GET /api/v1/health` responds successfully.
-   [ ] Role D can execute `POST /api/v1/diagnostics`.
-   [ ] The frontend handles `200`, `400`, `422`, `503` and `500`
    responses.
-   [ ] The frontend renders evidence, recommendations and references
    dynamically.
-   [ ] Data-quality warnings are visible.
-   [ ] Long-running requests show a loading state.
-   [ ] Integration changes are tested against the actual shared
    environment.

**Backend owner:** Diagnostic AI backend team\
**API documentation:** `http://127.0.0.1:8000/docs` (when the local
server is running)
