"""Independent manual-source audit and playable MP4 projection. No embed execution."""
import json,hashlib,time,threading,concurrent.futures,urllib.parse
from pathlib import Path
from collections import Counter
import validate_catalog as v
import cine_catalog_store as store
SOURCE=Path("minhas_fontes_cine.txt")
OUTPUT=Path("generated/cine_sanitized.json")
REPORT=Path("generated/cine_sanitized_audit.json")
MAX_CANDIDATES=120
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def sanitize(rows,probe):
    accepted=[];rejected=[];seen=set()
    for row in rows:
        url=row.get("url360","")
        if url in seen:continue
        seen.add(url)
        if len(seen)>MAX_CANDIDATES:
            rejected.append({"id":row.get("id",""),"reason":"budget_deferred"});continue
        if not urllib.parse.urlsplit(url).path.lower().endswith(".mp4"):
            rejected.append({"id":row.get("id",""),"reason":"native_cinema_mp4_required"});continue
        accepted.append(row)
    def check(row):
        result,reason=probe(row,"movies")
        if result is not None and store.accepted(result):
            clean={k:result[k] for k in ("id","title","category","duration","series","season","episode","description","origin_url","url360","width","height","profile","video_codec","audio_codec","audio_language","validation","direct_stream","license","rights_reference") if k in result}
            # Only the verified origin is exposed. Never publish raw HTML, tokens, or arbitrary external posters.
            for k in ("rights_reference","license"):
                if k in clean:
                    u=urllib.parse.urlsplit(str(clean[k]))
                    if u.scheme!="https" or u.query or u.fragment or u.username or u.password:clean.pop(k)
            clean.update(stream_url=clean["origin_url"],stream_type="direct",priority=1,source="manual_public",source_input=SOURCE.name)
            return clean,None
        return None,{"id":row.get("id",""),"reason":reason if result is None else "catalog_contract_rejected"}
    good=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        for result,failure in pool.map(check,accepted):
            if result:good.append(result)
            else:rejected.append(failure)
    return store.merge({"items":good}),rejected
def main():
    source_hash=digest(SOURCE)
    # Space outbound collection reads; existing isolated UID firewall protects redirects and FFmpeg child requests.
    lock=threading.Lock();last=[0.0];original=v.read
    def paced(url):
        with lock:
            delay=max(0,0.5-(time.monotonic()-last[0]))
            if delay:time.sleep(delay)
            last[0]=time.monotonic()
        return original(url)
    v.read=paced
    rows=v.manual("movies")
    good,rejected=sanitize(rows,v.probe)
    if digest(SOURCE)!=source_hash:raise RuntimeError("source changed during audit")
    OUTPUT.parent.mkdir(exist_ok=True)
    store.write(OUTPUT,{"schema":1,"source_sha256":source_hash,"scope":"validated_manual_direct","items":good})
    audit=v.SOURCE_AUDIT.get("movies",[])
    report={"schema":1,"source_sha256":source_hash,"source_lines":len(audit),"source_audit":audit,"candidates":len(rows),"approved":len(good),"rejected":rejected,"reason_counts":dict(Counter(x["reason"] for x in rejected))}
    store.write(REPORT,report)
    print("SANITIZED",len(good),"SOURCE_LINES",len(audit),"CANDIDATES",len(rows),flush=True)
if __name__=="__main__":main()
