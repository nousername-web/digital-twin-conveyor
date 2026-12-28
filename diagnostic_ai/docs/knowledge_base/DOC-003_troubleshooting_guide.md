---
document_id: DOC-003
procedure_id: 
title: Troubleshooting Guide - Conveyor 2 Drive
asset_id: conveyor2_drive
data_label: synthetic
source_reference: none (synthetic project document; summarises PROC-BRG-01 and PROC-SNS-01)
version: 0.3
owner: B
related_scenarios: [S0, S1, S2]
signals_referenced: [motor_temp, vibration_rms, motor_current, belt_speed, throughput]
---

# Troubleshooting Guide - Conveyor 2 Drive

## 1. Purpose and scope
This guide helps to choose the right procedure from the observed signal pattern on the Conveyor 2 drive (motor, gearbox and belt). It covers normal operation, bearing wear and temperature sensor drift. It does not replace the detailed procedures PROC-BRG-01 and PROC-SNS-01. All comparisons are made against the normal operating baseline.

## 2. Symptoms and signal signature
Normal operation: all signals are within the normal envelope, there is no fault, and the correct output is a healthy state with no diagnosis.

| Observed pattern | Likely cause | Procedure |
|---|---|---|
| All signals within the normal envelope | Normal operation, no fault | None: report a healthy state |
| vibration_rms rises, motor_temp creeps up, motor_current rises slightly; belt_speed and throughput at baseline | Bearing wear | PROC-BRG-01 |
| Only motor_temp drifts; vibration_rms, motor_current, belt_speed and throughput at baseline | Temperature sensor drift (the sensor is wrong, not the machine) | PROC-SNS-01 |
| Signatures of bearing wear and sensor drift overlap | Possible combined faults | Report uncertainty; use both procedures |
| Data missing, stale or incomplete | Not enough evidence | Report "insufficient evidence" |

## 3. Checks / diagnosis steps
1. Check that the data are recent and complete. If not, stop and report "insufficient evidence".
2. Compare every signal with its normal baseline.
3. If all signals are within the normal envelope, report a healthy state and do not raise a diagnosis.
4. If vibration_rms deviates together with motor_temp, go to PROC-BRG-01.
5. If only motor_temp deviates, go to PROC-SNS-01.
6. If the evidence is mixed or contradictory, report more than one possible cause and state the uncertainty.

## 4. Severity levels (baseline-relative)
Severity is defined in each procedure (PROC-BRG-01 and PROC-SNS-01), as factors or differences relative to the normal baseline. They are synthetic and indicative.

## 5. Recommended action
- Healthy state: no action, keep monitoring.
- Bearing wear: follow the action for the observed severity in PROC-BRG-01.
- Sensor drift: verify the sensor with a second reference measurement and do not shut down the machine on temperature alone (PROC-SNS-01).
- Uncertain or combined case: check both causes and escalate to qualified maintenance staff if in doubt.

## 6. Safety notes and limitations
- Never recommend an immediate shutdown on the basis of motor_temp alone.
- Every diagnosis must cite its evidence and its source procedure.
- This is a synthetic project document based on simulated behaviour. It is not a certified maintenance instruction.
