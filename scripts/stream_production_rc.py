#!/usr/bin/env python3
"""Private single-stream HLS bridge. Never use an arbitrary URL supplied by a client."""
import asyncio, contextlib, hmac, json, os, re, shutil, time, secrets
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from aiohttp import web
from startup_bumpers import Startup
BASE=Path.home()/"nasc-twist"
CONF=BASE/"config"
KEY=CONF/"stream.key"
CAP=4_000_000_000
ID=re.compile(r"[A-Za-z0-9_-]{1,80}")
SEG=re.compile(r"seg[0-9]{8}\.ts")
YT=re.compile(r"[A-Za-z0-9_-]{11}")
def manifest_buffer_ready(body,min_seconds=0,min_segments=2):
    segments=re.findall(rb"#EXTINF:([0-9]+(?:\.[0-9]+)?),",body)
    if not segments:return False
    if b"#EXT-X-ENDLIST" in body:return True
    return len(segments)>=min_segments and sum(float(x) for x in segments)>=min_seconds
class Bridge:
 def __init__(self,base=BASE,canary=False):
  self.base=base;self.conf=base/"config";self.work=base/"cache"/("qa_hls" if canary else "production_hls")
  self.work.mkdir(parents=True,exist_ok=True,mode=0o700);self.token=(self.conf/"stream.key").read_text().strip()
  if len(self.token)<32:raise ValueError("weak token")
  self.canary=canary;self.lock=asyncio.Lock();self.proc=None;self.active=None;self.last=0;self.yt_active=False;self.epoch=0;self.startup=Startup(self)
 def rows(self):
  d=json.loads((self.conf/"sources.json").read_text());rows={}
  for kind,limit in (("tv",49),("cine",300),("youtube",300)):
   items=d.get(kind,[])
   if not isinstance(items,list) or len(items)>limit:raise ValueError("source limit")
   for row in items:
    i=row.get("id","")
    if not ID.fullmatch(i) or i in rows:raise ValueError("invalid source id")
    if row.get("authorized") is not True:continue
    if kind=="youtube":
     if not YT.fullmatch(i):continue
    elif row.get("language") not in ("pt-BR","por","pt") or row.get("verified") is not True or (kind=="tv" and row.get("country")!="BR") or (kind=="cine" and row.get("kind") not in ("movie","episode")):continue
    rows[i]=dict(row,group=kind)
  if self.canary:rows["qa_synthetic"]={"group":"cine","local_file":"qa_synthetic.mp4","mode":"transcode"}
  return rows
 def auth(self,token):
  if not hmac.compare_digest(token,self.token):raise web.HTTPNotFound()
 def source(self,row):
  local=row.get("local_file")
  if local:
   p=(self.base/"media"/local).resolve()
   if not p.is_relative_to((self.base/"media").resolve()) or not p.is_file():raise ValueError("invalid local media")
   return str(p),False
  # External media must be provisioned by the owner, not by a client request.
  url=row.get("url","");u=urlsplit(url)
  if not row.get("trusted_publisher_manifest") or u.scheme!="https" or not u.hostname or u.username or u.password or u.fragment or u.port not in (None,443):raise ValueError("unapproved publisher")
  return url,True
 async def stop(self):
  p=self.proc;self.proc=None;self.active=None
  if p and p.returncode is None:
   p.terminate()
   try:await asyncio.wait_for(p.wait(),5)
   except asyncio.TimeoutError:p.kill();await p.wait()
  for f in self.work.iterdir():
   if f.is_file() and (SEG.fullmatch(f.name) or f.name.startswith("index.m3u8") or f.name.endswith(".ts.tmp")):f.unlink(missing_ok=True)
 async def start(self,ident,row):
  async with self.lock:
   if self.active==ident and self.proc and (self.proc.returncode is None or (self.work/"index.m3u8").exists()):self.last=time.monotonic();return
   if self.yt_active or (self.active and time.monotonic()-self.last<90):raise web.HTTPServiceUnavailable(text="busy")
   await self.stop();source,remote=self.source(row)
   if shutil.disk_usage(self.work).free<512*1024**2:raise web.HTTPServiceUnavailable(text="storage")
   w,h=(640,360) if row["group"]=="tv" or row.get("startup_360") else (854,480)
   a=["nice","-n","10","ffmpeg","-nostdin","-v","error","-threads","1","-filter_threads","1"]
   if row["group"]=="cine":a+=["-re"]
   a+=["-protocol_whitelist","https,http,tcp,tls,crypto" if remote else "file,crypto"]
   if remote:a+=["-rw_timeout","10000000"]
   a+=["-i",source,"-map","0:v:0","-map","0:a:0","-sn","-dn"]
   # Remux is allowed only for a source independently verified as already compatible.
   if row.get("mode")=="remux" and row.get("codec_verified") is True:a+=["-c","copy"]
   else:a+=["-vf",f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24","-c:v","libx264","-profile:v","baseline","-level:v","3.0","-pix_fmt","yuv420p","-preset","ultrafast","-threads","1","-b:v","650k" if row["group"]=="tv" else "850k","-maxrate","1000k","-bufsize","1800k","-g","72","-keyint_min","24","-sc_threshold","0","-force_key_frames","expr:gte(t,if(lt(n_forced,4),n_forced,3+3*(n_forced-3)))","-c:a","aac","-ar","44100","-ac","2","-b:a","96k"]
   self.epoch=int(time.time())%90_000_000
   a+=["-f","hls","-hls_init_time","1","-hls_time","3","-hls_list_size","12","-hls_delete_threshold","8","-hls_flags","delete_segments+independent_segments+temp_file","-start_number",str(self.epoch),"-hls_segment_filename",str(self.work/"seg%08d.ts"),str(self.work/"index.m3u8")]
   self.proc=await asyncio.create_subprocess_exec(*a,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
   self.active=ident;self.last=time.monotonic()
 async def cleanup(self):
  while True:
   await asyncio.sleep(1)
   await self.startup.expire()
   async with self.lock:
    if self.active:
     size=sum(f.stat().st_size for f in self.work.iterdir() if f.is_file())
     if size>=CAP or shutil.disk_usage(self.work).free<256*1024**2 or time.monotonic()-self.last>90:await self.stop()
 async def ready(self,ident):
  until=time.monotonic()+90
  while time.monotonic()<until:
   async with self.lock:
    if self.active!=ident:break
    p=self.work/"index.m3u8"
    if p.is_file():
     b=p.read_bytes()
     if manifest_buffer_ready(b,min_segments=5):return b
    if not self.proc or self.proc.returncode is not None:break
   await asyncio.sleep(.5)
  raise web.HTTPServiceUnavailable(text="buffer unavailable")
 def app(self):
  app=web.Application(client_max_size=1024)
  async def health(r):
   rows=self.rows();return web.json_response({"service":"nasc-twist","mode":"production_candidate" if not self.canary else "qa","streaming_ready":bool([x for x in rows if x!="qa_synthetic"]),"counts":{k:sum(x["group"]==k for i,x in rows.items() if i!="qa_synthetic") for k in ("tv","cine","youtube")},"cache_limit_bytes":CAP,"cache_bytes":sum(f.stat().st_size for f in self.work.iterdir() if f.is_file()),"max_concurrent":1})
  async def stream(r):
   self.auth(r.match_info["token"]);i=r.match_info["id"];name=r.match_info["name"]
   row=self.rows().get(i)
   if not row or row["group"]=="youtube":raise web.HTTPNotFound()
   if name=="index.m3u8":
    if row.get("lazy"):
     if not self.allowed_rows(i):raise web.HTTPServiceUnavailable(text="no_active_source")
     data=await self.startup.manifest(i,row)
    else:
     await self.start(i,row);data=await self.ready(i)
    mime="application/vnd.apple.mpegurl"
   elif re.fullmatch(r"bumper_(loading_cine|tuning_tv|fallback_offline)\.ts",name):
    if not row.get("lazy") or not self.allowed_rows(i):raise web.HTTPNotFound()
    data=await self.startup.segment(i,name[7:-3]);mime="video/mp2t"
   elif SEG.fullmatch(name):
    async with self.lock:
     p=self.work/name
     if self.active!=i or not p.is_file() or p.stat().st_size>16*1024**2:raise web.HTTPNotFound()
     self.last=time.monotonic();data=p.read_bytes();mime="video/mp2t"
   else:raise web.HTTPNotFound()
   return web.Response(body=data,content_type=mime,headers={"Cache-Control":"no-store"})
  async def yt(r):
   self.auth(r.match_info["token"]);u=urlsplit(r.query.get("url",""))
   i=parse_qs(u.query).get("v",[""])[0] if u.hostname in ("www.youtube.com","youtube.com","m.youtube.com") and u.path=="/watch" else u.path.lstrip("/") if u.hostname=="youtu.be" else ""
   row=self.rows().get(i)
   if u.scheme!="https" or u.username or u.password or not YT.fullmatch(i) or not row or row["group"]!="youtube":raise web.HTTPForbidden(text="video not approved")
   async with self.lock:
    if self.yt_active or self.active:raise web.HTTPServiceUnavailable(text="busy")
    self.yt_active=True
   p=None
   try:
    p=await asyncio.create_subprocess_exec("yt-dlp","--ignore-config","--no-playlist","--no-cache-dir","--no-part","--no-warnings","-f","best[ext=mp4][height<=480][vcodec^=avc1][acodec^=mp4a]","-o","-","https://www.youtube.com/watch?v="+i,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
    first=await asyncio.wait_for(p.stdout.read(65536),60)
    if not first:raise web.HTTPBadGateway(text="compatible progressive unavailable")
    out=web.StreamResponse(headers={"Content-Type":"video/mp4","Cache-Control":"no-store"});await out.prepare(r);await out.write(first)
    while chunk:=await asyncio.wait_for(p.stdout.read(65536),30):await out.write(chunk)
    await out.write_eof();return out
   finally:
    if p and p.returncode is None:p.kill();await p.wait()
    self.yt_active=False
  async def lifecycle(app):
   t=asyncio.create_task(self.cleanup());yield;t.cancel()
   with contextlib.suppress(asyncio.CancelledError):await t
   await self.startup.close();await self.stop()
  app.cleanup_ctx.append(lifecycle)
  app.router.add_get("/health",health);app.router.add_get("/stream/{token}/{id}/{name}",stream);app.router.add_get("/yt/{token}",yt)
  return app
if __name__=="__main__":
 import argparse
 p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8789);p.add_argument("--qa",action="store_true");p.add_argument("--bind",default="127.0.0.1");a=p.parse_args()
 web.run_app(Bridge(canary=a.qa).app(),host=a.bind,port=a.port,access_log=None,handler_cancellation=True)
