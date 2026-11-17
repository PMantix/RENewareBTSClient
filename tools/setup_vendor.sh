#!/usr/bin/env bash
# Rebuild vendor/ (git-ignored): copy Neware BTS binaries + user config, then decompile
# the .NET client assemblies with ILSpy (ilspycmd 7.2.1 runs on the .NET 6 runtime).
# Read-only with respect to the Neware install; safe while tests are running.
set -euo pipefail
R="$(cd "$(dirname "$0")/.." && pwd)"
V="$R/vendor"
C="/c/Program Files (x86)/NEWARE/BTSClient80"
S="/c/Program Files (x86)/NEWARE/BTSServer80/bin"
CFG="/c/Users/user/Documents/NEWARE/BTSClient"
mkdir -p "$V/client" "$V/server" "$V/config" "$V/decompiled" "$V/tools"

cp "$C"/*.dll "$C"/*.exe "$C"/*.config "$C"/*.csv "$C"/*.txt "$C"/*.py "$V/client/" 2>/dev/null || true
cp -r "$C/Specification" "$C/devinfo" "$V/client/" 2>/dev/null || true
cp "$S"/*.dll "$S"/*.exe "$S"/*.pdb "$S"/*.ini "$S"/*.txt "$S"/*.csv "$V/server/" 2>/dev/null || true
cp "$CFG"/*.ini "$CFG"/*.iconf "$CFG"/DefaultStep.xml "$V/config/" 2>/dev/null || true

ILS_DIR="$V/tools/ilspycmd"
if [ ! -f "$ILS_DIR/tools/net6.0/any/ilspycmd.dll" ]; then
  curl -sSL -o "$V/tools/ilspycmd.nupkg" https://www.nuget.org/api/v2/package/ilspycmd/7.2.1.6856
  python -I -c "import sys,zipfile;zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" \
    "$V/tools/ilspycmd.nupkg" "$ILS_DIR"
fi
ILS="$ILS_DIR/tools/net6.0/any/ilspycmd.dll"

for a in BTSAPI BTS BTSLib Common Proto Network NetworkBase Interface Communication \
         Neware.BTS.Service BTSService CommonMySql Step BTSData Regedit; do
  f="$V/client/$a.dll"; [ -f "$f" ] || f="$V/client/$a.exe"
  mkdir -p "$V/decompiled/$a"
  dotnet "$ILS" -p -o "$V/decompiled/$a" -r "$V/client" "$f" >/dev/null 2>"$V/decompiled/$a.err" \
    && echo "ok   $a" || echo "FAIL $a (see vendor/decompiled/$a.err)"
done

# Expression compiler host for starts with conditions (btsmon/conditions.py): our x64 exe
# calling a copy of Neware's CaiLang.dll, which logs into <exe dir>/LogData.
mkdir -p "$V/cailang/LogData"
cp "$C/CaiLang.dll" "$V/cailang/"
MSYS_NO_PATHCONV=1 /c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe -nologo -platform:x64   "-out:$(cygpath -w "$V/cailang/CaiLangHost.exe")" "$(cygpath -w "$R/tools/cailang/CaiLangHost.cs")"   && echo "ok   cailang host -> vendor/cailang"

# Recover .proto schemas from descriptors embedded in the decompiled Proto sources
mkdir -p "$V/protos"
python -I "$R/tools/dump_protos.py" "$V/decompiled/Proto" "$V/protos" && echo "ok   protos -> vendor/protos"

# Optional native RE tools (needs network): self-contained 64-bit Python + capstone in
# vendor/tools/py64, used by tools/disasm.py and tools/pdb_publics.py.
#   curl -sSL -o py.zip https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip
#   unzip into vendor/tools/py64, enable "import site" in python312._pth, run get-pip.py,
#   then: vendor/tools/py64/python.exe -m pip install capstone pefile
