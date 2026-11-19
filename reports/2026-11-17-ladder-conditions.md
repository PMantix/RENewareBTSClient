# 2026-11-17: ladder schedules with expression conditions (GUI start) and condition support in btsmon

## Setup
- Device 35 (BTS83, 192.168.1.35), channels 35-4-1..8, Lot 2 switching cells k-1..k-8
  (C about 270 mAh), boards armed (k-7 pass-through, others auto-follow), OCV 3.572-3.574 V.
- Schedules `DendriteMargin\ladder_lot2\schedules_B\SwitchingCell_Lot2Ladder_k-n_4-n.xml`
  (177 steps, 211 expression/SET conditions, one step with 6 conditions).
- `prepare_start_test` refused them (`Step3/Limit/Other/Cnd1 not supported`), so the user
  started all eight from the BTS GUI (tests 673-682, 08:35:17-08:36:10).

## What was run
- Nothing was sent by us. Read-only: live feed (MCP), NDC files via `tools/watch_steps.py`
  (60 s poll), GUI log `BTSClient80/LogData/BTSClient20261117.log`, server
  `StartInfo20261117.log`.
- Offline: ported conditions (`btsmon/conditions.py`), rebuilt all eight starts and compared.

## Results
Offline (F-COND-1..4): all 1416 step records match the server log byte for byte (condition
GUIDs masked); GUID-file count and order match the GUI log (1 CndFileEx, 211 CndFileBuild,
211 ftCndFile per start, 1269 packets); CaiLang.dll compiles deterministically via our host.

On hardware (GUI-started, observed with our monitor), first pass of the schedule, PC time:

| Step | Condition | Observed (4-6 / 4-8 shown, all 8 the same path) |
|---|---|---|
| 2 CCCV 54 mA -> 4.1 V | native stop 2 mA | CV at about 12 700 s, 2 mA cutoff at 16 474 / 16 673 s (0x1B5) |
| 3 rest 30 min | SET User7=0, User8=0; IF LS_Current - 0.003 > 0 GOTO 175 | false (LS_Current about 0.002 A): ended on time (0x1B2), went to 4 |
| 4 CC dchg 54 mA | IF Voltage - 2.65 < 0 GOTO 127 | fired at 2.6498 / 2.6495 V (0x1BD) after 13 933 / 13 866 s, about 208.8 / 207.8 mAh |
| 127 rest 20 s | SET User9 = User7 + LS_DischargeAh; User10 = User8 + 1 | ended on time, 3.356 / 3.379 V |
| 128 rest 1 s | IF LS_Voltage - 3.48 < 0 GOTO 5 | fired after 0.1 s -> 5 (real end, no dip retry) |
| 5 rest 30 min | SET User1 = User7 ...; IF User1 outside 0.09-0.26 GOTO 175 | no jump: User1 within window |
| 6 CC chg 54 mA | IF ChargeAh - 0.20*User1 > 0 GOTO next | fired at 2788.2 / 2774.7 s: 41.76 / 41.58 mAh = 0.20 x step 4 discharge (41.76 / 41.56) |

Later in the run (2026-11-18, all 8 channels, no protection events, no skips):
- Pulse ladders (steps 8-23, 26-41, 44-59): all steps ended on their time limits;
  step 24 ended at exactly 0.30 x User1 (62.64 mAh on 4-6).
- Step 60 discharge -> 130 -> 131 -> 61 like step 4 (2.6499 V, about 162 mAh on 4-6).
- 0.5C rung: steps 65/66 resistance guards passed (no jump to 154); step 67 (136 mA) ended
  on `ChargeAh > 0.8*User1` (167.0 mAh on 4-6), NOT on the IR-compensated
  `Voltage - 0.82*I*User4 > 4.08`; terminal voltage at the jump 4.22-4.23 V (4-7: 4.16 V),
  so User4 >= about 1.3 ohm (4-7 >= about 0.75 ohm), boards in the current path.
- Step 69 (87 mA) -> 133 -> 134 -> 70 -> 71 -> 72; about 180 mAh on 4-7.
- Post-rest voltage at the dip checks (threshold 3.48 V): 3.35-3.39 V after 54 mA steps,
  3.465-3.472 V after the 87 mA steps 69 and 79 (8-15 mV margin). 0 dip retries so far.
- 1C rung: step 77 charge ended on the IR-compensated limit (see item 4); step 79 (87 mA)
  ended on 2.65 V after 162.8-169.0 mAh -> 136 -> 137 -> 80.

Pass 1 completed on all 8 channels (2026-11-19): final CCCV (122), leakage check (123),
54 mA reference discharge (124, about 206-207 mAh, ended on 2.65 V), dip check 151/152
(3.37-3.39 V), then step 125. Rate ladder: all 8 ran 0.5C-2C; 2.5C skipped on 4-6, 4-8
(User4 about 1.40-1.41 ohm > 1.385-1.391), 3C run only on 4-7 (about 0.71 ohm), skipped on the
other 7 (> 1.159 ohm); every skip came from the pre-pulse rest check (steps 94/104/114).
No dip retries, no protection events. 0.5C charge ended on 0.8*User1, 1C-3C on the
IR-compensated limit (max terminal 4.837 V on 4-3 at 2.5C).

Each channel was then paused about 60-90 s into the step 125 rest, cleared, and restarted
from `schedules_C` (same 177-step file with a resume header: SET User1/User2 to the
loop-1 values, jump to step 6) through our MCP start path: tests 674/677/680/683
(F-COND-6, all replies result 0).

## New facts
- F-COND-5 Observed: the server evaluates the schedule's expressions as written. `LS_*` =
  the previous step's final values (A, V, Ah); `Voltage`, `ChargeAh` are live; user
  variables carry values across steps through SET chains; GOTO <step> and GOTO next
  (65526) both work; jumps log event 0x1BD "If conditions jump to the next step".

## Problems / adjustments for next time
1. Our start code could not run these schedules (fixed offline, commit 32194b6). Verified
   on the wire 2026-11-19: 9 condition starts (62-1-1 + the 8 resumes), all result 0 (F-COND-6).
2. Schedule: step 4 (and the other dip-checked discharges) also carry a native 225 mAh
   capacity limit and a 4.6 h time limit. If either ends the discharge before 2.65 V, the
   step goes straight to 5 without the 127/128 accounting, User7 stays 0 and step 5 sends
   the cell to shutdown (175). Today the cells stopped at about 208 mAh (16 mAh margin).
   For higher-capacity cells or a C/rate change, raise those native limits or route them
   through the same accounting step.
3. Schedule: the dip check (`LS_Voltage - 3.48 < 0` after a 20 s rest) separates a real end
   of discharge from a switching-cell dip by the recovered voltage. All rung discharges run
   at 87 mA (only the charge rate changes, 0.5-3C), and the recovery after 87 mA is very
   repeatable: 3.465-3.472 V at steps 133 and 136 (within 1 mV per cell), vs 3.35-3.39 V
   after the 54 mA discharges. The margin to 3.48 V is therefore a steady 8-15 mV: no
   retries so far, but a drift of about 10 mV (temperature, ageing over the 1000-cycle loop)
   would turn every real end into a "dip" and retry the discharge (up to 200 x), adding tail
   capacity to User7. Consider a threshold with more margin for the 87 mA checks (or a
   longer rest). (An earlier note here assumed the discharge rate rises with the rung; it
   does not.)
4. Schedule: the IR-compensated 4.08 V charge limit is inactive at 0.5C (the 0.8*User1 cap
   ends the charge at 4.16-4.23 V terminal) and becomes the binding limit from 1C (step 77
   ended on it at 143-149 mAh, 4.24-4.39 V terminal). So the 0.5C rung charges to 80 % of
   User1 while 1C+ rungs charge less; the rungs do not start their discharges from the same
   SOC. Fine if intended; otherwise make the cap and the voltage term consistent.
   Implied User4 at the 1C jump: 1.25-1.39 ohm (auto-follow boards), 0.73 ohm (4-7,
   pass-through).
5. MCP: the start token is valid 60 s; a 177-step / 211-condition summary takes longer to
   review. Prepare, review, then prepare again just before approving (or lengthen it).
6. My clock estimate for the step 6 end was off by about 20 min (mixing device and PC time);
   the watcher and the events are the reference, not mental arithmetic.

## Questions
- Q7 (open-questions.md): user go-ahead for a condition start on 62-1-1 with no cell.
