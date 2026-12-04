import unittest
from unittest.mock import patch
import source_translator as t
import validator as v
class TestTranslator(unittest.TestCase):
 def test_m3u(self):
  x=list(t.extract_m3u('#EXTM3U\n#EXTINF:-1 tvg-logo="https://a.org/p.jpg" group-title="news",TV, Brasil\nhttps://a.org/a.m3u8',"https://a.org/"))
  self.assertEqual(x[0]["title"],"TV, Brasil");self.assertEqual(x[0]["category"],"news")
 def test_json(self):
  x=list(t.extract_json({"items":[{"title":"Filme","url":"https://a.org/a.mp4"}]}))
  self.assertEqual(len(x),1)
 def test_rss(self):
  x=list(t.extract_rss('<rss><channel><item><title>Filme</title><enclosure url="https://a.org/a.mp4"/></item></channel></rss>',"https://a.org/"))
  self.assertEqual(x[0]["title"],"Filme")
 def test_html(self):
  x=list(t.extract_html('<meta property="og:title" content="Filme"><video poster="p.jpg"><source src="a.mp4"></video>',"https://a.org/"))
  self.assertEqual(x[0]["url"],"a.mp4")
 def test_no_embed(self):
  self.assertFalse(t.direct("https://a.org/embed/123","cine"));self.assertFalse(t.direct("https://a.org/a.mp4?token=secret","cine"))
 def test_hls(self):
  master="#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=1280x720\n720.m3u8\n#EXT-X-STREAM-INF:RESOLUTION=854x480\n480.m3u8\n#EXT-X-STREAM-INF:RESOLUTION=640x360\n360.m3u8"
  with patch.object(t,"fetch",side_effect=[(master,"https://a.org/master.m3u8"),("#EXTM3U\n#EXT-X-TARGETDURATION:5","https://a.org/360.m3u8")]):
   self.assertEqual(v.hls("https://a.org/master.m3u8"),"https://a.org/360.m3u8")
 def test_archive_actual_file(self):
  import json
  doc={"metadata":{"mediatype":"movies","licenseurl":"https://creativecommons.org/publicdomain/mark/1.0/","language":"por","title":"Filme","date":"1980"},"files":[{"name":"arquivo real.mp4","height":"360","width":"640","length":"3000","size":"1000"}]}
  with patch.object(t,"fetch",return_value=(json.dumps(doc),"https://archive.org/")):
   self.assertEqual(t.archive_item("filme")[0]["url"],"https://archive.org/download/filme/arquivo%20real.mp4")
 def test_archive_search_error_not_empty(self):
  with patch.object(t,"fetch",return_value=('{"error":"invalid query"}',"https://archive.org/")):
   with self.assertRaisesRegex(ValueError,"archive_search_invalid_response"):
    t.archive_search("https://archive.org/advancedsearch.php?q=language%3Apor")
if __name__=="__main__":unittest.main()
