"""Metadata index only. No unverified playback URL is published."""
import datetime,html,json,re,urllib.parse,urllib.request,time
from pathlib import Path
LIMIT=520
def fetch(url,max_bytes=8*1024*1024):
 for i in range(3):
  try:
   req=urllib.request.Request(url,headers={"User-Agent":"NASC-Everest-Catalog/3.0","Accept":"application/json"})
   with urllib.request.urlopen(req,timeout=20) as r:
    data=r.read(max_bytes+1)
    if len(data)>max_bytes:raise ValueError("response too large")
    return json.loads(data)
  except Exception:
   if i==2:raise
   time.sleep(2*(i+1))
def clean(x,n=260):
 if isinstance(x,list):x=" ".join(str(v) for v in x)
 return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",str(x or "")))).strip()[:n]
def movies():
 out={};query='mediatype:movies AND (subject:"feature film" OR collection:feature_films) AND licenseurl:*publicdomain*'
 for page in range(1,31):
  params=urllib.parse.urlencode({"q":query,"fl[]":["identifier","title","description","year","subject","licenseurl","language"],"rows":100,"page":page,"output":"json","sort[]":"downloads desc"},doseq=True)
  j=fetch("https://archive.org/advancedsearch.php?"+params)
  docs=j.get("response",{}).get("docs",[])
  if not docs:break
  for d in docs:
   ident=str(d.get("identifier",""));title=clean(d.get("title"),150);lic=d.get("licenseurl","")
   if isinstance(lic,list):lic=next((v for v in lic if isinstance(v,str) and "creativecommons.org/publicdomain/" in v),"")
   if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",ident) or not title or not re.fullmatch(r"https?://(?:www\.)?creativecommons\.org/publicdomain/(?:mark|zero)/1\.0/?",str(lic)):continue
   if re.search(r"(?i)\b(trailer|preview|teaser|sample|clip)\b",title):continue
   out[ident]={"id":"ia-"+ident,"title":title,"description":clean(d.get("description")),"category":"Filmes","year":clean(d.get("year"),12),"language":clean(d.get("language"),32),"genres":clean(d.get("subject"),90),"poster":"https://archive.org/services/img/"+ident,"reference":"https://archive.org/details/"+ident,"license":str(lic),"source":"Internet Archive","playback":"unverified"}
   if len(out)>=LIMIT:return list(out.values())
  print("MOVIE_PAGE",page,len(out),flush=True)
 return list(out.values())
def series():
 out={}
 for page in range(12):
  rows=fetch("https://api.tvmaze.com/shows?page="+str(page))
  if not isinstance(rows,list):raise ValueError("series schema")
  for d in rows:
   if not isinstance(d.get("id"),int) or not clean(d.get("name"),150):continue
   ident=d["id"];url=d.get("url","")
   if not url.startswith("https://www.tvmaze.com/"):url="https://www.tvmaze.com/shows/"+str(ident)
   out[ident]={"id":"tvmaze-"+str(ident),"title":clean(d["name"],150),"description":clean(d.get("summary")),"category":"Séries","year":clean(d.get("premiered"),10),"language":clean(d.get("language"),32),"genres":clean(d.get("genres"),90),"poster":str((d.get("image") or {}).get("medium","")),"reference":url,"license":"CC BY-SA (TVmaze metadata)","source":"TVmaze","playback":"unverified"}
   if len(out)>=LIMIT:return list(out.values())
  print("SERIES_PAGE",page,len(out),flush=True)
  time.sleep(.2)
 return list(out.values())
def publish(kind,rows):
 assert len(rows)>=1 and len({r["id"] for r in rows})==len(rows)
 p=Path("discovery_"+kind+".jsonl");tmp=p.with_suffix(".tmp")
 with tmp.open("w",encoding="utf-8",newline="\n") as f:
  for row in rows:f.write(json.dumps(row,ensure_ascii=False,separators=(",",":"))+"\n")
 assert tmp.stat().st_size<2*1024*1024
 tmp.replace(p)
 print("INDEX",kind,len(rows),p.stat().st_size,flush=True)
 return len(rows)
if __name__=="__main__":
 from concurrent.futures import ThreadPoolExecutor
 with ThreadPoolExecutor(max_workers=2) as pool:
  f=pool.submit(movies);s=pool.submit(series)
  counts={"movies":publish("movies",f.result()),"series":publish("series",s.result())}
 manifest={"schema":1,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"counts":counts,"scope":"metadata_only_not_verified_playback","attribution":["Internet Archive: per-item rights declaration","TVmaze: CC BY-SA; link to original listing"]}
 p=Path("discovery_manifest.json");p.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 print("TOTAL",json.dumps(counts),flush=True)
