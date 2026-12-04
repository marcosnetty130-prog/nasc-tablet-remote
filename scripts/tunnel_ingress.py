"""Authenticated HTTPS tunnel ingress for approved media, never a generic relay."""
import asyncio,hmac,json,re,time
from collections import deque
from pathlib import Path
from aiohttp import web,ClientSession,ClientTimeout
BASE=Path.home()/"nasc-twist"
KEY=(BASE/"config/stream.key").read_text().strip()
def same(a,b):return hmac.compare_digest(a,b)
BUDGET={False:deque(),True:deque()}
def limit(segment=False):
    q=BUDGET[segment];now=time.monotonic()
    while q and q[0]<=now-60:q.popleft()
    if len(q)>=(120 if segment else 30):raise web.HTTPTooManyRequests()
    q.append(now)
async def guard(r):
    # TLS terminates at the SSH tunnel provider; this service listens only on loopback.
    # Forwarded headers are not proof of identity. Require the actual secret instead.
    if r.path=="/health":
        if not same(r.headers.get("X-Stream-Key",""),KEY):raise web.HTTPNotFound()
        limit()
        return web.json_response({"service":"nasc-twist","status":"ok","authenticated":True},headers={"Cache-Control":"no-store"})
    m=re.fullmatch(r"/stream/([A-Za-z0-9_-]{43,128})/([A-Za-z0-9_-]{1,80})/(index\.m3u8|seg[0-9]{8}\.ts)",r.path)
    if not m or not same(m.group(1),KEY):raise web.HTTPNotFound()
    # External media admission is independent of catalog discovery.
    rows=json.loads((BASE/"catalog_index.json").read_text())["items"]
    row=next((x for x in rows if x["id"]==m.group(2)),None)
    if not row:raise web.HTTPNotFound()
    allowed=BASE/"config/external_allowed.json"
    ids=json.loads(allowed.read_text()) if allowed.exists() else []
    if row["id"] not in ids:raise web.HTTPNotFound()
    limit(r.path.endswith(".ts"))
    async with ClientSession(timeout=ClientTimeout(total=180),auto_decompress=False) as s:
        async with s.get("http://127.0.0.1:8787"+r.path,allow_redirects=False) as q:
            out=web.StreamResponse(status=q.status,headers={"Content-Type":q.headers.get("Content-Type","application/octet-stream"),"Cache-Control":"no-store"})
            await out.prepare(r)
            async for chunk in q.content.iter_chunked(65536):await out.write(chunk)
            await out.write_eof()
            return out
if __name__=="__main__":
    app=web.Application(client_max_size=1024)
    app.router.add_get("/{tail:.*}",guard)
    web.run_app(app,host="127.0.0.1",port=8791,access_log=None,handler_cancellation=True)
