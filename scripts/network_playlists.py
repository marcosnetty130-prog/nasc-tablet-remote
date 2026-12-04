"""Authenticated M3U endpoints, with no credentials in repository artifacts."""
import ipaddress,json,re,struct,zlib
from urllib.parse import urlsplit
from aiohttp import web
from private_bridge_playlist import export

def origin(bridge,host):
    # Do not trust arbitrary Host/X-Forwarded-Host for embedding credentials.
    try:
        u=urlsplit("http://"+host)
        ip=ipaddress.ip_address(u.hostname)
        if not ip.is_loopback and any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")) and u.port==8787:
            return "http://"+host
    except (ValueError,TypeError):pass
    p=next((bridge.base/"config"/n for n in ("tunnel_origin","https_origin") if (bridge.base/"config"/n).is_file()),bridge.base/"config/https_origin")
    if p.exists():
        o=p.read_text().strip().rstrip("/")
        u=urlsplit(o)
        if u.scheme=="https" and u.hostname and not (u.username or u.password or u.query or u.fragment or u.path):return o
    return "http://127.0.0.1:8787"

def generic_png():
    def chunk(t,b):return struct.pack(">I",len(b))+t+b+struct.pack(">I",zlib.crc32(t+b)&0xffffffff)
    w,h=160,90
    pixels=b"".join(b"\0"+b"".join(bytes((245,158,11) if 20<=x<140 and 65<=y<70 else (22,27,34) if 15<=x<145 and 15<=y<75 else (13,17,23)) for x in range(w)) for y in range(h))
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))+chunk(b"IDAT",zlib.compress(pixels))+chunk(b"IEND",b"")
ART=generic_png()
def register(app,bridge):
    async def playlist(req):
        bridge.auth(req.match_info["token"])
        kind=req.match_info["kind"]
        if kind not in ("tv","cine"):raise web.HTTPNotFound()
        o=origin(bridge,req.host)
        rows=[]
        for i,r in bridge.rows().items():
            if r.get("group")!=kind or not r.get("lazy") or not bridge.allowed_rows(i):continue
            row=dict(r)
            # Avoid untrusted local file paths and non-HTTP image URLs.
            row.pop("poster_cache",None);row.pop("poster_origin",None)
            art=row.get("logo") or row.get("poster") or ""
            try:
                u=urlsplit(art)
                if row.get("artwork_verified") is not True or u.scheme!="https" or not u.hostname or u.username or u.password or u.fragment or any(c.isspace() for c in art):raise ValueError()
            except (ValueError,TypeError):
                art=o+"/playlist/"+bridge.token+"/art.png"
            row["logo"]=art;row["poster"]=art
            rows.append(row)
        payload,count=export(rows,o,bridge.token,kind,o if o.startswith("https://") else None,metadata_only=True)
        return web.Response(text=payload,content_type="audio/x-mpegurl",headers={"Cache-Control":"no-store","Referrer-Policy":"no-referrer"})
    async def art(req):
        bridge.auth(req.match_info["token"])
        return web.Response(body=ART,content_type="image/png",headers={"Cache-Control":"no-store"})
    app.router.add_get("/playlist/{token}/{kind:tv|cine}.m3u",playlist)
    app.router.add_get("/playlist/{token}/art.png",art)
