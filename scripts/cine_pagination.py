"""Checkpoint independent Archive collections; advance only after completing a batch."""
import json
from pathlib import Path
COLLECTIONS=("feature_films","classic_tv","moviesandfilms","television")
PAGE_SIZE=25
BATCH_SIZE=6
def load(path="pagination_state.json"):
    p=Path(path)
    if not p.exists():return {"schema":1,"collections":{k:{"page":1,"offset":0,"done":False} for k in COLLECTIONS}}
    x=json.loads(p.read_text(encoding="utf-8"))
    if x.get("schema")!=1:raise ValueError("checkpoint schema")
    for k in COLLECTIONS:
        c=x["collections"][k]
        if type(c["page"]) is not int or c["page"]<1 or type(c["offset"]) is not int or not 0<=c["offset"]<PAGE_SIZE or type(c["done"]) is not bool:raise ValueError("checkpoint bounds")
    return x
def batch(state,key,docs):
    return docs[state["collections"][key]["offset"]:state["collections"][key]["offset"]+BATCH_SIZE]
def advance(state,key,docs,n):
    c=state["collections"][key]
    if n!=len(batch(state,key,docs)):raise ValueError("incomplete batch")
    if not docs or c["offset"]+n>=len(docs) and len(docs)<PAGE_SIZE:
        c["done"]=True;c["offset"]=0
    elif c["offset"]+n>=len(docs):
        c["page"]+=1;c["offset"]=0
    else:c["offset"]+=n
def write(state,path="pagination_state.json"):
    p=Path(path);tmp=p.with_suffix(".incoming");tmp.write_text(json.dumps(state,indent=2)+"\n",encoding="utf-8");tmp.replace(p)
