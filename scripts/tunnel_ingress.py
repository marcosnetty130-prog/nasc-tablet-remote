"""Authenticated, fixed-route HTTPS ingress for approved NASC streaming."""
import asyncio,hmac,json,re,time
from collections import deque
from pathlib import Path
from aiohttp import web,ClientSession,ClientTimeout
from source_ledger import active_rows
BASE=Path.home()/"nasc-twist"
KEY=(BASE/"config/stream.key").read_text().strip()
if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}",KEY):raise RuntimeError("invalid stream credential")
TOKEN=r"[A-Za-z0-9_-]{43,128}"
ID=r"[A-Za-z0-9_-]{1,80}"
SEG=r"seg[0-9]{8}\.ts"
LEGACY_PLAY=re.compile(r"/playlist/("+TOKEN+r")/(tv\.m3u|cine\.m3u|art\.png)")
LEGACY_STREAM=re.compile(r"/stream/("+TOKEN+r")/("+ID+r")/(index\.m3u8|"+SEG+r"|bumper_(?:loading_cine|tuning_tv|fallback_offline)\.ts)")
EVEREST=re.compile(r"/everest/("+TOKEN+r")/(tv\.json|cine\.json|queue\.json|art\.png|art/"+ID+r"\.jpg|media/"+ID+r"/(?:index\.m3u8|video\.mp4|"+SEG+r")|release/"+ID+r")")
YT=re.compile(r"/yt/("+TOKEN+r")/([A-Za-z0-9_-]{11})/(index\.m3u8|video\.mp4|"+SEG+r")")
RANGE=re.compile(r"bytes=(?:[0-9]{1,15}-[0-9]{0,15}|-[0-9]{1,15})")
BUDGET={False:deque(),True:deque()}
def same(a,b):return hmac.compare_digest(a,b)
def limit(segment=False):
    q=BUDGET[segment];now=time.monotonic()
    while q and q[0]<=now-60:q.popleft()
    if len(q)>=(120 if segment else 30):raise web.HTTPTooManyRequests()
    q.append(now)
def admitted(ident,base=BASE):
    try:
        index=json.loads((base/"catalog_index.json").read_text())["items"]
        rows={r["id"]:r for r in index if r.get("kind") in ("tv","cine") and r.get("language")=="pt-BR" and r.get("state")=="metadata_only" and r.get("authorization") in ("official_publisher_candidate","item_license_declared","authorized_download")}
        ledger=json.loads((base/"catalog/source_ledger.json").read_text())
        return ident in rows and bool(active_rows(ledger,ident,rows))
    except (OSError,ValueError,KeyError,TypeError,AttributeError):return False
def route(path,method,header):
    if path=="/health":
        return same(header,KEY) and method=="GET"
    m=EVEREST.fullmatch(path) or YT.fullmatch(path)
    if m:
        if not same(header,KEY) or not same(m.group(1),KEY):return False
        release=bool(EVEREST.fullmatch(path) and m.group(2).startswith("release/"))
        return method=="POST" if release else method in ("GET","HEAD")
    m=LEGACY_PLAY.fullmatch(path)
    if m:return same(m.group(1),KEY) and method in ("GET","HEAD")
    m=LEGACY_STREAM.fullmatch(path)
    return bool(m and same(m.group(1),KEY) and method in ("GET","HEAD") and admitted(m.group(2)))
async def guard(r):
    if not route(r.path,r.method,r.headers.get("X-Stream-Key","")):raise web.HTTPNotFound()
    limit(r.path.endswith((".ts",".mp4")))
    if r.path=="/health":
        return web.json_response({"service":"nasc-twist","status":"ok","authenticated":True},headers={"Cache-Control":"no-store"})
    params={}
    if r.query:
        if not r.path.endswith(("tv.json","cine.json")):raise web.HTTPBadRequest()
        for k,v in r.query.items():
            if k not in ("page","q","category") or len(v)>100 or k in params:raise web.HTTPBadRequest()
            params[k]=v
    headers={}
    if "Range" in r.headers:
        if not r.path.endswith(".mp4") or not RANGE.fullmatch(r.headers["Range"]):raise web.HTTPBadRequest()
        headers["Range"]=r.headers["Range"]
    if r.method=="POST" and r.content_length not in (None,0):raise web.HTTPBadRequest()
    try:
        async with ClientSession(timeout=ClientTimeout(total=None,sock_connect=5,sock_read=100),auto_decompress=False) as s:
            async with s.request(r.method,"http://127.0.0.1:8787"+r.path,params=params,headers=headers,allow_redirects=False) as q:
                if q.status not in (200,206,416):return web.Response(status=q.status if q.status in (400,404,409,429,503) else 502)
                out_headers={"Content-Type":q.headers.get("Content-Type","application/octet-stream"),"Cache-Control":"no-store","Referrer-Policy":"no-referrer"}
                for h in ("Content-Length","Content-Range","Accept-Ranges"):
                    if h in q.headers:out_headers[h]=q.headers[h]
                out=web.StreamResponse(status=q.status,headers=out_headers)
                await out.prepare(r)
                if r.method!="HEAD":
                    async for chunk in q.content.iter_chunked(65536):await out.write(chunk)
                await out.write_eof()
                return out
    except (asyncio.TimeoutError,ConnectionError,OSError):raise web.HTTPBadGateway()
if __name__=="__main__":
    app=web.Application(client_max_size=1024)
    app.router.add_route("*","/{tail:.*}",guard)
    web.run_app(app,host="127.0.0.1",port=8791,access_log=None,handler_cancellation=True)
