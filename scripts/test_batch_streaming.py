"""Offline regressions for batch receipts, playlists and startup HLS."""
import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import batch_validate_catalog as batch
from source_ledger import active_rows,eligible
from startup_bumpers import prefix,splice
from network_playlists import generic_png,origin
class BatchTest(unittest.TestCase):
    def test_receipt_admission_without_provider_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);cfg={"sources":[{"id":"iptv_org_br","category":"tv","policy":"publisher_review"}]}
            row={"id":"tv_test","title":"TV Teste","kind":"tv","country":"BR","language":"pt-BR","state":"metadata_only","authorization":"official_publisher_candidate","resolver":"tv"}
            r={"ok":True,"http_status":200,"video_frames":2,"audio_frames":2,"url_sha256":"a"*64,"checked_at":time.time()}
            self.assertEqual(batch.apply(base,cfg,[(row,[r])]),1)
            d=json.loads((base/"catalog/source_ledger.json").read_text())
            self.assertEqual(d["sources"]["iptv_org_br"]["state"],"candidate")
            self.assertEqual(active_rows(d,"tv_test",{"tv_test":row})[0]["_batch_url_sha256"],["a"*64])
            d["works"]["tv_test"]["links"][0]["batch_receipts"][0]["checked_at"]=0
            self.assertEqual(eligible(d,"tv_test"),[])
            batch.apply(base,cfg,[(row,[{"ok":False}])])
            self.assertEqual(eligible(json.loads((base/"catalog/source_ledger.json").read_text()),"tv_test"),[])
    def test_real_decoded_sample(self):
        import shutil
        if not shutil.which("ffprobe"):self.skipTest("ffprobe unavailable")
        p=Path(__file__).resolve().parent.parent/"assets/bumpers/tuning_tv.ts"
        if not p.is_file():self.skipTest("bumper asset absent")
        with patch.object(batch,"http_ok",return_value=True):
            row={"kind":"tv","language":"pt-BR","language_evidence":"synthetic fixture"}
            r=batch.probe(str(p),row)
            self.assertTrue(r["ok"],r)
            self.assertGreater(r["video_frames"],0)
            self.assertGreater(r["audio_frames"],0)
            self.assertEqual(batch.probe(str(p),dict(row,kind="cine",work_type="film"))["reason"],"duration")
    def test_probe_http_reject(self):
        with patch.object(batch,"http_ok",return_value=False),patch.object(batch.subprocess,"run") as proc:
            self.assertEqual(batch.probe("https://example.org",{"kind":"tv"})["reason"],"http_not_200")
            proc.assert_not_called()
    def test_splice_and_roll(self):
        self.assertIn(b"bumper_loading_cine.ts",prefix(["loading_cine"]))
        b=b"#EXTM3U\n#EXT-X-TARGETDURATION:3\n#EXT-X-MEDIA-SEQUENCE:101\n#EXTINF:3,\nseg00000101.ts\n"
        out,first=splice(b,["loading_cine"],None)
        self.assertIn(b"#EXT-X-DISCONTINUITY\n#EXTINF:3,",out)
        self.assertIn(b"#EXT-X-MEDIA-SEQUENCE:0",out)
        out,first=splice(b.replace(b"101",b"102"),["loading_cine"],first)
        self.assertIn(b"#EXT-X-MEDIA-SEQUENCE:2",out)
        self.assertIn(b"#EXT-X-DISCONTINUITY-SEQUENCE:1",out)
        self.assertNotIn(b"bumper_",out)
    def test_image_and_origin(self):
        self.assertTrue(generic_png().startswith(b"\x89PNG"))
        with tempfile.TemporaryDirectory() as tmp:
            from types import SimpleNamespace
            base=Path(tmp);(base/"config").mkdir();(base/"config/https_origin").write_text("https://example.org")
            bridge=SimpleNamespace(base=base)
            self.assertEqual(origin(bridge,"evil.example"),"https://example.org")
            self.assertEqual(origin(bridge,"192.168.0.81:8787"),"http://192.168.0.81:8787")
class RouteTest(unittest.IsolatedAsyncioTestCase):
    async def test_playlist_auth_and_filter(self):
        from aiohttp import web
        from aiohttp.test_utils import TestClient,TestServer
        from network_playlists import register
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);(base/"config").mkdir();(base/"config/https_origin").write_text("https://example.org")
            key="a"*43
            row={"id":"tv_test","title":"TV Teste","kind":"tv","group":"tv","lazy":True,"country":"BR","language":"pt-BR","state":"metadata_only","authorization":"official_publisher_candidate","resolver":"tv"}
            def auth(token):
                if token!=key:raise web.HTTPNotFound()
            bridge=SimpleNamespace(base=base,token=key,auth=auth,rows=lambda:{"tv_test":row,"tv_denied":dict(row,id="tv_denied")},allowed_rows=lambda i:[row] if i=="tv_test" else [])
            app=web.Application();register(app,bridge)
            async with TestClient(TestServer(app)) as client:
                res=await client.get("/playlist/wrong/tv.m3u")
                self.assertEqual(res.status,404)
                res=await client.get("/playlist/"+key+"/tv.m3u")
                self.assertEqual(res.status,200);body=await res.text()
                self.assertIn('tvg-language="pt-BR"',body)
                self.assertIn("https://example.org/stream/"+key+"/tv_test/index.m3u8",body)
                self.assertNotIn("tv_denied",body)
                res=await client.get("/playlist/"+key+"/cine.m3u")
                self.assertEqual((await res.text()).strip(),"#EXTM3U")
                res=await client.get("/playlist/"+key+"/art.png")
                self.assertTrue((await res.read()).startswith(b"\x89PNG"))
if __name__=="__main__":unittest.main()
