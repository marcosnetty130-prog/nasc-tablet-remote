#!/usr/bin/env python3
"""Revalidate authorized catalog items; never infer rights from HTTP success."""
import argparse, collections, concurrent.futures as F, contextlib, hashlib, json, os, re, subprocess, time
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
import lazy_catalog as lc
from source_ledger import atomic, seed

BASE=Path.home()/"nasc-twist"
PHRASES=("mazzaropi","bang bang dublado","faroeste dublado","ação dublado","romance dublado","comédia dublado","seriado dublado","séries clássicas dubladas","filme completo dublado","cinema brasileiro")
PT={"pt","pt-br","por","pob","portuguese"}
def read(path,default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
def fingerprint(url):
    return hashlib.sha256(url.encode()).hexdigest()
def http_ok(url):
    # GET, not a full download; close immediately after headers.
    with urlopen(Request(url,headers={"User-Agent":"NASC probe/2"}),timeout=5) as r:
        return r.status==200 and urlsplit(r.geturl()).scheme=="https"
def probe(url,row):
    now=time.time()
    try:
        if not http_ok(url):return {"ok":False,"reason":"http_not_200"}
        p=subprocess.run(["nice","-n","19","ffprobe","-v","error","-threads","1","-rw_timeout","5000000","-analyzeduration","1200000","-probesize","500000","-read_intervals","%+2","-show_frames","-show_streams","-show_format","-show_entries","frame=media_type,stream_index:stream=index,codec_type,codec_name,width,height:stream_tags=language:format=duration","-of","json",url],capture_output=True,timeout=12)
        if p.returncode or p.stderr.strip():return {"ok":False,"reason":"ffprobe_error"}
        d=json.loads(p.stdout)
        v=next((s for s in d["streams"] if s["codec_type"]=="video"),None)
        a=next((s for s in d["streams"] if s["codec_type"]=="audio"),None)
        if not v or not a or not v.get("width") or not v.get("height"):return {"ok":False,"reason":"missing_av"}
        frames=collections.Counter(f.get("stream_index") for f in d.get("frames",[]))
        if not frames[v["index"]] or not frames[a["index"]]:return {"ok":False,"reason":"no_decoded_av_frames"}
        lang=str(a.get("tags",{}).get("language","und")).lower()
        if lang not in PT and not (lang in ("und","") and row.get("language")=="pt-BR" and row.get("language_evidence")):return {"ok":False,"reason":"language"}
        dur=lc.duration(d.get("format",{}).get("duration"))
        if row["kind"]=="cine" and dur<(900 if row["work_type"]=="episode" else 3000):return {"ok":False,"reason":"duration"}
        return {"ok":True,"http_status":200,"checked_at":now,"url_sha256":fingerprint(url),"video":v["codec_name"],"audio":a["codec_name"],"width":v["width"],"height":v["height"],"video_frames":frames[v["index"]],"audio_frames":frames[a["index"]],"audio_track_language":lang or "und","language_evidence":row.get("language_evidence"),"duration":dur,"scope":"decoded_av_sample_not_full_playback"}
    except subprocess.TimeoutExpired:return {"ok":False,"reason":"timeout_12s"}
    except Exception as e:return {"ok":False,"reason":type(e).__name__}
def artwork_ok(url):
    try:
        u=urlsplit(url)
        if u.scheme!="https" or not u.hostname or u.username or u.password:return False
        with urlopen(Request(url,headers={"User-Agent":"NASC artwork/1"}),timeout=3) as r:
            head=r.read(16)
            return r.status==200 and (head.startswith((b"\x89PNG\r\n\x1a\n",b"\xff\xd8\xff",b"GIF87a",b"GIF89a")) or (head.startswith(b"RIFF") and head[8:12]==b"WEBP"))
    except Exception:return False
def check(row,cfg):
    try:
        urls=lc.resolve(row,cfg)
        if row["kind"]=="tv":
            from hls_variant import choose
            selected=[]
            for url in urls:
                try:
                    if ".m3u8" in urlsplit(url).path.lower():
                        url=choose(lc.fetch(url).decode("utf-8-sig"),url,360,lambda u:lc.permitted(u,lc.publisher_domains(cfg,row.get("source_id","iptv_org_br"))))
                    selected.append(url)
                except Exception:continue
            urls=selected
        receipts=[probe(u,row) for u in dict.fromkeys(urls)]
        if any(r.get("ok") for r in receipts):row=dict(row,artwork_verified=artwork_ok(row.get("logo") or row.get("poster") or ""))
        return row,receipts or [{"ok":False,"reason":"no_eligible_url"}]
    except Exception as e:return row,[{"ok":False,"reason":type(e).__name__}]
def authorized(r):
    return r.get("state")=="metadata_only" and r.get("language")=="pt-BR" and ((r.get("kind")=="tv" and r.get("country")=="BR" and r.get("resolver")=="tv" and r.get("authorization")=="official_publisher_candidate") or (r.get("kind")=="cine" and r.get("resolver")=="archive" and r.get("work_type") in ("film","episode") and r.get("authorization")=="item_license_declared"))
def discover(base,cfg,existing,pages,max_metadata,offset=0):
    tv=[r for r in existing if authorized(r) and r["kind"]=="tv"]
    cine=[r for r in existing if authorized(r) and r["kind"]=="cine"]
    try:tv+=lc.tv_index(cfg)[0]
    except Exception as e:print("TV_DISCOVERY_ERROR",type(e).__name__,flush=True)
    historical=read(base/"data/historical_candidates.json",{"items":[]})["items"]
    ids={r.get("archive_identifier"):None for r in historical+existing if r.get("archive_identifier")}
    known={r.get("archive_identifier") for r in cine}
    for page in range(1,pages+1):
        for phrase in PHRASES:
            q='mediatype:movies AND licenseurl:* AND (title:"'+phrase+'" OR subject:"'+phrase+'")'
            try:
                doc=lc.get_json(cfg["cine"]["search_endpoint"]+"?"+urlencode({"q":q,"fl[]":"identifier","rows":100,"page":page,"output":"json"}))
                for x in doc["response"]["docs"]:
                    i=x.get("identifier","")
                    if lc.IDENT.fullmatch(i):ids.setdefault(i,None)
            except Exception as e:print("ARCHIVE_QUERY_ERROR",type(e).__name__,flush=True)
    def metadata(i):
        try:return lc.archive_row(i,lc.archive_meta(i),cfg)
        except Exception:return None
    todo=[i for i in ids if i not in known]
    if todo:
        off=offset%len(todo);todo=todo[off:]+todo[:off]
    with F.ThreadPoolExecutor(max_workers=3) as pool:
        for row in pool.map(metadata,todo[:max_metadata]):
            if row:cine.append(row)
    return list({r["id"]:r for r in tv+cine if authorized(r)}.values())
@contextlib.contextmanager
def ledger_lock(path):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a") as lock:
        if os.name!="nt":
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX)
        yield
def apply(base,cfg,results):
    cat=base/"catalog";ip=base/"catalog_index.json";lp=cat/"source_ledger.json"
    with ledger_lock(cat/"ledger_write.lock"):
        doc=read(ip,{"schema":1,"state":"metadata_only","items":[]})
        d=read(lp,{"schema":1,"sources":{},"works":{},"aliases":{}})
        out={r["id"]:r for r in doc["items"]}
        good={}
        for row,receipts in results:
            passed=[x for x in receipts if x.get("ok")]
            if passed:
                row=dict(row)
                if row["kind"]=="cine":row["duration"]=passed[0]["duration"]
                out[row["id"]]=row;good[row["id"]]=passed
        merged=dict(doc,items=list(out.values()))
        d=seed(merged,cfg,d)
        for row,receipts in results:
            if row["id"] not in d["aliases"]:continue
            sid=row.get("source_id") or ("iptv_org_br" if row["kind"]=="tv" else "archive_pt")
            work=d["works"][d["aliases"][row["id"]]]
            for link in work["links"]:
                if link["catalog_id"]!=row["id"] or link["source_id"]!=sid:continue
                if row["id"] in good:
                    link.update(state="verified",last_ok=time.time(),verification_scope="batch_decoded_av",batch_receipts=good[row["id"]])
                elif link.get("verification_scope")=="batch_decoded_av":
                    from source_ledger import batch_hashes
                    if not batch_hashes(link):link.update(state="unavailable",batch_receipts=[])
        # Publish index before ledger; a crash cannot admit a link without its receipt.
        atomic(ip,merged);atomic(lp,d)
        atomic(cat/"batch_validation_latest.json",{"schema":1,"checked_at":time.time(),"physical_playback":False,"receipts":[{"id":r["id"],"kind":r["kind"],"probes":p} for r,p in results]})
        return len(good)
def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=BASE);p.add_argument("--pages",type=int,default=3);p.add_argument("--max-metadata",type=int,default=750);p.add_argument("--no-discovery",action="store_true");a=p.parse_args()
    os.umask(0o077);b=a.base;cfg=read(b/"catalog_sources.json",{})
    if not cfg.get("sources"):cfg=read(b/"config/catalog_sources.json",cfg)
    existing=read(b/"catalog_index.json",{"items":[]})["items"]
    for kind in ("tv","cine"):
        existing+=read(b/"data"/("catalog_"+kind+".json"),{"items":[]})["items"]
    rows=discover(b,cfg,existing,max(1,a.pages),max(0,a.max_metadata)) if not a.no_discovery else list({r["id"]:r for r in existing if authorized(r)}.values())
    results=[]
    with F.ThreadPoolExecutor(max_workers=3) as pool:
        for row,receipts in pool.map(lambda r:check(r,cfg),rows):
            results.append((row,receipts));print("PROBE",row["id"],[r.get("reason","ok") for r in receipts],flush=True)
    print("BATCH",len(results),"VALIDATED",apply(b,cfg,results),flush=True)
if __name__=="__main__":main()
