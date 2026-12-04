"""Optional HLS startup/failure bumpers for the authenticated NASC lazy bridge.
The reserved seg98xxxxxx.ts namespace never overlaps the bridge's normal epoch.
Only already-admitted TV/cinema IDs can use these assets. No URLs from clients.
"""
import asyncio
import contextlib
import math
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from aiohttp import web

ASSET_SEG=re.compile(r"seg[0-9]{3}\.ts")
REAL_SEG=re.compile(r"seg[0-9]{8}\.ts")
RESERVED=re.compile(r"seg98[0-9]{6}\.ts")
TARGET=12
HDR={"Cache-Control":"no-store"}

def parse_manifest(body,pattern):
    text=body.decode("utf-8") if isinstance(body,bytes) else body
    seq=0; segments=[]; duration=None; ended=False
    for line in text.splitlines():
        line=line.strip()
        if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):seq=int(line.split(":",1)[1])
        elif line.startswith("#EXTINF:"):
            duration=float(line.split(":",1)[1].split(",",1)[0])
            if not math.isfinite(duration) or not 0<duration<=TARGET:raise ValueError("segment duration")
        elif line=="#EXT-X-ENDLIST":ended=True
        elif line.startswith(("#EXT-X-KEY","#EXT-X-MAP","#EXT-X-BYTERANGE","#EXT-X-DISCONTINUITY")):
            raise ValueError("unsupported source manifest")
        elif line and not line.startswith("#"):
            if duration is None or not pattern.fullmatch(line):raise ValueError("invalid segment")
            segments.append((duration,line));duration=None
    if not segments:raise ValueError("empty manifest")
    return seq,segments,ended

def render(seq,segments,discontinuities=(),disc_seq=0,end=False):
    if not segments:raise ValueError("empty playlist")
    out=["#EXTM3U","#EXT-X-VERSION:3",f"#EXT-X-TARGETDURATION:{TARGET}",f"#EXT-X-MEDIA-SEQUENCE:{seq}","#EXT-X-INDEPENDENT-SEGMENTS"]
    if disc_seq:out.append(f"#EXT-X-DISCONTINUITY-SEQUENCE:{disc_seq}")
    for i,(duration,name) in enumerate(segments):
        if i in discontinuities:out.append("#EXT-X-DISCONTINUITY")
        out.extend([f"#EXTINF:{duration:.6f},",name])
    if end:out.append("#EXT-X-ENDLIST")
    return ("\n".join(out)+"\n").encode()

@dataclass
class Session:
    ident:str
    row:dict
    seed:int=field(default_factory=lambda:98_000_000+secrets.randbelow(30_000)*32)
    started:float=field(default_factory=time.monotonic)
    last:float=field(default_factory=time.monotonic)
    prefix:list=field(default_factory=list)
    files:dict=field(default_factory=dict)
    task:object=None
    origin_seq:object=None
    ready:bool=False
    failed:bool=False
    final:object=None
    last_manifest:object=None
    real_announced:bool=False
    prefix_breaks:list=field(default_factory=list)

class Bumpers:
    def __init__(self,bridge):
        self.bridge=bridge;self.root=bridge.base/"assets/bumpers"
        self.session=None;self.lock=asyncio.Lock()
        self.assets={}
        for key in ("loading_cine","tuning_tv","fallback_offline"):
            folder=self.root/key
            _,rows,end=parse_manifest((folder/"index.m3u8").read_bytes(),ASSET_SEG)
            if not end or not all((folder/n).is_file() and 0<(folder/n).stat().st_size<1_000_000 for _,n in rows):
                raise ValueError("invalid bumper assets")
            self.assets[key]=[(dur,folder/name) for dur,name in rows]

    def append(self,s,key):
        result=[]
        for d,path in self.assets[key]:
            if len(s.files)>=32:raise ValueError("bumper sequence budget")
            name=f"seg{s.seed+len(s.files):08d}.ts"
            s.files[name]=path;result.append((d,name))
        return result

    async def prefetch(self,s):
        try:
            await self.bridge.start(s.ident,s.row)
            body=await self.bridge.ready(s.ident)
            seq,_,_=parse_manifest(body,REAL_SEG)
            s.origin_seq=seq
            s.ready=True
            s.last_manifest=body
        except asyncio.CancelledError:raise
        except Exception:s.failed=True

    async def close(self):
        s=self.session
        if s and s.task and not s.task.done():
            s.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):await s.task

    async def response(self,request,handler):
        match=request.match_info
        if not request.path.startswith("/stream/") or not all(k in match for k in ("token","id","name")):
            return await handler(request)
        ident=match["id"];name=match["name"]
        self.bridge.auth(match["token"])
        row=self.bridge.rows().get(ident)
        if not row or not row.get("lazy") or row.get("group") not in ("tv","cine"):
            return await handler(request)
        if not self.bridge.allowed_rows(ident):raise web.HTTPServiceUnavailable(text="no_active_source")
        if name!="index.m3u8":
            if RESERVED.fullmatch(name):
                s=self.session
                if not s or s.ident!=ident or name not in s.files:raise web.HTTPNotFound()
                s.last=time.monotonic()
                return web.Response(body=s.files[name].read_bytes(),content_type="video/mp2t",headers=HDR)
            if self.session and self.session.ident==ident:self.session.last=time.monotonic()
            return await handler(request)
        async with self.lock:
            s=self.session
            if s and time.monotonic()-s.last>90:
                await self.close();self.session=None;s=None
            if s and s.ident!=ident:raise web.HTTPConflict(text="stream busy")
            if s is None:
                if self.bridge.yt_active or (self.bridge.active and self.bridge.active!=ident and time.monotonic()-self.bridge.last<90):
                    raise web.HTTPConflict(text="stream busy")
                s=Session(ident,row);self.session=s
                s.task=asyncio.create_task(self.prefetch(s))
                if row["group"]=="tv":
                    await asyncio.wait({s.task},timeout=2)
                    if not s.ready:s.prefix=self.append(s,"tuning_tv")
                else:s.prefix=self.append(s,"loading_cine")
            s.last=time.monotonic()
            if s.final is not None:body=s.final
            elif s.failed:
                # Startup failure only; don't claim media playback or retry indefinitely.
                fallback=self.append(s,"fallback_offline")
                body=render(0,s.prefix+fallback,tuple(s.prefix_breaks)+((len(s.prefix),) if s.prefix else ()),end=True)
                s.final=body
            elif s.ready:
                try:
                    raw=s.last_manifest if not s.real_announced else await self.bridge.ready(ident)
                    seq,real,ended=parse_manifest(raw,REAL_SEG)
                    s.real_announced=True
                    if seq<s.origin_seq:raise ValueError("source sequence reset")
                    if seq==s.origin_seq:
                        body=render(0,s.prefix+real,tuple(s.prefix_breaks)+((len(s.prefix),) if s.prefix else ()),end=ended)
                    else:
                        body=render(len(s.prefix)+seq-s.origin_seq,real,disc_seq=len(s.prefix_breaks)+(1 if s.prefix else 0),end=ended)
                except Exception:
                    # A running stream has its own timeline; never rewind to a startup clip.
                    raise web.HTTPServiceUnavailable(text="stream unavailable")
            else:
                # The clip is static pre-rendered media, not a success receipt.
                # Extend once if the initial clip is almost exhausted before VOD buffer is ready.
                if s.row["group"]=="cine" and len(s.prefix)==len(self.assets["loading_cine"]) and time.monotonic()-s.started>=12:
                    s.prefix_breaks.append(len(s.prefix))
                    s.prefix+=self.append(s,"loading_cine")
                    body=render(0,s.prefix,tuple(s.prefix_breaks))
                else:
                    body=render(0,s.prefix,tuple(s.prefix_breaks))
            return web.Response(body=body,content_type="application/vnd.apple.mpegurl",headers=HDR)

def register(app,bridge):
    bumpers=Bumpers(bridge)
    @web.middleware
    async def middleware(request,handler):return await bumpers.response(request,handler)
    async def cleanup(app):await bumpers.close()
    app.middlewares.append(middleware)
    app.on_shutdown.append(cleanup)
    return bumpers
