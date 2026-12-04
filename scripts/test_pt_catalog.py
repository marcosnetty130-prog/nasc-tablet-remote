import unittest
from cine_catalog_store import portuguese,curate_cine,curate_tv
class TestPT(unittest.TestCase):
 def test_language(self):
  self.assertTrue(portuguese("pt-BR"));self.assertTrue(portuguese("por"));self.assertFalse(portuguese("und"));self.assertFalse(portuguese("eng"))
 def test_tv(self):
  self.assertEqual(curate_tv([{"title":"Canal (1080p)","category":"news","audio_language":"por"},{"title":"Foreign","audio_language":"eng"}]),[{"title":"Canal","category":"Notícias","audio_language":"por"}])
 def test_missing(self):
  self.assertEqual(curate_cine([{"title":"Test","audio_language":"und"}]),[])
if __name__=="__main__":unittest.main()
