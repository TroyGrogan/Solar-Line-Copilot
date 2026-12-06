# SOP-LAM-002 Laminator operation

Internal standard operating procedure of the simulated Solar Line Copilot plant. Applies to laminator LAM-01 on Line 1. Revision C.

## 1 Purpose

Laminate SLC-400M module stacks (glass, EVA, cell strings, EVA, backsheet) so the encapsulant cures fully without overheating the cells.

## 2 Responsibilities

Line operators run the laminator and respond to its alerts. Maintenance owns the heater, thermocouples and vacuum system. The quality engineer decides on held modules.

## 3 Cycle

One module stack per cycle, nominal cycle time 42 s at the laminator station. The laminator is the slowest station on Line 1, so it sets the line's pace: every minute it stands still costs the line about 1.4 modules.

## 4 Process limits

### 4.1 Platen temperature

Setpoint 147.5 °C. Hold the platen between 145 and 150 °C for the whole cure. Below 145 °C the EVA does not cure fully; above 150 °C the cells are stressed and lose power, about 1 W of Pmax for every °C above 150 °C.

An out-of-spec platen raises a critical alert after one minute outside 145–150 °C. A platen anomaly alert can come earlier: it means the temperature has moved away from its normal behaviour, before it breaks the limit.

### 4.2 Over-temperature interlock

Above 152.5 °C the laminator stops itself (fault code 3, platen over-temperature interlock). Do not reset it from the panel. Maintenance must inspect the heater zones and thermocouple first; a repair typically takes 20 to 45 minutes. The laminator can restart only when the repair is done and the platen is back below 149.5 °C.

### 4.3 Vacuum and lid

Vacuum below 1 mbar during the cure. A vacuum pump fault (code 1) or lid sensor fault (code 2) stops the cycle; clear the cause, then restart.

## 5 Responding to a platen alert

1. Check the platen reading against the handheld reference thermometer.
2. If the platen is drifting up, call maintenance to check the thermocouple and heater zone 3, the usual cause of drift.
3. Note the time the alert started. Every module laminated while the platen was above 150 °C is held: tag it HOLD-LAM and send it for IV re-test, even if it passed IV test (SOP-IVT-001 §6).
4. Do not adjust the setpoint to compensate for a drifting reading.
5. Record the event, the modules held and the maintenance action in the shift log.

## 6 Fault codes

| Code | Fault | Operator action |
|---|---|---|
| 1 | Vacuum pump fault | Check pump breaker and seals, call maintenance if it repeats |
| 2 | Lid sensor fault | Check the lid closes fully and the sensor is clean |
| 3 | Platen over-temperature interlock | Stop, call maintenance, follow §4.2 and §5 |

## 7 Records

The line logs every module's laminator peak platen temperature against its serial number automatically. Shift logs are kept for 2 years.
