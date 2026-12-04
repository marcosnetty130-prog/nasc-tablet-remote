import importlib.util,unittest,tempfile,json
from pathlib import Path
spec=importlib.util.spec_from_file_location("auto_ingest_pipeline",Path(__file__).with_name("auto_ingest_pipeline.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
SRC={"id":"acervo","enabled":True,"kind":"cine","url":"https://example.org/catalog.json","allowed_hosts":["example.org","media.example.org"],"language":"pt-BR","authorization":"authorized_download","rights_reference":"licença de teste"}
BASE=SRC["url"]
def item(*variants,**kw):return {"title":"Filme de teste","language":"pt-BR","year":1960,"variants":list(variants),**kw}
def v(name,**kw):return {"url":"https://media.example.org/"+name,**kw}
class TestIngest(unittest.TestCase):
 def test_prefers_pt_mp4_480(self):
  x=m.plan(item(v("a-720p.mkv",codec="hevc",language="pt-BR"),v("a-480p.mp4",codec="h264",language="pt-BR"),v("a-360p.mp4",language="eng")),SRC,BASE)
  self.assertEqual(x["candidates"][0]["height_hint"],480);self.assertEqual(len(x["candidates"]),2)
 def test_size_cap(self):
  self.assertIsNone(m.plan(item(v("a-480p.mp4",bytes=m.MAX_INPUT+1)),SRC,BASE))
 def test_reject_credentials_and_private(self):
  for u in ("http://media.example.org/a.mp4","https://media.example.org/a.mp4?token=x","https://x@media.example.org/a.mp4","https://127.0.0.1/a.mp4","https://media.example.org.evil.test/a.mp4","https://media.example.org/a.zip"):
   self.assertIsNone(m.candidate({"url":u},BASE,SRC["allowed_hosts"]))
 def test_requires_individual_language(self):
  self.assertIsNone(m.plan({"title":"T","variants":[v("a.mp4")]},SRC,BASE))
 def test_no_4k(self):
  self.assertIsNone(m.candidate(v("a-2160p.mp4"),BASE,SRC["allowed_hosts"]))
 def test_metadata_json(self):
  rows=list(m.item_rows(json.dumps({"items":[item(v("a-480p.mp4"),description="Sinopse",genres=["Drama"])]}).encode(),"application/json",BASE,SRC))
  p=m.plan(rows[0],SRC,BASE);self.assertEqual(p["description"],"Sinopse");self.assertEqual(p["genres"],["Drama"])
 def test_html_direct_only(self):
  rows=list(m.item_rows(b'<meta property="og:title" content="Filme"><meta property="og:locale" content="pt_BR"><a href="https://media.example.org/a-480p.mp4">Download</a><a href="https://media.example.org/a.zip">ZIP</a>',"text/html",BASE,SRC))
  self.assertEqual(len(m.plan(rows[0],SRC,BASE)["candidates"]),1)
 def test_empty_and_disabled_config(self):
  self.assertEqual(m.validate_config({"schema":1,"sources":[{"enabled":False}]}),[])
 def test_authorization_required(self):
  s=dict(SRC,rights_reference="")
  with self.assertRaises(ValueError):m.validate_config({"schema":1,"sources":[s]})
 def test_public_dns_rejection(self):
  from unittest.mock import patch
  with patch.object(m.socket,"getaddrinfo",return_value=[(2,1,6,"",("192.168.0.1",443))]):
   with self.assertRaisesRegex(ValueError,"non_public_dns"):m.connection("https://media.example.org/a.mp4",SRC["allowed_hosts"])
if __name__=="__main__":unittest.main(verbosity=2)
