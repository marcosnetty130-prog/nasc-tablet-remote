"""Authenticated lazy bridge adapter for the existing on-device HLS engine."""
import argparse, asyncio, json, time, contextlib, os
from urllib.parse import urlsplit
from hls_variant import select, manifest_copy_candidate, copy_compatible
from network_guard import public_url
from collections import defaultdict, deque
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from aiohttp import web
from lazy_catalog import resolve, fetch, permitted
from stream_production_rc import Bridge
class LazyBridge(Bridge):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.cfg=json.loads((self.base/"catalog_sources.json").read_text())
        self.resolve_lock=asyncio.Lock()
        self.attempts={}
        self.pending={}
        self.checked={}
        self.rate=defaultdict(deque)
        self.log=logging.getLogger("nasc.bridge")
        if not self.log.handlers:
            (self.base/"logs").mkdir(exist_ok=True)
            handler=RotatingFileHandler(self.base/"logs"/"bridge_audit.log",maxBytes=5*1024*1024,backupCount=3)
            self.log.addHandler(handler);self.log.setLevel(logging.INFO)
    def rows(self):
        rows=super().rows()
        index=self.base/"catalog_index.json"
        if not index.exists():return rows
        for r in json.loads(index.read_text())["items"]:
            if r.get("state")!="metadata_only" or r.get("language")!="pt-BR":continue
            if r.get("authorization") not in ("official_publisher_candidate","item_license_declared"):continue
            i=r["id"]
            if not __import__("re").fullmatch(r"[A-Za-z0-9_-]{1,80}",i):continue
            if i in rows:continue
            rows[i]=dict(r,group=r["kind"],lazy=True)
        return rows
    async def start(self,ident,row):
        if not row.get("lazy"):return await super().start(ident,row)
        async with self.resolve_lock:
            if self.active==ident and self.proc and (self.proc.returncode is None or (self.work/"index.m3u8").exists()):
                self.last=time.monotonic();return
            if self.yt_active or (self.active and time.monotonic()-self.last<90):raise web.HTTPServiceUnavailable(text="busy")
            try: urls=await asyncio.wait_for(asyncio.to_thread(resolve,row,self.cfg),25)
            except Exception:raise web.HTTPBadGateway(text="catalog resolution failed")
            if not urls:raise web.HTTPBadGateway(text="no eligible source")
            self.pending[ident]=list(urls[:3]);self.attempts[ident]=row
            await self.next_source(ident)
    async def next_source(self,ident):
        if not self.pending.get(ident):raise web.HTTPBadGateway(text="sources unavailable")
        row=self.attempts[ident];u=self.pending[ident].pop(0)
        mode="transcode"
        try:
            await asyncio.wait_for(asyncio.to_thread(public_url,u),5)
            if row.get("resolver")=="tv" and ".m3u8" in urlsplit(u).path.lower():
                body=await asyncio.wait_for(asyncio.to_thread(fetch,u),8)
                v=select(body.decode("utf-8-sig"),u,360,lambda x:permitted(x,self.cfg["tv"]["publisher_suffixes"]))
                if v:
                    u=v["url"]
                    await asyncio.wait_for(asyncio.to_thread(public_url,u),5)
                    if manifest_copy_candidate(v,640,360):mode="remux"
        except Exception:raise web.HTTPBadGateway(text="media origin unavailable")
        self.checked.pop(ident,None)
        await super().start(ident,dict(row,url=u,trusted_publisher_manifest=True,mode=mode,codec_verified=(mode=="remux")))
        self.attempts[ident]=dict(row,chosen_mode=mode,chosen_url=u)
    async def validate_first(self,ident,body):
        # Check produced segment, not the upstream manifest's codec claim.
        if self.checked.get(ident)==self.epoch:return body
        name=next((x for x in body.decode().splitlines() if __import__("re").fullmatch(r"seg[0-9]{8}\.ts",x)),None)
        if not name:raise web.HTTPBadGateway(text="missing segment")
        p=None
        try:
            p=await asyncio.create_subprocess_exec("ffprobe","-v","error","-show_streams","-of","json",str(self.work/name),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
            out,_=await asyncio.wait_for(p.communicate(),5)
            row=self.attempts.get(ident,{})
            w,h=(640,360) if row.get("group")=="tv" else (854,480)
            if p.returncode or not copy_compatible(json.loads(out)["streams"],w,h):raise ValueError("incompatible output")
            self.checked[ident]=self.epoch
            return body
        except Exception:
            row=self.attempts.get(ident,{})
            if row.get("chosen_mode")!="remux":raise web.HTTPBadGateway(text="output validation failed")
            async with self.resolve_lock:
                async with self.lock:await self.stop()
                await super().start(ident,dict(row,url=row["chosen_url"],trusted_publisher_manifest=True,mode="transcode",codec_verified=False))
                self.attempts[ident]=dict(row,chosen_mode="transcode")
            return await self.validate_first(ident,await super().ready(ident))
        finally:
            if p and p.returncode is None:p.kill();await p.wait()
    async def ready(self,ident):
        try:return await self.validate_first(ident,await super().ready(ident))
        except web.HTTPServiceUnavailable:
            async with self.resolve_lock:
                if self.active!=ident or not self.pending.get(ident):raise
                async with self.lock:await self.stop()
                await self.next_source(ident)
            return await self.validate_first(ident,await super().ready(ident))
    def app(self):
        app=super().app()
        async def keepalive():
            while True:
                try:
                    p=await asyncio.create_subprocess_exec("/system/bin/ping","-c","1","-W","2","192.168.0.1",stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
                    try:await asyncio.wait_for(p.wait(),4)
                    except TimeoutError:p.kill();await p.wait()
                except OSError:pass
                await asyncio.sleep(15)
        async def lifecycle(app):
            t=asyncio.create_task(keepalive())
            yield
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError):await t
        app.cleanup_ctx.append(lifecycle)
        async def sync_loop():
            from sync_lazy_catalog import sync
            while True:
                try:await asyncio.to_thread(sync,self.base)
                except Exception as e:print("SYNC_FAILED",type(e).__name__,flush=True)
                await asyncio.sleep(900)
        async def sync_lifecycle(app):
            task=asyncio.create_task(sync_loop())
            yield
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):await task
        app.cleanup_ctx.append(sync_lifecycle)
        async def catalog(r):
            self.auth(r.match_info["token"]);kind=r.match_info["kind"]
            if kind not in ("tv","cine"):raise web.HTTPNotFound()
            items=[{k:v for k,v in x.items() if k in ("id","title","logo","poster","category","duration","series","season","episode","state")} for x in self.rows().values() if x["group"]==kind]
            return web.json_response({"state":"metadata_only_not_playback_verified","items":items})
        async def status(r):
            index=[x for x in self.rows().values() if x.get("lazy")]
            return web.json_response({"service":"nasc-twist","mode":"lazy_catalog","indexed":{k:sum(x["group"]==k for x in index) for k in ("tv","cine")},"max_concurrent":1,"playback_homologated":False,"wifi_keepalive_seconds":15,"variant_selection":True})
        app.router.add_get("/catalog/{token}/{kind}",catalog)
        app.router.add_get("/lazy-health",status)
        @web.middleware
        async def health_override(req,handler):
            if req.path=="/health":return await status(req)
            now=time.monotonic()
            # Segment requests use a separate budget so 3-second HLS remains playable.
            peer=req.remote or "unknown"
            segment=req.path.endswith(".ts")
            key=(peer,segment)
            q=self.rate[key]
            while q and q[0]<=now-60:q.popleft()
            if len(q)>=(120 if segment else 30):raise web.HTTPTooManyRequests()
            q.append(now)
            if len(self.rate)>1024:
                for k,v in list(self.rate.items()):
                    if not v or v[-1]<=now-60:self.rate.pop(k,None)
            return await handler(req)
        app.middlewares.append(health_override)
        return app
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8787);p.add_argument("--bind",default="127.0.0.1");a=p.parse_args()
    web.run_app(LazyBridge().app(),host=a.bind,port=a.port,access_log=None,handler_cancellation=True)
