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
   if not name.lower().endswith(".mp4") or d<(900 if series else 2700) or not (0<w<=640 and 0<h<=480):continue
   ep=re.search(r"(?i)(.*?)\b(?:S|T)(\d{1,2})\s*E(\d{1,3})\b",title+" "+name)
   if series and not ep:continue
   u="https://archive.org/download/"+urllib.parse.quote(i,safe="")+"/"+urllib.parse.quote(name,safe="")
   row={"id":"custom_"+hashlib.sha256(u.encode()).hexdigest()[:20],"title":title,"description":text(m.get("description")),"category":"Séries" if series else "Filmes","year":text(m.get("date",m.get("year","")),10),"genres":text(m.get("subject",""),100),"license":lic,"rights_reference":"https://archive.org/details/"+i,"source":"archive_org","origin_url":u,"url360":u,"poster":"https://archive.org/services/img/"+i,"poster_origin":"https://archive.org/services/img/"+i,"duration":d,"width":int(w),"height":int(h),"size_bytes":int(num(f.get("size")))}
   if series:row.update(series=text(ep.group(1),100).strip(" -._"),season=int(ep.group(2)),episode=int(ep.group(3)))
   if not series or row["series"] and row["episode"]>0:out.append(row)
  return sorted(out,key=lambda x:x["size_bytes"] or 10**15)[:(3 if series else 1)]
 except Exception:return []
def probe(r):
 u=r["origin_url"]
 try:
  p=sp.run(["ffmpeg","-nostdin","-hide_banner","-rw_timeout","10000000","-ss","60","-i",u,"-t","4","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,errors="replace",timeout=25,check=True)
  s=p.stderr;t=re.search(r"Duration: (\d+):(\d+):([\d.]+)",s);v=re.search(r"Video: h264 \(([^)]+Baseline)\).*?yuv420p.*?, (\d+)x(\d+)",s)
  if not t or not v or "Audio: aac" not in s:return None
  d=int(t[1])*3600+int(t[2])*60+float(t[3]);w,h=map(int,v.groups()[1:])
  if d<(900 if r["category"]=="Séries" else 2700) or not (0<w<=640 and 0<h<=360):return None
  if not re.search(r"frame=\s*[1-9]\d*",s) or "black_start:" in s or "silence_start:" in s:return None
  with urllib.request.urlopen(urllib.request.Request(u,headers={"Range":"bytes=0-1023"}),timeout=8) as response:
   if response.status!=206 or len(response.read(1025))!=1024:return None
  r.update(duration=d,width=w,height=h,profile=v[1],video_codec="h264",audio_codec="aac",direct_stream=True,validation="runner_probe",playback="verified",validation_method="FFmpeg decoded sample and HTTP 206")
  print("VERIFIED",r["title"],d,flush=True);return r
 except Exception:return None
tasks=[]
for series,q in [(False,'mediatype:movies AND collection:feature_films AND (subject:western OR title:western) AND licenseurl:*publicdomain*'),(True,'mediatype:movies AND collection:classic_tv AND licenseurl:*publicdomain*')]:
 try:
  p=urllib.parse.urlencode({"q":q,"fl[]":["identifier","title"],"rows":65,"page":1,"output":"json","sort[]":"downloads desc"},doseq=True)
  docs=read("https://archive.org/advancedsearch.php?"+p)["response"]["docs"];tasks.extend((x,series) for x in docs)
  print("SEARCH",series,len(docs),flush=True)
 except Exception as e:print("SEARCH_FAIL",type(e).__name__,flush=True)
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:rows=[x for group in pool.map(discover,tasks) for x in group]
print("CANDIDATES",len(rows),flush=True)
out=[]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
 for r in pool.map(probe,rows[:24]):
  if r:out.append(r)
  Path("verified_new.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
print("TOTAL",len(out),flush=True)

# Persist only verified complete works, normalize series names and preserve prior
# qualified catalog entries. No metadata-only items are presented as playable.
for x in out:
 if x["category"]=="Séries":
  x["series"]="Bonanza" if x["series"].startswith("Bonanza") else "Tate" if x["series"].startswith("Tate") else x["series"]
  x["title"]=f'{x["series"]} — T{x["season"]:02d}E{x["episode"]:02d}'
 else:x["genres"]="Faroeste"
p=Path("cine_catalog.json")
try:old=json.loads(p.read_text(encoding="utf-8"))
except Exception:old={"schema":1,"items":[]}
rows={x["id"]:x for x in old.get("items",[]) if x.get("validation")=="runner_probe" and float(x.get("duration",0))>=(900 if x.get("category")=="Séries" else 2700)}
rows.update({x["id"]:x for x in out})
for x in rows.values():
 if x.get("category")=="Séries":
  x["series"]="Bonanza" if x.get("series","").startswith("Bonanza") else "Tate" if x.get("series","").startswith("Tate") else x.get("series","")
  x["title"]=f'{x["series"]} — T{x["season"]:02d}E{x["episode"]:02d}'
 elif x.get("title")=="Public Domain Movies" and x.get("origin_url","").endswith("/Death_Rides_a_Horse.mp4"):x.update(title="Death Rides a Horse",genres="Faroeste")
 elif x.get("title")=="ANGEL AND THE BADMAN video quality upgrade":x.update(title="Angel and the Badman",genres="Faroeste")
old.update(strict_cinema=True,status="ready" if rows else "no_compatible_sources",items=sorted(rows.values(),key=lambda x:(x.get("series",x["title"]).casefold(),x.get("season",0),x.get("episode",0)))[:2000])
p.write_text(json.dumps(old,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
