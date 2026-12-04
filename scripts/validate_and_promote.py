#!/usr/bin/env python3
"""Bounded per-item A/V admission for existing approved NASC sources.
Never grants an entire provider active status from one item or fabricates language.
Receipts contain no media URLs or keys. Run from the Twist deployment directory.
"""
import argparse, collections, concurrent.futures, fcntl, hashlib, json, os, pathlib, re, shutil, subprocess, time
from urllib.parse import urlencode, quote
import lazy_catalog as lc
from source_ledger import atomic, seed, active_rows

BASE=pathlib.Path.home()/"nasc-twist"
def probe(url,row):
    try:
        p=subprocess.run(["ffprobe","-v","error","-rw_timeout","4000000","-analyzeduration","1000000","-probesize","500000","-show_streams","-show_format","-of","json",url],capture_output=True,timeout=6)
        if p.returncode:return {"ok":False,"reason":"ffprobe_exit"}
        d=json.loads(p.stdout); v=next((x for x in d["streams"] if x.get("codec_type")=="video"),None)
        audio=[x for x in d["streams"] if x.get("codec_type")=="audio"]
        if not v or not audio or not v.get("width") or not v.get("height"):return {"ok":False,"reason":"missing_av"}
        a=audio[0]; lang=str(a.get("tags",{}).get("language","und")).lower()
        if lang not in ("pt","pt-br","por","und",""):return {"ok":False,"reason":"audio_track_not_portuguese"}
        dur=lc.duration(d.get("format",{}).get("duration"))
        if row["kind"]=="cine" and dur<(900 if row["work_type"]=="episode" else 3000):return {"ok":False,"reason":"duration_unconfirmed_or_short"}
        return {"ok":True,"video":v["codec_name"],"audio":a["codec_name"],"width":v["width"],"height":v["height"],"audio_track_language":lang or "und","language_evidence":row.get("language_evidence"),"duration":dur,"checked_at":time.time(),"scope":"stream_metadata_probe"}
    except subprocess.TimeoutExpired:return {"ok":False,"reason":"timeout_6s"}
    except Exception as e:return {"ok":False,"reason":type(e).__name__}

def check(row,cfg):
    try:
        urls=lc.resolve(row,cfg)
        if row["kind"]=="cine":urls=[u for u in urls if u.lower().endswith(".mp4")]
        if not urls:return row,{"ok":False,"reason":"no_eligible_mp4_or_stream"}
        last={"ok":False,"reason":"no_stream"}
        for u in urls[:1]:
            last=probe(u,row)
            if last["ok"]:break
        return row,last
    except Exception as e:return row,{"ok":False,"reason":type(e).__name__}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--base",type=pathlib.Path,default=BASE)
    p.add_argument("--cine-probes",type=int,default=12)
    p.add_argument("--new-metadata",type=int,default=12)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args(); b=a.base;c=b/"catalog";os.umask(0o077)
    cfg=json.loads((b/"catalog_sources.json").read_text())
    idx=json.loads((b/"catalog_index.json").read_text())
    ledger=json.loads((c/"source_ledger.json").read_text())
    existing={r["id"]:r for r in idx["items"]}
    rows=[r for r in existing.values() if r.get("state")=="metadata_only" and r.get("language")=="pt-BR" and r.get("authorization") in ("official_publisher_candidate","item_license_declared")]
    tv=[r for r in rows if r["kind"]=="tv"]
    discovery=json.loads((c/"tv_discovery_br.json").read_text())
    # Keep the BR/PT join and publisher admission of the existing indexer.
    try:
        fresh,br,pt=lc.tv_index(cfg)
        tv=list({r["id"]:r for r in tv+fresh}.values())
        print("TV_DISCOVERY",len(discovery),"BR_ROWS",br,"PT_IDS",pt,"eligible",len(tv),flush=True)
    except Exception as e:print("TV_DISCOVERY_ERROR",type(e).__name__,flush=True)
    cine=[r for r in rows if r["kind"]=="cine"]
    ids={}
    for phrase in ("dublado","filme completo dublado","mazzaropi","faroeste dublado","seriado dublado"):
        q='mediatype:movies AND licenseurl:* AND (title:"'+phrase+'" OR subject:"'+phrase+'")'
        try:
            j=lc.get_json(cfg["cine"]["search_endpoint"]+"?"+urlencode({"q":q,"fl[]":"identifier","rows":1000,"page":1,"output":"json"}))["response"]
            print("ARCHIVE_QUERY",phrase,"hits",j.get("numFound"),flush=True)
            for x in j["docs"]:
                i=x.get("identifier","")
                if lc.IDENT.fullmatch(i):ids.setdefault(i,None)
        except Exception as e:print("ARCHIVE_QUERY_ERROR",phrase,type(e).__name__,flush=True)
    known={r.get("archive_identifier") for r in cine}
    # Recover historical IDs first, then new discoveries. Bound the batch for 1GB RAM.
    hist=[r.get("archive_identifier") for r in existing.values() if r.get("state")=="historical_candidate" and r.get("archive_identifier")]
    candidates=list(dict.fromkeys(hist[:a.new_metadata//2]+[i for i in ids if i not in known]))[:a.new_metadata]
    def meta(i):
        try:return lc.archive_row(i,lc.archive_meta(i),cfg)
        except Exception:return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        new=[r for r in pool.map(meta,candidates) if r]
    print("ARCHIVE_METADATA",len(candidates),"eligible",len(new),flush=True)
    cine=list({r["id"]:r for r in new+cine}.values())
    # Prefer unverified records for expansion, but also sample an active item.
    def is_active(r):return bool(active_rows(ledger,r["id"],existing))
    cine.sort(key=lambda r:(is_active(r),r["id"]))
    batch=tv[:49]+cine[:a.cine_probes]
    receipts=[]; good=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        for row,result in pool.map(lambda r:check(r,cfg),batch):
            receipt=dict(result,id=row["id"],kind=row["kind"],work_type=row.get("work_type"))
            receipts.append(receipt)
            if result["ok"]:good.append(row)
            print("PROBE",row["kind"],row["id"],result["ok"],result.get("reason","av_metadata_ok"),flush=True)
    stamp=int(time.time())
    atomic(c/("batch_validation_"+str(stamp)+".json"),{"schema":1,"checked_at":stamp,"receipts":receipts,"physical_playback":False})
    if a.apply and good:
        with (c/"ledger_write.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            ip=b/"catalog_index.json";lp=c/"source_ledger.json"
            doc=json.loads(ip.read_text());d=json.loads(lp.read_text())
            out={r["id"]:r for r in doc["items"]}
            accepted=[]
            for r in good:
                sid=r.get("source_id") or ("archive_pt" if r["kind"]=="cine" else "iptv_org_br")
                if d["sources"].get(sid,{}).get("state")!="active":continue
                out[r["id"]]=r;accepted.append(r)
            merged=dict(doc,items=list(out.values()))
            d=seed(merged,cfg,d)
            for r in accepted:
                sid=r.get("source_id") or ("archive_pt" if r["kind"]=="cine" else "iptv_org_br")
                work=d["works"][d["aliases"][r["id"]]]
                for link in work["links"]:
                    if link["catalog_id"]==r["id"] and link["source_id"]==sid:
                        link.update(state="verified",last_ok=time.time(),verification_scope="ffprobe_av_metadata")
            backup=c/("batch_backup_"+str(stamp));backup.mkdir(mode=0o700)
            for f in (ip,lp):shutil.copy2(f,backup/f.name)
            try:atomic(ip,merged);atomic(lp,d)
            except BaseException:
                for f in (ip,lp):
                    tmp=f.with_suffix(".restore");shutil.copy2(backup/f.name,tmp);os.replace(tmp,f)
                raise
            print("PROMOTED_OR_REVALIDATED",len(accepted),flush=True)
            eligible={r["id"]:r for r in out.values() if r.get("state")=="metadata_only" and r.get("language")=="pt-BR"}
            print("ACTIVE",dict(collections.Counter(r["kind"]+":"+str(r.get("work_type")) for i,r in eligible.items() if active_rows(d,i,eligible))),flush=True)
    print("SUMMARY",len(batch),len(good),dict(collections.Counter(r.get("reason","ok") for r in receipts)),flush=True)
if __name__=="__main__":main()
