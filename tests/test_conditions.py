"""Conditions (expression IF / SET) in step files: slots vs the server's StartInfo log for a
GUI start of the same file (test 679, 2026-11-17), GUID-file order vs the GUI log, packet
layouts from the decompiled CmdStart80/82 + PacketSendZwjFile, and the full transaction
against a fake server."""
import json
import os
import struct
import zlib
from datetime import date, datetime

import pytest

from btsmon import conditions as C
from btsmon import gui_defaults
from btsmon import protocol as P
from btsmon import start as T
from btsmon import stepfile
from btsmon import steps as S

DATA = os.path.join(os.path.dirname(__file__), "data")
LADDER = os.path.join(DATA, "ladder_k1.xml")
LOGGED = json.load(open(os.path.join(DATA, "startinfo_ladder_k1.json"), encoding="utf-8"))
SYSSET = {"StartModee": "0", "PrtWhenSingleStartt": "0", "IsSplitCCCV": "False", "IsCCCVRange": "True",
          "CurrAbsDefault": "100", "IsCVContinueCutoffDelay": "True", "CVContinueCutoffDelay": "100",
          "IsCCCVCurr0NotProtect": "False", "CapRetentionRateCycle": "5"}
SYSGLOBAL = {"ZeroRecord": "0", "PrtWhenPanErr": "0", "IsRevDataAddTime": "False", "IsCCDelaySampling": "False"}
DEV35 = {"zwj_func": [255, 255, 255, 0, 1], "voltage_range_v": 5.0,
         "chl_ranges": {"4-1": {"chg_range_ma": 12000.0, "ranges_ma": [1000.0, 6000.0, 12000.0], "parallel": False}},
         "chl_map": {"4-1": {"real_chl": 24, "aux_id": None}}}
CH = {"dev_type": 25, "dev_id": 35, "unit": 4, "chl": 1}
NOW = datetime(2026, 11, 17, 8, 35, 17)


class FakeCompiled(dict):
    def __missing__(self, k):
        return b"\x59" + k.encode()


def _guids():
    n = [0]

    def g():
        n[0] += 1
        return struct.pack("<I", n[0]) + bytes(12)
    return g


def _ladder_records(guid=None):
    recs, _ = stepfile.load(LADDER)
    gui_defaults.apply(recs, SYSSET, 12000.0, [1000.0, 6000.0, 12000.0], False)
    plan = C.attach(recs, guid or _guids(), FakeCompiled(), date(2026, 11, 17))
    return recs, plan


def _mask(d):
    d = dict(d)
    for k, v in d.items():
        if k.startswith("condition"):
            b = bytearray(v)
            if b[0] == C.T_SET:
                b[6:22] = bytes(16)
            else:
                b[1:17] = bytes(16)
            d[k] = bytes(b)
    return d


def test_ladder_records_match_gui_start_byte_for_byte():
    recs, _ = _ladder_records()
    logged = {r["step_id"]: r for r in LOGGED["rows"]}
    assert len(recs) == len(logged) == 177
    for r in recs:
        lg = logged[r.step_id]
        assert (r.step_index, r.step_type) == (lg["step_index"], lg["step_type"])
        want = _mask(S.decode_logged(lg["step_type"], lg["bitmap"], lg["data"]))
        assert _mask(S.decode_logged(r.step_type, *S.logged_form(r))) == want, r.step_id


def test_guid_files_follow_gui_order_and_guids_match_slots():
    recs, plan = _ladder_records()
    sent = LOGGED["guid_files"]                         # (guid, type, Data/End, index)
    kinds = {"CndFileEx": C.FT_EX, "CndFileBuild": C.FT_BUILD, "ftCndFile": C.FT_TEXT}
    assert [kinds[t] for _, t, ct, ix in sent if (ct, ix) == ("Data", "1")] == [f.file_type for f in plan.files]
    assert [(ct, ix) for _, _, ct, ix in sent] == [("Data", "1"), ("Data", "2"), ("End", "2")] * len(plan.files)
    # in the GUI's log the Ex file's GUID is the one in the conditionFile slot (step 125)
    lg = {r["step_id"]: r for r in LOGGED["rows"]}[125]
    slot = S.decode_logged(lg["step_type"], lg["bitmap"], lg["data"])["condition1"]
    assert slot[0] == C.T_FILE and slot[1:17].hex().upper() == sent[0][0]
    # ours: every slot GUID has its Build + Text file, in slot order
    ours = [f for f in plan.files if f.file_type == C.FT_EX]
    assert len(ours) == 1 and recs[124].fields["condition1"][1:17] == ours[0].guid
    builds = [f.guid for f in plan.files if f.file_type == C.FT_BUILD]
    assert builds == [f.guid for f in plan.files if f.file_type == C.FT_TEXT]
    assert builds == [c.guid for r in recs for c in r.conditions]
    assert plan.count == 211


def test_slot_layouts():
    g = bytes(range(16))
    e = C.Condition(C.T_EXPRESSION, 3, 175, 0.0, "LS_Current - 0.003", guid=g)
    assert C.encode_slot(e, 3) == bytes([22]) + g + bytes([0, 0, 0, 0, 0, 3]) + struct.pack("<H", 175) + bytes(8)
    nxt = C.Condition(C.T_EXPRESSION, 5, C.JUMP_NEXT, 1.5, "x", guid=g)
    b = C.encode_slot(nxt, 6)            # type | guid | func u16 | arrType u16 | arrCount u8 | cmp | jump u16 | f64
    assert b[22] == 5 and b[23:25] == struct.pack("<H", 7) and b[25:] == struct.pack("<d", 1.5)
    s = C.Condition(C.T_SET, 4, 0, 0.0, "0.0", user_id=77, globle_type=2, guid=g)
    assert C.encode_slot(s, 3) == (bytes([23]) + struct.pack("<IB", 77, 2) + g + bytes(2)).ljust(33, b"\0")
    assert C.file_slot(g) == bytes([24]) + g + bytes([0, 0, 0, 0, 0, 4, 0, 0]) + bytes(8)


def test_guid_file_packets():
    g = bytes(range(16))
    bodies = C.guid_file_bodies(C.FT_BUILD, g, b"\x01\x02\x03", 4, 1)
    head = bodies[0][2]
    assert len(head) == 200 and head[:8] == bytes([1, 1, 1, 4, 1, 0, 0, 0]) and not any(head[8:])
    assert bodies[1] == (C.CT_DATA, 2, b"\x01\x02\x03")
    assert bodies[2] == (C.CT_END, 2, struct.pack("<I", zlib.crc32(b"\x01\x02\x03")))
    body = C.zwj_file_body(25, g, C.FT_TEXT, C.CT_END, 2, b"abcd")
    assert body == bytes([25]) + g + bytes([200, 2]) + struct.pack("<II", 4, 2) + b"abcd"


def test_expression_text_file():
    c = C.Condition(C.T_EXPRESSION, 3, 0, 0.0, "Voltage - 2.65", name="DipCut")
    b = C.expression_text_file(c, date(2026, 11, 17))
    assert len(b) == 692 + 6 + 14
    assert struct.unpack_from("<H8sIIII", b) == (1, b"20261117", 692, 6, 698, 14)
    assert b[692:] == b"DipCutVoltage - 2.65"


def test_refusals(tmp_path):
    base = ('<root><config type="Step File" version="18"><Head_Info/><Step_Info Num="1">'
            '<Step1 Step_ID="1" Step_Type="4"><Limit><Main><Time Value="1000"/></Main>'
            '<Other CndCount="1"><Cnd1 type="{t}" Function="{f}" CmpType="3" Jump_Line="{j}" Value="0" '
            'TimeGoto="{tg}" ExpressionName="n" Expression="Voltage" GlobleUserID="77" GLobleType="{g}" /></Other>'
            '</Limit></Step1></Step_Info></config></root>')
    ok = dict(t=22, f=0, j=0, tg=0, g=1)
    p = tmp_path / "x.xml"
    p.write_text(base.format(**ok))
    recs, _ = stepfile.load(str(p))
    assert recs[0].conditions[0].describe() == "IF Voltage > 0 GOTO -"
    for bad, msg in ((dict(t=1), "type 1"), (dict(f=2), "Function"), (dict(j=65535), "Jump_Line"),
                     (dict(tg=1), "TimeGoto"), (dict(t=23, g=1), "GLobleType")):
        p.write_text(base.format(**{**ok, **bad}))
        with pytest.raises(stepfile.UnsupportedStepFile, match=msg):
            stepfile.load(str(p))


@pytest.mark.skipif(not os.path.exists(C.CAILANG_HOST), reason="vendor/cailang not built")
def test_cailang_host_compiles_and_rejects():
    out = C.compile_expressions(["User8 + 1", "LS_Current - 0.003", "User8 + 1"])
    assert set(out) == {"User8 + 1", "LS_Current - 0.003"} and all(out.values())
    assert C.compile_expressions(["User8 + 1"]) == {"User8 + 1": out["User8 + 1"]}   # deterministic
    with pytest.raises(C.UnsupportedCondition, match="does not compile"):
        C.compile_expressions(["User8 +* 1"])


def test_full_ladder_start_against_fake_server():
    from tests.test_start import _fake_server
    p = T.build_plan(LADDER, CH, DEV35, SYSSET, SYSGLOBAL, NOW, bytes(16), _guids(), FakeCompiled())
    assert p.info["conditions"] == 211 and p.info["guid_files"] == 423
    received = []
    r = T.run_plan(p, port=_fake_server(received), out=lambda s: None)
    assert r.ok
    sent = [struct.unpack_from("<H", f, 13)[0] for f in received[1:]]
    first = sent.index(0xC1)
    assert sent[:first] == [0x76, 0xD6, 0xC6] + [0xD1] * 7 + [0xF0]
    assert sent[first:first + 1269] == [0xC1] * 1269 and sent[first + 1269:] == [0xD7, 0xEB, 0xE3]
    desc = T.describe(p.records)
    assert "    IF LS_Current - 0.003 > 0 GOTO step 175" in desc and "    SET User7 = 0.0" in desc
