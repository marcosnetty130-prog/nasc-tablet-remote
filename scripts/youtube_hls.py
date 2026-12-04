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
    p=await asyncio.create_subprocess_exec("yt-dlp","--ignore-config","--no-playlist","--no-cache-dir","--no-warnings","--socket-timeout","8","--retries","0","-f","best[ext=mp4][height<=360][vcodec^=avc1][acodec^=mp4a]","-g","https://www.youtube.com/watch?v="+ident,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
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

# Immutable, reviewed 360p assets: cache only the published checksum-matched file.
async def reviewed_mp4(base,row):
    import hashlib,os,shutil
    from urllib.parse import urljoin
    asset=row.get("asset","");digest=row.get("sha256","");size=row.get("size_bytes",0)
    prefix="https://github.com/marcosnetty130-prog/nasc-tablet-remote/releases/download/yt-cache-latest/"
    if not re.fullmatch(r"nasc-[a-f0-9]{24}\.mp4",asset) or not re.fullmatch(r"[a-f0-9]{64}",digest) or type(size)!=int or not 0<size<=8*1024**2 or row.get("stream_url")!=prefix+asset or row.get("audio_language")!="pt-BR" or row.get("height")!=360 or not row.get("license"):
        raise web.HTTPNotFound()
    root=base/"cache/youtube_verified";root.mkdir(mode=0o700,parents=True,exist_ok=True)
    final=root/(digest+".mp4");tmp=root/(digest+".part")
    def valid():
        if not final.is_file() or final.is_symlink() or final.stat().st_size!=size:return False
        h=hashlib.sha256()
        with final.open("rb") as f:
            for chunk in iter(lambda:f.read(65536),b""):h.update(chunk)
        return h.hexdigest()==digest
    if await asyncio.to_thread(valid):return final
    if shutil.disk_usage(root).free<4*1024**3+size:raise web.HTTPServiceUnavailable(text="storage")
    if sum(p.stat().st_size for p in root.glob("*.mp4"))+size>24*1024**2:raise web.HTTPServiceUnavailable(text="cache capacity")
    try:
        url=prefix+asset
        async with ClientSession(timeout=ClientTimeout(total=75),headers={"User-Agent":"NASC-Reviewed-Media/1","Accept-Encoding":"identity"},auto_decompress=False) as s:
            for _ in range(4):
                u=urlsplit(url)
                if u.scheme!="https" or u.username or u.password or u.port not in (None,443) or u.hostname not in ("github.com","release-assets.githubusercontent.com","objects.githubusercontent.com","github-releases.githubusercontent.com"):raise ValueError("media host")
                async with s.get(url,allow_redirects=False) as response:
                    if response.status in (301,302,303,307,308):
                        url=urljoin(url,response.headers["Location"]);continue
                    if response.status!=200:raise ValueError("media HTTP")
                    h=hashlib.sha256();count=0
                    with tmp.open("wb") as out:
                        async for chunk in response.content.iter_chunked(65536):
                            count+=len(chunk)
                            if count>size:raise ValueError("size")
                            h.update(chunk);out.write(chunk)
                        out.flush();os.fsync(out.fileno())
                    if count!=size or h.hexdigest()!=digest:raise ValueError("integrity")
                    break
            else:raise ValueError("redirect limit")
        p=await asyncio.create_subprocess_exec("ffprobe","-v","error","-protocol_whitelist","file","-read_intervals","%+2","-show_frames","-show_streams","-of","json",str(tmp),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
        try:raw,err=await asyncio.wait_for(p.communicate(),25)
        finally:
            if p.returncode is None:p.kill();await p.wait()
        if p.returncode or err:raise ValueError("probe")
        d=json.loads(raw);v=next(x for x in d["streams"] if x["codec_type"]=="video");a=next(x for x in d["streams"] if x["codec_type"]=="audio")
        if not (v["codec_name"]=="h264" and v.get("profile") in ("Constrained Baseline","Baseline","Main") and 0<v["level"]<=30 and v["pix_fmt"]=="yuv420p" and v["height"]==360 and v["width"]<=640 and a["codec_name"]=="aac" and a.get("profile")=="LC" and a["sample_rate"] in ("44100","48000") and a["channels"]==2 and any(x.get("media_type")=="video" for x in d["frames"]) and any(x.get("media_type")=="audio" for x in d["frames"])):raise ValueError("codec")
        os.chmod(tmp,0o600);os.replace(tmp,final)
        print("YT_VERIFIED_MP4_READY",row["videoId"],count,flush=True)
        return final
    finally:tmp.unlink(missing_ok=True)

def register(app,bridge):
    mp4_lock=asyncio.Lock()
    async def hls(r):
        bridge.auth(r.match_info["token"]);ident=r.match_info["id"];name=r.match_info["name"]
        if not VID.fullmatch(ident):raise web.HTTPNotFound()
        row=bridge.rows().get(ident)
        explicitly_approved=bool(row and row.get("group")=="youtube" and row.get("authorized") is True and row.get("rights_reference") and row.get("license"))
        approved_review=reviewed(bridge.base).get(ident)
        if not explicitly_approved and not approved_review:raise web.HTTPNotFound()
        if name=="video.mp4":
            if not approved_review:raise web.HTTPNotFound()
            try:
                async with mp4_lock:media=await reviewed_mp4(bridge.base,approved_review)
            except web.HTTPException:raise
            except Exception as e:
                print("YT_MP4_UNAVAILABLE",ident,type(e).__name__,flush=True)
                raise web.HTTPBadGateway(text="reviewed media unavailable")
            return web.FileResponse(media,headers={"Content-Type":"video/mp4","Cache-Control":"no-store"})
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
                    await Bridge.start(bridge,ident,dict(group="cine",url=source,trusted_publisher_manifest=True,mode="transcode",startup_360=True))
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
