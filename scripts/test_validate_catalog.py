import importlib.util,unittest
from unittest.mock import patch
import socket
from pathlib import Path
spec=importlib.util.spec_from_file_location("catalog",Path(__file__).with_name("validate_catalog.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Test(unittest.TestCase):
 def test_public(self):
  with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   for u in ["https://new-provider.example/film.mp4","http://new-provider.example/live.m3u8","https://new-provider.example/list?lang=es"]:
    self.assertEqual(m.safe(u),u)
   with self.assertRaises(ValueError):m.safe("https://new-provider.example/list?token=secret")
   with self.assertRaises(ValueError):m.safe("https://user:pass@new-provider.example/list")
 def test_private(self):
  for ip in ["127.0.0.1","192.168.0.102","169.254.169.254","10.0.0.1","224.0.0.1"]:
   with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",(ip,443))]):
    with self.assertRaises(ValueError):m.safe("https://anything.example/live.m3u8")
 def test_series(self):
  with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   x=m.item("Serie X S02E03","https://public.example/video.mp4","movies")
   self.assertEqual((x["series"],x["season"],x["episode"]),("Serie X",2,3))
 def test_variant(self):
  raw='#EXTM3U\n#EXT-X-STREAM-INF:RESOLUTION=1280x720,CODECS="avc1.640028"\nhi.m3u8\n#EXT-X-STREAM-INF:RESOLUTION=640x360,CODECS="avc1.42E01E"\nlo.m3u8\n'
  with patch.object(m,"read",return_value=raw),patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   self.assertEqual(m.compatible_variant("https://x.example/master.m3u8"),"https://x.example/lo.m3u8")
 def test_inline_extinf(self):
  title,attrs=m.extinf('#EXTINF:-1 tvg-id="TVBrasil.br" tvg-name="TV Brasil" group-title="Gerais,Brasil",TV Brasil')
  self.assertEqual(title,"TV Brasil");self.assertEqual(attrs["group-title"],"Gerais,Brasil")
 def test_playlist_metadata(self):
  with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   rows=m.playlist_rows('#EXTM3U\n#EXTINF:-1 tvg-name="Canal A" tvg-logo="https://x.example/a.jpg",Canal A\nhttps://x.example/a.m3u8\n',"https://x.example/list.m3u","channels","Canais")
   self.assertEqual(rows[0]["title"],"Canal A");self.assertEqual(rows[0]["poster"],"https://x.example/a.jpg")
 def test_archive_query(self):
  calls=[]
  def response(url):
   calls.append(url)
   if "/advancedsearch.php?" in url:return '{"response":{"docs":[{"identifier":"open-test","title":"Open film"}]}}'
   return '{"metadata":{"title":"Open film","licenseurl":"https://creativecommons.org/publicdomain/mark/1.0/"},"files":[{"name":"small.mp4","size":"2000","height":"360"}]}'
  with patch.object(m,"read",side_effect=response),patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   rows=m.archive_rows("https://archive.org/advanced_search.php?q=subject%3Afilm")
   self.assertEqual(len(rows),1);self.assertTrue(rows[0]["url360"].endswith("small.mp4"));self.assertIn("output=json",calls[0])
 def test_health_dns(self):
  from tv_health_check import check
  with patch("validate_catalog.safe",side_effect=socket.gaierror(-2,"DNS")):
   self.assertEqual(check("https://example.org/live.m3u8")["reason"],"dns_resolution_failed")
 def test_health_timeout(self):
  import subprocess
  from tv_health_check import bounded
  with patch("tv_health_check.subprocess.run",side_effect=subprocess.TimeoutExpired("probe",3)):
   self.assertEqual(bounded("https://example.org/live.m3u8")["reason"],"timeout_3s")
 def test_br_import_budget(self):
  self.assertGreaterEqual(m.MAX_TV_PROBES,500)
  raw="#EXTM3U\n"+"".join(f"#EXTINF:-1,Canal {i}\nhttps://x.example/{i}.m3u8\n" for i in range(150))
  with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   self.assertEqual(len(m.playlist_rows(raw,m.BR_PLAYLIST,"channels","Canais")),150)
 def test_orphan_url_not_channel(self):
  raw='#EXTM3U\nhttps://x.example/orphan.m3u8\n#EXTINF:-1,Canal A\nhttps://x.example/a.m3u8\nhttps://x.example/b.m3u8\n'
  with patch.object(socket,"getaddrinfo",return_value=[(2,1,6,"",("8.8.8.8",443))]):
   rows=m.playlist_rows(raw,m.BR_PLAYLIST,"channels","Canais")
   self.assertEqual([x["title"] for x in rows],["Canal A"])
 def test_fair_budget_and_dedup(self):
  a=lambda i,line:{"id":str(i),"url":str(i),"_source_line":line}
  rows=m.fair_candidates([a(0,0)],[a(1,1),a(2,1),a(3,1),a(1,2),a(4,2),a(5,3)],"url",4)
  self.assertEqual([x["id"] for x in rows],["0","1","5","2"])
  self.assertTrue(all("_source_line" not in x for x in rows))
 def test_each_source_has_turn(self):
  a=lambda i,line:{"id":str(i),"url":str(i),"_source_line":line}
  rows=m.fair_candidates([], [a(1,1),a(2,1),a(3,1),a(4,2),a(5,3)],"url",3)
  self.assertEqual([x["id"] for x in rows],["1","4","5"])
 def test_registry_separation(self):
  import tempfile,json
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"sources.json"
   p.write_text(json.dumps({"schema":2,"tv_sources":[{"id":"br","type":"m3u","url":m.BR_PLAYLIST,"enabled":True}],"movie_sources":[{"id":"ref","type":"reference","url":"https://example.org","enabled":False},{"id":"bad","type":"torrent","url":"https://example.org","enabled":True},{"id":"movie","type":"mp4","url":"https://example.org/test.mp4","enabled":True,"rights_reference":"https://example.org/license"}]}))
   tv,a=m.registry_inputs("channels",p);self.assertEqual(len(tv),1)
   cine,a=m.registry_inputs("movies",p);self.assertEqual(len(cine),1);self.assertEqual(cine[0][1],"movie")
   self.assertEqual({x["status"] for x in a},{"registry_disabled","registry_invalid_entry"})
 def test_registry_no_rights(self):
  import tempfile,json
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"sources.json";p.write_text(json.dumps({"schema":2,"movie_sources":[{"id":"x","type":"mp4","url":"https://example.org/x.mp4","enabled":True}]}))
   rows,a=m.registry_inputs("movies",p);self.assertFalse(rows);self.assertEqual(a[0]["status"],"registry_rights_review")
 def test_registry_invalid_schema(self):
  import tempfile
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"sources.json";p.write_text("[]")
   rows,a=m.registry_inputs("channels",p);self.assertFalse(rows);self.assertEqual(a[0]["status"],"registry_invalid")
if __name__=="__main__":
    unittest.main()