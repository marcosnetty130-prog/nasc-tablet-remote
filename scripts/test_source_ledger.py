"""Deterministic source failover and preservation tests (fixtures, not live playback)."""
import unittest,tempfile
from pathlib import Path
from source_ledger import *
class LedgerTest(unittest.TestCase):
    def fixture(self):
        cfg={"sources":[{"id":s,"category":"cine","policy":"reviewed"} for s in ("a","b","c","d")]}
        row={"id":"legacy_film","kind":"cine","title":"Obra Teste","year":1950,"poster":"poster.jpg","archive_identifier":"native_a","source_id":"a"}
        other=dict(row,id="new_origin",source_id="b",archive_identifier="native_b",poster="changed.jpg")
        d=seed({"items":[row,other]},cfg,now=1)
        for s in ("a","b"):
            d["sources"][s]=source_state(d["sources"][s],"probe",2,samples=[{"av_ok":True,"h264_aac":True}]*8+[{}]*2)
            d["sources"][s]=source_state(d["sources"][s],"canary",3,samples=[{"av_ok":True}]*5)
        for l in d["works"]["legacy_film"]["links"]:l["state"]="verified";l["last_ok"]=2
        return d,cfg,row
    def test_failover(self):
        d,cfg,row=self.fixture()
        self.assertEqual(len(d["works"]),1)
        self.assertEqual(len(eligible(d,"legacy_film")),2)
        d["sources"]["a"]=source_state(d["sources"]["a"],"404",3,"HTTP 404")
        self.assertEqual(eligible(d,"legacy_film")[0]["source_id"],"b")
        self.assertEqual(d["works"]["legacy_film"]["poster"],"poster.jpg")
        self.assertEqual(seed({"items":[]},cfg,d,now=4)["works"]["legacy_film"]["title"],"Obra Teste")
    def test_probation(self):
        s=source_state({},"probe",1,samples=[{"av_ok":True,"h264_aac":True}]*7+[{}]*3)
        self.assertEqual(s["state"],"down")
        s=source_state(s,"probe",2,samples=[{"av_ok":True}]*10)
        self.assertEqual(s["state"],"probation")
    def test_health(self):
        s={"state":"active"}
        for t in range(1,4):s=source_state(s,"timeout",t)
        self.assertEqual(s["state"],"down")
        self.assertEqual(s["cooldown_until"],1803)
        self.assertEqual(source_state(s,"tick",3+30*DAY)["state"],"retired")
        self.assertEqual(source_state(s,"sentinel_ok",1804)["state"],"probation")
    def test_canary(self):
        s=source_state({"state":"active"},"canary",1,samples=[{"av_ok":True}]*3+[{}]*2)
        self.assertEqual(s["state"],"degraded")
        self.assertEqual(source_state(s,"canary",2,samples=[{}]*5)["state"],"down")
    def test_concentration(self):
        d,_,_=self.fixture()
        self.assertIsNone(report(d)["categories"]["cine"]["concentration_pass"])
    def test_resolver_gate(self):
        d,_,row=self.fixture();rows={"legacy_film":row,"new_origin":dict(row,id="new_origin",source_id="b")}
        self.assertEqual(len(active_rows(d,"legacy_film",rows)),2)
        d["sources"]["a"]=source_state(d["sources"]["a"],"bad_body",4,"domain for sale")
        self.assertEqual([x["source_id"] for x in active_rows(d,"legacy_film",rows)],["b"])
        d["sources"]["b"]=source_state(d["sources"]["b"],"404",5)
        self.assertEqual(active_rows(d,"legacy_film",rows),[])
    def test_distinct_editions(self):
        d,cfg,row=self.fixture()
        seed({"items":[dict(row,id="different_year",year=1951)]},cfg,d,now=3)
        self.assertEqual(len(d["works"]),2)
    def test_atomic(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"ledger.json"
            atomic(p,{"n":1});atomic(p,{"n":2})
            self.assertEqual(json.loads(p.read_text())["n"],2)
            self.assertEqual(json.loads(p.with_suffix(".previous.json").read_text())["n"],1)
if __name__=="__main__":unittest.main(verbosity=2)
