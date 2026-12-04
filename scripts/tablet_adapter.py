"""Bridge the validated catalog to the actual Java/Go API16 index contract."""
import argparse,hashlib,json,math,re,urllib.parse
from pathlib import Path
import cine_catalog_store as store
MAX_TV=100
MAX_BYTES=240*1024
def stable_url(s,ext):
    try:
        u=urllib.parse.urlsplit(s)
        return isinstance(s,str) and len(s)<=2048 and not any(ord(c)<33 for c in s) and u.scheme in ("http","https") and u.hostname and not u.username and not u.password and not u.query and not u.fragment and u.port in (None,80 if u.scheme=="http" else 443) and u.path.lower().endswith(ext)
    except (ValueError,TypeError,AttributeError):return False
def identity(url):return "custom_"+hashlib.sha256(url.encode()).hexdigest()[:20]
def text(x,n):return re.sub(r"[\x00-\x1f\x7f]"," ",str(x or "")).strip()[:n]
def from_catalog(row,registry):
    # Catalog contract from the modular validator. Never infer a playable URL from an ID.
    if not isinstance(row,dict) or row.get("validation")!="runner_probe" or row.get("direct_stream") is not True:return None
    kind=row.get("kind")
    if kind not in ("tv","cine"):return None
    source=registry.get(row.get("source_id"))
    if not source or source.get("enabled") is not True:return None
    if source.get("kind")!=kind or not stable_url(row.get("url360"),(".m3u8",) if kind=="tv" else (".mp4",)):return None
    url=row["url360"]
    # Only an explicitly approved media origin with a declared rights reference.
    rights=source.get("rights_reference","")
    if not rights.startswith("https://") or row.get("rights_reference")!=rights or urllib.parse.urlsplit(url).hostname not in source.get("allowed_media_hosts",[]):return None
    clean={k:row[k] for k in ("width","height","video_codec","audio_codec","audio_language","profile","duration","display_aspect_ratio","season","episode","series","year","genre","genres","country","work_verified","work_type","metadata_evidence","license","poster_origin","poster_validation","poster_verified_url","poster_width","poster_height","poster_bytes") if k in row}
    clean.update(id=identity(url),title=text(row.get("title"),150),category=text(row.get("category"),80),description=text(row.get("description"),450),poster="",source="manual_public",source_id=source["id"],rights_reference=rights,validation="runner_probe",direct_stream=True)
    if not clean["title"]:return None
    if kind=="cine":
        clean.update(origin_url=url,url360=url,stream_url=url,priority=1)
        if not clean.get("metadata_evidence"):return None
        if store.pt_cine(clean):return kind,clean
    else:
        try:
            if not (clean["video_codec"]=="h264" and clean["profile"] in ("Baseline","Constrained Baseline","Main") and clean["audio_codec"]=="aac" and type(clean["width"]) is int and type(clean["height"]) is int and 0<clean["width"]<=854 and 0<clean["height"]<=480):return None
        except KeyError:return None
        if not store.pt_tv(clean):return None
        clean.update(url=url,selected_url=url,category=clean["category"] or "Canais")
        return kind,clean
    return None
def approved_registry(doc):
    if doc.get("schema")!=2:raise ValueError("registry schema")
    result={}
    for key,kind in (("tv_sources","tv"),("movie_sources","cine")):
        for x in doc[key]:
            if x["id"] in result:raise ValueError("duplicate source id")
            result[x["id"]]=dict(x,kind=kind)
    return result
def require_load(path):
    if not Path(path).is_file():raise ValueError("required index missing: "+path)
    return store.load(path)
def make_cine(master,legacy,native,external):
    # Existing master first: preserve every original ID and URL or fail closed.
    rows=store.curate_cine(store.merge({"items":store.curate_cine(master["items"])},{"items":store.curate_cine(legacy["items"])},{"items":store.curate_cine(native+external)}))
    have={x["id"]:x["origin_url"] for x in rows}
    if any(have.get(x["id"])!=(x.get("origin_url") or x.get("url360")) for x in master["items"] if store.pt_cine(x)):raise ValueError("existing cinema index would shrink")
    return rows,store.project(rows,legacy)
def make_tv(prior,external):
    rows=store.curate_tv(prior["items"])
    ids={x["id"] for x in rows};urls={x["url"] for x in rows}
    for x in store.curate_tv(external):
        if x["id"] in ids or x["url"] in urls or len(rows)>=MAX_TV:continue
        trial=dict(prior,items=rows+[x])
        if len(store.encoded(trial))>MAX_BYTES:continue
        rows.append(x);ids.add(x["id"]);urls.add(x["url"])
    return dict(prior,items=rows,status="ready" if rows else prior.get("status","no_compatible_sources"))
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--catalog",default="catalog.json")
    ap.add_argument("--native",action="store_true",help="also merge the current approved native cinema feed")
    a=ap.parse_args()
    master=require_load("cine_catalog_full.json");legacy=require_load("cine_catalog.json");tv=require_load("channels_validated.json")
    cfg=approved_registry(json.loads(Path("sources.json").read_text(encoding="utf-8")))
    new_cine=[];new_tv=[];rejected=0
    p=Path(a.catalog)
    if p.is_file():
        if p.stat().st_size>16*1024*1024:raise ValueError("catalog size")
        for row in store.load(p)["items"]:
            try:r=from_catalog(row,cfg)
            except (ValueError,TypeError,AttributeError):r=None
            if r is None:rejected+=1;continue
            (new_cine if r[0]=="cine" else new_tv).append(r[1])
    native=[]
    if a.native:
        # Existing isolated FFprobe pipeline supplies already validated records.
        for x in require_load("movies_validated.json")["items"]:
            if store.accepted(x):native.append(dict(x,priority=1))
    rows,window=make_cine(master,legacy,native,new_cine)
    updated_tv=make_tv(tv,new_tv)
    line_data=b"".join(store.encoded(x) for x in rows)
    if len(line_data)>4*1024*1024 or any(len(store.encoded(x))>12000 for x in rows):raise ValueError("device index bound")
    films=sum(x["category"]=="Filmes" for x in rows);episodes=len(rows)-films
    # Serialize and check all bounds before writing; Git publishes all files atomically.
    if rows!=master["items"] or Path("cine_catalog_playable.jsonl").read_bytes()!=line_data:
        store.write("cine_catalog_full.json",store.payload(rows,"master_validated"))
        store.write("cine_catalog.json",store.payload(window,"legacy_device_window"))
        tmp=Path("cine_catalog_playable.jsonl.incoming");tmp.write_bytes(line_data);tmp.replace("cine_catalog_playable.jsonl")
        store.write("cine_catalog_counts.json",{"schema":1,"films":films,"episodes":episodes,"device_items":len(window),"target_films":200,"target_episodes":300,"target_reached":films>=200 and episodes>=300})
    if updated_tv["items"]!=tv["items"]:store.write("channels_validated.json",updated_tv)
    print("ADAPTER_OK", "cine",len(rows),"tv",len(updated_tv["items"]),"added_cine",len(rows)-len(master["items"]),"added_tv",len(updated_tv["items"])-len(tv["items"]),"rejected_external",rejected,flush=True)
if __name__=="__main__":main()
