# SOP-IVT-001 IV test and binning

Internal standard operating procedure of the simulated Solar Line Copilot plant. Applies to IV tester IVT-01 on Line 1. Revision B.

## 1 Purpose

Measure every finished module's current–voltage (IV) curve under a simulated sun flash, decide pass or reject against the nameplate, and record the result against the module's serial number.

## 2 Method

The flash tester exposes the module to 1000 W/m² for about 10 ms at 25 °C cell temperature (STC) and records Pmax, Voc, Isc, Vmp and Imp. Nominal cycle time is 38 s including loading. Results are corrected to 25 °C using the product's temperature coefficients.

## 3 Calibration

Flash a golden reference module at the start of every shift. If its Pmax differs from its certified value by more than 0.5%, recalibrate the irradiance before testing production modules.

## 4 Pass, reject and binning

For the SLC-400M, nameplate Pmax is 400 W with a 0/+5 W tolerance.

| Measured Pmax | Result | Bin |
|---|---|---|
| Below 400.0 W | Reject | — |
| 400.0 to 404.9 W | Pass | 400 W |
| 405.0 W and above | Pass | 405 W |

Voc and Isc must also be within ±3% of nameplate (Voc 37.10 V, Isc 13.65 A); outside that the module is rejected whatever its Pmax.

## 5 Rejects

Label a rejected module with its serial number and reason, and move it to the rework rack. Normal scatter gives about 1 reject in 100. If 5% or more of modules are rejected over 30 minutes (and at least 3), the line raises a reject-rate alert: stop and call the quality engineer.

A run of modules testing a few watts low usually starts upstream, not at the tester. The usual cause is lamination above 150 °C (SOP-LAM-002 §4.1); check the laminator's platen alerts for the same period before suspecting the flash lamp.

## 6 Re-test of held modules

Modules tagged HOLD-LAM (laminated above 150 °C) are re-tested after 24 hours. A held module ships only if the re-test passes §4. Record both results against the serial number.

## 7 Fault codes

| Code | Fault | Operator action |
|---|---|---|
| 1 | Flash lamp fault | Check lamp hours; replace if past 100,000 flashes, then re-calibrate (§3) |
| 2 | Contact probe error | Clean and re-seat the probes, then re-test the last module |
