import unittest
from private_bridge_playlist import export
class Test(unittest.TestCase):
 def row(self):
  return dict(id="abc",kind="tv",title="Canal",country="BR",category="TV Aberta",logo="https://example.org/logo.jpg",authorized=True,private_source=True,owner_authorized=True,fresh_av_sample=True,language_verified=True,aspect_verified=True,audio_language="por",video_codec="h264",profile="Constrained Baseline",audio_codec="aac",audio_sample_rate=44100,width=640,height=360)
 def test_lan(self):
  s,n=export([self.row()],"http://192.168.1.20:8787","x"*43,"tv");self.assertEqual(n,1);self.assertIn("/stream/"+("x"*43)+"/abc/index.m3u8",s)
 def test_https(self):
  with self.assertRaises(ValueError):export([self.row()],"https://example.org","x"*43,"tv")
  s,n=export([self.row()],"https://example.org","x"*43,"tv","https://example.org");self.assertEqual(n,1)
 def test_no_rights(self):
  r=self.row();r["owner_authorized"]=False
  self.assertEqual(export([r],"http://192.168.1.20:8787","x"*43,"tv")[1],0)
 def test_bad_audio(self):
  r=self.row();r["language_verified"]=False
  self.assertEqual(export([r],"http://192.168.1.20:8787","x"*43,"tv")[1],0)
if __name__=="__main__":unittest.main()
