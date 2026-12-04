"""Persistent validated catalog with a bounded API16 projection."""
import argparse,json,math,re,urllib.parse,hashlib
from pathlib import Path
MAX_MASTER=2000
DEVICE_MAX=60
DEVICE_BYTES=240*1024
def load(path):
    p=Path(path)
    if not p.exists():return {"schema":1,"items":[]}
    x=json.loads(p.read_text(encoding="utf-8"))
    if x.get("schema")!=1 or not isinstance(x.get("items"),list):raise ValueError("invalid catalog schema")
    return x
def accepted(row):
    try:
        if row.get("validation")!="runner_probe" or row.get("direct_stream") is not True:return False
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",row["id"]):return False
        if not str(row.get("title","")).strip():return False
        d=float(row["duration"])
        episode=row.get("category")=="Séries"
        if row.get("category") not in ("Filmes","Séries") or not math.isfinite(d) or d<(900 if episode else 2700):return False
        if episode and not (str(row.get("series","")).strip() and type(row.get("season")) is int and row["season"]>=0 and type(row.get("episode")) is int and row["episode"]>0):return False
        u=urllib.parse.urlsplit(row.get("origin_url") or row.get("url360") or "")
        if u.scheme not in ("https","http") or not u.hostname or u.username or u.password or u.query or u.fragment or not u.path.lower().endswith(".mp4"):return False
        return row.get("video_codec")=="h264" and row.get("profile") in ("Baseline","Constrained Baseline","Main") and row.get("audio_codec") in ("aac","mp3") and 0<int(row["width"])<=854 and 0<int(row["height"])<=480
    except (KeyError,ValueError,TypeError,OverflowError):return False
def merge(*sources):
    by_url={};ids=set()
    for source in sources:
        for row in source["items"]:
            if not accepted(row):continue
            x=dict(row);u=x.get("origin_url") or x["url360"]
            if x["id"] in ids or u in by_url:continue
            x["origin_url"]=u;x["url360"]=u;x["stream_url"]=u
            by_url[u]=x;ids.add(x["id"])
    return list(by_url.values())[:MAX_MASTER]
def payload(rows,scope):
    return {"schema":1,"status":"ready" if rows else "no_compatible_sources","strict_cinema":True,"storage":"direct_stream_index","scope":scope,"items":rows}
def encoded(x):
    return (json.dumps(x,ensure_ascii=False,separators=(",",":"))+"\n").encode("utf-8")
def write(path,data):
    p=Path(path);tmp=p.with_suffix(".tmp");tmp.write_bytes(encoded(data));tmp.replace(p)
def project(master,prior):
    # Keep working entries available in their existing order; fill spare slots.
    ids={x["id"]:x for x in master}
    priority=[x for x in master if x.get("priority",0) in (1,100)]
    priority_ids={x["id"] for x in priority}
    old=priority+[ids[x["id"]] for x in prior["items"] if x["id"] in ids and x["id"] not in priority_ids]
    used={x["id"] for x in old}
    rows=[]
    for x in old+[x for x in master if x["id"] not in used]:
        if len(rows)>=DEVICE_MAX:break
        if len(encoded(payload(rows+[x],"legacy_device_window")))>DEVICE_BYTES:continue
        rows.append(x)
    return rows
def append_sanitized(rows,path="generated/cine_sanitized.json",source="minhas_fontes_cine.txt"):
    # Preserve existing IDs and URLs. Stale or malformed output cannot change the working catalog.
    try:
        p=Path(path)
        if not p.is_file():return rows
        manifest=load(p)
        if manifest.get("source_sha256")!=hashlib.sha256(Path(source).read_bytes()).hexdigest():return rows
        candidate=merge(manifest)
        known={x["id"]:x for x in rows}
        by_url={x["origin_url"]:x for x in rows}
        result=[dict(x) for x in rows]
        current={x["id"]:x for x in result}
        for x in candidate:
            if x.get("stream_type")!="direct":continue
            existing=known.get(x["id"]) or by_url.get(x["origin_url"])
            if existing:
                current[existing["id"]]["priority"]=1
                continue
            if len(result)>=MAX_MASTER:break
            if any(y["id"]==x["id"] or y["origin_url"]==x["origin_url"] for y in result[len(rows):]):continue
            result.append(dict(x,priority=1))
        return sorted(result,key=lambda x:0 if x.get("priority") in (1,100) else 1)
    except (ValueError,OSError,KeyError,TypeError):return rows

def portuguese(lang):
    return str(lang or "").strip().lower().replace("_","-") in ("por","pt","pt-br","pt-pt","pob","portuguese","português")
def clean_title(value):
    import html
    value=html.unescape(re.sub(r"<[^>]+>"," ",str(value or "")))
    value=re.sub(r"(?i)\s*[\[(]?(?:1080p|720p|480p|360p|h264|x264|web-dl|dvdrip|brrip|dublado|legendado)[\])]?\s*$","",value)
    return re.sub(r"\s+"," ",value).strip(" -_.")[:150]
def pt_cine(row):
    if not portuguese(row.get("audio_language")):return False
    if not accepted(row):return False
    title=clean_title(row.get("title"))
    if not title or re.search(r"(?i)\b(trailer|teaser|preview|sample|clip|entrevista|interview|ceremony|cerimônia|newsreel|excerpt|making.of|compilation|compilação|music video|videoclipe|full album|documentary|documentário)\b",title):return False
    # Require a genuine film/episode classification; old untagged rows are quarantined.
    return True
def pt_tv(row):
    return portuguese(row.get("audio_language"))
def curate_cine(rows):
    out=[]
    for row in rows:
        if not pt_cine(row):continue
        x=dict(row)
        x["title"]=clean_title(x["title"])
        if x["category"]=="Séries":
            x["series"]=clean_title(x["series"])
            x["title"]=f'{x["series"]} — T{x["season"]:02d}E{x["episode"]:02d}'
        # Preserve only a real image reference, never label generated placeholders as covers.
        if not x.get("poster_origin") and str(x.get("poster","")).startswith(("https://","http://")):x["poster_origin"]=x["poster"]
        out.append(x)
    return out
def curate_tv(rows):
    cats={"news":"Notícias","news;general":"Notícias","sports":"Esportes","kids":"Infantil","entertainment":"Entretenimento","movies":"Filmes","series":"Séries","music":"Música","documentary":"Documentários","general":"TV Aberta","education":"Educação","legislative":"Legislativo","religious":"Religioso","religion":"Religioso"}
    out=[]
    for row in rows:
        if not pt_tv(row):continue
        x=dict(row);x["title"]=clean_title(x.get("title"))
        c=str(x.get("category","")).strip();x["category"]=cats.get(c.casefold(),c if c in cats.values() else "Outros")
        if x.get("id")=="sbt_news":x["category"]="Notícias"
        if x["title"]:out.append(x)
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("mode",choices=["prepare","publish"])
    ap.add_argument("--result",default="cine_catalog.json")
    a=ap.parse_args()
    prior=load("cine_catalog.json");master=load("cine_catalog_full.json")
    manual=load("movies_validated.json")
    # Only independently validated direct media can enter; never convert metadata into playback claims.
    manual["items"]=[dict(x,priority=1,source_input="minhas_fontes_cine.txt") for x in manual["items"] if x.get("source")=="manual_public" or x.get("source")=="archive_org"]
    if a.mode=="prepare":
        write("cine_catalog.json",payload(curate_cine(append_sanitized(merge(manual,master,prior))),"discovery_workspace"));return
    rows=curate_cine(append_sanitized(merge(manual,master,prior,load(a.result))))
    write("cine_catalog_full.json",payload(rows,"master_validated"))
    p=Path("cine_catalog_playable.jsonl");tmp=p.with_suffix(".incoming")
    with tmp.open("wb") as f:
        for row in rows:f.write(encoded(row))
    if tmp.stat().st_size>4*1024*1024:raise ValueError("playable index byte limit")
    tmp.replace(p)
    device=project(rows,prior)
    write("cine_catalog.json",payload(device,"legacy_device_window"))
    f=sum(x["category"]=="Filmes" for x in rows);e=len(rows)-f
    write("cine_catalog_counts.json",{"schema":1,"films":f,"episodes":e,"device_items":len(device),"target_films":200,"target_episodes":300,"target_reached":f>=200 and e>=300})
    print("CATALOG_MASTER",f,e,"DEVICE",len(device),flush=True)
if __name__=="__main__":main()
