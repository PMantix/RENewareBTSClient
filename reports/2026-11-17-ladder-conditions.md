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

## New facts
- F-COND-5 Observed: the server evaluates the schedule's expressions as written. `LS_*` =
  the previous step's final values (A, V, Ah); `Voltage`, `ChargeAh` are live; user
  variables carry values across steps through SET chains; GOTO <step> and GOTO next
  (65526) both work; jumps log event 0x1BD "If conditions jump to the next step".

## Problems / adjustments for next time
1. Our start code could not run these schedules (now fixed offline, commit 32194b6); the
   GuidFile packets are still unverified on the wire: first condition start on 62-1-1 (Q7).
2. Schedule: step 4 (and the other dip-checked discharges) also carry a native 225 mAh
   capacity limit and a 4.6 h time limit. If either ends the discharge before 2.65 V, the
   step goes straight to 5 without the 127/128 accounting, User7 stays 0 and step 5 sends
   the cell to shutdown (175). Today the cells stopped at about 208 mAh (16 mAh margin).
   For higher-capacity cells or a C/rate change, raise those native limits or route them
   through the same accounting step.
3. MCP: the start token is valid 60 s; a 177-step / 211-condition summary takes longer to
   review. Prepare, review, then prepare again just before approving (or lengthen it).
4. My clock estimate for the step 6 end was off by about 20 min (mixing device and PC time);
   the watcher and the events are the reference, not mental arithmetic.

## Questions
- Q7 (open-questions.md): user go-ahead for a condition start on 62-1-1 with no cell.
