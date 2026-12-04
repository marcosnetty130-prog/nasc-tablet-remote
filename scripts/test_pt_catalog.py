import unittest
from cine_catalog_store import portuguese,curate_cine,curate_tv
class TestPT(unittest.TestCase):
 def test_language(self):
  self.assertTrue(portuguese("pt-BR"));self.assertTrue(portuguese("por"));self.assertFalse(portuguese("und"));self.assertFalse(portuguese("eng"))
 def test_tv(self):
  self.assertEqual(curate_tv([{"title":"Canal (1080p)","category":"news","audio_language":"por","validation":"runner_probe","video_codec":"h264","profile":"Baseline","audio_codec":"aac","width":640,"height":360},{"title":"Foreign","audio_language":"eng"}]),[{"title":"Canal","category":"Notícias","audio_language":"por","validation":"runner_probe","video_codec":"h264","profile":"Baseline","audio_codec":"aac","width":640,"height":360}])
 def test_missing(self):
  self.assertEqual(curate_cine([{"title":"Test","audio_language":"und"}]),[])
 def test_strict_gate(self):
  from test_tablet_adapter import movie,config
  from tablet_adapter import from_catalog
  for bad in (dict(duration=2999),dict(poster_validation="missing"),dict(metadata_evidence=""),dict(audio_language="eng")):
   self.assertIsNone(from_catalog(dict(movie(),**bad),config()))
 def test_clean(self):
  from cine_catalog_store import clean_title
  self.assertEqual(clean_title("O_Auto [720p] Dublado x264.mp4"),"O Auto")
if __name__=="__main__":unittest.main()

