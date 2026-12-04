"""One on-demand HLS pipeline for explicitly approved YouTube IDs and reviewed Commons media."""
import asyncio,json,re,time
from pathlib import Path
from urllib.parse import urlsplit,unquote
from aiohttp import web,ClientSession,ClientTimeout
from stream_production_rc import Bridge,SEG
VID=re.compile(r"[A-Za-z0-9_-]{11}")
def reviewed(base):
    p=base/"config/youtube_reviewed.json"
    if not p.exists():return {}
    rows={}
    for x in json.loads(p.read_text()).get("items",[]):
        i=x.get("videoId","");u=urlsplit(x.get("rights_reference",""))
        if not VID.fullmatch(i) or x.get("media_origin")!="reviewed_wikimedia_commons" or x.get("source")!="authorized_youtube":continue
        if not x.get("license") or u.scheme!="https" or u.netloc!="commons.wikimedia.org" or not u.path.startswith("/wiki/File:"):continue
        rows[i]=x
    return rows
async def commons_source(row):
    title=unquote(urlsplit(row["rights_reference"]).path.removeprefix("/wiki/"))
    async with ClientSession(timeout=ClientTimeout(total=12),headers={"User-Agent":"NASC-Twist/1.0 personal media client"}) as s:
        async with s.get("https://commons.wikimedia.org/w/api.php",params={"action":"query","titles":title,"prop":"imageinfo","iiprop":"url|mime","format":"json"},allow_redirects=False) as r:
            r.raise_for_status();j=await r.json()
    info=next(iter(j["query"]["pages"].values()))["imageinfo"][0]
    u=urlsplit(info["url"])
    if u.scheme!="https" or u.netloc!="upload.wikimedia.org" or not info.get("mime","").startswith("video/"):raise ValueError("unapproved media")
    return info["url"]
async def youtube_source(ident):
    p=await asyncio.create_subprocess_exec("yt-dlp","--ignore-config","--no-playlist","--no-cache-dir","--no-warnings","--socket-timeout","8","--retries","0","-f","best[ext=mp4][height<=480][vcodec^=avc1][acodec^=mp4a]","-g","https://www.youtube.com/watch?v="+ident,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
    try:
        out,_=await asyncio.wait_for(p.communicate(),25)
        if p.returncode:raise ValueError("provider unavailable")
        lines=out.decode().splitlines()
        if len(lines)!=1:raise ValueError("progressive stream unavailable")
        u=urlsplit(lines[0])
        if u.scheme!="https" or not u.hostname or not u.hostname.endswith(".googlevideo.com") or u.username or u.password or u.port not in (None,443):raise ValueError("unexpected media host")
        return lines[0]
    finally:
        if p.returncode is None:p.kill();await p.wait()
def register(app,bridge):
    async def hls(r):
        bridge.auth(r.match_info["token"]);ident=r.match_info["id"];name=r.match_info["name"]
        if not VID.fullmatch(ident):raise web.HTTPNotFound()
        row=bridge.rows().get(ident)
        explicitly_approved=bool(row and row.get("group")=="youtube" and row.get("authorized") is True and row.get("rights_reference") and row.get("license"))
        approved_review=reviewed(bridge.base).get(ident)
        if not explicitly_approved and not approved_review:raise web.HTTPNotFound()
        if name=="index.m3u8":
            async with bridge.resolve_lock:
                if bridge.active!=ident or not bridge.proc:
                    if bridge.yt_active or (bridge.active and time.monotonic()-bridge.last<90):raise web.HTTPServiceUnavailable(text="busy")
                    try:
                        if explicitly_approved:
                            try:source=await youtube_source(ident)
                            except Exception:
                                if not approved_review:raise
                                source=await commons_source(approved_review)
                        else:source=await commons_source(approved_review)
                    except Exception:raise web.HTTPBadGateway(text="media source unavailable")
                    await Bridge.start(bridge,ident,dict(group="cine",url=source,trusted_publisher_manifest=True,mode="transcode"))
                else:bridge.last=time.monotonic()
            body=await Bridge.ready(bridge,ident)
            return web.Response(body=body,content_type="application/vnd.apple.mpegurl",headers={"Cache-Control":"no-store"})
        if SEG.fullmatch(name):
            async with bridge.lock:
                p=bridge.work/name
                if bridge.active!=ident or not p.is_file() or p.stat().st_size>16*1024**2:raise web.HTTPNotFound()
                bridge.last=time.monotonic();data=p.read_bytes()
            return web.Response(body=data,content_type="video/mp2t",headers={"Cache-Control":"no-store"})
        raise web.HTTPNotFound()
    app.router.add_get("/yt/{token}/{id}/{name}",hls)
