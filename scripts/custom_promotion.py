"""Promote only locally decoded, authorized, API16-compatible media with durable receipts."""
import collections,hashlib,json,os,re,shutil,subprocess,time
from pathlib import Path
CAP=2*1024**3
RESERVE=4*1024**3
ID=re.compile(r"custom_[a-f0-9]{20}")
SHA=re.compile(r"[a-f0-9]{64}")
PT={"pt","por","pt-br","pt_br","ptbr","portuguese","português","portugues"}
def atomic(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    tmp=path.with_suffix(".incoming")
    fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,"w") as f:
        json.dump(obj,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
def read(path,default=None):
    try:return json.loads(path.read_text())
    except (OSError,ValueError):return default
def verify_output(p,item,input_probe):
    minimum=900 if item.get("work_type")=="episode" else 3000
    if not input_probe.get("sample_decoded") or not minimum<=float(input_probe.get("duration",0))<=21600:
        raise ValueError("input receipt")
    if str(input_probe.get("audio_language","")).lower() not in PT|{"und"} or item.get("language") not in PT|{"pt-BR"}:
        raise ValueError("language receipt")
    q=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file","-read_intervals","%+3","-show_frames","-show_streams","-show_format","-of","json",str(p)],capture_output=True,timeout=30)
    if q.returncode or q.stderr:raise ValueError("output probe")
    d=json.loads(q.stdout)
    v=next(x for x in d["streams"] if x["codec_type"]=="video" and not x.get("disposition",{}).get("attached_pic"))
    a=next(x for x in d["streams"] if x["codec_type"]=="audio")
    frames=collections.Counter(f.get("stream_index") for f in d["frames"])
    duration=float(d["format"]["duration"])
    if not (frames[v["index"]]>0 and frames[a["index"]]>0 and v["codec_name"]=="h264" and v.get("profile") in ("Baseline","Constrained Baseline","Main") and 0<int(v["level"])<=30 and v["pix_fmt"]=="yuv420p" and (v["width"],v["height"])==(854,480) and a["codec_name"]=="aac" and a.get("profile")=="LC" and a["channels"]==2 and a["sample_rate"] in ("44100","48000") and minimum<=duration<=21600 and abs(duration-float(input_probe["duration"]))<=max(1.0,duration*.01)):
        raise ValueError("output codec duration or decode")
    digest=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):digest.update(chunk)
    return {"ok":True,"sample_decoded":True,"video_frames":frames[v["index"]],"audio_frames":frames[a["index"]],"video":"h264","audio":"aac","width":854,"height":480,"duration":duration,"audio_track_language":input_probe["audio_language"],"media_sha256":digest.hexdigest(),"checked_at":time.time()}
def local_receipt(base,row,link=None):
    try:
        ident=row["id"]
        if not ID.fullmatch(ident) or row.get("authorization")!="authorized_download" or row.get("resolver")!="custom_cache" or row.get("language")!="pt-BR":return None
        root=base/"cache/everest_preconvert";p=root/(ident+".mp4")
        d=read(base/"catalog/custom_ingest"/(ident+".json"),{})
        proof=d.get("local_proof",{})
        meta=read(root/(ident+".json"),{})
        st=p.stat()
        if p.is_symlink() or not p.is_file() or d.get("promoted") is not True or d.get("id")!=ident or d.get("source_id")!=row["custom_source_id"] or not proof.get("ok") or not proof.get("sample_decoded") or proof.get("video_frames",0)<=0 or proof.get("audio_frames",0)<=0 or not SHA.fullmatch(proof.get("media_sha256","")) or proof.get("bytes")!=st.st_size or proof.get("mtime_ns")!=st.st_mtime_ns or meta.get("url_sha256")!=proof.get("url_sha256"):return None
        if link is not None and (link.get("verification_scope")!="custom_local_decoded_av" or link.get("local_proof",{}).get("media_sha256")!=proof["media_sha256"]):return None
        return proof
    except (OSError,KeyError,TypeError,ValueError):return None
def promote(base,item,src,staged,result):
    from batch_validate_catalog import ledger_lock
    from source_ledger import seed
    ident=item["id"];sid=src["id"];work=item.get("work_type","film")
    if not ID.fullmatch(ident) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",sid) or item.get("source_id")!=sid or src.get("authorization")!="authorized_download" or not str(src.get("rights_reference","")).strip() or item.get("language") not in PT|{"pt-BR"} or work not in ("film","episode"):
        raise ValueError("authorization")
    if work=="episode" and not (item.get("series") and type(item.get("season")) is int and type(item.get("episode")) is int):raise ValueError("episode metadata")
    root=base/"cache/everest_preconvert"
    if staged.resolve().parent!=root.resolve() or staged.name!=ident+".staged.mp4" or staged.is_symlink():raise ValueError("staged file")
    if result.get("id")!=ident or result.get("source_id")!=sid or not SHA.fullmatch(result.get("selected_url_sha256","")) or not SHA.fullmatch(result.get("download",{}).get("sha256","")) or result.get("download",{}).get("bytes",0)<=0:raise ValueError("download receipt")
    proof=verify_output(staged,item,result["probe"])
    if sum(p.stat().st_size for p in root.glob("*.mp4") if p.is_file())>CAP or shutil.disk_usage(root).free<RESERVE:raise ValueError("storage limit")
    row={k:item[k] for k in ("title","description","year","genres","poster","series","season","episode") if k in item}
    row.update(id=ident,kind="cine",source_id="custom_"+sid,custom_source_id=sid,resolver="custom_cache",state="metadata_only",authorization="authorized_download",rights_reference=src["rights_reference"],license=src["rights_reference"],language="pt-BR",language_evidence=item.get("language_evidence") or "authorized source and decoded Portuguese audio track",work_type=work,category="Séries" if work=="episode" else "Filmes",duration=proof["duration"],artwork_verified=(base/"assets/everest_art"/(ident+".jpg")).is_file())
    lp=base/"catalog/source_ledger.json";ip=base/"catalog_index.json"
    with ledger_lock(base/"catalog/ledger_write.lock"):
        doc=read(ip,{"schema":1,"state":"metadata_only","items":[]})
        ledger=read(lp,{"schema":1,"sources":{},"works":{},"aliases":{}})
        if local_receipt(base,row):return row
        final=root/(ident+".mp4")
        if final.exists():raise ValueError("existing unverified cache entry")
        os.replace(staged,final)
        st=final.stat();proof.update(bytes=st.st_size,mtime_ns=st.st_mtime_ns,url_sha256=result["selected_url_sha256"])
        atomic(root/(ident+".json"),{"bytes":st.st_size,"url_sha256":proof["url_sha256"],"duration":proof["duration"]})
        atomic(base/"catalog/custom_ingest"/(ident+".json"),dict(result,promoted=True,local_proof=proof))
        merged=dict(doc,items=list({r["id"]:r for r in doc["items"]+[row]}.values()))
        ledger=seed({"items":[row]},{"sources":[{"id":row["source_id"],"category":"cine","policy":"authorized_download"}]},ledger)
        ledger["sources"][row["source_id"]].update(state="active",policy="authorized_download",last_ok=time.time())
        w=ledger["works"][ledger["aliases"][ident]]
        link=next(x for x in w["links"] if x["catalog_id"]==ident and x["source_id"]==row["source_id"])
        link.update(state="verified",last_ok=time.time(),verification_scope="custom_local_decoded_av",local_proof=proof)
        atomic(ip,merged);atomic(lp,ledger)
    return row
