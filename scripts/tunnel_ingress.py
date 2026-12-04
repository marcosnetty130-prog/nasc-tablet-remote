"""Authenticated HTTPS tunnel ingress for approved media, never a generic relay."""
import asyncio,hmac,json,re,time
from collections import deque
from pathlib import Path
from source_ledger import active_rows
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
def admitted(ident,base=BASE):
    """Admit current catalog IDs only when a verified active source link exists."""
    try:
        index=json.loads((base/"catalog_index.json").read_text())["items"]
        rows={r["id"]:r for r in index if r.get("kind") in ("tv","cine") and r.get("language")=="pt-BR" and r.get("state")=="metadata_only" and r.get("authorization") in ("official_publisher_candidate","item_license_declared")}
        ledger=json.loads((base/"catalog/source_ledger.json").read_text())
        return ident in rows and bool(active_rows(ledger,ident,rows))
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return False
async def guard(r):
    # TLS terminates at the SSH tunnel provider; this service listens only on loopback.
    # Forwarded headers are not proof of identity. Require the actual secret instead.
    if r.path=="/health":
        if not same(r.headers.get("X-Stream-Key",""),KEY):raise web.HTTPNotFound()
        limit()
        return web.json_response({"service":"nasc-twist","status":"ok","authenticated":True},headers={"Cache-Control":"no-store"})
    playlist=re.fullmatch(r"/playlist/([A-Za-z0-9_-]{43,128})/(?:tv\\.m3u|cine\\.m3u|art\\.png)",r.path)
    if playlist:
        if not same(playlist.group(1),KEY):raise web.HTTPNotFound()
        limit()
    m=re.fullmatch(r"/stream/([A-Za-z0-9_-]{43,128})/([A-Za-z0-9_-]{1,80})/(index\.m3u8|seg[0-9]{8}\.ts|bumper_(?:loading_cine|tuning_tv|fallback_offline)\.ts)",r.path)
    if not playlist:
        if not m or not same(m.group(1),KEY):raise web.HTTPNotFound()
        if not admitted(m.group(2)):raise web.HTTPNotFound()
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
