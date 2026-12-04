"""Private SkyTube feed and low-memory relay of reviewed compatibility assets."""
import argparse,asyncio,hmac,json,re,time
from pathlib import Path
from urllib.parse import urlsplit
from aiohttp import web,ClientSession,ClientTimeout
ROOT="https://github.com/marcosnetty130-prog/nasc-tablet-remote/releases/download/yt-cache-latest/"
FEED="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/youtube_feed.json"
VID=re.compile(r"[A-Za-z0-9_-]{11}")
ASSET=re.compile(r"nasc-[a-f0-9]{24}\.(mp4|jpg)")
class Sky:
    def __init__(self,base):
        self.base=base
        self.key=(base/"config/stream.key").read_text().strip()
        if len(self.key)<43:raise ValueError("weak key")
        self.items=[];self.updated=0;self.refresh_lock=asyncio.Lock();self.busy=asyncio.Lock()
    def auth(self,r):
        provided=r.match_info.get("token","") or r.headers.get("X-Stream-Key","")
        if not hmac.compare_digest(provided,self.key):raise web.HTTPUnauthorized()
    async def refresh(self):
        async with self.refresh_lock:
            if self.items and time.monotonic()-self.updated<300:return
            try:
                async with ClientSession(timeout=ClientTimeout(total=12)) as s:
                    async with s.get(FEED,allow_redirects=False) as q:
                        q.raise_for_status();data=json.loads(await q.content.read(200000))
                items=[];seen=set()
                for x in data["items"]:
                    v=x.get("videoId","")
                    if not VID.fullmatch(v) or v in seen or x.get("source")!="authorized_youtube" or not x.get("rights_reference") or not x.get("license"):continue
                    if not ASSET.fullmatch(x.get("asset","")) or not x["asset"].endswith(".mp4") or not ASSET.fullmatch(x.get("poster_asset","")) or not x["poster_asset"].endswith(".jpg"):continue
                    if not x.get("title") or not x.get("author") or x.get("video_codec")!="h264" or x.get("audio_codec")!="aac" or not 0<x.get("height",0)<=480:continue
                    items.append(x);seen.add(v)
                if items:self.items=items
                self.updated=time.monotonic()
            except Exception:
                if not self.items:raise web.HTTPServiceUnavailable(text="feed unavailable")
    async def page(self,r):
        self.auth(r);await self.refresh()
        try:offset=max(0,int(r.query.get("offset","0")));limit=min(10,max(1,int(r.query.get("limit","10"))))
        except ValueError:raise web.HTTPBadRequest()
        q=r.query.get("q","").casefold()[:160]
        rows=[x for x in self.items if not q or q in (x["title"]+" "+x["author"]).casefold()]
        def item(x):
            v=x["videoId"]
            return {"videoId":v,"title":x["title"],"channel":x["author"],"author":x["author"],"description":x.get("description",""),"thumbnail":"/remote/yt/"+self.key+"/poster/"+v,"stream_url":"/remote/yt/"+self.key+"/play/"+v,"duration":x.get("duration",0),"width":x["width"],"height":x["height"],"license":x["license"],"watch_url":x.get("watch_url","")}
        return web.json_response({"schema":1,"items":[item(x) for x in rows[offset:offset+limit]],"next_offset":offset+limit if offset+limit<len(rows) else None,"total":len(rows),"source":"reviewed_assets","live_search":False},headers={"Cache-Control":"no-store"})
    async def asset(self,r):
        self.auth(r);await self.refresh()
        x=next((x for x in self.items if x["videoId"]==r.match_info["id"]),None)
        if not x:raise web.HTTPNotFound()
        video=r.match_info["kind"]=="play"
        if video and self.busy.locked():raise web.HTTPServiceUnavailable(text="busy")
        if video:await self.busy.acquire()
        try:
            headers={}
            if video and r.headers.get("Range"):
                v=r.headers["Range"]
                if not re.fullmatch(r"bytes=\d*-\d*",v):raise web.HTTPBadRequest()
                headers["Range"]=v
            url=ROOT+x["asset" if video else "poster_asset"]
            async with ClientSession(timeout=ClientTimeout(total=None,sock_connect=10,sock_read=20),auto_decompress=False) as s:
                for _ in range(3):
                    async with s.get(url,headers=headers,allow_redirects=False) as q:
                        if q.status in (301,302,303,307,308):
                            url=q.headers.get("Location","");p=urlsplit(url)
                            if p.scheme!="https" or p.hostname not in ("release-assets.githubusercontent.com","objects.githubusercontent.com","github-releases.githubusercontent.com") or p.username or p.password:raise web.HTTPBadGateway()
                            continue
                        if q.status not in (200,206):raise web.HTTPBadGateway()
                        cap=8*1024*1024 if video else 256*1024
                        if q.content_length and q.content_length>cap:raise web.HTTPBadGateway()
                        out=web.StreamResponse(status=q.status,headers={**{k:q.headers[k] for k in ("Content-Length","Content-Range","Accept-Ranges") if k in q.headers},"Content-Type":"video/mp4" if video else "image/jpeg","Cache-Control":"no-store"})
                        await out.prepare(r);total=0
                        async for chunk in q.content.iter_chunked(65536):
                            total+=len(chunk)
                            if total>cap:raise RuntimeError("asset limit")
                            await out.write(chunk)
                        await out.write_eof();return out
                raise web.HTTPBadGateway()
        finally:
            if video:self.busy.release()
    def app(self):
        app=web.Application(client_max_size=1024)
        for name in ("feed","search"):
            app.router.add_get("/remote/yt/"+name,self.page)
            app.router.add_get("/remote/yt/{token}/"+name,self.page)
        app.router.add_get("/remote/yt/{token}/{kind:play|poster}/{id}",self.asset)
        return app
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--port",type=int,default=8792);a=p.parse_args()
    web.run_app(Sky(Path.home()/"nasc-twist").app(),host="127.0.0.1",port=a.port,access_log=None,handler_cancellation=True)
