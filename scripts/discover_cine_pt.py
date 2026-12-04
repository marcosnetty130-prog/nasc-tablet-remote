import json,re,urllib.request,urllib.parse,subprocess,concurrent.futures,datetime,hashlib,html,math
from pathlib import Path
import cine_pagination as pagination
def read(url,cap=8*1024*1024):
 with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"EverestCinema/4"}),timeout=15) as r:
  b=r.read(cap+1)
  if len(b)>cap:raise ValueError("limit")
  return json.loads(b)
def clean(x,n=300):
 return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]*>"," ",str(x or "")))).strip()[:n]
def number(x):
 try:return float(x)
 except (TypeError,ValueError):return 0
def license_ok(x):
 return bool(re.fullmatch(r"https?://(?:www\.)?creativecommons\.org/(?:publicdomain/(?:mark|zero)/1\.0|licenses/(?:by|by-sa)/[234]\.0)/?",str(x)))
def qualifies(x):
 d=number(x.get("duration"));series=x.get("category")=="Séries"
 return math.isfinite(d) and d>=(1080 if series else 3000) and (not series or bool(x.get("series")) and isinstance(x.get("season"),int) and x["season"]>=0 and isinstance(x.get("episode"),int) and x["episode"]>0)
def inspect(doc,series):
 ident=doc.get("identifier","")
 if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",ident):return []
 try:
  data=read("https://archive.org/metadata/"+ident);m=data.get("metadata",{});lic=m.get("licenseurl","")
  if not license_ok(lic):return []
  title=clean(m.get("title",ident),150)
  if re.search(r"(?i)\b(trailer|preview|teaser|sample|clip|interview|entrevista|cerimônia|ceremony|newsreel|excerpt|nudist|naked|porn)\b",title):return []
  rows=[]
  for f in data.get("files",[]):
   name=str(f.get("name",""));d=number(f.get("length"));w=number(f.get("width"));h=number(f.get("height"))
   if not name.lower().endswith(".mp4") or d<(1080 if series else 3000) or not (0<w<=854 and 0<h<=480):continue
   ep=re.search(r"(?i)(.*?)\b(?:S|T)(\d{1,2})\s*E(\d{1,3})\b",title+" "+name)
   if series and not ep:continue
   url="https://archive.org/download/"+urllib.parse.quote(ident,safe="")+"/"+urllib.parse.quote(name,safe="")
   row={"id":"custom_"+hashlib.sha256(url.encode()).hexdigest()[:20],"title":title,"description":clean(m.get("description")),"category":"Séries" if series else "Filmes","year":clean(m.get("date",m.get("year","")),10),"genres":clean(m.get("subject",""),100),"license":lic,"rights_reference":"https://archive.org/details/"+ident,"source":"archive_org","origin_url":url,"url360":url,"poster":"https://archive.org/services/img/"+ident,"poster_origin":"https://archive.org/services/img/"+ident,"duration":d,"width":int(w),"height":int(h),"playback":"unverified"}
   if series:row.update(series=clean(ep.group(1),100).strip(" -._"),season=int(ep.group(2)),episode=int(ep.group(3)))
   if qualifies(row):rows.append(row)
  return sorted(rows,key=lambda x:x["width"]*x["height"])[:1] if not series else rows[:12]
 except Exception:return None
def probe(row):
 u=row["origin_url"]
 try:
  p=subprocess.run(["ffprobe","-v","error","-rw_timeout","10000000","-show_streams","-show_format","-of","json",u],capture_output=True,text=True,timeout=25,check=True)
  j=json.loads(p.stdout);v=next(x for x in j["streams"] if x["codec_type"]=="video");a=next(x for x in j["streams"] if x["codec_type"]=="audio")
  row=dict(row,duration=number(j["format"].get("duration")))
  if not qualifies(row):return None
  if not (v.get("codec_name")=="h264" and v.get("profile") in ("Baseline","Constrained Baseline","Main") and v.get("pix_fmt")=="yuv420p" and 0<v.get("width",0)<=854 and 0<v.get("height",0)<=480 and a.get("codec_name") in ("aac","mp3")):return None
  with urllib.request.urlopen(urllib.request.Request(u,headers={"Range":"bytes=0-1023"}),timeout=8) as response:
   if response.status!=206 or len(response.read(1025))!=1024:return None
  p=subprocess.run(["ffmpeg","-nostdin","-v","info","-rw_timeout","10000000","-ss","60","-i",u,"-t","4","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,timeout=30,check=True)
  if not re.search(r"frame=\s*[1-9]\d*",p.stderr) or "black_start:" in p.stderr or "silence_start:" in p.stderr:return None
  from cine_catalog_store import portuguese
  if not portuguese(a.get("tags",{}).get("language","und")):return None
  from validate_catalog import reviewed_cinema
  row=reviewed_cinema(row)
  if row is None:return None
  return dict(row,width=v["width"],height=v["height"],video_codec="h264",audio_codec=a["codec_name"],profile=v["profile"],direct_stream=True,validation="runner_probe",playback="verified",audio_language=a.get("tags",{}).get("language","und"))
 except Exception:return None
def main():
 state=pagination.load()
 verified=[]
 old=Path("cine_catalog.json")
 try:known={x["id"] for x in json.loads(old.read_text(encoding="utf-8")).get("items",[])}
 except Exception:known=set()
 for series,collection in [(False,"feature_films"),(True,"classic_tv"),(False,"moviesandfilms"),(True,"television")]:
  cur=state["collections"][collection]
  if cur["done"]:continue
  q="mediatype:movies AND collection:"+collection+" AND (language:por OR language:Portuguese OR language:pt)"
  params=urllib.parse.urlencode({"q":q,"fl[]":["identifier","title"],"rows":pagination.PAGE_SIZE,"page":cur["page"],"output":"json","sort[]":"identifier asc"},doseq=True)
  try:docs=read("https://archive.org/advancedsearch.php?"+params)["response"]["docs"]
  except Exception as e:print("PAGE_RETRY",collection,type(e).__name__,flush=True);continue
  batch=pagination.batch(state,collection,docs)
  with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
   inspected=list(pool.map(lambda d:inspect(d,series),batch))
  if any(x is None for x in inspected):
   print("METADATA_RETRY",collection,cur["page"],cur["offset"],flush=True);continue
  rows={r["id"]:r for group in inspected for r in group if r["id"] not in known}
  with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
   fresh_rows=[r for r in pool.map(probe,rows.values()) if r]
  verified.extend(fresh_rows);known.update(x["id"] for x in fresh_rows)
  print("CHECKPOINT",collection,cur["page"],cur["offset"],"verified",len(fresh_rows),flush=True)
  pagination.advance(state,collection,docs,len(batch))
 # All rows published for playback must pass both duration and actual native codec/sample checks.
 old=Path("cine_catalog.json")
 try:prior=json.loads(old.read_text(encoding="utf-8")).get("items",[])
 except Exception:prior=[]
 fresh={x["id"]:x for x in prior if qualifies(x) and x.get("validation")=="runner_probe"}
 fresh.update({x["id"]:x for x in verified})
 for x in fresh.values():x["stream_url"]=x.get("origin_url",x.get("url360",""))
 out={"schema":1,"status":"ready" if fresh else "no_compatible_sources","strict_cinema":True,"storage":"direct_stream_index","generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"items":list(fresh.values())[:2000]}
 old.write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 pagination.write(state)
 print("VERIFIED",len(fresh),flush=True)
if __name__=="__main__":main()
