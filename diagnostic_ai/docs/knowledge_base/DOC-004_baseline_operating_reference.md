---
document_id: DOC-004
procedure_id: 
title: Baseline Data and Operating Reference - Conveyor 2 Drive
asset_id: conveyor2_drive
data_label: synthetic
source_reference: common reference sheet v0.1 by A (synthetic simulation assumptions, not a manufacturer datasheet)
version: 0.5
owner: B
related_scenarios: [S0, S1, S2]
signals_referenced: [motor_temp, vibration_rms, motor_current, belt_speed, throughput]
---

# Baseline Data and Operating Reference - Conveyor 2 Drive

## 1. Purpose and scope
This document gives the normal operating reference for the Conveyor 2 drive (motor, gearbox and belt) on the bottling line. All values are synthetic simulation assumptions defined in the common reference sheet. They are not real measurements and not manufacturer limits, and must not be used for real equipment.

## 2. Symptoms and signal signature
Normal operation of the monitored signals (one measurement per second, Gaussian noise centred on the baseline):

| Signal | Unit | Normal value (baseline) | Noise (standard deviation) |
|---|---|---|---|
| motor_temp | degrees C | 55 | 0.3 |
| vibration_rms | mm/s RMS | 1.8 | 0.08 |
| motor_current | A | 4.5 | 0.08 |
| belt_speed | m/s | 0.50 | 0.005 |
| throughput | units/min | 120 | 1.5 |

Small variations around the baseline are normal noise and are not a fault.

## 3. Checks / diagnosis steps
1. Compare each signal with its normal value, taking the noise into account.
2. Treat a deviation as meaningful only when it is clearly larger than the noise and sustained over time.
3. If a baseline value is missing, report "insufficient evidence".

## 4. Severity levels (baseline-relative)
End-of-progression values used for the simulated faults (synthetic):
- Bearing wear: vibration_rms from 1.8 to about 5.4 mm/s RMS (about three times normal); motor_temp from 55 to about 67 degrees C (+12); motor_current from 4.5 to about 4.8 A (+7 percent); belt_speed and throughput unchanged.
- Temperature sensor drift: measured motor_temp from 55 to about 73 degrees C (+18); all other signals unchanged; the real motor temperature does not change.

Detailed severity levels are given in PROC-BRG-01 and PROC-SNS-01. No absolute alarm limits are defined;
Detailed severity levels are given in PROC-BRG-01 and PROC-SNS-01. No absolute alarm limits are defined; diagnosis uses deviation from the baseline.

## 5. Recommended action
- Do not quote absolute limits from this document in a diagnosis. Use baseline-relative comparisons.
- Refer to PROC-BRG-01 for bearing wear and PROC-SNS-01 for temperature sensor checks.

## 6. Safety notes and limitations
- Synthetic document: all values are simulation assumptions, not certified data.
- Any change of a baseline value must be agreed in writing with A and C, then updated here.
