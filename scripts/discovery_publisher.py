#!/usr/bin/env python3
"""Publish only a signed, expiring HTTPS origin. No stream tokens or GitHub credentials in the manifest."""
import argparse,base64,hashlib,hmac,json,os,re,secrets,stat,time,urllib.request,urllib.error
from pathlib import Path
from urllib.parse import urlsplit
BASE=Path.home()/"nasc-twist"
API="https://api.github.com/repos/marcosnetty130-prog/nasc-tablet-remote/contents/server_discovery.json"
HOST=re.compile(r"(?i)(?:[a-z0-9-]+\.(?:app\.lhr\.life|lhr\.life|lhr\.rocks|lhrtunnel\.link)|[a-f0-9]{10,40}\.localhost\.run|[a-z0-9-]+\.trycloudflare\.com)")
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kw):return None
OP=urllib.request.build_opener(NoRedirect(),urllib.request.ProxyHandler({}))
def secret(path,create=False):
    if create and not path.exists():
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f:f.write(secrets.token_hex(32)+"\n");f.flush();os.fsync(f.fileno())
    if path.is_symlink() or stat.S_IMODE(path.stat().st_mode)&0o077:raise ValueError("unsafe_secret_permissions")
    return path.read_text().strip()
def origin(base):
    config=base/"config"
    preferred=config/"cloudflare_origin"
    ready=config/"cloudflare_ready"
    path=config/"tunnel_origin"
    try:
        if time.time()-int(ready.read_text().strip())<90 and preferred.is_file():
            candidate=preferred.read_text().strip().rstrip("/")
            if re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com",candidate):
                path=preferred
    except (OSError,ValueError):pass
    o=path.read_text().strip().rstrip("/")
    u=urlsplit(o)
    if u.scheme!="https" or not HOST.fullmatch(u.hostname or "") or u.port is not None or u.username or u.password or u.path or u.query or u.fragment:raise ValueError("invalid_origin")
    return o
def request(url,headers=None,method="GET",body=None,timeout=12):
    req=urllib.request.Request(url,data=body,headers={"User-Agent":"NASC-discovery/1",**(headers or {})},method=method)
    with OP.open(req,timeout=timeout) as r:
        data=r.read(128*1024+1)
        if len(data)>128*1024:raise ValueError("response_limit")
        return r.status,json.loads(data) if data else {}
def verify_health(base,o):
    status,d=request(o+"/health",{"X-Stream-Key":secret(base/"config/stream.key")})
    if status!=200 or d.get("service")!="nasc-twist" or d.get("authenticated") is not True:raise ValueError("health")
    try:request(o+"/health")
    except urllib.error.HTTPError as e:
        if e.code!=404:raise
    else:raise ValueError("unauthenticated_health")
def manifest(base,o,now=None):
    key=bytes.fromhex(secret(base/"config/discovery.key",True));now=int(time.time() if now is None else now);expiry=now+6*3600
    msg=f"nasc-discovery-v1\n{o}\n{now}\n{expiry}\n".encode()
    return {"schema":1,"origin":o,"issued_at":now,"expires_at":expiry,"signature":hmac.new(key,msg,hashlib.sha256).hexdigest()}
def atomic(path,d):
    tmp=path.with_suffix(".incoming")
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,"w") as f:json.dump(d,f,ensure_ascii=True,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def publish(base,m):
    if not (base/"config/github_discovery.token").is_file():
        from discovery_git_publish import publish_git
        commit=publish_git(base,m)
        atomic(base/"config/discovery_published.json",m)
        print("DISCOVERY_PUBLISHED_DEPLOY_KEY",commit[:12],flush=True)
        return
    token=secret(base/"config/github_discovery.token")
    if not token or not re.fullmatch(r"[A-Za-z0-9_]{20,255}",token):raise ValueError("invalid_publisher_credential")
    headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","Content-Type":"application/json"}
    body={"message":"Refresh signed Twist discovery origin","branch":"main","content":base64.b64encode((json.dumps(m,indent=2)+"\n").encode()).decode()}
    try:_,current=request(API+"?ref=main",headers)
    except urllib.error.HTTPError as e:
        if e.code!=404:raise
    else:body["sha"]=current["sha"]
    status,d=request(API,headers,"PUT",json.dumps(body).encode())
    if status not in (200,201) or not d.get("commit",{}).get("sha"):raise ValueError("publish_failed")
    atomic(base/"config/discovery_published.json",m)
    print("DISCOVERY_PUBLISHED",d["commit"]["sha"][:12],flush=True)
def tick(base,manual=False):
    o=origin(base);p=base/"config/discovery_published.json"
    if not manual and p.is_file():
        try:
            old=json.loads(p.read_text())
            if old["origin"]==o and old["expires_at"]>time.time()+3*3600:return
        except Exception:pass
    if not manual and not ((base/"config/github_discovery.token").is_file() or (base/"config/github_discovery_deploy").is_file()):raise ValueError("publisher_credential_missing")
    verify_health(base,o);m=manifest(base,o)
    if manual:
        atomic(base/"config/discovery_manifest_local.json",m);print(json.dumps(m),flush=True)
    else:publish(base,m)
def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=BASE);p.add_argument("--manifest-only",action="store_true");p.add_argument("--watch",action="store_true");a=p.parse_args();os.umask(0o077)
    if not a.watch:tick(a.base,a.manifest_only);return
    last=""
    while True:
        try:tick(a.base);last=""
        except Exception as e:
            safe=type(e).__name__+":"+str(getattr(e,"code",""))
            if isinstance(e,ValueError) and str(e) in ("publisher_credential_missing","invalid_origin","unsafe_secret_permissions","health","unauthenticated_health"):safe=str(e)
            if safe!=last:print("DISCOVERY_RETRY",safe,flush=True);last=safe
        time.sleep(30)
if __name__=="__main__":main()
