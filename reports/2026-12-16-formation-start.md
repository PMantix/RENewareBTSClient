# 2026-12-16: Lot2 formation step files (CVContinueCutoffDelay, AdvancedPrt) and a mis-addressed start

## Setup
- BTS Client 8.0.1.492 GUI + btsmon MCP server (process started 11:22, i.e. before the code changes of this session).
- Test channel 35-1-1: no cell (user), idle, last test 669 (2026-11-13). Lot2 Batch 2 formation running on
  35-4-1..8 (tests 691/694/694/694/694/684/678/685, GUI start 11:20).
- Step files: copies of `DendriteMargin/formation/schedules/Formation_lot2b2_now_k-9_4-1.xml`
  (tests/data/formation_lot2b2_k9.xml, unchanged; tests/data/formation_k9_gui_check.xml).

## What was run
1. 19:57:51, user, BTS GUI: start of formation_k9_gui_check.xml (CVContinueCutoffDelay 250, step 2
   Curr_Bias_Prt Abs 11000) on 35-1-1 -> test 670. Step 1 tripped 0x275 (first-use voltage < 1.5 V,
   open terminals) after 0.1 s, buzzer; user cleared it.
2. 20:15:05, btsmon MCP prepare_start_test/execute (user OK) of the Remark-only copy on "35-1-1"
   (mis-addressed, see Results).
3. User corrected the entry (unit 1, chl 1) and restarted the MCP server (20:19:26, with the
   resolve_channel fix). Map packet checked offline: header `23 01`, entry `01 01 00`.
4. 20:20:58, btsmon MCP start (user OK) of formation_k9_btsmon_35-1-1.xml (unchanged schedule,
   Remark only) on 35-1-1 -> test 671.

## Results
- Test 670 StartInfo rows (tests/data/startinfo_formation_670.json): step-global `05 64000000` (100 ms
  from sysSet, the file's 250 ignored); step 2 prt_curr_abs 11000.0 (file wins over CurrAbsDefault);
  all 16 step rows equal btsmon's encoding byte for byte. Q8 and Q9 answered (F-START-8, F-STEP-7).
- btsmon start: **mis-addressed.** The user's new allowlist entry `"35-1-1"` carried
  `"unit": 4, "chl": 8` (copied from the 35-4-8 line). The guards (allowlist, idle, voltage window)
  read the live data of the name 35-1-1 and passed; the packets used the entry's fields, so the map
  packet (0x0076) went to dev 35 unit 4, map entry unit 4 / chl 8 / real chl 31, i.e. 35-4-8,
  which was running test 685. The server answered 0x8076 result=1; btsmon stopped at that stage:
  no step, start or confirm packet was sent (start_sent false). 35-4-8 checked read-only right after:
  still running test 685, step 2 CC_Chg 5.35 mA, protect 0, no new events.

- Test 671 (btsmon): map, barcode, remark, step, step_global (`05 64000000`), global_prt, start,
  confirm all result 0; server returned test 671 for 1-1. Step 1 entered, then 0x275 after 0.1 s
  (same as the GUI's test 670; the MCP "NOT CONFIRMED" only means the state was protect/beep, not
  running, by the time it looked). StartInfo rows of 671 equal those of the GUI's 670 byte for byte
  except step 2's prt_curr_abs (12000.0 vs the check copy's 11000.0), i.e. btsmon starts the Lot2
  formation schedule exactly as BTS does. All running channels unaffected afterwards.

## New facts
- F-START-9 Observed: BtsServer refuses a channel map (0x0076) for a channel that is running, with
  0x8076 result=1, and the running test carries on undisturbed.

## Problems
- btsmon trusted an allowlist entry's name for its checks and its fields for addressing. Fixed:
  `control.resolve_channel` refuses an entry whose dev_id-unit-chl differs from its name (or lacks
  them); used by Controller.check, start.check_start and tools/start_test.py. Tests added.
- The running MCP server had loaded the old control.py; it must be restarted for the fix to apply.
- Clearing test 671 through btsmon was refused: the channel was in `beep` (alarm after 0x275) and
  btsmon only cleared from stopped/protect/pause, while the GUI also allows beep
  (WorkType.AllowClearFlag, WorkType.cs:261). The user cleared it from the GUI (0xE4 at device time
  21:27:00); btsmon now allows clear from beep too (commit e4de996). First btsmon clear from beep
  still to be observed.

## Questions
- None new. The allowlist entry for 35-1-1 must be corrected by the user (unit 1, chl 1).
