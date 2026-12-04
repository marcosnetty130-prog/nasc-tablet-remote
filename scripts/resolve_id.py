"""TMDB identity lookup only; no stream inference from an ID."""
import argparse,difflib,hashlib,json,os,time
from pathlib import Path
from tmdb_enricher import norm,request
def lookup(title,year,kind,cache,client=request):
    if kind not in ("movie","tv") or not norm(title) or not 1880<=year<=2100:raise ValueError("invalid identity")
    key=hashlib.sha256(json.dumps([norm(title),year,kind]).encode()).hexdigest()
    try:data=json.loads(cache.read_text())
    except (OSError,ValueError):data={}
    old=data.get(key,{})
    if time.time()-old.get("at",0)<90*86400:return old["result"]
    query={"query":title,"include_adult":"false","year" if kind=="movie" else "first_air_date_year":year}
    candidates=[]
    for row in (client("search/"+kind,query) or {}).get("results",[]):
        if row.get("adult") or type(row.get("id")) is not int:continue
        dt=row.get("release_date" if kind=="movie" else "first_air_date","")
        try:y=int(dt[:4])
        except (ValueError,TypeError):continue
        names=[row.get(k,"") for k in ("title","original_title","name","original_name")]
        similarity=max(difflib.SequenceMatcher(None,norm(title),norm(t)).ratio() for t in names)
        score=.85*similarity+.15*max(0,1-abs(y-year)/5)
        candidates.append(dict(tmdb_id=row["id"],title=next((t for t in names if t),title),year=y,kind=kind,score=round(score,4),similarity=round(similarity,4)))
    candidates.sort(key=lambda r:(-r["score"],r["tmdb_id"]))
    top=candidates[:3]
    matched=bool(top and top[0]["similarity"]>=.80 and top[0]["score"]>=.80 and (len(top)==1 or top[0]["score"]-top[1]["score"]>=.03))
    result={"title":title,"year":year,"kind":kind,"status":"matched" if matched else "ambiguous","match":top[0] if matched else None,"candidates":top}
    if matched:
        os.umask(0o077);cache.parent.mkdir(parents=True,exist_ok=True)
        data[key]={"at":time.time(),"result":result};tmp=cache.with_suffix(".incoming");tmp.write_text(json.dumps(data));tmp.replace(cache)
    return result
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--title",required=True);p.add_argument("--year",type=int,required=True);p.add_argument("--kind",choices=["movie","tv"],required=True);p.add_argument("--cache",type=Path,default=Path("data/id_cache.json"));a=p.parse_args()
    if not os.environ.get("TMDB_API_KEY"):raise SystemExit("TMDB_API_KEY missing")
    print(json.dumps(lookup(a.title,a.year,a.kind,a.cache),ensure_ascii=False))
