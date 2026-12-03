import unittest,json
from cine_catalog_store import merge,project,accepted,encoded,payload,DEVICE_BYTES
def film(i):
 u=f"https://example.org/{i}.mp4"
 return dict(id=f"test-{i}",title=f"Test {i}",category="Filmes",duration=2800,origin_url=u,video_codec="h264",profile="Constrained Baseline",audio_codec="aac",width=640,height=360,validation="runner_probe",direct_stream=True)
class TestStore(unittest.TestCase):
 def test_reject_html(self):self.assertFalse(accepted(dict(film(1),origin_url="https://example.org/embed/1")))
 def test_short(self):self.assertFalse(accepted(dict(film(1),duration=2699)))
 def test_missing_hierarchy(self):self.assertFalse(accepted(dict(film(1),category="Séries")))
 def test_episode(self):self.assertTrue(accepted(dict(film(1),category="Séries",duration=900,series="Test",season=1,episode=1)))
 def test_dedup(self):self.assertEqual(len(merge({"items":[film(1)]},{"items":[film(1),dict(film(1),id="other")]})),1)
 def test_preserve_master(self):
  rows=merge({"items":[film(i) for i in range(500)]})
  self.assertEqual(len(rows),500)
  self.assertEqual(len(project(rows,{"items":rows[-2:]})),60)
  self.assertEqual(project(rows,{"items":rows[-2:]})[0]["id"],"test-498")
 def test_size(self):
  rows=[dict(film(i),description="x"*10000) for i in range(100)]
  self.assertLessEqual(len(encoded(payload(project(rows,{"items":[]}),"legacy_device_window"))),DEVICE_BYTES)
 def test_main_480_mp3(self):self.assertTrue(accepted(dict(film(1),profile="Main",width=854,height=480,audio_codec="mp3")))
 def test_reject_high(self):self.assertFalse(accepted(dict(film(1),profile="High")))
 def test_manual_priority(self):self.assertEqual(project([film(1),dict(film(2),priority=1)],{"items":[film(1)]})[0]["id"],"test-2")
 def test_credentials(self):self.assertFalse(accepted(dict(film(1),origin_url="https://example.org/x.mp4?token=secret")))
class TestCheckpoint(unittest.TestCase):
 def test_independent_collections(self):
  import cine_pagination as p
  import tempfile
  from pathlib import Path
  with tempfile.TemporaryDirectory() as d:
   name=Path(d)/"state.json";s=p.load(name);docs=list(range(25))
   self.assertEqual(p.batch(s,"feature_films",docs),list(range(6)))
   p.advance(s,"feature_films",docs,6);p.write(s,name);s=p.load(name)
   self.assertEqual(s["collections"]["feature_films"]["offset"],6)
   self.assertEqual(s["collections"]["classic_tv"]["offset"],0)
   for _ in range(4):p.advance(s,"feature_films",docs,len(p.batch(s,"feature_films",docs)))
   self.assertEqual(s["collections"]["feature_films"]["page"],2)
 def test_incomplete(self):
  import cine_pagination as p
  import tempfile
  with tempfile.TemporaryDirectory() as d:
   s=p.load(d+"/none.json")
   with self.assertRaises(ValueError):p.advance(s,"classic_tv",list(range(25)),1)
class TestSanitizedMerge(unittest.TestCase):
 def test_append_and_stale(self):
  import hashlib,tempfile
  from pathlib import Path
  from cine_catalog_store import append_sanitized
  with tempfile.TemporaryDirectory() as d:
   source=Path(d)/"sources.txt";source.write_text("example")
   path=Path(d)/"sanitized.json";rows=merge({"items":[film(1)]})
   x=dict(film(2),stream_type="direct")
   path.write_text(json.dumps({"schema":1,"source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),"items":[x]}))
   result=append_sanitized(rows,path,source)
   self.assertEqual([i["id"] for i in result],["test-2","test-1"])
   self.assertEqual(result[1],rows[0])
   source.write_text("changed")
   self.assertEqual(append_sanitized(rows,path,source),rows)
if __name__=="__main__":unittest.main()


