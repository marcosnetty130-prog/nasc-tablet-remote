"""Free SSH tunnel supervisor: pinned server key, authenticated ingress, local state only."""
import os,re,subprocess,time,threading,urllib.request,urllib.error,json
from pathlib import Path
BASE=Path.home()/"nasc-twist"
CONF=BASE/"config"
PIN="SHA256:pG6qrBxubYfWa1Zadu/V0NUgjEDiBds/7e2xzte/QNM"
def pin():
    path=CONF/"localhost-run-known-hosts"
    data=subprocess.check_output(["ssh-keyscan","-T","5","-t","ed25519","localhost.run"],stderr=subprocess.DEVNULL,timeout=10)
    fp=subprocess.check_output(["ssh-keygen","-lf","-"],input=data,timeout=5).decode()
    if PIN not in fp:raise RuntimeError("host key mismatch")
    path.write_bytes(data);path.chmod(0o600)
    return path
def verify(origin):
    token=(CONF/"stream.key").read_text().strip()
    req=urllib.request.Request(origin+"/health",headers={"X-Stream-Key":token})
    try:
        with urllib.request.urlopen(req,timeout=12) as r:
            if r.status!=200 or not json.load(r).get("authenticated"):raise RuntimeError("health failure")
    except urllib.error.HTTPError as e:
        print("TUNNEL_EDGE",e.code,"server",e.headers.get("Server","unknown"),"content_type",e.headers.get("Content-Type","unknown"),flush=True)
        raise
    try:urllib.request.urlopen(origin+"/health",timeout=8)
    except urllib.error.HTTPError as e:
        if e.code!=404:raise
    else:raise RuntimeError("unauthenticated exposure")
def publish(origin):
    from private_bridge_playlist import export
    from everest_playlists import atomic
    from source_ledger import active_rows
    index=json.loads((BASE/"catalog_index.json").read_text())["items"]
    candidates={r["id"]:r for r in index if r.get("kind") in ("tv","cine") and r.get("language")=="pt-BR" and r.get("state")=="metadata_only" and r.get("authorization") in ("official_publisher_candidate","item_license_declared")}
    ledger=json.loads((BASE/"catalog/source_ledger.json").read_text())
    rows=[r for i,r in candidates.items() if active_rows(ledger,i,candidates)]
    token=(CONF/"stream.key").read_text().strip()
    for kind in ("tv","cine"):
        data,n=export(rows,origin,token,kind,origin,metadata_only=True)
        if n:
            p=BASE/"catalog"/(kind+"_lazy_https.m3u");atomic(p,data);p.chmod(0o600)
        print("TUNNEL_EXPORT",kind,n,flush=True)
    p=CONF/"tunnel_origin";tmp=p.with_suffix(".incoming");tmp.write_text(origin+"\n");tmp.chmod(0o600);tmp.replace(p)
def main():
    os.umask(0o077)
    while True:
        p=None
        try:
            known=pin()
            p=subprocess.Popen(["ssh","-T","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","UserKnownHostsFile="+str(known),"-o","GlobalKnownHostsFile=/dev/null","-o","HostKeyAlgorithms=ssh-ed25519","-o","IdentitiesOnly=yes","-o","IdentityFile=none","-o","ConnectTimeout=12","-o","ServerAliveInterval=20","-o","ServerAliveCountMax=2","-o","ExitOnForwardFailure=yes","-R","80:127.0.0.1:8791","nokey@localhost.run"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
            origins=[]
            def read():
                for line in p.stdout:
                    # Log bounded diagnostics, stripping terminal formatting and URL paths.
                    clean=re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]","",line).strip()
                    if re.search(r"(?i)denied|error|failed|tunnel|forward|authenticated|blocked",clean):
                        safe=re.sub(r"https?://[^\s]+",lambda m: m.group(0).split("/",3)[0]+"//"+m.group(0).split("/",3)[2].split("?")[0],clean)
                        print("SSH_STATUS",safe[:240],flush=True)
                    # Accept only the random tunnel domains, never support/admin links.
                    for host in re.findall(r"https://([a-zA-Z0-9-]+\.(?:app\.lhr\.life|lhr\.life|lhr\.rocks|lhrtunnel\.link)|[a-f0-9]{10,40}\.localhost\.run)(?![a-zA-Z0-9.-])",clean,re.I):
                        if "https://"+host not in origins:
                            origins.append("https://"+host);print("TUNNEL_ASSIGNED_HOST",host,flush=True)
            threading.Thread(target=read,daemon=True).start()
            for _ in range(15):
                if p.poll() is not None or origins:break
                time.sleep(2)
            if not origins:raise RuntimeError("no assigned tunnel hostname")
            origin=origins[-1]
            for attempt in range(5):
                try:verify(origin);break
                except (urllib.error.HTTPError,urllib.error.URLError,RuntimeError) as e:
                    print("TUNNEL_HEALTH_ATTEMPT",attempt+1,type(e).__name__,getattr(e,"code",""),flush=True)
                    if attempt==4:raise
                    time.sleep(3)
            publish(origin)
            print("TUNNEL_HEALTH_OK",origin,flush=True)
            while p.poll() is None:
                time.sleep(20)
                verify(origin)
                if origins[-1]!=origin:
                    origin=origins[-1];verify(origin)
                publish(origin)
        except Exception as e:print("TUNNEL_RETRY",type(e).__name__,getattr(e,"code",""),str(e) if isinstance(e,RuntimeError) else "",flush=True)
        finally:
            if p and p.poll() is None:
                p.terminate()
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
            (CONF/"tunnel_origin").unlink(missing_ok=True)
        time.sleep(20)
if __name__=="__main__":main()
