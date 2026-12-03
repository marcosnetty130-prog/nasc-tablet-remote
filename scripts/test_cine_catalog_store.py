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
 def test_credentials(self):self.assertFalse(accepted(dict(film(1),origin_url="https://example.org/x.mp4?token=secret")))
if __name__=="__main__":unittest.main()
