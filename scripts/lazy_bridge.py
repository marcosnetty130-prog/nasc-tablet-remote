"""Authenticated lazy bridge adapter for the existing on-device HLS engine."""
import argparse, asyncio, json, time, contextlib, os, hashlib
from urllib.parse import urlsplit
from hls_variant import choose, variants, manifest_copy_candidate, copy_compatible
from pathlib import Path
from aiohttp import web
from lazy_catalog import resolve, fetch, permitted, publisher_domains
from stream_production_rc import Bridge, manifest_buffer_ready
from source_ledger import active_rows
class LazyBridge(Bridge):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.cfg=json.loads((self.base/"catalog_sources.json").read_text())
        self.resolve_lock=asyncio.Lock()
        self.attempts={}
        self.pending={}
        self.output_checked={}
        self.output_lock=asyncio.Lock()
        self.session_source={}
        self.session_deadline={}
        self.session_started={}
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
    def allowed_rows(self,ident):
        try:
            d=json.loads((self.base/"catalog/source_ledger.json").read_text())
            return active_rows(d,ident,self.rows())
        except (OSError,ValueError,KeyError):return []
    async def start(self,ident,row):
        if not row.get("lazy"):return await super().start(ident,row)
        async with self.resolve_lock:
            allowed=self.allowed_rows(ident)
            if not allowed:
                if self.active==ident:
                    async with self.lock:await self.stop()
                raise web.HTTPServiceUnavailable(text="no_active_source")
            if self.active==ident and self.proc and self.session_source.get(ident) in [r["id"] for r in allowed] and self.proc.returncode is None:
                self.last=time.monotonic();return
            if self.yt_active or (self.active and self.active!=ident and time.monotonic()-self.last<90):
                raise web.HTTPConflict(text="stream busy")
            if self.active==ident:
                async with self.lock:await self.stop()
            self.session_started={ident:time.monotonic()}
            self.session_deadline={ident:self.session_started[ident]+(65 if row.get("group")=="cine" else 25)}
            self.pending={ident:[]}
            self.attempts={ident:row}
            for r in allowed:
                try:
                    left=self.session_deadline[ident]-time.monotonic()
                    if left<=0:break
                    urls=await asyncio.wait_for(asyncio.to_thread(resolve,r,self.cfg),min(8,left))
                    self.pending[ident].extend((u,r) for u in (urls[:12] if "_batch_url_sha256" in r else urls[:3]))
                except Exception:continue
                if len(self.pending[ident])>=12:break
            self.pending[ident]=self.pending[ident][:12]
            await self.next_source(ident)
    async def next_source(self,ident):
        reason="no_eligible_candidate"
        while self.pending.get(ident):
            left=self.session_deadline[ident]-time.monotonic()
            if left<=0:reason="startup_timeout_25s";break
            u,row=self.pending[ident].pop(0)
            if row["id"] not in [r["id"] for r in self.allowed_rows(ident)]:
                reason="source_inactive";continue
            if row.get("resolver")=="tv" and ".m3u8" in urlsplit(u).path.lower():
                try:
                    body=await asyncio.wait_for(asyncio.to_thread(fetch,u),min(5,left))
                    u=choose(body.decode("utf-8-sig"),u,360,lambda v:permitted(v,publisher_domains(self.cfg,row.get("source_id","iptv_org_br"))))
                except Exception:reason="manifest_fetch_failed";continue
            if "_batch_url_sha256" in row and hashlib.sha256(u.encode()).hexdigest() not in row["_batch_url_sha256"]:
                reason="url_not_batch_verified";continue
            p=None
            try:
                left=self.session_deadline[ident]-time.monotonic()
                if left<=0:raise TimeoutError()
                p=await asyncio.create_subprocess_exec("ffprobe","-v","error","-rw_timeout","5000000","-analyzeduration","1500000","-probesize","500000","-show_streams","-of","json",u,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                out,_=await asyncio.wait_for(p.communicate(),min(7,left))
                if p.returncode:raise ValueError("ffprobe_failed")
                streams=json.loads(out)["streams"]
                v=next((x for x in streams if x.get("codec_type")=="video"),None)
                a=next((x for x in streams if x.get("codec_type")=="audio"),None)
                if not v or not a:raise ValueError("missing_av")
                w,h=(640,360) if row["group"]=="tv" else (854,480)
                mode="remux" if copy_compatible(streams,w,h) else "transcode"
            except Exception as e:
                reason="ffprobe_timeout" if isinstance(e,TimeoutError) else "ffprobe_invalid"
                continue
            finally:
                if p and p.returncode is None:p.kill();await p.wait()
            try:
                self.output_checked.clear()
                self.session_source={ident:row["id"]}
                self.attempts[ident]=row
                print("MODE",mode,"IN",v.get("codec_name"),a.get("codec_name"),"ID",ident,flush=True)
                await asyncio.wait_for(super().start(ident,dict(row,url=u,trusted_publisher_manifest=True,mode=mode,codec_verified=(mode=="remux"),startup_360=True)),max(.1,self.session_deadline[ident]-time.monotonic()))
                return
            except Exception:
                reason="ffmpeg_start_failed"
                async with self.lock:await self.stop()
        async with self.lock:
            if self.active==ident:await self.stop()
        raise web.HTTPServiceUnavailable(text=reason)
    async def buffered(self,ident):
        deadline=self.session_deadline.get(ident,time.monotonic()+25)
        while time.monotonic()<deadline:
            async with self.lock:
                if self.active!=ident:break
                path=self.work/"index.m3u8"
                if path.is_file():
                    body=path.read_bytes()
                    vod=self.attempts.get(ident,{}).get("group")=="cine"
                    if manifest_buffer_ready(body,min_seconds=25 if vod else 0,min_segments=6 if vod else 2):
                        return body
                if not self.proc or self.proc.returncode is not None:break
            await asyncio.sleep(.25)
        raise web.HTTPServiceUnavailable(text="buffer unavailable")
    async def checked_buffer(self,ident):
        async with self.output_lock:
            if self.session_source.get(ident) not in [r["id"] for r in self.allowed_rows(ident)]:raise web.HTTPServiceUnavailable(text="no_active_source")
            if self.output_checked.get(ident)==self.epoch:
                async with self.lock:
                    if self.active==ident and self.proc and self.proc.returncode is None and (self.work/"index.m3u8").is_file():return (self.work/"index.m3u8").read_bytes()
                raise web.HTTPServiceUnavailable(text="ffmpeg_stopped")
            body=await self.buffered(ident)
            import re
            names=[s for s in body.decode().splitlines() if re.fullmatch(r"seg[0-9]{8}\.ts",s)]
            if not names:raise web.HTTPServiceUnavailable(text="invalid segment")
            p=None
            try:
                p=await asyncio.create_subprocess_exec("ffprobe","-v","error","-show_streams","-of","json",str(self.work/names[-1]),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
                out,_=await asyncio.wait_for(p.communicate(),max(.1,min(5,self.session_deadline[ident]-time.monotonic())))
                row=self.attempts.get(ident,{})
                w,h=(640,360) if row.get("group")=="tv" else (854,480)
                if p.returncode or not copy_compatible(json.loads(out)["streams"],w,h):raise ValueError("incompatible output")
                self.output_checked={ident:self.epoch}
                print("MANIFEST_READY",ident,"SECONDS",round(time.monotonic()-self.session_started[ident],3),"OUT",[(s.get("codec_type"),s.get("codec_name"),s.get("width"),s.get("height")) for s in json.loads(out)["streams"]],flush=True)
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
                    if self.active==ident:
                        async with self.lock:await self.stop()
                    if not self.pending.get(ident) or time.monotonic()>=self.session_deadline.get(ident,0):raise web.HTTPServiceUnavailable(text="startup_timeout_or_candidates_exhausted")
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
        from network_playlists import register
        register(app,self)
        @web.middleware
        async def health_override(req,handler):
            if req.path=="/health":return await status(req)
            # Check active-source admission on segments too, not only manifest opens.
            if req.path.startswith("/stream/"):
                parts=req.path.split("/")
                if len(parts)==5 and parts[4].endswith(".ts"):
                    self.auth(parts[2]);ident=parts[3]
                    if self.active==ident and ident in self.session_source and self.session_source[ident] not in [r["id"] for r in self.allowed_rows(ident)]:
                        async with self.lock:await self.stop()
                        raise web.HTTPServiceUnavailable(text="no_active_source")
            try:return await handler(req)
            except web.HTTPServiceUnavailable as e:
                if e.text=="busy":raise web.HTTPConflict(text="stream busy")
                raise
        app.middlewares.append(health_override)
        from youtube_hls import register
        register(app,self)
        if (self.base/"config/enable_bumpers").is_file():
            from bumper_hls import register as register_bumpers
            try:register_bumpers(app,self)
            except (OSError,ValueError):print("SEGMENTED_BUMPERS_UNAVAILABLE_USING_TS",flush=True)
        return app
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8787);p.add_argument("--bind",default="127.0.0.1");a=p.parse_args()
    web.run_app(LazyBridge().app(),host=a.bind,port=a.port,access_log=None,handler_cancellation=True)
