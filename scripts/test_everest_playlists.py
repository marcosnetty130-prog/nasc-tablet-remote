import unittest
from everest_playlists import partition,m3u,cine_reason
class Test(unittest.TestCase):
 def tv(self):
  return dict(id="a",title="Canal",tvg_id="Canal.br@SD",category="Notícias",audio_language="por",validation="runner_probe",video_codec="h264",audio_codec="aac",profile="Main",width=640,height=360,selected_url="https://example.org/live.m3u8",logo="https://example.org/logo.jpg")
 def test_tv_country(self):
  a=self.tv();g,b=partition([a,dict(a,id="b",tvg_id="Canal.pt@SD")],"tv")
  self.assertEqual((len(g),len(b)),(1,1))
 def test_dedupe(self):
  a=self.tv();g,b=partition([a,dict(a,id="b",tvg_id="Canal.br@HD")],"tv");self.assertEqual(len(g),1)
 def test_no_mix(self):
  self.assertEqual(cine_reason({"title":"Show ao vivo","category":"Filmes"}),"nao_e_filme_ou_episodio_individual")
 def test_m3u(self):
  data=m3u([self.tv()],"tv");self.assertTrue(data.startswith("#EXTM3U\n"));self.assertIn('group-title="Notícias"',data);self.assertIn("https://example.org/live.m3u8",data)
if __name__=="__main__":unittest.main()
