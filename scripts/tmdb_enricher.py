"""Optional TMDB metadata, exact normalized title + year; never infer media rights."""
import os,json,re,html,unicodedata,urllib.parse,urllib.request
def clean(s):
    return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]*>"," ",str(s or "")))).strip()
def norm(s):
    s=unicodedata.normalize("NFKD",clean(s).casefold())
    return "".join(c for c in s if c.isalnum())
def request(path,params):
    key=os.environ.get("TMDB_API_KEY","").strip()
    if not key:return None
    if not re.fullmatch(r"[A-Za-z0-9/_-]+",path) or ".." in path:raise ValueError("invalid_api_path")
    args=dict(params,language="pt-BR",api_key=key)
    url="https://api.themoviedb.org/3/"+path+"?"+urllib.parse.urlencode(args)
    # Do not follow redirects with the API key or log the URL.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):raise ValueError("tmdb_redirect")
    with urllib.request.build_opener(NoRedirect()).open(url,timeout=8) as r:
        return json.loads(r.read(2*1024*1024))
def enrich(row,client=request):
    x=dict(row);x["description"]=clean(x.get("description"))[:1800]
    if client is request and not os.environ.get("TMDB_API_KEY","").strip():return x,"no_key"
    ep=x.get("category")=="Séries"
    title=clean(x.get("series") if ep else x.get("title"))
    title=re.sub(r"\s*\((?:18|19|20)\d{2}\)\s*$","",title)
    year=str(x.get("year",""))
    if not title or not re.fullmatch(r"(18|19|20)\d{2}",year):return x,"no_identity"
    typ="tv" if ep else "movie"
    params={"query":title,"include_adult":"false","first_air_date_year" if ep else "year":year}
    if not ep:params["region"]="BR"
    data=client("search/"+typ,params) or {}
    matches=[]
    for m in data.get("results",[]):
        titles=[m.get(k,"") for k in ("title","original_title","name","original_name")]
        date=m.get("first_air_date" if ep else "release_date","")
        if str(date)[:4]==year and any(norm(t)==norm(title) for t in titles) and not m.get("adult"):matches.append(m)
    if len(matches)!=1:return x,"ambiguous_or_missing"
    m=matches[0]
    if not isinstance(m.get("id"),int):return x,"invalid_match"
    detail=client(typ+"/"+str(m["id"]),{}) or {}
    official=clean(detail.get("name" if ep else "title") or m.get("name" if ep else "title"))
    if not official:return x,"missing_title"
    genres=[g.get("name","") for g in detail.get("genres",[]) if isinstance(g,dict)]
    countries=detail.get("origin_country",[])+[g.get("iso_3166_1","") for g in detail.get("production_countries",[]) if isinstance(g,dict)]
    x.update(tmdb_id=m["id"],metadata_locale="pt-BR",tmdb_attribution="This product uses the TMDB API but is not endorsed or certified by TMDB.",genres=genres,genre="Séries" if ep else ("Nacional" if "BR" in countries else (genres[0] if genres else x.get("genre","Outros"))))
    if "BR" in countries:x["country"]="BR"
    if ep:
        season=x.get("season");episode=x.get("episode")
        if type(season) is not int or type(episode) is not int:return row,"invalid_episode"
        ed=client("tv/"+str(m["id"])+"/season/"+str(season)+"/episode/"+str(episode),{}) or {}
        x.update(series=official,title=f"{official} — T{season:02d}E{episode:02d}",description=clean(ed.get("overview") or x["description"])[:1800])
    else:x.update(title=f"{official} ({year})",description=clean(detail.get("overview") or x["description"])[:1800])
    poster=detail.get("poster_path")
    if isinstance(poster,str) and re.fullmatch(r"/[A-Za-z0-9_.-]+\.(?:jpg|png)",poster):x["tmdb_poster_source"]="https://image.tmdb.org/t/p/w500"+poster
    return x,"matched"
