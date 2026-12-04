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
    # A cloud runner cannot attest Android playback or local network egress isolation.
    # Require independent real-device evidence before promotion.
    evidence=Path(os.environ.get("NASC_DEVICE_EVIDENCE","device_evidence.json"))
    if not evidence.is_file():failures.append("physical device / external HTTPS evidence missing")
    else:failures.append("device evidence requires independent verification")
    if failures:raise SystemExit("RELEASE_BLOCKED: "+", ".join(failures))
if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromModule(__import__(__name__))
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():raise SystemExit(1)
    release_gate()
