import requests, json, time
B="https://cotavista.fr/api/v1/"
S=requests.Session(); S.headers.update({"Accept":"application/json","User-Agent":"etl-precos/1.0"})
def g(p,**k):
    r=S.get(B+p,params=k,timeout=60); time.sleep(1.1)
    print("REQ",r.status_code,r.url,flush=True)
    return r.json() if r.ok else {"erro":r.text[:500]}
def todos(p,**k):
    out=[];n=1
    while True:
        j=g(p,page=n,**k)
        if "data" not in j: print(j); return out
        out+=j["data"]; m=j.get("meta",{})
        if n>=m.get("last_page",1): return out
        n+=1
for p in ("stages","units"):
    for x in todos(p): print("DIC",p,json.dumps(x,ensure_ascii=False))
mk={x["id"]:x["name"] for x in todos("markets")}
for i,n in mk.items():
    if any(k in n.lower() for k in ("rungis","min ","import","perpignan","marseille","dunkerque")): print("MKT",i,n)
ps=[x for x in todos("products",search="avocat")]
for x in ps: print("PRO",x["id"],x["code"],x["source_label"])
for u in ("openapi.json","../docs/api.json"):
    r=S.get(B+u,timeout=60); print("DOC",u,r.status_code,r.text[:200])
r=S.get("https://cotavista.fr/docs/api.json",timeout=60)
if r.ok:
    try:
        d=r.json()
        for path,v in d["paths"].items(): print("PATH",path,json.dumps([(q.get("name"),q.get("description"),q.get("schema")) for m in v.values() if isinstance(m,dict) for q in m.get("parameters",[])],ensure_ascii=False))
    except Exception as e: print(e)
