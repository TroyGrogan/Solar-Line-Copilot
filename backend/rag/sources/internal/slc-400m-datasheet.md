# SLC-400M datasheet

Internal document of the simulated Solar Line Copilot plant. The SLC-400M is a fictional product: these are the nameplate values the line simulator, IV test and analytics are built around.

## Product

SLC-400M monocrystalline PERC module, 400 W, built on Line 1 (stringer STR-01, laminator LAM-01, IV tester IVT-01). 108 half-cut cells in 6 strings. Every module is 100% flash tested at the end of the line (SOP-IVT-001) and carries its serial number from stringing to packing.

## Electrical data (STC)

Standard test conditions: irradiance 1000 W/m², cell temperature 25 °C, air mass AM 1.5.

| Parameter | SLC-400M |
|---|---|
| Max power, Pmax (W) | 400 |
| Power tolerance (W) | 0/+5 |
| Max power voltage, Vmp (V) | 31.00 |
| Max power current, Imp (A) | 12.90 |
| Open circuit voltage, Voc (V) | 37.10 |
| Short circuit current, Isc (A) | 13.65 |
| Module efficiency (%) | 20.5 |

## Temperature characteristics

| Parameter | Value |
|---|---|
| Temperature coefficient of Pmax | -0.34 %/°C |
| Temperature coefficient of Voc | -0.25 %/°C |
| Temperature coefficient of Isc | +0.045 %/°C |
| Nominal operating cell temperature (NOCT) | 43 ± 2 °C |

At a cell temperature of 45 °C the module produces about 6.8% less than its STC rating (20 °C × 0.34 %/°C).

## Mechanical data

| Parameter | Value |
|---|---|
| Cells | 108 half-cut mono PERC cells (6 × 18) |
| Dimensions | 1722 × 1134 × 30 mm |
| Weight | 21.5 kg |
| Front glass | 3.2 mm tempered, anti-reflective coating |
| Encapsulant | EVA, laminated at 145–150 °C (SOP-LAM-002) |
| Junction box | IP68, 3 bypass diodes |
| Max system voltage | 1500 V DC |

## Manufacturing acceptance

A module ships only if it passes IV test at or above its 400 W nameplate (SOP-IVT-001 §4) and was laminated within the 145–150 °C platen limits (SOP-LAM-002 §4.1). Modules laminated above 150 °C are held for re-test even when they pass.
