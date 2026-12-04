"""Enrich existing catalog without changing media identity or dropping any records."""
import argparse, pathlib, json
import cine_catalog_store as store
from tmdb_enricher import enrich
from poster_optimizer import optimize,CACHE
def prepare():
    changes={};audit=[]
    for name,kind in (("cine_catalog_full.json","cine"),("channels_validated.json","tv")):
        for old in store.load(name)["items"]:
            x=old
            try:
                x,status=enrich(old) if kind=="cine" else (dict(old),"not_applicable")
            except Exception as e:status=type(e).__name__;x=dict(old)
            try:x,pstatus=optimize(x,kind)
            except Exception as e:pstatus=type(e).__name__
            changes[old["id"]]={"original":old,"updated":x,"kind":kind}
            audit.append({"id":old["id"],"metadata":status,"poster":pstatus})
    store.write("artwork_updates.json",{"schema":1,"items":list(changes.values()),"audit":audit})
    print("ARTWORK",len(audit),audit,flush=True)
def apply(path):
    patches={x["original"]["id"]:x for x in store.load(path)["items"]}
    def update(old,kind):
        p=patches.get(old["id"])
        if not p or p["kind"]!=kind:return old
        before=p["original"];after=p["updated"]
        # Preserve current concurrent changes and playback/authorization fields.
        if any(old.get(k)!=before.get(k) for k in ("origin_url","url360","selected_url","url","title","poster_origin","poster","source","rights_reference")):return old
        allowed=("title","description","genre","genres","country","series","tmdb_id","tmdb_attribution","metadata_locale","tmdb_poster_source","poster","logo","poster_source","poster_cache","poster_cache_sha256","poster_cache_bytes","poster_cache_width","poster_cache_height","poster_origin","poster_verified_url","poster_validation","poster_width","poster_height","poster_bytes")
        result=dict(old)
        for k in allowed:
            if k in after:result[k]=after[k]
        if kind=="cine" and not store.pt_cine(result):return old
        return result
    master=store.load("cine_catalog_full.json");prior=store.load("cine_catalog.json");tv=store.load("channels_validated.json")
    rows=[update(x,"cine") for x in master["items"]];index={x["id"]:x for x in rows}
    legacy=[index.get(x["id"],x) for x in prior["items"]]
    channels=[update(x,"tv") for x in tv["items"]]
    lines=b"".join(store.encoded(x) for x in rows)
    if len(lines)>4*1024*1024 or any(len(store.encoded(x))>12000 for x in rows) or len(store.encoded(dict(prior,items=legacy)))>240*1024 or len(store.encoded(dict(tv,items=channels)))>240*1024:raise ValueError("device_bounds")
    store.write("cine_catalog_full.json",dict(master,items=rows));store.write("cine_catalog.json",dict(prior,items=legacy));store.write("channels_validated.json",dict(tv,items=channels))
    p=pathlib.Path("cine_catalog_playable.jsonl");tmp=p.with_suffix(".incoming");tmp.write_bytes(lines);tmp.replace(p)
    print("ARTWORK_APPLIED",len(rows),len(channels),flush=True)
if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("--apply");args=a.parse_args()
    if args.apply:apply(args.apply)
    else:prepare()
