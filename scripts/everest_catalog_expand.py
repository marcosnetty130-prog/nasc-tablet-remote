"""Low priority incremental expansion using the existing strict validator; never promotes unprobed sources."""
import json,os,time,sys,concurrent.futures as F
from pathlib import Path
import batch_validate_catalog as v
from source_ledger import eligible,batch_hashes,atomic
B=Path.home()/"nasc-twist"
os.umask(0o077)
state=B/"catalog/premium_expansion_state.json"
cfg=v.read(B/"catalog_sources.json",{})
if not cfg.get("sources"):cfg=v.read(B/"config/catalog_sources.json",cfg)
d=v.read(state,{"cycle":0,"attempts":{}});cycle=int(d.get("cycle",0))+1;attempts=d.get("attempts",{})
existing=v.read(B/"catalog_index.json",{"items":[]})["items"]
# Short bounded discovery windows; rotate metadata coverage over cycles.
rows=v.discover(B,cfg,existing,1,60,offset=(cycle-1)*60)
ledger=v.read(B/"catalog/source_ledger.json",{})
now=time.time()
def due(r):
    links=eligible(ledger,r["id"])
    fresh=any(any(p.get("ok") and now-p.get("checked_at",0)<20*3600 for p in l.get("batch_receipts",[])) for l in links if l.get("catalog_id")==r["id"])
    return not fresh and now-attempts.get(r["id"],0)>900
pending=sorted((r for r in rows if due(r)),key=lambda r:(0 if r["kind"]=="tv" else 1,attempts.get(r["id"],0),r["id"]))
print("EXPANSION_START",cycle,"candidates",len(rows),"due",len(pending),flush=True)
with F.ThreadPoolExecutor(max_workers=3) as pool:
    # Only probes run concurrently; apply() remains serialized in the main thread.
    futures={pool.submit(v.check,row,cfg):row for row in pending[:48]}
    for future in F.as_completed(futures):
        row=futures[future]
        try:rr,receipts=future.result()
        except Exception as e:rr,receipts=row,[{"ok":False,"reason":type(e).__name__}]
        count=v.apply(B,cfg,[(rr,receipts)])
        attempts[row["id"]]=time.time()
        atomic(state,{"cycle":cycle,"attempts":attempts})
        print("EXPANSION_PROBE",row["id"],count,[r.get("reason","ok") for r in receipts],flush=True)
atomic(state,{"cycle":cycle,"attempts":attempts})
# NASC_CUSTOM_INGEST_PLAN_V1
# Safe periodic intake. Site-specific promotion remains gated until a real source is verified.
try:
    import subprocess
    subprocess.run([sys.executable,str(B/"auto_ingest_pipeline.py"),"--promote"],timeout=14400,check=True)
except Exception as e:
    print("CUSTOM_INTAKE_RETRY",type(e).__name__,flush=True)
print("EXPANSION_END",cycle,flush=True)
