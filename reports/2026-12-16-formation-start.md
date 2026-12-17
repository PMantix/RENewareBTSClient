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
2. 20:15:05, btsmon MCP prepare_start_test/execute (user OK) of the Remark-only copy on "35-1-1".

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

## New facts
- F-START-9 Observed: BtsServer refuses a channel map (0x0076) for a channel that is running, with
  0x8076 result=1, and the running test carries on undisturbed.

## Problems
- btsmon trusted an allowlist entry's name for its checks and its fields for addressing. Fixed:
  `control.resolve_channel` refuses an entry whose dev_id-unit-chl differs from its name (or lacks
  them); used by Controller.check, start.check_start and tools/start_test.py. Tests added.
- The running MCP server had loaded the old control.py; it must be restarted for the fix to apply.

## Questions
- None new. The allowlist entry for 35-1-1 must be corrected by the user (unit 1, chl 1).
