---
document_id: DOC-002
procedure_id: PROC-SNS-01
title: Temperature Sensor Verification Procedure - Conveyor 2 Drive
asset_id: conveyor2_drive
data_label: synthetic
source_reference: none (synthetic project document; aligned with the common reference sheet v0.1 by A)
version: 0.5
owner: B
related_scenarios: [S2]
signals_referenced: [motor_temp, vibration_rms, motor_current, belt_speed, throughput]
---

# Temperature Sensor Verification Procedure - Conveyor 2 Drive

## 1. Purpose and scope
This procedure describes how to check whether an abnormal motor_temp reading comes from a faulty or drifting temperature sensor rather than from a real machine problem on the Conveyor 2 drive. It does not cover mechanical faults such as bearing wear (see PROC-BRG-01). All comparisons are made against the normal operating baseline. All numbers in this document are synthetic simulation assumptions, not real measurements or manufacturer limits.

## 2. Symptoms and signal signature
Sensor drift pattern: only the measured motor temperature drifts, and every other signal stays at its normal value. When the temperature reading alone moves, the likely cause is a drifting sensor, not the machine (PROC-SNS-01).

Technical signature:
- The measured motor_temp drifts progressively and roughly linearly away from its baseline, about 18 degrees C above its normal value at the end of the drift (roughly +33 percent).
- All other signals (vibration_rms, motor_current, belt_speed, throughput) stay at their baseline.

The real motor temperature does not change. The sensor reading is wrong, not the machine.

Distinguishing feature: only the temperature measurement changes. If a second signal also deviates, this is not a sensor problem: apply PROC-BRG-01 instead.

## 3. Checks / diagnosis steps
1. Compare motor_temp with its normal baseline over the recent data window and confirm the drift is progressive.
2. Check that all the other signals are at their baseline.
3. If any other signal also deviates, stop this procedure and go to PROC-BRG-01.
4. If only motor_temp deviates, treat sensor drift as the likely cause and plan a physical verification (section 5).
5. Record the data window used for the diagnosis, so that the result can be traced.

## 4. Severity levels (baseline-relative)
Severity is judged from the size of the drift while the other signals stay at baseline. The values below are synthetic and indicative.
- Early: motor_temp a few degrees C above normal, no other signal changing.
- Moderate: motor_temp about 8 to 12 degrees C above normal and still drifting, other signals unchanged.
- Severe: motor_temp about 15 degrees C or more above normal, other signals unchanged. Confidence in the sensor fault increases the longer the other signals stay at baseline.

## 5. Recommended action
Recommended actions when only the motor temperature reading drifts and all other signals stay normal (sensor drift pattern):
- Do NOT shut down the machine automatically on the basis of motor_temp alone.
- Verify the sensor: compare it with a second reference measurement (for example a handheld thermometer or infrared reading on the motor housing).
- If the reference reading is normal, the sensor is suspect: report it to maintenance for recalibration or replacement, and mark the drifted data as unreliable.
- If the reference reading confirms a high temperature, treat it as a real thermal problem and escalate to qualified maintenance staff.
- Continue monitoring all other signals during the check.

## 6. Safety notes and limitations
- Follow the site safety rules when taking a physical measurement near a running motor. Lock out and tag out the drive before opening any guard.
- This is a synthetic project document based on simulated behaviour. It is not a certified maintenance instruction.
- If the data are stale or incomplete, the correct output is "insufficient evidence", not a guess.
- A combined case (sensor drift and a real fault at the same time) cannot be resolved by this procedure alone: report uncertainty and check both causes.
