---
document_id: DOC-001
procedure_id: PROC-BRG-01
title: Bearing Wear Inspection Procedure - Conveyor 2 Drive
asset_id: conveyor2_drive
data_label: synthetic
source_reference: none (synthetic project document; aligned with the common reference sheet v0.1 by A)
version: 0.5
owner: B
related_scenarios: [S1]
signals_referenced: [vibration_rms, motor_temp, motor_current, belt_speed, throughput]
---

# Bearing Wear Inspection Procedure - Conveyor 2 Drive

## 1. Purpose and scope
This procedure describes how to recognise, assess and respond to progressive bearing wear on the Conveyor 2 drive (motor, gearbox and belt) of the bottling line. It does not cover temperature sensor faults (see PROC-SNS-01) or complete drive failure. All values are relative to the normal operating baseline. All numbers in this document are synthetic simulation assumptions, not real measurements or manufacturer limits.

## 2. Symptoms and signal signature
Bearing wear pattern: vibration is rising and the motor temperature is creeping up at the same time, while the motor current rises slightly. When vibration and motor temperature both increase together, the likely cause is bearing wear (PROC-BRG-01).

Technical signature (signals vibration_rms, motor_temp, motor_current):
- vibration_rms rises progressively above its baseline, with a curve that accelerates slightly. This is the main indicator. At the end of the progression it is about three times its normal value.
- motor_temp rises slowly, about 12 degrees C above its normal value at the end of the progression (roughly +20 percent).
- motor_current rises slightly, about 7 percent above its normal value at the end of the progression.
- belt_speed and throughput stay at their baseline, within normal noise. They do not indicate bearing wear.

The progression develops over a few minutes in compressed demo time, then stays stable at a plateau.

Distinguishing feature: vibration_rms AND motor_temp move together in the same direction over a sustained period. If only motor_temp changes while the other signals stay at baseline, this is not bearing wear: apply the sensor verification procedure PROC-SNS-01 first.

## 3. Checks / diagnosis steps
1. Compare the current vibration_rms with its normal baseline over the recent data window.
2. Check that the increase is progressive and sustained, clearly larger than normal noise, not a single spike.
3. Check whether motor_temp shows a matching upward trend.
4. Check motor_current for a slight increase.
5. Check that belt_speed and throughput are at baseline (they are not expected to change).
6. If only motor_temp changed and vibration_rms is stable, stop this procedure and go to PROC-SNS-01.
7. If two or more signals support the pattern, treat bearing wear as the likely cause and assess severity (section 4).
8. Record the data window used for the diagnosis, so that the result can be traced.

## 4. Severity levels (baseline-relative)
Severity is judged from how far the signals deviate from their normal baseline. The factors below are synthetic, indicative values, to be validated against the replay data.
- Early: vibration_rms up to about 1.5 times its normal value; motor_temp close to normal or only slightly higher; motor_current close to normal.
- Moderate: vibration_rms about 1.5 to 2.5 times its normal value; motor_temp clearly rising; motor_current may be slightly higher.
- Severe: vibration_rms about 2.5 to 3 times its normal value or more; motor_temp about 10 degrees C or more above normal; motor_current about 5 to 7 percent above normal.

## 5. Recommended action
Recommended actions when vibration and motor temperature keep rising together (bearing wear pattern), to inspect and verify the bearing:
- Early: continue operation, increase monitoring frequency, and schedule a bearing inspection at the next planned stop.
- Moderate: plan an inspection soon; check lubrication and bearing condition; keep watching the trend.
- Severe: arrange an urgent inspection by qualified maintenance staff. Any decision to reduce load or stop the machine is taken by a human operator, never automatically.
- In all cases, confirm the diagnosis with a physical inspection before replacing parts.

## 6. Safety notes and limitations
- Lock out and tag out the drive before any physical inspection of the motor, gearbox or belt.
- This is a synthetic project document based on simulated behaviour. It is not a certified maintenance instruction.
- The diagnosis relies on multi-signal evidence. With weak or missing data, the correct output is "insufficient evidence", not a guess.
- Do not recommend an immediate shutdown on the basis of temperature alone (see PROC-SNS-01).
