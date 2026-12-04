import io,tempfile,pathlib,unittest
from PIL import Image
from poster_optimizer import convert,optimize
from tmdb_enricher import enrich
class Tests(unittest.TestCase):
 def test_jpeg(self):
  b=io.BytesIO();Image.effect_noise((1200,1800),100).convert("RGB").save(b,"PNG")
  for kind,maxsize in (("cine",(400,600)),("tv",(240,240))):
   data,size,q=convert(b.getvalue(),kind);self.assertLess(len(data),100000);self.assertLessEqual(size[0],maxsize[0]);self.assertLessEqual(size[1],maxsize[1])
   with Image.open(io.BytesIO(data)) as im:self.assertEqual((im.format,im.mode),("JPEG","RGB"))
 def test_cache(self):
  b=io.BytesIO();Image.new("RGBA",(500,700),(1,2,3,120)).save(b,"PNG")
  with tempfile.TemporaryDirectory() as d:
   r={"id":"a","poster_origin":"https://example.org/poster.png","origin_url":"https://example.org/movie.mp4"}
   a,s=optimize(r,"cine",pathlib.Path(d),lambda u:b.getvalue());self.assertEqual(s,"optimized");self.assertEqual(a["origin_url"],r["origin_url"])
   a,s=optimize(a,"cine",pathlib.Path(d),lambda u:self.fail("cache miss"));self.assertEqual(s,"cached")
 def test_metadata(self):
  def client(path,params):
   if path=="search/movie":return {"results":[{"id":3,"title":"Exemplo","release_date":"2000-01-01"}]}
   return {"title":"Exemplo","overview":"Sinopse em português.","genres":[{"name":"Drama"}],"poster_path":"/abc.jpg"}
  r,s=enrich({"title":"Exemplo (2000)","year":"2000","category":"Filmes","origin_url":"https://example.org/a.mp4"},client)
  self.assertEqual(s,"matched");self.assertEqual(r["genre"],"Drama");self.assertEqual(r["description"],"Sinopse em português.");self.assertEqual(r["origin_url"],"https://example.org/a.mp4")
 def test_ambiguous(self):
  r,s=enrich({"title":"Exemplo","year":"2000"},lambda *a:{"results":[{"id":1,"title":"Exemplo","release_date":"2000-01-01"},{"id":2,"title":"Exemplo","release_date":"2000-01-01"}]});self.assertEqual(s,"ambiguous_or_missing")
if __name__=="__main__":unittest.main()
