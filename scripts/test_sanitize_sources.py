import unittest
from sanitize_sources import sanitize
def row(i,url=None):
 return {"id":"test-"+str(i),"title":"Test","category":"Filmes","url360":url or f"https://example.org/{i}.mp4"}
def probe(r,kind):
 return dict(r,origin_url=r["url360"],duration=2800,width=640,height=360,profile="Main",video_codec="h264",audio_codec="aac",validation="runner_probe",direct_stream=True),"ok"
class TestSanitize(unittest.TestCase):
 def test_direct(self):
  good,bad=sanitize([row(1)],probe);self.assertEqual(len(good),1);self.assertEqual(good[0]["priority"],1);self.assertEqual(good[0]["stream_type"],"direct");self.assertFalse(bad)
 def test_embed_not_stream(self):
  good,bad=sanitize([row(1,"https://example.org/embed/123")],probe);self.assertFalse(good);self.assertEqual(bad[0]["reason"],"native_cinema_mp4_required")
 def test_duplicate(self):
  good,bad=sanitize([row(1),row(1)],probe);self.assertEqual(len(good),1)
 def test_short(self):
  def short(r,k):
   x,s=probe(r,k);x["duration"]=100;return x,s
  self.assertFalse(sanitize([row(1)],short)[0])
 def test_failed_probe(self):
  self.assertFalse(sanitize([row(1)],lambda r,k:(None,"timeout"))[0])
 def test_private_query(self):
  self.assertFalse(sanitize([row(1,"https://example.org/1.mp4?token=x")],probe)[0])
if __name__=="__main__":unittest.main()
