"""Step conditions ("If" rows) for BTS83 starts: the expression / SET subset used by this
PC's schedules, ported from the decompiled client.

Sources (vendor/decompiled):
  XmlStep.LoadCnd (Common/common/XmlStep.cs:1433)          XML <Limit><Other><CndN .../>
  ConditionStep.EncodeF (ConditionStep.cs:2021)            33-byte slot in the step record
  StepItem.EncodeConditionF (StepItem.cs:3460)             > 5 conditions -> a CndFileEx
  CmdStart80.SetCndFile / SetExpressionFile /              GUID files sent after StepGlobal
    SetSingleGuidFile, CmdStart82.SetGuidFileHead
  ExpressionStepFile.Encode (ExpressionStepFile.cs)        ftCndFile body
  ExpressionFile.Complit -> CaiLang.dll CompressCaiLang    CndFileBuild body (compiled)
  PacketSendZwjFile (NetworkBase/BTSCS)                    cmdEx 0x00C1, reply 0x80C1

Supported (anything else raises UnsupportedCondition):
  type 22 expression: "IF <expr> <cmp> <value> GOTO <step | next | none>", Function 0
  type 23 set, GLobleType 2 (Expression): "SET <user var> = <expr>", Function 0
Expressions are compiled with Neware's own CaiLang.dll through our x64 host
(tools/cailang/CaiLangHost.cs -> vendor/cailang/), never re-implemented.
"""
from __future__ import annotations

import os
import struct
import subprocess
import uuid
import zlib
from dataclasses import dataclass, field
from datetime import date

T_EXPRESSION, T_SET, T_FILE = 22, 23, 24
SET_GLOBAL, SET_EXPRESSION = 1, 2
JUMP_NEXT = 65526                    # ConditionStep.jumpType.nextStep
JUMP_MAX_STEP = 60672                # jumpType.maxStepID: real step numbers are below
CMP_OPS = {1: "==", 2: "!=", 3: ">", 4: ">=", 5: "<", 6: "<="}   # CompareBase.compareType
COND_LEN = 33
MAX_IN_STEP = 5                      # more -> one conditionFile slot + a CndFileEx

# PacketSendZwjFile.FileType / CmdType
FT_BUILD, FT_EX, FT_TEXT = 1, 2, 200
CT_DATA, CT_END = 1, 2
CMD_ZWJ_FILE = 0x00C1
USER_LAST = 100                      # user1..user30 = 71..100; later ids are not contiguous

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAILANG_HOST = os.path.join(REPO, "vendor", "cailang", "CaiLangHost.exe")


class UnsupportedCondition(ValueError):
    pass


def user_name(vid: int) -> str:
    """Expression.ValueType user1 = 71 ... (Expression.cs)."""
    return f"User{vid - 70}" if 71 <= vid <= USER_LAST else f"var{vid}"


@dataclass
class Condition:
    type: int
    cmp: int
    jump: int
    value: float
    expression: str
    name: str = ""
    user_id: int = 0                  # GlobleUserID (SET target), Expression.ValueType
    globle_type: int = 0
    function: int = 0
    guid: bytes = b""                 # set when the plan is built (EncodeConditionF: new GUID)

    def describe(self) -> str:
        if self.type == T_SET:
            return f"SET {user_name(self.user_id)} = {self.expression}"
        tgt = "next" if self.jump == JUMP_NEXT else (f"step {self.jump}" if self.jump else "-")
        val = f"{self.value:g}"
        return f"IF {self.expression} {CMP_OPS.get(self.cmp, self.cmp)} {val} GOTO {tgt}"


def from_xml(el, where: str) -> Condition:
    """XmlStep.LoadCnd for one <CndN> element, restricted to the supported subset."""
    a = el.attrib
    try:
        typ = int(a.get("type", "0"))
        func = int(a.get("Function", "0"))
        cmp_ = int(a.get("CmpType", "0"))
        jump = int(a.get("Jump_Line", "0"))
        value = float(a.get("Value", "0") or 0)
        user = int(a.get("GlobleUserID", "0"))
        gtype = int(a.get("GLobleType", "0"))
    except ValueError as e:
        raise UnsupportedCondition(f"{where}: bad attribute ({e})")
    expr = a.get("Expression", "")
    known = {"type", "Function", "CmpType", "Jump_Line", "Value", "TimeGoto", "ExpressionName",
             "Expression", "ThrowParam", "GlobleUserID", "GLobleType", "GlobalVar", "Aux"}
    extra = set(a) - known
    if extra or len(el):
        raise UnsupportedCondition(f"{where}: attributes/children {sorted(extra) or [c.tag for c in el]} not supported")
    if func != 0:
        raise UnsupportedCondition(f"{where}: Function {func} not supported")
    if a.get("TimeGoto", "0") not in ("0", ""):
        raise UnsupportedCondition(f"{where}: TimeGoto not supported")
    if not expr.strip():
        raise UnsupportedCondition(f"{where}: empty expression")
    if not (expr + a.get("ExpressionName", "")).isascii():
        raise UnsupportedCondition(f"{where}: non-ASCII expression/name not supported")
    if typ == T_EXPRESSION:
        if cmp_ not in CMP_OPS:
            raise UnsupportedCondition(f"{where}: CmpType {cmp_} not supported")
        if not (jump == 0 or jump == JUMP_NEXT or 0 < jump < JUMP_MAX_STEP):
            raise UnsupportedCondition(f"{where}: Jump_Line {jump} (finish/protect/stop/... targets) not supported")
    elif typ == T_SET:
        if gtype != SET_EXPRESSION:
            raise UnsupportedCondition(f"{where}: SET with GLobleType {gtype} not supported")
    else:
        raise UnsupportedCondition(f"{where}: condition type {typ} not supported")
    return Condition(typ, cmp_, jump, value, expr, a.get("ExpressionName", ""), user, gtype, func)


# ---- 33-byte slot (ConditionStep.EncodeF) ----------------------------------------------
def encode_slot(c: Condition, step_index: int) -> bytes:
    if len(c.guid) != 16:
        raise ValueError("condition GUID not assigned")
    if c.type == T_SET:
        b = bytes([T_SET]) + struct.pack("<IB", c.user_id, c.globle_type) + c.guid + struct.pack("<h", c.function)
        return b.ljust(COND_LEN, b"\0")
    jump = step_index + 1 if c.jump == JUMP_NEXT else c.jump
    b = bytes([c.type]) + c.guid + struct.pack("<HHBBH", c.function, 0, 0, c.cmp, jump)
    if c.type == T_EXPRESSION:
        b += struct.pack("<d", c.value)
    else:                                   # conditionFile: BTS.ToInt64(Value)
        b += struct.pack("<q", int(c.value))
    assert len(b) == COND_LEN
    return b


def file_slot(guid: bytes) -> bytes:
    """The conditionFile slot standing in for > 5 conditions (fresh ConditionStep:
    CompareType default greaterOrEqual, JumpLine 0, Value 0)."""
    return bytes([T_FILE]) + guid + struct.pack("<HHBBHq", 0, 0, 0, 4, 0, 0)


# ---- expression compilation (CaiLang.dll) ---------------------------------------------
def compile_expressions(exprs: list[str], host: str = CAILANG_HOST) -> dict[str, bytes]:
    """Compile with Neware's CaiLang.dll via our x64 host. Returns {expr: code}; raises on
    any compile error (the GUI refuses the start then too)."""
    uniq = list(dict.fromkeys(exprs))
    if not uniq:
        return {}
    if not os.path.exists(host):
        raise UnsupportedCondition(f"expression compiler host missing: {host} (run tools/setup_vendor.sh)")
    for e in uniq:
        if "\n" in e or "\r" in e:
            raise UnsupportedCondition(f"multi-line expression not supported: {e!r}")
    inp = "\r\n".join(uniq).encode("mbcs") + b"\r\n"
    r = subprocess.run([host], input=inp, capture_output=True, timeout=60,
                       cwd=os.path.dirname(host))
    lines = r.stdout.decode("mbcs", "replace").splitlines()
    if r.returncode != 0 or len(lines) != len(uniq):
        raise UnsupportedCondition(f"expression compiler failed (rc {r.returncode}): {r.stderr.decode('mbcs', 'replace')[:300]}")
    out = {}
    for e, line in zip(uniq, lines):
        if not line.startswith("OK "):
            raise UnsupportedCondition(f"expression {e!r} does not compile: {line}")
        out[e] = bytes.fromhex(line[3:])
    return out


def expression_text_file(c: Condition, today: date | None = None) -> bytes:
    """ExpressionStepFile.Encode: st_Expression_HeadInfo (Pack=1, 692 bytes) + name + expr,
    both Encoding.Default (ANSI)."""
    name = c.name.encode("mbcs")
    expr = c.expression.encode("mbcs")
    head_len = 2 + 8 + 8 + 8 + 666
    d = (today or date.today()).strftime("%Y%m%d").encode()
    head = struct.pack("<H8sIIII", 1, d, head_len, len(name), head_len + len(name), len(expr))
    return head + b"\0" * 666 + name + expr


# ---- GUID file packets (CmdStart80.SetSingleGuidFile + CmdStart82.SetGuidFileHead) -----
def guid_file_head(file_type: int, unit: int, mask: int) -> bytes:
    return (bytes([1, file_type, 1, unit]) + struct.pack("<I", mask)).ljust(200, b"\0")


def guid_file_bodies(file_type: int, guid: bytes, value: bytes, unit: int, mask: int) -> list[tuple[int, int, bytes]]:
    """Three packets per file: (cmd_type, index, data) = (Data,1,head) (Data,2,value)
    (End,2,crc32(value))."""
    crc = struct.pack("<I", zlib.crc32(value) & 0xFFFFFFFF)
    return [(CT_DATA, 1, guid_file_head(file_type, unit, mask)), (CT_DATA, 2, value), (CT_END, 2, crc)]


def zwj_file_body(dev_type: int, guid: bytes, file_type: int, cmd_type: int, index: int, data: bytes) -> bytes:
    """PacketSendZwjFile.Encode after the PacketSendEx head: devType u8 | guid[16] |
    fileType u8 | cmdType u8 | u32 len | u32 index | data."""
    return bytes([dev_type]) + guid + bytes([file_type, cmd_type]) + struct.pack("<II", len(data), index) + data


@dataclass
class GuidFile:
    file_type: int
    guid: bytes
    value: bytes
    step_index: int
    what: str


@dataclass
class ConditionPlan:
    files: list[GuidFile] = field(default_factory=list)
    count: int = 0


def attach(records, new_guid=None, compiled: dict | None = None, today: date | None = None) -> ConditionPlan:
    """Assign GUIDs, fill each record's condition1..5 slots (StepItem.EncodeConditionF) and
    build the GUID files in the order CmdStart80 sends them: all CndFileEx (SetCndFile),
    then CndFileBuild + ftCndFile per expression/SET condition (SetExpressionFile)."""
    new_guid = new_guid or (lambda: uuid.uuid4().bytes_le)
    plan = ConditionPlan()
    exprs = [c.expression for r in records for c in r.conditions]
    compiled = compiled if compiled is not None else compile_expressions(exprs)
    ex_files: list[GuidFile] = []
    for r in records:
        conds = r.conditions
        if not conds:
            continue
        for c in conds:
            c.guid = new_guid()
        plan.count += len(conds)
        if len(conds) > MAX_IN_STEP:
            fguid = new_guid()
            buf = b"".join(encode_slot(c, r.step_index) for c in conds)
            ex_files.append(GuidFile(FT_EX, fguid, buf, r.step_index, f"step {r.step_index}: {len(conds)} conditions"))
            r.fields["condition1"] = file_slot(fguid)
        else:
            for i, c in enumerate(conds, start=1):
                r.fields[f"condition{i}"] = encode_slot(c, r.step_index)
    plan.files += ex_files
    for r in records:
        for c in r.conditions:
            plan.files.append(GuidFile(FT_BUILD, c.guid, compiled[c.expression], r.step_index, c.expression))
            plan.files.append(GuidFile(FT_TEXT, c.guid, expression_text_file(c, today), r.step_index, c.expression))
    return plan
