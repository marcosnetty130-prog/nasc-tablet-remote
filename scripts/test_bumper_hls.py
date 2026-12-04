#!/usr/bin/env python3
"""Local HTTP canaries with the actual Twist-generated clips; no public media."""
import asyncio, pathlib, time, re
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from bumper_hls import register,parse_manifest,REAL_SEG,RESERVED

BASE=pathlib.Path.home()/"nasc-twist"
def body(seq=100):
    return ("#EXTM3U\n#EXT-X-TARGETDURATION:3\n#EXT-X-MEDIA-SEQUENCE:"+str(seq)+"\n"+"".join(f"#EXTINF:3.000,\nseg{i:08d}.ts\n" for i in range(seq,seq+6))).encode()
class Bridge:
    def __init__(self,group="cine",delay=.2,fail=False):
        self.base=BASE;self.active=None;self.yt_active=False;self.last=0;self.group=group;self.delay=delay;self.fail=fail;self.seq=100
    def auth(self,token):
        if token!="test-token":raise web.HTTPNotFound()
    def rows(self):
        return {"qa":dict(id="qa",lazy=True,group=self.group),"qa2":dict(id="qa2",lazy=True,group=self.group),"denied":dict(id="denied",lazy=True,group=self.group)}
    def allowed_rows(self,ident):return [self.rows()[ident]] if ident in ("qa","qa2") else []
    async def start(self,ident,row):
        self.active=ident;self.last=time.monotonic();await asyncio.sleep(self.delay)
        if self.fail:raise web.HTTPServiceUnavailable()
    async def ready(self,ident):return body(self.seq)
    def app(self):
        app=web.Application()
        async def original(r):
            self.auth(r.match_info["token"])
            return web.Response(body=b"real",content_type="video/mp2t")
        app.router.add_get("/stream/{token}/{id}/{name}",original)
        reg=register(app,self);return app,reg

async def get(client,path):
    async with client.get(path) as r:return r.status,await r.read()
def path(name="index.m3u8",ident="qa",token="test-token"):return f"/stream/{token}/{ident}/{name}"
async def main():
    b=Bridge();app,reg=b.app()
    async with TestClient(TestServer(app)) as client:
        status,first=await get(client,path())
        assert status==200
        _,prefix,end=parse_manifest(first,REAL_SEG);assert len(prefix)==8 and not end
        assert all(RESERVED.fullmatch(n) for _,n in prefix)
        status,seg=await get(client,path(prefix[0][1]));assert status==200 and len(seg)>188
        assert (await get(client,path(token="invalid")))[0]==404
        assert (await get(client,path(ident="denied")))[0]==503
        assert (await get(client,path("seg99999999.ts")))[0]==200 # outside reserved; original handler handles real names
        assert (await get(client,path("seg98000000.ts")))[0] in (200,404)
        assert (await get(client,path(ident="qa2")))[0]==409
        await asyncio.sleep(.3)
        status,merged=await get(client,path());assert status==200 and b"#EXT-X-DISCONTINUITY\n" in merged
        assert b"seg00000100.ts" in merged and prefix[0][1].encode() in merged
        b.seq=101;status,rolled=await get(client,path());assert status==200 and b"#EXT-X-MEDIA-SEQUENCE:9\n" in rolled and b"#EXT-X-DISCONTINUITY-SEQUENCE:1\n" in rolled
        assert prefix[0][1].encode() not in rolled
    print("CINE_PREFIX_TRANSITION_AUTH_ROLL_OK")
    b=Bridge("tv",.05);app,_=b.app()
    async with TestClient(TestServer(app)) as client:
        status,raw=await get(client,path());assert status==200 and b"seg00000100.ts" in raw and not re.search(rb"seg98\d{6}\.ts",raw)
    print("FAST_TV_NO_BUMPER_OK")
    b=Bridge("tv",2.1);app,_=b.app()
    async with TestClient(TestServer(app)) as client:
        status,raw=await get(client,path());assert status==200 and len(parse_manifest(raw,REAL_SEG)[1])==4
        await asyncio.sleep(.3)
        status,raw=await get(client,path());assert status==200 and b"#EXT-X-DISCONTINUITY\n" in raw
    print("SLOW_TV_TUNING_OK")
    b=Bridge("cine",.05,True);app,_=b.app()
    async with TestClient(TestServer(app)) as client:
        assert (await get(client,path()))[0]==200
        await asyncio.sleep(.1)
        status,raw=await get(client,path());assert status==200 and raw.endswith(b"#EXT-X-ENDLIST\n") and b"#EXT-X-DISCONTINUITY\n" in raw and len(re.findall(rb"#EXTINF:",raw))==13
    print("OFFLINE_FALLBACK_OK")
    b=Bridge("cine",.3);app,reg=b.app()
    async with TestClient(TestServer(app)) as client:
        assert (await get(client,path()))[0]==200
        reg.session.started-=13
        status,raw=await get(client,path());assert status==200 and len(re.findall(rb"#EXTINF:",raw))==16
        await asyncio.sleep(.35)
        status,raw=await get(client,path());assert status==200 and raw.count(b"#EXT-X-DISCONTINUITY\n")==2
        b.seq=101;status,raw=await get(client,path());assert status==200 and b"#EXT-X-DISCONTINUITY-SEQUENCE:2\n" in raw
    print("REPEATED_CINE_DISCONTINUITY_OK")
    print("BUMPER_HTTP_CANARY 5/5")
if __name__=="__main__":asyncio.run(main())
