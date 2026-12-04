import unittest
from tablet_adapter import from_catalog,make_cine,make_tv,identity
def movie(url="https://media.example.org/a.mp4"):
 return dict(kind="cine",source_id="c",url360=url,title="Test film",category="Filmes",rights_reference="https://example.org/rights",validation="runner_probe",direct_stream=True,width=854,height=480,profile="Main",video_codec="h264",audio_codec="mp3",audio_language="por",duration=3600,year="2000",work_verified=True,work_type="film",poster_origin="https://media.example.org/p.jpg",poster_verified_url="https://media.example.org/p.jpg",poster_validation="http200_decoded_image",poster_width=320,poster_height=480,poster_bytes=12345)
def tv():
 return dict(movie("https://media.example.org/a.m3u8"),kind="tv",source_id="t",profile="Baseline",audio_codec="aac",width=640,height=360,duration=None)
def config():
 return {i:dict(id=i,kind=k,enabled=True,rights_reference="https://example.org/rights",allowed_media_hosts=["media.example.org"],reviewed_works={u:dict(work_type="film",year="2000",poster_origin="https://media.example.org/p.jpg") for u in ("https://media.example.org/a.mp4","https://media.example.org/b.mp4")}) for i,k in [("c","cine"),("t","tv")]}
class TestAdapter(unittest.TestCase):
 def test_movie(self):
  k,r=from_catalog(movie(),config());self.assertEqual(k,"cine");self.assertEqual(r["origin_url"],r["url360"]);self.assertEqual(r["id"],identity(r["url360"]))
 def test_tv(self):
  k,r=from_catalog(tv(),config());self.assertEqual(k,"tv");self.assertEqual(r["selected_url"],r["url"])
 def test_tv_main_denied(self):self.assertIsNone(from_catalog(dict(tv(),profile="Main"),config()))
 def test_short_denied(self):self.assertIsNone(from_catalog(dict(movie(),duration=20),config()))
 def test_metadata_denied(self):self.assertIsNone(from_catalog(movie("https://media.example.org/embed/1"),config()))
 def test_wrong_host_denied(self):self.assertIsNone(from_catalog(movie("https://other.example.org/a.mp4"),config()))
 def test_disabled(self):
  c=config();c["c"]["enabled"]=False;self.assertIsNone(from_catalog(movie(),c))
 def test_cinema_preservation(self):
  old=from_catalog(movie(),config())[1];new=from_catalog(movie("https://media.example.org/b.mp4"),config())[1];m={"items":[old]}
  rows,win=make_cine(m,m,[],[old,new]);self.assertEqual(len(rows),2);self.assertEqual(rows[0]["id"],old["id"])
 def test_episode(self):
  x=dict(movie(),category="Séries",series="Series",season=1,episode=2,duration=1080,work_type="episode")
  cfg=config();cfg["c"]["reviewed_works"][x["url360"]]["work_type"]="episode"
  self.assertEqual(from_catalog(x,cfg)[1]["episode"],2)
  self.assertIsNone(from_catalog(dict(x,episode=0),cfg))
 def test_tv_preservation(self):
  old=from_catalog(tv(),config())[1];new=dict(old,id="new",url="https://media.example.org/b.m3u8",selected_url="https://media.example.org/b.m3u8")
  result=make_tv({"schema":1,"items":[old]},[old,new]);self.assertEqual([x["id"] for x in result["items"]],[old["id"],new["id"]])
if __name__=="__main__":unittest.main()
