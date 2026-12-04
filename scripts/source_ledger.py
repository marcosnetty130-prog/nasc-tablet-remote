"""Persistent source/identity ledger. No media URLs or secrets in health records."""
import argparse, hashlib, json, os, re, time, unicodedata, tempfile
from pathlib import Path
from collections import Counter,defaultdict
DAY=86400
STATES={"candidate","probation","active","degraded","down","retired"}
def atomic(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=".source-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(obj,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        if path.exists():
            previous=path.with_suffix(".previous.json")
            tmp=previous.with_suffix(".incoming")
            tmp.write_bytes(path.read_bytes());tmp.chmod(0o600);os.replace(tmp,previous)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)
def normalized(value):
    return " ".join(re.findall(r"[a-z0-9]+",unicodedata.normalize("NFKD",str(value)).encode("ascii","ignore").decode().lower()))
def identity(row):
    kind=row["kind"]
    if kind=="tv":
        native=row.get("tvg_id") or row.get("channel_id")
        return "tv:"+str(native).lower() if native else "legacy:"+row["id"]
    imdb=row.get("imdb_id")
    episode=(row.get("season"),row.get("episode"))
    suffix=":"+str(episode[0])+":"+str(episode[1]) if row.get("work_type")=="episode" else ""
    if isinstance(imdb,str) and re.fullmatch(r"tt\d{7,12}",imdb):return kind+":"+imdb+suffix
    year=str(row.get("year",""))
    if re.fullmatch(r"(18|19|20)\d{2}",year) and normalized(row.get("title","")):
        return kind+":"+normalized(row.get("series") or row["title"])+":"+year+suffix
    return "legacy:"+row["id"]
def new_id(row):
    return "work_"+hashlib.sha256(identity(row).encode()).hexdigest()[:24]
def source_state(state,event,now,reason="",samples=None):
    s=dict(state);old=s.get("state","candidate")
    if old not in STATES:raise ValueError("state")
    s.setdefault("state",old);s["checked_at"]=now;s["reason"]=reason[:200]
    if old=="retired":return s
    if event=="sentinel_ok":
        s["consecutive_timeouts"]=0
        if old=="down":s["state"]="probation";s["cooldown_until"]=0
    elif event in ("dns","404","stopped","bad_body"):
        s["state"]="down"
    elif event=="timeout":
        s["consecutive_timeouts"]=s.get("consecutive_timeouts",0)+1
        if s["consecutive_timeouts"]>=3:s["state"]="down"
    elif event=="probe":
        if samples is None or len(samples)!=10:raise ValueError("ten samples required")
        good=sum(bool(x.get("av_ok")) for x in samples)
        compatible=any(x.get("av_ok") and x.get("h264_aac") for x in samples)
        s["probe_ok"]=good;s["probe_total"]=10
        s["state"]="probation" if good>=8 and compatible else "down"
        if s["state"]=="probation":s["probe_passed_at"]=now;s["down_since"]=None;s["consecutive_timeouts"]=0
    elif event=="canary":
        if samples is None or len(samples)!=5:raise ValueError("five samples required")
        good=sum(bool(x.get("av_ok")) for x in samples)
        s["canary_ok"]=good;s["canary_total"]=5
        if good/5<.30:s["state"]="down"
        elif good/5<.70:s["state"]="degraded"
        elif old in ("active","degraded") or (old=="probation" and s.get("probe_ok",0)>=8 and s.get("probe_total")==10 and s.get("probe_passed_at")):s["state"]="active";s["last_ok"]=now
    elif event=="stale" and old=="active":s["state"]="degraded"
    elif event=="tick":
        if old=="down" and now-s.get("down_since",now)>=30*DAY:s["state"]="retired"
    else:
        if event not in ("sentinel_ok","stale","tick"):raise ValueError("event")
    if s["state"]=="down":
        if old!="down":s["down_since"]=now;s["cooldown_until"]=now+1800
    elif s["state"] in ("active","degraded"):s["down_since"]=None
    return s
def seed(doc,cfg,old=None,now=None):
    now=time.time() if now is None else now
    data=old or {"schema":1,"sources":{},"works":{},"aliases":{}}
    for s in cfg["sources"]:
        data["sources"].setdefault(s["id"],{"state":"candidate","category":s["category"],"policy":s["policy"],"created_at":now})
    by_key={w["identity"]:i for i,w in data["works"].items()}
    for row in doc["items"]:
        original=row["id"];key=identity(row)
        i=data["aliases"].get(original) or by_key.get(key) or original
        w=data["works"].setdefault(i,{"identity":key,"kind":row["kind"],"title":row["title"],"poster":row.get("poster") or row.get("logo"),"links":[],"first_seen":now})
        data["aliases"][original]=i;by_key[key]=i
        sid=row.get("source_id") or ("archive_pt" if row["kind"]=="cine" else "iptv_org_br")
        native=row.get("archive_identifier") or row.get("tvg_id") or original
        if not any(l["source_id"]==sid and l["native_id"]==native for l in w["links"]):
            w["links"].append({"source_id":sid,"native_id":native,"catalog_id":original,"state":"unverified","last_ok":None})
        w["last_seen"]=now
    return data
def eligible(data,ident):
    w=data["works"].get(data["aliases"].get(ident,ident),{})
    def admitted(l):
        if l["state"]!="verified":return False
        state=data["sources"].get(l["source_id"],{}).get("state")
        if l.get("verification_scope")=="batch_decoded_av":
            return state not in (None,"retired") and bool(batch_hashes(l))
        return state=="active"
    return [l for l in w.get("links",[]) if admitted(l)][:3]
def batch_hashes(link,now=None):
    now=time.time() if now is None else now
    return [r["url_sha256"] for r in link.get("batch_receipts",[]) if r.get("ok") is True and r.get("http_status")==200 and r.get("video_frames",0)>0 and r.get("audio_frames",0)>0 and 0<=now-r.get("checked_at",0)<=DAY and re.fullmatch(r"[0-9a-f]{64}",r.get("url_sha256",""))]
def active_rows(data,ident,rows):
    """Resolve only verified links whose source is active; preserve the public ID."""
    result=[]
    for link in eligible(data,ident):
        row=rows.get(link["catalog_id"])
        if not row:continue
        sid=row.get("source_id") or ("archive_pt" if row.get("kind")=="cine" else "iptv_org_br")
        if sid==link["source_id"]:
            result.append(dict(row,_batch_url_sha256=batch_hashes(link)) if link.get("verification_scope")=="batch_decoded_av" else row)
    return result
def report(data):
    counts=Counter(s["state"] for s in data["sources"].values())
    kinds=defaultdict(lambda:{"ids":0,"servable":0,"redundant":0,"sources":Counter()})
    for i,w in data["works"].items():
        k=kinds[w["kind"]];k["ids"]+=1;links=eligible(data,i)
        sources={l["source_id"] for l in links}
        k["servable"]+=bool(sources);k["redundant"]+=len(sources)>=2
        for s in sources:k["sources"][s]+=1
    for k in kinds.values():
        k["coverage"]="partial" if len(k["sources"])<3 or k["servable"]!=k["ids"] else "covered"
        k["concentration_pass"]=None if k["ids"]<20 else (bool(k["servable"]) and max(k["sources"].values(),default=0)/k["servable"]<=.25)
        k["concentration_status"]="not_evaluated" if k["ids"]<20 else ("pass" if k["concentration_pass"] else "fail")
    return {"source_states":dict(counts),"categories":dict(kinds),"candidates":[i for i,s in data["sources"].items() if s["state"] in ("candidate","probation")]}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=Path.home()/"nasc-twist");a=p.parse_args()
    os.umask(0o077);b=a.base;path=b/"catalog/source_ledger.json"
    old=json.loads(path.read_text()) if path.exists() else None
    data=seed(json.loads((b/"catalog_index.json").read_text()),json.loads((b/"catalog_sources.json").read_text()),old)
    atomic(path,data);r=report(data);atomic(b/"catalog/source_coverage.json",r);print(json.dumps(r,ensure_ascii=False))
