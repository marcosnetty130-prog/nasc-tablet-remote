#!/usr/bin/env python3
"""Local-only reversible deployment and activation; no remote device commands."""
import json,os,re,shutil,subprocess,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request,urlopen

MODULES=("source_ledger","lazy_bridge","stream_production_rc","tunnel_ingress","sync_lazy_catalog","batch_validate_catalog","network_playlists","startup_bumpers","bumper_hls")
def main():
    base=Path.home()/"nasc-twist"
    src=Path(__file__).resolve().parent
    prefix=Path(os.environ["PREFIX"])
    services=prefix/"var/service"
    found={}
    for d in services.iterdir() if services.is_dir() else []:
        p=d/"run"
        if not p.is_file():continue
        text=p.read_text(errors="replace")
        for role in ("lazy_bridge","tunnel_ingress"):
            if role+".py" in text:found[role]=d
    restart=base/"restart.sh"
    if not restart.is_file() and "lazy_bridge" not in found:raise SystemExit("Proxy service not identified; no changes made.")
    # Older deployments launch scripts at the root, not from the Git scripts directory.
    # Preserve the previous versions and keep all secrets/config files untouched.
    backup=base/"catalog"/("runtime_backup_"+str(time.time_ns()))
    backup.mkdir(parents=True,mode=0o700)
    copied=[]
    try:
        for module in MODULES:
            source=src/(module+".py");dest=base/source.name
            if not source.is_file():raise FileNotFoundError(source.name)
            compile(source.read_text(encoding="utf-8"),source.name,"exec")
            if dest.exists():shutil.copy2(dest,backup/dest.name)
            tmp=dest.with_suffix(".incoming");shutil.copy2(source,tmp);os.replace(tmp,dest);copied.append(dest)
        if restart.is_file():
            subprocess.run(["bash",str(restart)],cwd=base,check=True,timeout=60,capture_output=True)
        else:
            subprocess.run(["sv","restart",str(found["lazy_bridge"])],check=True,timeout=30,capture_output=True)
        if "tunnel_ingress" in found and found.get("lazy_bridge")!=found["tunnel_ingress"]:
            subprocess.run(["sv","restart",str(found["tunnel_ingress"])],check=True,timeout=30,capture_output=True)
        key=(base/"config/stream.key").read_text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}",key):raise ValueError("Invalid stream key")
        p=next((base/"config"/n for n in ("tunnel_origin","https_origin") if (base/"config"/n).is_file()),None)
        if not p:raise ValueError("HTTPS origin not configured")
        o=p.read_text().strip().rstrip("/");u=urlsplit(o)
        if u.scheme!="https" or not u.hostname or u.path or u.query or u.fragment or u.username or u.password:raise ValueError("Invalid HTTPS origin")
        # Verify the actual routes, not only health of the old proxy.
        for kind in ("tv","cine"):
            path="/playlist/"+key+"/"+kind+".m3u"
            for origin in ("http://127.0.0.1:8787",o):
                with urlopen(Request(origin+path,headers={"User-Agent":"NASC activation"}),timeout=15) as res:
                    if res.status!=200 or not res.read(16).startswith(b"#EXTM3U"):raise ValueError("Playlist verification failed")
        print("ACTIVATION_OK",backup.name)
        for kind in ("tv","cine"):print(o+"/playlist/"+key+"/"+kind+".m3u")
    except Exception as e:
        for dest in reversed(copied):
            previous=backup/dest.name
            if previous.is_file():
                tmp=dest.with_suffix(".restore");shutil.copy2(previous,tmp);os.replace(tmp,dest)
            else:dest.unlink(missing_ok=True)
        # Do not expose exception URLs, keys or service output.
        try:
            if restart.is_file():subprocess.run(["bash",str(restart)],cwd=base,timeout=60,check=False,capture_output=True)
            elif "lazy_bridge" in found:subprocess.run(["sv","restart",str(found["lazy_bridge"])],timeout=30,check=False,capture_output=True)
            if "tunnel_ingress" in found and found.get("lazy_bridge")!=found["tunnel_ingress"]:subprocess.run(["sv","restart",str(found["tunnel_ingress"])],timeout=30,check=False,capture_output=True)
        except Exception:pass
        raise SystemExit("Activation failed ("+type(e).__name__+"); runtime restored from "+backup.name)
if __name__=="__main__":main()
