"""Bounded source root sentinel; source liveness never proves media eligibility."""
import argparse, fcntl, concurrent.futures as F, json, os, socket, time, urllib.request as R, urllib.error as E
from pathlib import Path
from source_ledger import atomic,seed,source_state,report
def check(src):
    try:
        with R.urlopen(R.Request(src["url"],headers={"User-Agent":"NASC catalog sentinel/1"}),timeout=min(12,src.get("timeout_seconds",8))) as r:
            raw=r.read(65536).lower()
            if not raw.strip():return "bad_body","empty body"
            for marker in (b"website has been stopped",b"domain for sale",b"account suspended",b"<title>404"):
                if marker in raw:return "bad_body",marker.decode("ascii")
            return "sentinel_ok","HTTP "+str(r.status)
    except E.HTTPError as e:
        return ("404","HTTP 404") if e.code==404 else ("root_error","HTTP "+str(e.code))
    except (TimeoutError,socket.timeout):return "timeout","timeout"
    except E.URLError as e:
        if isinstance(e.reason,socket.gaierror):return "dns",str(e.reason)
        if isinstance(e.reason,TimeoutError):return "timeout","timeout"
        return "root_error",type(e.reason).__name__
    except Exception as e:return "root_error",type(e).__name__
def _run(base):
    now=time.time();path=base/"catalog/source_ledger.json"
    cfg=json.loads((base/"catalog_sources.json").read_text())
    old=json.loads(path.read_text()) if path.exists() else None
    d=seed(json.loads((base/"catalog_index.json").read_text()),cfg,old,now)
    due=[s for s in cfg["sources"] if s.get("enabled") and d["sources"][s["id"]]["state"]!="retired" and now>=d["sources"][s["id"]].get("cooldown_until",0)]
    with F.ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(check,due))
    log=base/"logs/source_health.log";log.parent.mkdir(exist_ok=True)
    network_outage=bool(results) and all(event in ("dns","timeout","root_error") for event,_ in results)
    if log.exists() and log.stat().st_size>1024*1024:os.replace(log,log.with_suffix(".previous"))
    with log.open("a",encoding="utf-8") as f:
        for src,(event,reason) in zip(due,results):
            sid=src["id"];s=d["sources"][sid];before=s["state"]
            if network_outage:s.update(checked_at=now,reason="shared_network_outage: "+reason)
            elif event=="root_error":s.update(checked_at=now,reason=reason)
            else:s=source_state(s,event,now,reason)
            d["sources"][sid]=s
            f.write(json.dumps({"at":now,"source":sid,"from":before,"to":s["state"],"reason":reason},ensure_ascii=False)+"\n")
        for sid,s in list(d["sources"].items()):
            d["sources"][sid]=source_state(s,"tick",now,s.get("reason",""))
    atomic(path,d);r=report(d);atomic(base/"catalog/source_coverage.json",r)
    print("SOURCE_SENTINEL_OK",json.dumps(r,ensure_ascii=False),flush=True)
    return r
def run(base):
    with (base/"catalog/ledger_write.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return _run(base)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=Path.home()/"nasc-twist");a=p.parse_args()
    os.umask(0o077);run(a.base)
