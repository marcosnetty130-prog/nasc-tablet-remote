#!/data/data/com.termux/files/usr/bin/bash
# Read-only release diagnostic until the PR passes. Never print keys or playlist URLs.
set -eu
umask 077
export PATH="/data/data/com.termux/files/usr/bin:$PATH"
BASE="$HOME/nasc-twist"
python - "$BASE" >"$HOME/QA.txt.incoming" <<'PY'
import json,sys,urllib.request,urllib.error
from pathlib import Path
base=Path(sys.argv[1]);ok=True
try:
    with urllib.request.urlopen("http://127.0.0.1:8787/health",timeout=5) as r:
        status=json.load(r)
    print("LOCAL_HEALTH=200")
    counts=status.get("indexed",status.get("counts",{}))
    for kind,target in (("tv",49),("cine",300)):
        n=counts.get(kind,0);print(kind.upper(),n,target,sep=" ");ok &= n==target
except Exception as e:
    print("LOCAL_HEALTH_FAIL",type(e).__name__);ok=False
try:
    url=(base/"config/tunnel_origin").read_text().strip()
    key=(base/"config/stream.key").read_text().strip()
    if not url.startswith("https://"):raise ValueError("origin")
    req=urllib.request.Request(url+"/health",headers={"X-Stream-Key":key})
    with urllib.request.urlopen(req,timeout=12) as r:assert r.status==200
    print("EXTERNAL_HEALTH=200")
except Exception as e:
    print("EXTERNAL_HEALTH_FAIL",type(e).__name__);ok=False
print("RELEASE_READY_FOR_PLAYBACK_QA" if ok else "RELEASE_BLOCKED")
PY
mv "$HOME/QA.txt.incoming" "$HOME/QA.txt"
if command -v termux-tts-speak >/dev/null 2>&1; then
  termux-tts-speak "Diagnostico NASC concluido" >/dev/null 2>&1 || true
fi
cat "$HOME/QA.txt"
grep -q '^RELEASE_READY_FOR_PLAYBACK_QA$' "$HOME/QA.txt"
