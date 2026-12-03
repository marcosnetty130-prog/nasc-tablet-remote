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
unittest.main()
