# Findings ledger

Tags: **Observed** = seen on this PC / on the wire / on hardware. **Inferred** = static RE.
Citations are relative to `vendor/decompiled/` unless a full path is given.

## Installation and architecture (2026-11-13)

- F-SYS-1 Observed: BTS Client 8.0.1.493 (`BTS.exe`, .NET Framework 4.5.2, x64) and
  BTS Server 8.0.1.437 (service `BtsServer`, `BtsServerNT.exe`, native C++, `.pdb` shipped)
  plus bundled MySQL (service `MySQL`, port 3306, datadir `BTSServer80\Data\`).
- F-SYS-2 Observed: `BtsServerNT` listens on TCP 8001 (all interfaces) and UDP 8002.
  Two cyclers are connected *into* the server: 192.168.1.35 -> 192.168.1.250:8001 and
  192.168.0.2 -> 192.168.0.250:8001. `BTS.exe` holds two connections to 127.0.0.1:8001.
  Both processes hold several MySQL connections.
- F-SYS-3 Observed: almost all client assemblies are .NET (MSIL) and decompile cleanly
  with ILSpy 7.2 (ilspycmd on .NET 6 runtime). Server `BtsServer.dll`, `Btsapi.dll`,
  `Network.dll` are native.
- F-SYS-4 Observed: client user config in `C:\Users\user\Documents\NEWARE\BTSClient\`
  (`BTS.ini`, `BTSAuto.ini`, `SysConfigParam.iconf` ...). `SysConfigParam.iconf` has
  `PortTCP=0`, `PortUDP=0`.
- F-SYS-6 Observed (user + NdcFile names, 2026-11-13): hardware is BT-4008 and CT-4008
  cyclers behind two middle machines (192.168.1.35, 192.168.0.2). All recent data files
  carry dev_uid 250035 or 250062, i.e. **devType 25 = BTS83**, devIDs 35 and 62
  (dev_uid = devType*10000 + devID, `Common/common/DevType.cs`). DevID 35 = 192.168.1.35, DevID 62 = 192.168.0.2 (F-CS-9).
  Consequence: we use the **legacy-proto path (BTS82-84)**: RT data 0x80D4 with RTData83
  (float volt/curr), GetDeviceInfo via Plus 0x0201 (DevInfo83), Jump 0x00EC
  (ProtocJump83), Start via CmdStart83 (0x00D1 step chunks of <=3500 B with
  `Step.EncodeBts80`/`StepItem.EncodeF`, then 0x00EB ProtocStart83). See
  `docs/protocol-clientserver.md` §3-4.
- F-SYS-5 Observed: the GUI refers to channels like `CHANNEL-127.0.0.1-25-35-4-8-671`
  (`BTSAuto.ini` DaCookie). Inferred: server IP, devType 25, devID 35, unit 4, channel 8,
  test id 671. NDC file names use the same `<devuid>_<unit>_<chl>_<testid>` order.

## Data at rest (passive monitoring candidates)

- F-DATA-1 Observed: BtsServer writes live test data to
  `C:\Program Files (x86)\NEWARE\BTSServer80\NdcFile\<yyyymmdd>\<yyyymmdd>_<hhmmss>_<dev>_<unit>_<chl>_<testid>.ndc`
  plus `_step.ndc` and `_runInfo.ndc`, updated during the run (files for tests started
  2026-11-11 had mtime 2026-11-13 10:20). ~21k files, 3.7 GB total.
- F-DATA-2 Inferred: the client reads these with native `NdcReader.dll` (classes
  `CNdcFileV11..V13+`) and C# wrappers `Common/Common.Ndc/NdcFile.cs`,
  `Common/Common.Nda/NdaFile.cs`. The `.ndc` format is the same as inside `.ndax`
  exports, which the open-source Python package `NewareNDA` parses. Lead for a
  zero-command monitor: read `.ndc` files with shared read access.
- F-DATA-3 Inferred: MySQL (`MySqlHelper.cs:171`, user/password from BTS config) holds test
  metadata, e.g. `h_test` (incl. `ndc_path`), `test_note`, `bts902_testinfo_h_*`,
  step tables. Live point data is not obviously in MySQL.

- F-DATA-4 Observed (2026-11-13): live NDC files are **version 11**. Per test:
  `<stem>.ndc` (filetype 1, V/I per point: `<ff` V*1e4 and mA, pages of 4096 B with 132 B
  page header), `_runInfo.ndc` (18: step time, capacity mAs, energy, dt, epoch timestamp,
  step, index; sparse, ~every 7th point), `_step.ndc` (7: cycle, step no, step type),
  plus `_log.ndc` (9) and `_es.ndc` (16), not yet decoded. NewareNDA's v11 layouts decode
  them correctly (plausible V/I, step sequence, timestamps). Implemented in `btsmon/ndc.py`.
- F-DATA-5 Observed: reading with `btsmon/safe_read.py` (CreateFileW, share
  read+write+delete, read-only) holds each handle 0.2-8 ms for 8-160 kB files. A full scan of
  30 days (32 channels, ~100 files) takes ~2.4 s.
- F-DATA-6 Observed: middle-machine clocks (devices 35 and 62) are ~1 h ahead of the PC
  (EST): NDC timestamps vs file mtime differ by +3400..+3650 s, the rest being the
  server's write lag. Probably DST not applied on the devices. Use relative times and
  file mtimes; don't trust device timestamps as wall-clock time.
- F-DATA-7 Observed: server flushes NDC files every few minutes (data age 3 min at scan),
  data interval 10 s on the running tests. NDC files do not say whether an ended test
  finished, was stopped or hit a protection (maybe in `_log.ndc`); a channel whose file
  stopped growing is only "not live".

- F-DATA-8 Observed (2026-11-13): `_log.ndc` (filetype 9, v11) = event log. 4096 B pages,
  132 B page header, 45 records of 88 B (3960 B). Record: `0` u8 0xAA, `1` u32 seq
  (gaps occur), `9` u8 step no, `11` u8 step type, `17` u32 step time ms, `25` f32 V*1e4,
  `29` f32 mA, `33` u16 log code, `69` u16 year + u8 month/day/hour/min/sec (device clock),
  `80` u32 data index. Other bytes not decoded. Log codes map to `LogCode.csv` in the client
  install (UTF-16; columns code, name, ..., event text (en) col 6, lamp col 7:
  -1 record, 0 tip, 1 warning, 2-4 error).
  Checked on four ended tests, matching their history: 62-4-2 `0x1B6` cut-off V jump ->
  `0x1B2` time jump -> `0x1 Finish` on the End step -> `0x285` status changed;
  62-4-6 `0x238` into CV -> `0x2 Stop`; 62-4-7 `0x186` "CC, exceeding voltage limit"
  (lamp 2) at 4.3603 V -> later `0xE4` user clear channel; 35-5-3 Finish.
  End state rule (`btsmon/logcodes.py`): last event ignoring 0x285/0xE4: Finish ->
  finished, Stop -> stopped, lamp >= 1 -> protect (+ reason), else unknown.
- F-DATA-9 Observed: 35-4-x tests record at 1 s intervals, 62-x-x at 10 s.

## XML API (see docs/api-xml-protocol.md)

- F-API-1 Inferred: `BTSAPI.dll` implements an XML-over-TCP API (default port 502,
  `#\r\n` terminator), plus named-pipe and WCF transports, hosted inside `BTS.exe`.
  `BTSAPI/BTS.PipeAPI/TCPApiManager.cs:21,27`.
- F-API-2 Inferred: the API only starts when the registration code enables
  `StartMode.API` (52). `BTSLib/BTS/MainFrame.cs:5799`. Observed: no registration code is
  stored on this PC (no `SOFTWARE\NEWARE` key in HKLM/HKCU, no `%TEMP%\NEWARE\BtsRegedit`);
  ports 502/9527/9528 not listening. **Getting a code from Neware is the legitimate route;
  do not bypass.**
- F-API-3 Inferred: the API is a thin wrapper over `Network.Client` methods
  (`SendStop`, `LookForChl`, ...) in `Network.dll`. `BTSAPI/BTS.PipeAPI/CommonInterface.cs`.
  So anything the API can do, the 8001 client protocol can do.
- F-API-4 Inferred: API `start` takes a step-file path on the BTS PC, loaded with
  `XmlStep.LoadStepFile`. `CommonInterface.cs:878`.

## Client <-> server protocol (see docs/protocol-clientserver.md)

- F-CS-1 Inferred: binary framed packets; receive path `Network/Network/OnLineEx.cs:165`.
  Command byte, with 0xFE/0xFF -> 16-bit extended cmd, 0x7F -> "plus" extended cmd;
  length field int16 at offset 10, valid range 15..4095. Some payloads are protobuf
  (`Proto.dll`, Google.ProtocolBuffers 2.x).
- F-CS-2 Inferred: main protocol client is `Network/Network/Client.cs` (~20k lines). The GUI
  creates one `Client` per server node (`BTSLib/BTS/MainFrame.cs:14807`).
- F-CS-3 Inferred: frame = `FF x8`, devID u8 @8, unitID u8 @9, total length u16 LE @10,
  cmd u8 @12, body, checksum u8 (8-bit sum of bytes 8..n-3), trailer `0x5A`
  (`NetworkBase/Network/Packet.cs`). Extended commands: client sends cmd 0xFE with u16
  cmdEx @13; response cmdEx = request | 0x8000. Login example:
  `FF FF FF FF FF FF FF FF 00 00 12 00 00 03 01 02 18 5A` (checksum verified by hand).
- F-CS-4 Inferred: three body styles on one socket: fixed C structs (legacy), u32-length
  protobuf (BTS82-84), "Plus" header+protobuf (BTS85, and on recent 8.0 servers also
  heartbeat/device list/subscribe). 131 `.proto` schemas recovered into `vendor/protos/`
  by `tools/dump_protos.py`.
- F-CS-5 Inferred: handshake = Login (0x00) -> server pushes version (0x0081, includes
  build date that gates features, and the MySQL credentials lightly obfuscated) ->
  GetDevList (Plus 0x021B) -> SelectDev (Plus 0x021F, this is the data subscription) ->
  channel layout -> heartbeat every 10 s (Plus 0x0211). Realtime data is then pushed
  unsolicited (0x80BE / 0x80D4 / Plus 0x0202 depending on devType).
- F-CS-6 Inferred: control: Stop 0x000A / Plus 0x0208, Continue 0x000D / Plus 0x0209,
  Jump 0x0070 / 0x00EC / Plus 0x020A. "Pause" from the GUI is a Stop that Continue can
  resume. Start is a multi-packet transaction keyed by a GUID; the step XML is re-encoded
  (`ProtoStep.Encode` or `Step.EncodeBts80`), never sent as-is.
- F-CS-7 Inferred (disassembly of `BtsServer.dll` 8.0.1.437 with `tools/disasm.py` +
  PDB publics from `tools/pdb_publics.py`, 2026-11-13): client registration is keyed by
  connection ID, not IP.
  - Signatures: `CManager::OnConnect(DWORD conn, char* ip, int port)`,
    `RegisterOnlineLogin(DWORD, char*, int)`, `OnRegClient(DWORD conn, std::string& ip,
    CBuffer*, u16 ver)`, `LookForClientBgs(DWORD)`, `UnRegisterClientBgs(DWORD, int)`,
    `OnDisconnect(DWORD, int)`.
  - `OnRegClient` (RVA 0x294660): erases the pending-login entry for *this* conn
    (map `this+0x168` keyed by conn, 0x2947BF); if `(ver & 0xFE00) == 0 && ver != 1`
    (old client) it does `inet_addr(ip)` (0x2947FB, the only IP use besides a log line),
    rate-limits a log message per IP for 60 s (map `this+0x1B0`) and rejects only that
    login (`UnRegisterOnlineLogin(conn)`, 0x294B4B). Otherwise it creates
    `CClient800(conn, ip, ver)` (0x294B76) and inserts it into the client map keyed by conn
    (0x294D1E/0x294D50), then `SendSvrVerToClient`. No `DelClient`, no lookup of
    existing clients by IP.
  - Observed: a 127.0.0.1 connection is accepted and closed every 30 s all day
    (`Networt*.log`) without affecting the GUI or tests.
- F-CS-8 **Observed** (2026-11-13, `captures/2026-11-13/probe_login.log`, report
  `reports/2026-11-13-first-login-probe.md`): first live session from our own client.
  Login `FF×8 00 00 12 00 00 03 01 02 18 5A` -> `FF×8 00 00 10 00 80 00 90 5A` (result 0),
  no credentials. Server then pushes 0x0081 (byte 12 0xFE, result 0xFF, 658 B):
  version 0x0802, svrVer `8.0.1.437 (2025.01.23)`. Plus heartbeat 0x0211 -> 0x8211 and
  get-device-list 0x021B -> 0x821B work as documented; Plus responses have byte 12 = 0xFF.
  Devices: devType 25, DevIDs 35 and 62, online, version 283. GUI, middle machines and all
  15 running channels unaffected. Server logs a benign error 10038 when we close abruptly.
- F-CS-9 **Observed** (2026-11-13, `captures/2026-11-13/probe_devices.log`, report
  `reports/2026-11-13-device-info-and-subscribe.md`): DevID 35 = 192.168.1.35,
  DevID 62 = 192.168.0.2 (Plus GetDeviceInfo 0x0201 -> 0x8201 `IP`, `DevInfo83` ~1.8 kB).
  GetDeviceInfo triggers a one-shot RT snapshot of the device; Plus SelectDev 0x021F
  (empty proto) starts 0x80D4 RTData83 frames for every unit of that device every 2.0 s.
  RTData83 units: Volt = V*1e4, Curr = mA, CCap/DCCap = mAs, TestTime = step time ms,
  StepType = NDC step-type codes, PrtCode = log code. WorkType 16 = running, 32 = stopped,
  0 = idle. Other pushes: 0x80E4 every 5 s (unit 0xFE), 0x80BF. No effect on the GUI or
  the 15 running channels. BtsServer logs `SessionDisconnect error 10038` whenever any
  client leaves (benign).
- F-CS-10 Observed (decoded offline from `captures/2026-11-13/probe_devices.log`):
  DevInfo83. Dev 35: SN-NEWARE-ZWJ-4S-LX, middle-machine software 4S_4.3.7.0_20241105,
  5 XWJ units, each `ChgRange=DChgRange=12000`, `CurrRange=[1000, 6000, 12000]` (mA),
  `VolRange=5` V, SampleRate 2, firmware M04310500. Dev 62: 4S_4.3.3.3_20230731, 5 units,
  `ChgRange=50`, `CurrRange=[1, 25, 50]` (mA), `VolRange=5`, SampleRate 3, firmware
  M04310301/M04310500. Both: ChlMap of 40 main channels, units 1-5 x ChlID 1-8,
  RealChlID 0-7, no aux/parallel/temp boxes. So dev 35 is a 5 V / 12 A model, dev 62 a
  5 V / 50 mA model. Use these ranges as hard limits for any future start.
- F-CS-11 Observed: `btsmon.live` (login, heartbeat 10 s, device list, info + select for
  both devices) receives RT for all 80 channels every ~2 s; values agree with the NDC
  monitor; GUI, middle machines and the 15 running channels unaffected (21:06, 21:12).
- F-CS-12 **Observed** (2026-11-13 21:15-21:17, report
  `reports/2026-11-13-first-control-pause-resume.md`): first control commands from our own
  client, on 62-1-1 (no cell, GUI-started Rest step). Legacy Stop 0x000A
  `FF×8 3E 01 1A 00 FE 0A 00 19 01 00.. 7B 5A` -> 0x800A result 0, RT WorkType 16->32,
  GUI shows paused, `_log.ndc` records `0x2 Stop`. Continue 0x000D -> 0x800D result 0
  (one extra trailing byte), WorkType 32->16. Body: devType u8 + channel mask u64
  (bit = ChlID-1), header devID/unitID. No other channel affected.
- F-CS-13 **Observed** (2026-11-13 21:31-21:34, `reports/2026-11-13-jump-pause-clear.md`):
  on 62-1-1 (no cell, GUI-started 2 x Rest): Jump PacketProto 0x00EC ProtocJump83
  {DevType, DevID, UnitID, Channel mask, StepID = GUI step number} -> 0x80EC
  ProtocJump83Resp result 0, step 1 -> 2 with step time reset; server logs `0x4 Jump`.
  Clear flag legacy 0x0097 {devType u8, mask u64} from stopped -> 0x8097 result 0,
  WorkType 32 -> 0 (idle); server logs `0xE4 User clear channel`.
- Full detail with citations: `docs/protocol-clientserver.md` (its questions are P1-P10).

## Step files and the start sequence (2026-11-14)

- F-STEP-1 Inferred + checked against server logs: BTS83 step record (Step.EncodeBts80,
  Common/common/Step.cs:877-952) = `u16 len | u16 step index (GUI step no.) | i16 step id |
  u8 step type | u32 map[n] | data | u32 1`. Maps from StepItem.EncodeF
  (StepItem.cs:2333): up to 12 bit sets, trailing zero maps dropped (min 2), bit 31
  NEXT_MAP on all but the last. Each set bit = one field in map/bit order, most with a
  leading compare-operator byte (CompareBase.compareType, operator depends on step type,
  e.g. limit current LE for charge, GE otherwise). Little-endian; base units ms, 0.1 mV,
  mA, mAs. Implemented in `btsmon/steps.py`.
- F-STEP-2 Observed: BtsServer logs every started step in
  `BTSServer80/bin/StartInfo/StartInfo<date>.log` as `h_bts613_step` inserts with
  `bitmap_data` (maps as big-endian u32 hex) and `step_data` (the data bytes). All 973
  non-global step rows from 2026-11-11..13 decode and re-encode byte for byte with
  `btsmon.steps` (fields seen: map1 limits/protections/record, map2 bit25 cap protect,
  map3 bit6 abs-current protect, map4 bits 2-7 conditions + current range, map7 bit4
  nominal capacity, map10 bit13 step remark, map11 bits 11-12 C-rate). Fixture:
  `tests/data/startinfo_steps.json`. Type-254 rows (step 65535) are the global
  protection record, sent separately.
- F-STEP-3 Observed: the GUI's step file test_rest.xml (v18) run on 62-1-1 as test 141 is
  reproduced byte for byte by `btsmon.stepfile.load` + `steps.logged_form` (whole-test
  protect/record merged into non-end steps, Step.MergeSingleWholePrt Step.cs:2996;
  Operate -> param1, RateType -> param2 on every step).
- F-STEP-4 Observed (StartInfo logs vs step files, 6/6 supported GUI starts byte-identical
  after this) / Inferred (code): the GUI start (StepEdit.MergePrt, Step/Steps/StepEdit.cs:
  4166-4236) adds defaults from SysConfigParam.iconf [sysSet] and the channel's device
  info, ported in `btsmon/gui_defaults.py`:
  - `IsCCCVRange=True`: CCCV chg/dchg and PCCCV steps get curr_range = the smallest
    channel current range >= limit_curr (Step.SetCCCVRange, Step.cs:2950-2985).
  - `CurrAbsDefault=100` (%): CC chg, CC dchg and CCCV chg steps without their own value
    get prt_curr_abs = (step curr_range, else the channel ChgCurrRange) x 100 %
    (Step.MergeAtlPrt, Step.cs:1127-1205). E.g. dev 62 (ranges 1/25/50 mA, max 50):
    CCCV 5.4 mA -> range 25, prt_curr_abs 25; CC dchg -> prt_curr_abs 50.
  - Channel ranges: device info XwjInfo[XwjNo = RealChlID/8+1].ChgRange / CurrRange
    (Client.cs:1153-1159); now in the live feed as `chl_ranges`. Observed dev 35:
    1000/6000/12000 mA; dev 62: 1/25/50 mA.
  - This PC: StartModee=0, PrtWhenSingleStartt=0 (no advanced-protection template),
    IsSplitCCCV=False, no DefaultMinDuration. `gui_defaults` refuses other values.
- F-STEP-6 Inferred (StepEdit.GetStep, StepEdit.cs:5983) + Observed (DCR50_PR1-3 vs test
  143): on Start the GUI rebuilds the steps from its editing grid, not the file, so values
  go through the grid's display text: currents come back rounded to 4 decimals in mA
  (.NET `ToString("f4")`, SystemUnit.ToDisplayValueStr / GetRadio), e.g. 1.34445 ->
  1.3445, 0.14789 -> 0.1479. GetStep also sets Operator = "66". We send the file's
  exact values instead (difference < 0.00005 mA); the tests apply the rounding only to
  compare with the logged GUI starts.
- F-STEP-5 Observed (BTSClient80/LogData/BTSClient20261113.log, test 141 start
  21:30:45): GUI start sequence for one BTS83 channel, each stage sent after the previous
  stage's reply: Map (PacketSendChlMap70) -> Barcode (ProtocBarcode) -> Remark (0x00C6
  ProtocRemark) -> Step (0x00D1 ProtocSetStep82, 1 packet for <= 3500 B) -> StepGlobal
  (0x00F0) -> GlobalPrt (0x00D7 ProtocSetGrobalProtect82) -> Start (0x00EB
  ProtocStart83) -> reply result 0 -> StartConfirm (0x00E3 ProtocStartConfirm). Whole
  sequence ~90 ms. Byte layouts of the Map/Barcode/GlobalPrt packets still to be
  confirmed with a capture.
- F-START-1 Observed (StartInfo logs, 57 starts on devs 35 and 62): every start carries the
  same step-global record (type 254, step 65535): maps 80000000 80000000 00000010, data
  `05 64000000` = StepGlobalPrt map3 bit 4 CVContinueCutoffDelay, length byte 5 + u32 100,
  from SysConfigParam [sysSet] IsCVContinueCutoffDelay=True / CVContinueCutoffDelay=100
  (Step.MergeSysSetStepGlobalPrt, Step.cs:3505; StepGlobalPrt.Encode, StepGlobalPrt.cs:374).
  On the wire a CRC-32 (zlib) over maps+data follows (Crc32.cs); the log omits it.
- F-START-2 Observed (live device info, read-only, 2026-11-14): ZwjFunc dev 35 =
  ff ff ff 00 01, dev 62 = ff ff 7f. Device.EnableVer(VerN) = bit N-1 (Device.cs:5792,
  Client.cs:1057). Both have Ver1 (step remark), Ver8 (PrtWhenPanErr), Ver16 (global
  protection), Ver18 (C-rate); neither has Ver34 (capacity retention), which is why
  CapRetentionRateCycle=5 never shows in the logs.
- F-START-3 Inferred (SysGlobalPrt.Encode, SysGlobalPrt.cs:412; settings
  Documents/NEWARE/BTSClient/SysGlobalPrt.iconf, GlobalPrtApplyToAll=True): with this PC's
  settings the GlobalPrt DataBuf is `u32 0x400, u8 PrtWhenPanErr=0, u32 CRC-32` on both
  devices.
- F-START-4 Observed (BTSClient20261113.log + StartInfo h_test row, test 141 on 62-1-1):
  map `1-1-0-0` (unit, chl, aux, real chl 0); barcode/start fields: step_name =
  file name, test_name empty, batch_no = Sn = TestSn = start time `yyyy-MM-dd HH-mm-ss`,
  creator/remark/barcode empty, battery mass 0, start step 1.
- F-START-5 Inferred (Client.SendStart83 / CmdStart82.SetStep / CmdStart80.SetRemark /
  CmdStart76.SetBarcodeCmd / CmdStart83): full packet layouts, see
  docs/protocol-clientserver.md 3.4; ported in `btsmon/start.py`, tested offline against
  a fake server (tests/test_start.py). **Observed 2026-11-14**: first start on 62-1-1
  (test_rest.xml -> test 142), all 8 stages result 0, server logged the same steps as
  the GUI's test 141 (reports/2026-11-14-first-start.md).
- F-START-6 Inferred (Client.OnRespStart83, Client.cs): after a successful start the GUI
  also writes the test's XML info to MySQL (MySql.UpdateXmlInfo) and sets up auto-backup.
  We do neither (MySQL is read-only for us); effect on the GUI's view of that test to be
  checked on the first live start.
- F-START-7 Inferred (XmlStep.LoadHeadInfo, XmlStep.cs:970; CmdStart83.cs:51;
  CmdStart76.SetBarcodeCmd; Unit.GetScale ug = 1e-8): Head_Info `SCQ_F` (battery mass,
  base units; fallback `SCQ` in ug) becomes Step.BatteryMass. It touches no step record:
  the GUI sends it only as a double, in ug when RateType <= 105, in ProtocStart83 field 7
  and ProtocBarcode field 11 (absent when there is no mass). Ported in
  `btsmon/start.py:battery_mass`. Not yet seen on the wire; the server's StartInfo log
  ("battery mass", F-START-4) is where a first start with SCQ can be checked.
- F-START-8 Inferred (code) + Observed (logs), 2026-12-16: a step file's
  `Whole_Prt/CVContinueCutoffDelay Value=N` is StepGlobalPrt.CVContinueCutoffDelay
  (XmlStep.LoadGlobalPrt, XmlStep.cs:1045), unit **ms** (GUI label "ms" next to the setting,
  ConfigStep2.cs:920; text box UintWithoutZero). On the wire it is the step-global record of
  F-START-1 (type 254, map3 bit 4, length byte 5 + u32 N), never a step field. On a GUI start
  StepEdit.GetStep rebuilds StepGlobalPrt from the grid without this field (StepEdit.cs:5994),
  and MergeAtlPrt -> Step.MergeSysSetStepGlobalPrt (Step.cs:1129, 3505) sets it from
  SysConfigParam [sysSet] (IsCVContinueCutoffDelay=True, CVContinueCutoffDelay=100 here), so the
  file value is not what is sent; BTS writes the element only when it saves a step that already
  had sysSet merged (how batch4_formation_Step.xml got it). Observed: all 22 starts in the
  retained StartInfo logs (12-14..12-16, incl. 35-4-1..8 tests 678-694 at 12-16 11:20 from
  Switching_Electrode_Formation_Cycle.xml, which has no such element) carry `05 64000000`.
  **Observed 2026-12-16 (test 670, GUI start on 35-1-1 of a copy with Value=250,
  tests/data/startinfo_formation_670.json): the step-global row is `05 64000000` (100), so the
  file value is ignored and sysSet wins.** `btsmon` accepts
  the element, sends the sysSet value, and refuses a file whose value differs, so for files
  that agree (all Lot2 formation files: 100) the bytes are the same under either precedence.
- F-STEP-7 Inferred (code) + Observed-equivalent (offline), 2026-12-16: per-step
  `<AdvancedPrt><CC_Chg|CCCV_Chg|CC_DChg><Curr_Bias_Prt Abs=N>` (XmlProtect.LoadAdvanecdPrt,
  XmlProtect.cs:757-1065) is StepItem.Atl.<type>.prtCurrAbs in mA, encoded only from the node
  matching the step type as map3 bit 6 (>=, float; StepItem.cs:2915-2934), the field
  CurrAbsDefault fills when it is empty (F-STEP-4). A GUI start keeps the per-step Atl only when
  [sysSet] AllowAtlPrtInSingleStep=True (StepListPanel.GetSingleStepValue, StepListPanel.cs:8159;
  True on this PC), otherwise drops it. `stepfile` reads Abs into prt_curr_abs and refuses any
  other AdvancedPrt content (Per, ErrCountValue, Volt_Bias_Prt, a node for another step type);
  `start.build_plan` refuses AdvancedPrt when AllowAtlPrtInSingleStep is not True. The Lot2
  formation files (12000 mA on CC steps, 1000 mA on the CCCV step) hold exactly what
  CurrAbsDefault=100 % gives on a dev-35 channel, so on dev 35 the step bytes are identical
  with or without the element (tests/test_start.py). **Observed 2026-12-16 (test 670, same GUI
  start): step 2 with Abs=11000 was logged with `0400E02B46` (11000.0), the other CC steps
  12000.0, so the per-step value wins over CurrAbsDefault; all 16 step rows equal our encoding
  byte for byte.**
- F-START-9 Observed (2026-12-16 20:15, reports/2026-12-16-formation-start.md): a channel-map
  packet (0x0076) for a channel that is running (35-4-8, test 685) is answered 0x8076 result=1 and
  the running test is not disturbed. btsmon stops at the first non-zero reply, so nothing after the
  map was sent. (It was sent there by a mis-addressed allowlist entry; btsmon now refuses entries
  whose dev_id-unit-chl differs from their name, control.resolve_channel.)

## Conditions in step files (2026-11-17)

- F-COND-1 Observed (StartInfo20261117.log, GUI starts of SwitchingCell_Lot2Ladder_k-1..8 on
  35-4-1..8, tests 673-682): all 1416 step rows (177 x 8) are reproduced byte for byte by
  `stepfile.load` + `gui_defaults.apply` + `conditions.attach`, with the condition GUIDs
  masked (they are fresh per start). Condition slots: map4 bits 2-6, 33 bytes,
  `ConditionStep.EncodeF` (ConditionStep.cs:2021); expression type 22, SET type 23 with
  GLobleType 2; `Jump_Line` 65526 (nextStep) is sent as step index + 1, 0 = no jump. A step
  with > 5 conditions (step 125 here, 6) carries one conditionFile slot (type 24, cmp 4,
  StepItem.EncodeConditionF StepItem.cs:3460). Fixtures: tests/data/ladder_k1.xml,
  tests/data/startinfo_ladder_k1.json.
- F-COND-2 Observed (BTSClient80/LogData/BTSClient20261117.log, UTF-16): after StepGlobal the
  GUI sends 423 GUID files per ladder start in 1269 packets (Data 1, Data 2, End 2 each):
  first the CndFileEx, whose GUID equals the conditionFile slot's GUID logged by the server,
  then a CndFileBuild + ftCndFile pair per expression/SET condition in slot order (205 inline
  + 6 in the Ex file = 211). Same order as CmdStart80.SetCndFile / SetExpressionFile.
- F-COND-3 Inferred (PacketSendZwjFile.cs, CmdStart80.SetSingleGuidFile, CmdStart82.
  SetGuidFileHead, ExpressionStepFile.cs): packet and file layouts, see
  docs/protocol-clientserver.md 3.4 stage 5b. The file bytes themselves are not logged by
  the GUI or the server (the new per-test `_es.ndc` file is runtime state, not expressions),
  so they are unverified until a wire capture or a first start of ours.
- F-COND-4 Observed (local, 2026-11-17): Neware's CaiLang.dll (x64, exports CaiLang_Init/
  CompressCaiLang/ExecuteCaiLang/CaiLang_Exit) compiles expressions deterministically when
  hosted by our own x64 exe (tools/cailang/CaiLangHost.cs, built into vendor/cailang/ with a
  copy of the DLL). It writes its log to `<host exe dir>\LogData` and throws an SEH
  exception when that is not writable (e.g. hosted by PowerShell in System32), which is why
  the host and the DLL copy live in vendor/ and never in the Neware install.
- F-COND-5 Observed (2026-11-17, GUI starts on 35-4-1..8, events 0x1BD/0x1B2/0x1B5 in
  `_log.ndc`, reports/2026-11-17-ladder-conditions.md): the server evaluates expression
  conditions as written: `LS_Current`/`LS_Voltage`/`LS_DischargeAh` = previous step's
  final values in A/V/Ah, `Voltage`/`ChargeAh` live; SET user variables persist across
  steps; GOTO <step> and GOTO next both jump (event 0x1BD). Step 6 stopped at 0.20 x the
  step 4 discharge to within 0.02 mAh, so User1 carried the summed capacity exactly.
- F-COND-6 Observed (2026-11-19 02:31, 62-1-1, no cell): first client start of a step file with
  conditions (ladder_lot2/schedules_C/q7_check_62-1-1.xml -> test 143). All 0x80C1/0x80D7/0x80EB/
  0x80E3 replies result 0. Step 1 (6 conditions: SET User1/2/7/8 constants, a never-true GOTO, an
  IF User1 - 0.1 > 0 GOTO 3) left at once to step 3, so SETs apply before the IF in the same step;
  step 3 IF User8 + 1.0 > 0 GOTO 5 taken; step 5 IF Voltage - 0.9 < 0 GOTO next taken; the server's
  _step.ndc shows 1, 3, 5, 6 (the 600 s rests 2 and 4 never entered). Closes Q7.
- F-COND-6 Observed (2026-11-19, logs/start_20261119_*.log): nine starts with conditions
  through `btsmon.start` (MCP prepare/execute): 62-1-1 at 02:31 (q7_check_62-1-1.xml), then
  the eight ladder "loop 2+ resume" starts (schedules_C, 177 steps, 211 conditions) on
  35-4-1..8 between 03:12 and 06:20. Every reply was result 0: map, barcode, remark, 7 step
  chunks, step_global, 1311 GuidFile packets (0x00C1 -> 0x80C1, reply body devType +
  cmdType 1/2), global_prt, start (test ids returned), confirm. The resumed channels then
  executed the condition jumps (step 2 `IF User8 + 1.0 > 0 GOTO step 6`, event 0x1BD).
  This moves F-COND-3 (GuidFile packet layout) from Inferred to Observed-accepted.
