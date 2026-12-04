"""Authenticated lazy bridge adapter for the existing on-device HLS engine."""
import argparse, asyncio, json, time, contextlib, os
from urllib.parse import urlsplit
from hls_variant import choose, variants, manifest_copy_candidate, copy_compatible
from pathlib import Path
from aiohttp import web
from lazy_catalog import resolve, fetch, permitted, publisher_domains
from stream_production_rc import Bridge
class LazyBridge(Bridge):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.cfg=json.loads((self.base/"catalog_sources.json").read_text())
        self.resolve_lock=asyncio.Lock()
        self.attempts={}
        self.pending={}
        self.output_checked={}
        self.output_lock=asyncio.Lock()
    def rows(self):
        rows=super().rows()
        index=self.base/"catalog_index.json"
        if not index.exists():return rows
        for r in json.loads(index.read_text())["items"]:
            if r.get("state")!="metadata_only" or r.get("language")!="pt-BR":continue
            if r.get("authorization") not in ("official_publisher_candidate","item_license_declared"):continue
            i=r["id"]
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
        probe_source=row.get("resolver")!="tv"
        if row.get("resolver")=="tv" and ".m3u8" in urlsplit(u).path.lower():
            try:
                body=await asyncio.wait_for(asyncio.to_thread(fetch,u),8)
                master=u; text=body.decode("utf-8-sig")
                u=choose(text,master,360,lambda v:permitted(v,publisher_domains(self.cfg,row.get("source_id","iptv_org_br"))))
                selected=next((v for v in variants(text,master) if v["url"]==u),None)
                probe_source=selected is None or manifest_copy_candidate(selected,640,360)
            except Exception:pass
        p=None
        try:
            if not probe_source:raise ValueError("transcode directly")
            p=await asyncio.create_subprocess_exec("ffprobe","-v","error","-rw_timeout","4000000","-analyzeduration","1500000","-probesize","500000","-show_streams","-of","json",u,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
            out,_=await asyncio.wait_for(p.communicate(),7)
            w,h=(640,360) if row["group"]=="tv" else (854,480)
            if p.returncode==0 and copy_compatible(json.loads(out)["streams"],w,h):mode="remux"
        except Exception:pass
        finally:
            if p and p.returncode is None:p.kill();await p.wait()
        await super().start(ident,dict(row,url=u,trusted_publisher_manifest=True,mode=mode,codec_verified=(mode=="remux")))
    async def buffered(self,ident):
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            async with self.lock:
                if self.active!=ident:break
                path=self.work/"index.m3u8"
                if path.is_file():
                    body=path.read_bytes()
                    if body.count(b"#EXTINF:")>=2 or (b"#EXT-X-ENDLIST" in body and b"#EXTINF:" in body):
                        return body
                if not self.proc or self.proc.returncode is not None:break
            await asyncio.sleep(.25)
        raise web.HTTPServiceUnavailable(text="buffer unavailable")
    async def checked_buffer(self,ident):
        async with self.output_lock:
            body=await self.buffered(ident)
            if self.output_checked.get(ident)==self.epoch:return body
            import re
            names=[s for s in body.decode().splitlines() if re.fullmatch(r"seg[0-9]{8}\.ts",s)]
            if not names:raise web.HTTPServiceUnavailable(text="invalid segment")
            p=None
            try:
                p=await asyncio.create_subprocess_exec("ffprobe","-v","error","-show_streams","-of","json",str(self.work/names[-1]),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                out,_=await asyncio.wait_for(p.communicate(),5)
                row=self.attempts.get(ident,{})
                w,h=(640,360) if row.get("group")=="tv" else (854,480)
                if p.returncode or not copy_compatible(json.loads(out)["streams"],w,h):raise ValueError("incompatible output")
                self.output_checked={ident:self.epoch}
                return body
            except Exception:raise web.HTTPServiceUnavailable(text="output validation failed")
            finally:
                if p and p.returncode is None:p.kill();await p.wait()
    async def ready(self,ident):
        # The client gets an initial 6s buffer; remaining segments grow in background.
        # Keep the original 12-segment rolling window and cache ceiling.
        if ident not in self.attempts:return await super().ready(ident)
        while True:
            try:return await self.checked_buffer(ident)
            except web.HTTPServiceUnavailable:
                async with self.resolve_lock:
                    if self.active!=ident or not self.pending.get(ident):raise
                    async with self.lock:await self.stop()
                    await self.next_source(ident)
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
            return web.json_response({"service":"nasc-twist","mode":"lazy_catalog","indexed":{k:sum(x["group"]==k for x in index) for k in ("tv","cine")},"max_concurrent":1,"playback_homologated":False,"wifi_keepalive_seconds":15,"variant_selection":True,"youtube_hls":True,"youtube_reviewed":len(__import__("youtube_hls").reviewed(self.base))})
        app.router.add_get("/catalog/{token}/{kind}",catalog)
        app.router.add_get("/lazy-health",status)
        @web.middleware
        async def health_override(req,handler):
            if req.path=="/health":return await status(req)
            try:return await handler(req)
            except web.HTTPServiceUnavailable as e:
                if e.text=="busy":raise web.HTTPConflict(text="stream busy")
                raise
        app.middlewares.append(health_override)
        from youtube_hls import register
        register(app,self)
        return app
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8787);p.add_argument("--bind",default="127.0.0.1");a=p.parse_args()
    web.run_app(LazyBridge().app(),host=a.bind,port=a.port,access_log=None,handler_cancellation=True)
