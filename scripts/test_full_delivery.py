"""Fail closed if complete release evidence is missing."""
import asyncio,json,os,socket,subprocess,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestClient,TestServer
from hls_variant import select,manifest_copy_candidate
from network_guard import public_url
from stream_production_rc import Bridge
from resolve_id import lookup
class Unit(unittest.TestCase):
    def test_variants(self):
        text='#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080,CODECS="avc1.640028,mp4a.40.2"\nhi.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=700000,RESOLUTION=640x360,CODECS="avc1.42e01e,mp4a.40.2"\nlo.m3u8\n'
        v=select(text,"https://example.org/master.m3u8")
        self.assertEqual(v["url"],"https://example.org/lo.m3u8")
        self.assertTrue(manifest_copy_candidate(v,640,360))
        self.assertFalse(manifest_copy_candidate(dict(v,codecs="avc1.640028,mp4a.40.2"),640,360))
    def test_private(self):
        for ip in ("127.0.0.1","192.168.0.1","169.254.169.254","10.0.0.1","100.64.0.1","::1","::ffff:192.168.1.1"):
            with self.assertRaises(ValueError):public_url("https://example.org/",lambda *a,**kw:[(0,0,0,"",(ip,443))])
    def test_tmdb(self):
        with tempfile.TemporaryDirectory() as d:
            cache=Path(d)/"ids.json"
            res=lookup("Example",1950,"movie",cache,lambda *a:{"results":[{"id":1,"title":"Unrelated","release_date":"1950-01-01"}]})
            self.assertEqual(res["status"],"ambiguous")
            self.assertFalse(cache.exists())
class Playback(unittest.IsolatedAsyncioTestCase):
    async def test_first_segment(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d);(base/"config").mkdir();(base/"media").mkdir()
            token="q"*43
            (base/"config/stream.key").write_text(token)
            (base/"config/sources.json").write_text('{"tv":[],"cine":[],"youtube":[]}')
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=320x240:rate=24","-f","lavfi","-i","sine=frequency=440:sample_rate=44100","-t","10","-c:v","libx264","-preset","ultrafast","-threads","1","-c:a","aac","-shortest",str(base/"media/qa_synthetic.mp4")],check=True,timeout=30)
            bridge=Bridge(base,canary=True)
            async with TestClient(TestServer(bridge.app())) as c:
                r=await c.get("/stream/invalid/qa_synthetic/index.m3u8");self.assertEqual(r.status,401)
                t=time.monotonic();r=await c.get("/stream/"+token+"/qa_synthetic/index.m3u8");self.assertEqual(r.status,200)
                playlist=await r.text();elapsed=time.monotonic()-t
                self.assertLess(elapsed,15)
                segment=next(x for x in playlist.splitlines() if x.endswith(".ts"))
                r=await c.get("/stream/"+token+"/qa_synthetic/"+segment);self.assertEqual(r.status,200)
                data=await r.read()
                v=json.loads(subprocess.run(["ffprobe","-v","error","-show_streams","-of","json","-i","pipe:0"],input=data,capture_output=True,check=True).stdout)["streams"]
                self.assertTrue(any(x["codec_name"]=="h264" for x in v));self.assertTrue(any(x["codec_name"]=="aac" for x in v))
                print("FIRST_SEGMENT_SECONDS",round(elapsed,2))
def release_gate():
    failures=[]
    for kind,target in (("tv",49),("cine",300)):
        n=len(json.loads(Path("data/catalog_"+kind+".json").read_text())["items"])
        print("CATALOG_COUNT",kind,n,target)
        if n!=target:failures.append(kind+" count")
    # Secrets only supplied by explicitly configured repository CI.
    origin=os.environ.get("EVEREST_BRIDGE_HTTPS_ORIGIN","").rstrip("/")
    token=os.environ.get("EVEREST_BRIDGE_TOKEN","")
    if not origin.startswith("https://") or not token:
        failures.append("external HTTPS evidence missing")
    else:
        import urllib.request as R
        import urllib.error
        from urllib.parse import urlsplit
        import re
        try:
            public_url(origin)
            u=urlsplit(origin)
            if u.path or u.query:raise ValueError("origin")
            class NoRedirect(R.HTTPRedirectHandler):
                def redirect_request(self,*args,**kwargs):raise ValueError("redirect")
            opener=R.build_opener(NoRedirect())
            def get(path,headers=None):
                with opener.open(R.Request(origin+path,headers=headers or {}),timeout=25) as r:
                    if r.status!=200:raise ValueError("HTTP status")
                    return r.read(16*1024*1024+1)
            get("/health",{"X-Stream-Key":token})
            for kind in ("tv","cine"):
                ident=os.environ.get("NASC_QA_"+kind.upper()+"_ID","")
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",ident):raise ValueError("missing QA ID")
                prefix="/stream/"+token+"/"+ident+"/"
                t=time.monotonic()
                body=get(prefix+"index.m3u8").decode()
                elapsed=time.monotonic()-t
                print("EXTERNAL_FIRST_SEGMENT_SECONDS",kind,round(elapsed,2))
                if elapsed>=15:raise ValueError("latency")
                name=next(x for x in body.splitlines() if re.fullmatch(r"seg[0-9]{8}\.ts",x))
                raw=get(prefix+name)
                streams=json.loads(subprocess.run(["ffprobe","-v","error","-show_streams","-of","json","-i","pipe:0"],input=raw,capture_output=True,check=True,timeout=10).stdout)["streams"]
                from hls_variant import copy_compatible
                if not copy_compatible(streams,640 if kind=="tv" else 854,360 if kind=="tv" else 480):raise ValueError("codec")
        except Exception as e:failures.append("external QA "+type(e).__name__)
    if failures:raise SystemExit("RELEASE_BLOCKED: "+", ".join(failures))
if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__))
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():raise SystemExit(1)
    release_gate()
