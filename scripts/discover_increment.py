from pathlib import Path
import json,urllib.request,urllib.parse,re,hashlib,subprocess as sp,concurrent.futures,html,time
from datetime import datetime,timezone
def read(url):
 with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"StreamingNexus/1"}),timeout=10) as r:return json.load(r)
def text(x,n=250):return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",str(x or "")))).strip()[:n]
def num(x):
 try:return float(x)
 except:return 0
def discover(task):
 doc,series=task
 try:
  i=doc["identifier"]
  if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",i):return []
  j=read("https://archive.org/metadata/"+i);m=j["metadata"];lic=m.get("licenseurl","")
  if not re.fullmatch(r"https?://(?:www\.)?creativecommons\.org/(?:publicdomain/(?:mark|zero)/1\.0|licenses/(?:by|by-sa)/[234]\.0)/?",str(lic)):return []
  title=text(m.get("title",i),150)
  if re.search(r"(?i)\b(trailer|preview|teaser|sample|clip|interview|entrevista|ceremony|newsreel|excerpt|nudist|naked|porn)\b",title):return []
  out=[]
  for f in j["files"]:
   name=str(f.get("name",""));d=num(f.get("length"));w=num(f.get("width"));h=num(f.get("height"))
   if not name.lower().endswith(".mp4") or d<(1080 if series else 3000) or not (0<w<=854 and 0<h<=480):continue
   ep=re.search(r"(?i)(.*?)\b(?:S|T)(\d{1,2})\s*E(\d{1,3})\b",title+" "+name)
   if series and not ep:continue
   u="https://archive.org/download/"+urllib.parse.quote(i,safe="")+"/"+urllib.parse.quote(name,safe="")
   row={"id":"custom_"+hashlib.sha256(u.encode()).hexdigest()[:20],"title":title,"description":text(m.get("description")),"category":"Séries" if series else "Filmes","year":text(m.get("date",m.get("year","")),10),"genres":text(m.get("subject",""),100),"license":lic,"rights_reference":"https://archive.org/details/"+i,"source":"archive_org","origin_url":u,"url360":u,"poster":"https://archive.org/services/img/"+i,"poster_origin":"https://archive.org/services/img/"+i,"duration":d,"width":int(w),"height":int(h),"size_bytes":int(num(f.get("size")))}
   if series:row.update(series=text(ep.group(1),100).strip(" -._"),season=int(ep.group(2)),episode=int(ep.group(3)))
   if not series or row["series"] and row["episode"]>0:out.append(row)
  return sorted(out,key=lambda x:(x["size_bytes"] or 10**15))[:(12 if series else 3)]
 except Exception:return []
def probe(r):
 u=r["origin_url"]
 try:
  p=sp.run(["ffmpeg","-nostdin","-hide_banner","-rw_timeout","10000000","-ss","60","-i",u,"-t","4","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,errors="replace",timeout=25,check=True)
  s=p.stderr;t=re.search(r"Duration: (\d+):(\d+):([\d.]+)",s);v=re.search(r"Video: h264 \((Constrained Baseline|Baseline|Main)\).*?yuv420p.*?, (\d+)x(\d+)",s)
  if not t or not v or not re.search(r"Audio: (aac|mp3)\b",s):return None
  d=int(t[1])*3600+int(t[2])*60+float(t[3]);w,h=map(int,v.groups()[1:])
  if d<(1080 if r["category"]=="Séries" else 3000) or not (0<w<=854 and 0<h<=480):return None
  if not re.search(r"frame=\s*[1-9]\d*",s) or "black_start:" in s or "silence_start:" in s:return None
  with urllib.request.urlopen(urllib.request.Request(u,headers={"Range":"bytes=0-1023"}),timeout=8) as response:
   if response.status!=206 or len(response.read(1025))!=1024:return None
  lang=sp.run(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream_tags=language","-of","default=noprint_wrappers=1:nokey=1","-rw_timeout","5000000",u],capture_output=True,text=True,timeout=12,check=True).stdout.strip()
  from cine_catalog_store import portuguese
  if not portuguese(lang):return None
  from validate_catalog import reviewed_cinema
  r=reviewed_cinema(r)
  if r is None:return None
  r["audio_language"]=lang
  r.update(duration=d,width=w,height=h,profile=v[1],video_codec="h264",audio_codec=re.search(r"Audio: (aac|mp3)\b",s)[1],direct_stream=True,validation="runner_probe",playback="verified",validation_method="FFmpeg decoded sample and HTTP 206")
  print("VERIFIED",r["title"],d,flush=True);return r
 except Exception:return None


def work_key(x):
 if x.get("category")=="Séries":
  return ("series",re.sub(r"[^a-z0-9]+","",x.get("series","").casefold()),x.get("season"),x.get("episode"))
 return ("film",x.get("rights_reference","") or x.get("id",""))
def select_groups(rows,known,limit):
 groups={}
 for row in rows:
  k=work_key(row)
  if row["id"] in known or k in known:continue
  groups.setdefault(k,[]).append(row)
 return [v[:3] for v in list(groups.values())[:limit]]
def probe_group(rows):
 for r in rows:
  valid=probe(r)
  if valid:
   valid["stream_url"]=valid["origin_url"]
   if valid["category"]=="Séries":
    for name in ("Bonanza","Tate","Buffalo Bill Jr.","I Married Joan","Four Star Playhouse"):
     if valid["series"].casefold().startswith(name.casefold()):
      valid["series"]=name;break
    valid["title"]=f'{valid["series"]} — T{valid["season"]:02d}E{valid["episode"]:02d}'
   return valid
 return None
def main():
 import argparse
 from cine_catalog_store import load,merge,write,payload
 ap=argparse.ArgumentParser();ap.add_argument("--catalog",default="cine_catalog.json");ap.add_argument("--page",type=int);ap.add_argument("--checkpoint",default="cine_increment_state.json");a=ap.parse_args()
 p=Path(a.catalog);prior=load(p)
 checkpoint=Path(a.checkpoint)
 state=json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.exists() else {"schema":1,"film_page":3,"series_page":3}
 known={x["id"] for x in prior["items"]}|{work_key(x) for x in prior["items"]}
 out=[]
 for series,q,key in [(False,'mediatype:movies AND collection:feature_films AND (language:por OR language:Portuguese OR language:pt)',"film_page"),(True,'mediatype:movies AND (collection:classic_tv OR collection:television) AND (language:por OR language:Portuguese OR language:pt)',"series_page")]:
  page=a.page or int(state[key])
  try:
   params=urllib.parse.urlencode({"q":q,"fl[]":["identifier","title"],"rows":100,"page":page,"output":"json","sort[]":["downloads desc","identifier asc"]},doseq=True)
   docs=read("https://archive.org/advancedsearch.php?"+params)["response"]["docs"]
  except Exception as e:print("SEARCH_RETRY",key,type(e).__name__,flush=True);continue
  with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:rows=[x for group in pool.map(discover,[(d,series) for d in docs]) for x in group]
  groups=select_groups(rows,known,32)
  print("INCREMENT",key,page,"documents",len(docs),"works",len(groups),flush=True)
  with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
   for r in pool.map(probe_group,groups):
    if r and work_key(r) not in known:
     out.append(r);known.add(work_key(r));known.add(r["id"])
  # The regular identifier-sorted cursor still visits the full collections;
  # this additional popularity sweep deliberately samples at most 24 new works.
  if a.page is None:state[key]=page+1 if len(docs)==100 else 1
 rows=merge(prior,{"schema":1,"items":out})
 write(p,payload(rows,"discovery_workspace"))
 if a.page is None:write(checkpoint,state)
 print("INCREMENT_ADDED",len(rows)-len(prior["items"]),flush=True)
if __name__=="__main__":main()
