"""Offline tests for btsmon.start: packet layouts (from the decompiled CmdStart76..83), the
step-global record vs the server's StartInfo log, and the full transaction against a fake
BtsServer on localhost (never the real one)."""
import os
import socket
import struct
import threading
import zlib
from datetime import datetime

import pytest

from btsmon import protocol as P
from btsmon import start as T
from btsmon import steps as S

DATA = os.path.join(os.path.dirname(__file__), "data")
CH = {"dev_type": 25, "dev_id": 62, "unit": 1, "chl": 1}
DEV62 = {"zwj_func": [255, 255, 127],                       # observed device info, 2026-11-14
         "chl_ranges": {"1-1": {"chg_range_ma": 50.0, "ranges_ma": [1.0, 25.0, 50.0], "parallel": False}},
         "chl_map": {"1-1": {"real_chl": None, "aux_id": None}}}
SYSSET = {"StartModee": "0", "PrtWhenSingleStartt": "0", "IsSplitCCCV": "False", "IsCCCVRange": "True",
          "CurrAbsDefault": "100", "IsCVContinueCutoffDelay": "True", "CVContinueCutoffDelay": "100",
          "IsCCCVCurr0NotProtect": "False", "CapRetentionRateCycle": "5"}
SYSGLOBAL = {"ZeroRecord": "0", "PrtWhenPanErr": "0", "IsRevDataAddTime": "False", "IsCCDelaySampling": "False"}
GUID = bytes.fromhex("A6C4A6E710416B40B17F82478518DE26")
NOW = datetime(2026, 11, 13, 21, 30, 45)


def plan():
    return T.build_plan(os.path.join(DATA, "test_rest.xml"), CH, DEV62, SYSSET, SYSGLOBAL, NOW, GUID)


def _proto(pkt: bytes) -> dict:
    n = struct.unpack_from("<I", pkt, 15)[0]
    out: dict = {}
    for k, _, v in P.pb_fields(pkt[19:19 + n]):
        out.setdefault(k, []).append(v)
    return out


def test_stage_order_matches_gui_log():
    assert [s.name for s in plan().stages] == ["map", "barcode", "remark", "step", "step_global",
                                               "global_prt", "start"]


def test_map_packet():
    body = bytes([0xFE, 0x76, 0x00, 25]) + GUID + bytes([1, 0, 1, 1, 0, 0])   # 1 map: 1-1-0-0 (GUI log)
    assert plan().stages[0].packet == P.frame(body, 62, 1)
    assert plan().stages[0].packet[:12].hex(" ") == "ff ff ff ff ff ff ff ff 3e 01 28 00"


def test_barcode_and_start_contents():
    p = plan()
    bc = p.stages[1].packet
    assert bc[9] == 0 and bc[12:15] == bytes([0xFE, 0xD6, 0x00]) and bc[15:17] == bytes([25, 0])
    n = struct.unpack_from("<I", bc, 21)[0]
    f = {k: v for k, _, v in P.pb_fields(bc[25:25 + n])}
    assert f[1] == 25 and f[2] == 62 and f[4] == GUID and f[5] == 0 and 3 not in f
    assert f[6] == b"test_rest.xml" and f[7] == b"2026-11-13 21-30-45" and f[8] == b"" and f[10] == 0
    st = _proto(p.stages[-1].packet)
    assert st[5] == [GUID] and st[6] == [1] and st[8] == [b""] and st[9] == [b"2026-11-13 21-30-45"]
    assert st[11] == [b"2026-11-13 21-30-45"] and struct.unpack("<d", st[7][0])[0] == 0.0


def test_step_packet_carries_the_logged_records():
    p = plan()
    f = _proto(p.stages[3].packet)
    buf = f[9][0]
    assert f[5] == [3] and f[6] == [len(buf)] and f[7] == [1] and f[8] == [2] and f[10] == [GUID]
    pos, recs = 0, []
    while pos < len(buf):
        r, pos = S.decode_record(buf, pos)
        recs.append(r)
    assert [S.logged_form(r) for r in recs] == [S.logged_form(r) for r in p.records]


def test_step_global_matches_logged_254_record():
    buf = T.step_global_buf(100, None)
    body, crc = buf[:-4], struct.unpack("<I", buf[-4:])[0]
    maps = "".join(f"{x:08X}" for x in struct.unpack("<3I", body[:12]))
    assert (maps, body[12:].hex()) == ("800000008000000000000010", "0564000000")   # StartInfo rows
    assert crc == zlib.crc32(body)


def test_global_prt_by_capability():
    b = T.global_prt_buf(SYSGLOBAL, DEV62["zwj_func"])
    assert b[:5] == struct.pack("<IB", 0x400, 0) and struct.unpack("<I", b[5:])[0] == zlib.crc32(b[:5])
    assert T.global_prt_buf(SYSGLOBAL, [])[:4] == b"\0\0\0\0"
    with pytest.raises(ValueError):
        T.global_prt_buf(dict(SYSGLOBAL, FireTempH="60"), DEV62["zwj_func"])


def test_step_chunking():
    recs = [S.encode_record(S.StepRecord(4, {"limit_time": 1000, "remark": "x"}, i, i)) for i in range(1, 80)]
    pk = T.pkts_step(25, 62, 1, GUID, 1, recs)
    fs = [_proto(x) for x in pk]
    assert len(pk) > 1 and all(len(f[9][0]) <= T.STEP_CHUNK for f in fs)
    assert [f[7][0] for f in fs] == list(range(1, len(pk) + 1))
    assert [f[8][0] for f in fs] == [1] * (len(pk) - 1) + [2]
    assert b"".join(f[9][0] for f in fs) == b"".join(recs) and {f[6][0] for f in fs} == {len(b"".join(recs))}


def test_build_plan_refusals():
    with pytest.raises(ValueError, match="Ver16"):
        T.build_plan(os.path.join(DATA, "test_rest.xml"), CH, dict(DEV62, zwj_func=[255]), SYSSET, SYSGLOBAL)
    with pytest.raises(ValueError, match="aux"):
        T.build_plan(os.path.join(DATA, "test_rest.xml"), CH,
                     dict(DEV62, chl_map={"1-1": {"real_chl": 0, "aux_id": 3}}), SYSSET, SYSGLOBAL)


# ---- transaction against a fake server -------------------------------------------------
def _reply(cmd_ex, result=0, tests=(), guid=GUID):
    req = cmd_ex & 0x7FFF
    if req == T.CMD_MAP:
        body = bytes([25]) + guid
    elif req == T.CMD_BARCODE:
        pr = T.pb_int(1, 25) + T.pb_int(2, 62) + T.pb_int(4, result) + T.pb_bytes(5, GUID)
        body = bytes([25, 0]) + struct.pack("<II", 0, len(pr)) + pr
    elif req == T.CMD_GUID_FILE:              # PacketSendZwjFileResp: devType | cmdType
        body = bytes([25, 1])
    elif req == 0x000A:
        body = bytes([25]) + struct.pack("<Q", 1)
    else:
        pr = T.pb_int(1, 25) + T.pb_int(2, 62) + T.pb_int(3, 1) + T.pb_int(4, result)
        for u, c, t in tests:
            pr += T.pb_bytes(5, T.pb_int(1, u) + T.pb_int(2, c) + T.pb_int(3, t))
        body = struct.pack("<I", len(pr)) + pr
    return P.frame(bytes([0xFE, result]) + struct.pack("<H", cmd_ex) + body, 62, 1)


def _fake_server(received, start_result=0):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run():
        c, _ = srv.accept()
        c.settimeout(5)
        buf = bytearray()
        try:
            while True:
                d = c.recv(65536)
                if not d:
                    break
                buf += d
                for f in P.split_frames(buf):
                    received.append(f)
                    if f[12] == 0x00:
                        c.sendall(P.frame(bytes([0x80, 0x00])))
                        continue
                    cmd = struct.unpack_from("<H", f, 13)[0]
                    c.sendall(P.frame(bytes([0xFE, 0x00]) + struct.pack("<H", 0x80E4) + b"\0" * 8, 62, 1))  # a push
                    if cmd == T.CMD_START:
                        c.sendall(_reply(cmd | 0x8000, start_result, [(1, 1, 142)] if start_result == 0 else []))
                    elif cmd == T.CMD_MAP:
                        c.sendall(_reply(cmd | 0x8000, guid=f[16:32]))    # echo the request's guid
                    else:
                        c.sendall(_reply(cmd | 0x8000))
        except OSError:
            pass
        finally:
            c.close()
            srv.close()

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


def test_full_start_against_fake_server():
    received = []
    p = plan()
    r = T.run_plan(p, port=_fake_server(received), out=lambda s: None)
    assert r.ok and r.tests == [(1, 1, 142)] and not r.stop_sent
    sent = [struct.unpack_from("<H", f, 13)[0] for f in received[1:]]
    assert sent == [0x76, 0xD6, 0xC6, 0xD1, 0xF0, 0xD7, 0xEB, 0xE3]
    conf = _proto(received[-1])
    assert conf[5] == [GUID] and {k: v for k, _, v in P.pb_fields(conf[4][0])} == {1: 1, 2: 1, 3: 142}


def test_failed_start_reply_sends_safety_pause():
    received = []
    r = T.run_plan(plan(), port=_fake_server(received, start_result=3), out=lambda s: None)
    assert not r.ok and r.failed_stage == "start" and r.start_sent and r.stop_sent
    assert received[-1][12:15] == bytes([0xFE, 0x0A, 0x00])


# ---- Controller start (MCP prepare/execute) --------------------------------------------
import json  # noqa: E402

from btsmon import control as C  # noqa: E402
from btsmon import gui_defaults as G  # noqa: E402


class StartFeed:
    def __init__(self, state="idle"):
        self.ch = {"work_state": state, "work_type": 0, "step_no": 0, "step_time_s": 0.0,
                   "voltage_v": 0.445, "current_ma": 0.0, "test_id": 141}

    def channel(self, name):
        return dict(self.ch, live=True, age_s=0.1) if name == "62-1-1" else None

    def snapshot(self):
        return {"devices": {62: dict(DEV62, voltage_range_v=5.0)}}


@pytest.fixture
def ctl_env(tmp_path, monkeypatch):
    p = tmp_path / "allow.json"
    p.write_text(json.dumps({"channels": {"62-1-1": dict(CH, load="none")}}))
    monkeypatch.setattr(C, "load_allowlist", lambda path=str(p): json.loads(p.read_text())["channels"])
    monkeypatch.setattr(G, "load_sysset", lambda path=None: SYSSET)
    monkeypatch.setattr(T, "load_sysglobal", lambda path=None: SYSGLOBAL)
    xml = tmp_path / "test_rest.xml"
    xml.write_bytes(open(os.path.join(DATA, "test_rest.xml"), "rb").read())
    return tmp_path, xml


def test_prepare_start_summary_and_refusals(ctl_env):
    tmp, xml = ctl_env
    ctl = C.Controller(StartFeed(), port=1, log_dir=str(tmp))
    p = ctl.prepare_start("62-1-1", str(xml))
    assert p["steps"][0].startswith("1: rest: t 36000 s") and p["steps"][-1] == "3: end"
    assert p["packets"][-2:] == ["start", "confirm"]
    with pytest.raises(C.ControlRefused, match="allowlist"):
        ctl.prepare_start("35-1-1", str(xml))
    with pytest.raises(C.ControlRefused, match="idle"):
        C.Controller(StartFeed("running"), port=1).prepare_start("62-1-1", str(xml))
    hot = tmp / "hot.xml"
    hot.write_text(xml.read_text().replace('<Time Value="36000000"', '<Curr Value="80" /><Time Value="36000000"'))
    with pytest.raises(C.ControlRefused, match="exceeds the channel range|not supported"):
        ctl.prepare_start("62-1-1", str(hot))


def test_execute_start_token_against_fake_server(ctl_env):
    tmp, xml = ctl_env
    feed = StartFeed()
    received = []
    ctl = C.Controller(feed, port=_fake_server(received), log_dir=str(tmp))
    tok = ctl.prepare_start("62-1-1", str(xml))["token"]
    threading.Timer(1.0, lambda: feed.ch.update(work_state="running", step_no=1, test_id=142)).start()
    r = ctl.execute_token(tok)
    assert r.ok and r.response["tests"] == [(1, 1, 142)] and r.after["test_id"] == 142
    assert [struct.unpack_from("<H", f, 13)[0] for f in received[1:]][-2:] == [0xEB, 0xE3]
    assert list(tmp.glob("control_*_start_62-1-1.log"))
    with pytest.raises(C.ControlRefused, match="unknown or expired"):
        ctl.execute_token(tok)


def test_execute_start_refuses_changed_file(ctl_env):
    tmp, xml = ctl_env
    ctl = C.Controller(StartFeed(), port=1, log_dir=str(tmp))
    tok = ctl.prepare_start("62-1-1", str(xml))["token"]
    xml.write_bytes(xml.read_bytes() + b"\n")
    with pytest.raises(C.ControlRefused, match="changed since prepare"):
        ctl.execute_token(tok)


def test_start_expectations(ctl_env):
    tmp, xml = ctl_env
    ctl = C.Controller(StartFeed(), port=1, log_dir=str(tmp))
    p = ctl.prepare_start("62-1-1", str(xml), C.Expect("idle", 0.3, 0.6))     # no cell: floats ~0.445 V
    assert p["expected"]["voltage_v"] == [0.3, 0.6]
    with pytest.raises(C.ControlRefused, match="voltage is 0.445 V, expected 2.5..4.3 V"):
        ctl.prepare_start("62-1-1", str(xml), C.Expect("idle", 2.5, 4.3))     # "a cell was just loaded"
    with pytest.raises(C.ControlRefused, match="idle"):
        ctl.prepare_start("62-1-1", str(xml), C.Expect("running", 0.3, 0.6))


def test_scq_battery_mass_goes_into_barcode_and_start(tmp_path):
    """SCQ_F (base, here 1 g) is sent in ug in both packets (CmdStart76/83, RateType 105)."""
    src = open(os.path.join(DATA, "test_rest.xml"), encoding="utf-8").read()
    assert "<Head_Info>" in src
    p = tmp_path / "scq.xml"
    p.write_text(src.replace("<Head_Info>", '<Head_Info><SCQ Value="1000000" />'
                             '<SCQ_F Value="0.01" />', 1), encoding="utf-8")
    pl = T.build_plan(str(p), CH, DEV62, SYSSET, SYSGLOBAL, NOW, GUID)
    bc = pl.stages[1].packet
    n = struct.unpack_from("<I", bc, 21)[0]
    f = {k: v for k, _, v in P.pb_fields(bc[25:25 + n])}
    assert struct.unpack("<d", f[11])[0] == 0.01 / 1e-08
    st = _proto(pl.stages[-1].packet)
    assert struct.unpack("<d", st[7][0])[0] == 0.01 / 1e-08
    # steps are unchanged by SCQ
    assert [S.encode_record(r) for r in pl.records] == [S.encode_record(r) for r in plan().records]


def test_no_scq_sends_no_barcode_mass():
    bc = plan().stages[1].packet
    n = struct.unpack_from("<I", bc, 21)[0]
    assert 11 not in {k for k, _, _ in P.pb_fields(bc[25:25 + n])}


def _with_cv_delay(tmp_path, value: str) -> str:
    """test_rest.xml plus the Whole_Prt/CVContinueCutoffDelay element BTS writes when it
    saves a step file (same place as in the Lot2 formation files)."""
    src = open(os.path.join(DATA, "test_rest.xml"), encoding="utf-8").read()
    out = tmp_path / "test_rest_cvdelay.xml"
    out.write_text(src.replace("    <Whole_Prt>\n",
                               f'    <Whole_Prt>\n      <CVContinueCutoffDelay Value="{value}" />\n', 1),
                   encoding="utf-8")
    return str(out)


def _step_global_body(p) -> tuple:
    (sg,) = [s for s in p.stages if s.name == "step_global"]
    f = _proto(sg.packet)
    buf = [v for v in f.values() if isinstance(v[0], bytes) and len(v[0]) == 21][0][0]
    body, crc = buf[:-4], struct.unpack("<I", buf[-4:])[0]
    assert crc == zlib.crc32(body)
    return "".join(f"{x:08X}" for x in struct.unpack("<3I", body[:12])), body[12:].hex()


def test_file_cv_continue_cutoff_delay_equal_to_sysset(tmp_path):
    from btsmon import stepfile
    path = _with_cv_delay(tmp_path, "100")
    recs, info = stepfile.load(path)
    assert info["cv_continue_cutoff_delay"] == 100
    p = T.build_plan(path, CH, DEV62, SYSSET, SYSGLOBAL, NOW, GUID)
    # steps unchanged by the field; step-global record = the 22 logged GUI starts (F-START-1)
    assert [S.logged_form(r) for r in p.records] == [S.logged_form(r) for r in plan().records]
    assert _step_global_body(p) == ("800000008000000000000010", "0564000000")
    assert [s.packet for s in p.stages if s.name == "step_global"] == \
           [s.packet for s in plan().stages if s.name == "step_global"]


def test_file_cv_continue_cutoff_delay_mismatch_or_bad_refused(tmp_path):
    with pytest.raises(ValueError, match="CVContinueCutoffDelay=250 ms differs"):
        T.build_plan(_with_cv_delay(tmp_path, "250"), CH, DEV62, SYSSET, SYSGLOBAL, NOW, GUID)
    off = dict(SYSSET, IsCVContinueCutoffDelay="False")
    with pytest.raises(ValueError, match="differs"):
        T.build_plan(_with_cv_delay(tmp_path, "100"), CH, DEV62, off, SYSGLOBAL, NOW, GUID)
    from btsmon import stepfile
    with pytest.raises(stepfile.UnsupportedStepFile, match="not a u32"):
        stepfile.load(_with_cv_delay(tmp_path, "-1"))


def test_other_whole_prt_children_still_refused(tmp_path):
    from btsmon import stepfile
    src = open(os.path.join(DATA, "test_rest.xml"), encoding="utf-8").read()
    out = tmp_path / "x.xml"
    out.write_text(src.replace("    <Whole_Prt>\n", '    <Whole_Prt>\n      <CCCVCurr0NotProtect Value="1" />\n', 1),
                   encoding="utf-8")
    with pytest.raises(stepfile.UnsupportedStepFile, match="Whole_Prt/CCCVCurr0NotProtect"):
        stepfile.load(str(out))


DEV35 = {"zwj_func": [255, 255, 255, 0, 1],                 # observed device info (F-START-2)
         "chl_ranges": {"4-1": {"chg_range_ma": 12000.0, "ranges_ma": [1000.0, 6000.0, 12000.0], "parallel": False}},
         "chl_map": {"4-1": {"real_chl": None, "aux_id": None}}}
CH35 = {"dev_type": 25, "dev_id": 35, "unit": 4, "chl": 1}
SYSSET_ATL = dict(SYSSET, AllowAtlPrtInSingleStep="True")
FORMATION = os.path.join(DATA, "formation_lot2b2_k9.xml")   # unchanged copy of Formation_lot2b2_now_k-9_4-1.xml


def test_lot2_formation_plan_and_encoded_fields():
    p = T.build_plan(FORMATION, CH35, DEV35, SYSSET_ATL, SYSGLOBAL, NOW, GUID)
    assert [s.name for s in p.stages] == ["map", "barcode", "remark", "step", "step_global", "global_prt", "start"]
    assert len(p.records) == 16
    # Whole_Prt/CVContinueCutoffDelay=100 -> step-global map3 bit 4, u32 100 ms
    assert _step_global_body(p) == ("800000008000000000000010", "0564000000")
    # AdvancedPrt/<type>/Curr_Bias_Prt Abs -> map3 bit 6 (>=, float mA), round trip through the codec
    got = {}
    for r in p.records:
        d, _ = S.decode_record(S.encode_record(r), 0)
        if d.fields.get("prt_curr_abs") is not None:
            got[r.step_id] = d.fields["prt_curr_abs"]
    assert got == {2: 12000.0, 4: 12000.0, 6: 12000.0, 8: 12000.0, 10: 1000.0, 12: 12000.0, 14: 12000.0}


def test_lot2_formation_advancedprt_equals_gui_default_on_dev35(tmp_path):
    """On dev 35 the file's values are what CurrAbsDefault=100 % would give, so the steps
    are the same bytes whether BTS takes the file or the default."""
    import re
    stripped = tmp_path / "noadv.xml"
    stripped.write_text(re.sub(r"\s*<AdvancedPrt>.*?</AdvancedPrt>", "", open(FORMATION, encoding="utf-8").read(),
                               flags=re.S), encoding="utf-8")
    a = T.build_plan(FORMATION, CH35, DEV35, SYSSET_ATL, SYSGLOBAL, NOW, GUID)
    b = T.build_plan(str(stripped), CH35, DEV35, SYSSET_ATL, SYSGLOBAL, NOW, GUID)
    assert [S.encode_record(r) for r in a.records] == [S.encode_record(r) for r in b.records]


def test_lot2_formation_refusals(tmp_path):
    from btsmon import stepfile
    with pytest.raises(ValueError, match="AllowAtlPrtInSingleStep"):
        T.build_plan(FORMATION, CH35, DEV35, SYSSET, SYSGLOBAL, NOW, GUID)
    with pytest.raises(ValueError, match="exceeds the channel range"):       # 62-1-1: 50 mA max
        T.build_plan(FORMATION, CH, DEV62, SYSSET_ATL, SYSGLOBAL, NOW, GUID)
    src = open(FORMATION, encoding="utf-8").read()
    for old, new, msg in [('<Curr_Bias_Prt Abs="1000" />', '<Curr_Bias_Prt Abs="1000" Per="5" />', "Curr_Bias_Prt"),
                          ("<CCCV_Chg>", "<CC_Chg>", "CC_Chg not supported for step type 7"),
                          ('<Curr_Bias_Prt Abs="1000" />', '<Volt_Bias_Prt Abs="10" />', "Volt_Bias_Prt")]:
        f = tmp_path / "bad.xml"
        f.write_text(src.replace(old, new, 1).replace("</CCCV_Chg>", "</CC_Chg>" if new == "<CC_Chg>" else "</CCCV_Chg>", 1),
                     encoding="utf-8")
        with pytest.raises(stepfile.UnsupportedStepFile, match=msg):
            stepfile.load(str(f))


def test_gui_start_670_file_vs_settings_precedence():
    """GUI start of formation_k9_gui_check.xml (CVContinueCutoffDelay=250, step 2 Abs=11000)
    on 35-1-1, test 670 (F-START-8, F-STEP-7 Observed): the 16 logged step rows are our
    encoding byte for byte (per-step Abs wins over CurrAbsDefault), and the step-global row
    carries sysSet's 100 ms, not the file's 250."""
    import json
    from btsmon import gui_defaults, stepfile
    log = json.load(open(os.path.join(DATA, "startinfo_formation_670.json")))
    rows = {r["step_id"]: (r["bitmap"], r["data"]) for r in log["rows"]}
    recs, info = stepfile.load(os.path.join(DATA, "formation_k9_gui_check.xml"))
    gui_defaults.apply(recs, SYSSET_ATL, 12000.0, [1000.0, 6000.0, 12000.0], False)
    assert {r.step_id: S.logged_form(r) for r in recs} == {k: v for k, v in rows.items() if k != 65535}
    assert rows[2][1].endswith("0400E02B46")                  # 11000.0 from the file
    assert info["cv_continue_cutoff_delay"] == 250
    assert rows[65535] == ("800000008000000000000010", T.step_global_buf(100, None)[12:-4].hex().upper())
