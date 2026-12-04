"""Startup HLS timeline for the pre-encoded, authenticated status clips."""
import asyncio, math, re, time
from pathlib import Path
from aiohttp import web

NAMES={"loading_cine":15,"tuning_tv":8,"fallback_offline":10}
TARGET=20
def initial(kind):
    return "loading_cine" if kind=="cine" else "tuning_tv"
def bumper_uri(name):return "bumper_"+name+".ts"
def prefix(names,seq=0,end=False):
    lines=["#EXTM3U","#EXT-X-VERSION:3",f"#EXT-X-TARGETDURATION:{TARGET}",f"#EXT-X-MEDIA-SEQUENCE:{seq}"]
    for n,name in enumerate(names):
        if n:lines.append("#EXT-X-DISCONTINUITY")
        lines.extend([f"#EXTINF:{NAMES[name]:.3f},",bumper_uri(name)])
    if end:lines.append("#EXT-X-ENDLIST")
    return ("\n".join(lines)+"\n").encode()
def splice(body,names,first):
    """Use stable sequence numbers across rolling FFmpeg manifests."""
    lines=body.decode().splitlines()
    seq=int(next((x.split(":")[1] for x in lines if x.startswith("#EXT-X-MEDIA-SEQUENCE:")),"0"))
    if first is None:first=seq
    delta=seq-first
    if delta<0:raise ValueError("source sequence reset")
    if any(math.ceil(float(x.split(":")[1].split(",")[0]))>TARGET for x in lines if x.startswith("#EXTINF:")):raise ValueError("oversize HLS segment")
    content=[x for x in lines if not x.startswith(("#EXTM3U","#EXT-X-VERSION:","#EXT-X-TARGETDURATION:","#EXT-X-MEDIA-SEQUENCE:","#EXT-X-DISCONTINUITY-SEQUENCE:"))]
    if delta==0:
        out=prefix(names).decode().splitlines()+["#EXT-X-DISCONTINUITY"]+content
    else:
        out=prefix([],len(names)+delta).decode().splitlines()+[f"#EXT-X-DISCONTINUITY-SEQUENCE:{len(names)}"]+content
    return ("\n".join(out)+"\n").encode(),first
class Startup:
    def __init__(self,bridge):
        self.bridge=bridge;self.session=None;self.lock=asyncio.Lock()
        self.assets=bridge.base/"assets/bumpers"
    def asset(self,name):
        if name not in NAMES:return None
        p=self.assets/(name+".ts")
        return p if p.is_file() else None
    async def close(self):
        s=self.session;self.session=None
        if s and s["task"] and not s["task"].done():
            s["task"].cancel()
            await asyncio.gather(s["task"],return_exceptions=True)
    async def expire(self):
        async with self.lock:
            if self.session and time.monotonic()-self.session["last"]>90:await self.close()
    async def prepare(self,s,row):
        # Only one producer, including retries. Status clips are already encoded.
        for attempt in range(2):
            try:
                await self.bridge.start(s["id"],row)
                s["body"]=await self.bridge.ready(s["id"])
                return
            except asyncio.CancelledError:raise
            except Exception:
                if "fallback_offline" not in s["names"] and self.asset("fallback_offline"):s["names"].append("fallback_offline")
                if attempt==0:await asyncio.sleep(10)
        s["failed"]=True
    async def manifest(self,ident,row):
        name=initial(row["group"])
        if not self.asset(name):
            await self.bridge.start(ident,row)
            return await self.bridge.ready(ident)
        async with self.lock:
            s=self.session;now=time.monotonic()
            if s and (now-s["last"]>90 or (s["failed"] and now-s["last"]>20)):
                await self.close();s=None
            if s and s["id"]!=ident:raise web.HTTPConflict(text="stream busy")
            if not s:
                if self.bridge.yt_active or (self.bridge.active and self.bridge.active!=ident and now-self.bridge.last<90):raise web.HTTPConflict(text="stream busy")
                s={"id":ident,"names":[name],"body":None,"first":None,"failed":False,"last":now,"task":None}
                self.session=s;s["task"]=asyncio.create_task(self.prepare(s,row))
            s["last"]=now
            if s["body"] is None:return prefix(s["names"],end=s["failed"])
            if self.bridge.active!=ident:raise web.HTTPServiceUnavailable(text="stream expired")
            self.bridge.last=now
            if s["first"] is not None:
                p=self.bridge.work/"index.m3u8"
                if p.is_file():s["body"]=p.read_bytes()
            try:
                data,s["first"]=splice(s["body"],s["names"],s["first"])
            except ValueError:raise web.HTTPServiceUnavailable(text="HLS timeline invalid")
            return data
    async def segment(self,ident,name):
        async with self.lock:
            s=self.session
            if not s or s["id"]!=ident or time.monotonic()-s["last"]>90 or name not in s["names"]:raise web.HTTPNotFound()
            p=self.asset(name)
            if not p or p.stat().st_size>16*1024**2:raise web.HTTPNotFound()
            s["last"]=time.monotonic()
            return p.read_bytes()
