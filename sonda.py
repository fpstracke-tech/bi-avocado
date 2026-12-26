import requests, time, collections
B="https://cotavista.fr/api/v1/"
S=requests.Session(); S.headers.update({"Accept":"application/json","User-Agent":"etl-precos/1.0"})
def g(p,**k):
    for t in range(5):
        r=S.get(B+p,params=k,timeout=60); time.sleep(1.05)
        if r.status_code==429: time.sleep(30); continue
        if r.ok: return r.json()
        time.sleep(5)
    print("ERRO",p,k,r.status_code); return {"data":[],"meta":{}}
def todos(p,**k):
    out=[];n=1
    while True:
        j=g(p,page=n,per_page=100,**k); out+=j["data"]
        if n>=j["meta"].get("last_page",1): return out
        n+=1
mk={x["id"]:x["name"] for x in todos("markets")}
ps=[x for x in todos("products",search="avocat") if "biolog" not in x["source_label"].lower()]
print("N",len(ps))
for x in ps:
    q=todos("price-quotes",product_id=x["id"],**{"from":"2024-01-01"})
    c=collections.defaultdict(list)
    for r in q: c[(r["market_id"],r["stage_id"],r["unit_id"])].append(r)
    for (m,s,u),v in c.items():
        d=sorted(z["quote_date"] for z in v); p=[float(z["price"]) for z in v if z["price"]]
        print(f"COB;{x['id']};{x['source_label']};{x['calibre']};{mk.get(m,m)}({m});{s};{u};{len(v)};{d[0]};{d[-1]};{min(p) if p else ''};{max(p) if p else ''}",flush=True)
        if m in (81,155,156,200,201,112):
            for z in v: print(f"COT;{m};{s};{u};{z['quote_date']};{z['price']};{x['source_label']}")
