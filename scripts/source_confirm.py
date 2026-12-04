"""Apply completed input probes and independently recheck qualified links."""
import argparse,fcntl,json,os,time
from pathlib import Path
from source_ledger import atomic,source_state,report
from source_probe import probe
def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=Path.home()/"nasc-twist");a=p.parse_args()
    os.umask(0o077);b=a.base;cat=b/"catalog";ledger=cat/"source_ledger.json"
    receipts=json.loads((cat/"source_probe_receipt.json").read_text())
    if time.time()-receipts["sampled_at"]>3600:raise ValueError("stale input receipt")
    cfg=json.loads((b/"catalog_sources.json").read_text())
    rows={r["id"]:r for r in json.loads((b/"catalog_index.json").read_text())["items"]}
    evidence={}
    for sid,src in receipts["sources"].items():
        samples=src["samples"]
        if len(samples)!=10:continue
        qualified=list(dict.fromkeys(x["id"] for x in samples if x.get("av_ok")))
        with (cat/"ledger_write.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            d=json.loads(ledger.read_text())
            d["sources"][sid]=source_state(d["sources"][sid],"probe",time.time(),"input probe complete",samples)
            for work in d["works"].values():
                for link in work["links"]:
                    if link["source_id"]==sid and link["catalog_id"] in {x["id"] for x in samples}:
                        link["state"]="verified" if link["catalog_id"] in qualified else "unavailable"
                        if link["state"]=="verified":link["last_ok"]=time.time()
            atomic(ledger,d)
            print("PROBE_STATE",sid,d["sources"][sid]["state"],len(qualified),flush=True)
        if d["sources"][sid]["state"]!="probation" or len(qualified)<5:continue
        canary=[]
        for ident in qualified[-5:]:
            sample=probe(rows[ident],cfg);canary.append(sample)
            print("CANARY",sid,json.dumps(sample),flush=True)
        with (cat/"ledger_write.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            d=json.loads(ledger.read_text())
            if d["sources"][sid]["state"]=="probation":
                d["sources"][sid]=source_state(d["sources"][sid],"canary",time.time(),"independent input canary",canary)
            for work in d["works"].values():
                for link in work["links"]:
                    for sample in canary:
                        if link["source_id"]==sid and link["catalog_id"]==sample["id"]:
                            link["state"]="verified" if sample["av_ok"] else "unavailable"
                            if sample["av_ok"]:link["last_ok"]=time.time()
            atomic(ledger,d);atomic(cat/"source_coverage.json",report(d))
            evidence[sid]={"samples":canary,"state":d["sources"][sid]["state"]}
            atomic(cat/"source_canary_receipt.json",evidence)
            print("CANARY_STATE",sid,d["sources"][sid]["state"],flush=True)
if __name__=="__main__":main()
