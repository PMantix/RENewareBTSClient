"""Print one line whenever a watched channel changes step, cycle or state (read-only).

Reads the server's NDC files through btsmon.monitor (safe_read, poll >= 30 s). Meant as a
Monitor event stream: quiet while nothing changes, one line per transition, plus a line
for any terminal state (finished / stopped / protect / cleared / unknown) or read error.

    python tools/watch_steps.py 35-4-1 35-4-2 ... [--poll 60]
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

from btsmon import monitor


def key(s):
    sn = s.snapshot or {}
    return (s.test_id, s.state, sn.get("cycle"), sn.get("step_no"))


def line(s, prev):
    sn = s.snapshot or {}
    was = f" (was step {prev[3]})" if prev else ""
    if prev and prev[0] != s.test_id:
        was += f" NEWTEST (was test {prev[0]})"
    reason = f" reason={s.reason}" if s.reason else ""
    err = f" ERROR {s.error}" if s.error else ""
    return (f"{datetime.now():%H:%M:%S} {s.channel} test {s.test_id} {s.state}{reason} "
            f"cyc {sn.get('cycle')} step {sn.get('step_no')} {sn.get('step_type')}{was} "
            f"V={sn.get('voltage_v')} I={sn.get('current_ma')}mA "
            f"chg={sn.get('charge_mah')} dchg={sn.get('discharge_mah')}{err}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("channels", nargs="+")
    ap.add_argument("--poll", type=float, default=60)
    ap.add_argument("--no-initial", action="store_true",
                    help="do not print the first scan (re-arming); later changes, errors and terminal states still print")
    ap.add_argument("--state", help="JSON file with the last seen state per channel; compared on start "
                                    "(so a change while the watcher was down is still reported) and updated on change")
    a = ap.parse_args(argv)
    poll = max(a.poll, monitor.MIN_POLL_S)
    want = set(a.channels)
    last: dict = {}
    if a.state and os.path.exists(a.state):
        try:
            last = {k: tuple(v) if isinstance(v, list) else v for k, v in json.load(open(a.state)).items()}
        except (OSError, ValueError):
            last = {}
    first = a.no_initial and not last
    while True:
        try:
            newest = {}
            for s in monitor.scan(days=2):
                if s.channel in want and (s.channel not in newest or s.started > newest[s.channel].started):
                    newest[s.channel] = s
            for ch in sorted(want):
                s = newest.get(ch)
                if s is None:
                    if last.get(ch) != "missing":
                        print(f"{datetime.now():%H:%M:%S} {ch} no test files found", flush=True)
                        last[ch] = "missing"
                    continue
                k = key(s)
                if last.get(ch) != k or s.error:
                    if not first or s.error or s.state != "running":
                        print(line(s, last.get(ch) if isinstance(last.get(ch), tuple) else None), flush=True)
                    last[ch] = k
            first = False
            if a.state:
                try:
                    json.dump(last, open(a.state, "w"))
                except OSError as e:
                    print(f"{datetime.now():%H:%M:%S} cannot save state: {e}", flush=True)
        except Exception as e:                       # keep watching; report the failure
            print(f"{datetime.now():%H:%M:%S} watcher error {type(e).__name__}: {e}", flush=True)
        time.sleep(poll)


if __name__ == "__main__":
    sys.exit(main())
