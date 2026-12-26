import pandas as pd, warnings; warnings.filterwarnings("ignore")
import etl_qeneto as q
F=q.do_sharepoint()
f=next(f for n,f in F if "2021" in n)
for aba,b in pd.read_excel(f,sheet_name=None,header=None,dtype=object).items():
    ix=[i for i,l in b.head(15).iterrows() if {"AÑO","PESO NETO"}<={str(c).strip() for c in l}]
    print("ESP aba",aba,b.shape,ix)
    if not ix: continue
    d=b.loc[ix[0]+1:].copy(); d.columns=[str(c).strip() for c in b.loc[ix[0]]]
    print("ESP cols",list(d.columns))
    for c in ("TRANSPORTE","PRODUCTO","TIPO","P.A."):
        if c in d.columns: print("ESP",c,d.groupby(["AÑO",c]).size().to_dict())
    d["kg"]=pd.to_numeric(d["PESO NETO"],errors="coerce")
    x=d[d["AÑO"]==2025]; print("ESP 2025",x.groupby([c for c in ("PAIS DESTINO","TRANSPORTE","PRODUCTO") if c in x.columns]).kg.sum().div(1000).round(1).to_dict())
f=next(f for n,f in F if "2026" in n)
from python_calamine import CalamineWorkbook
C=None; R={}; V={}
for l in CalamineWorkbook.from_filelike(f).get_sheet_by_name("DETALLE").iter_rows():
    if C is None:
        c=[str(x).strip() for x in l]
        if "AÑO" in c and "VARIEDAD" in c: C={k:c.index(k) for k in c}
        continue
    if "PALTA" not in str(l[C["PRODUCTO"]]).upper() or "HASS" not in str(l[C["VARIEDAD"]]).upper(): continue
    p=l[C["PRODUCTO"]]; fr="CONGELADO" not in p
    try: kg=float(l[C["PESO NETO"]]);fob=float(l[C["FOB TOTAL"]]);fk=float(l[C["FOB/KG."]])
    except ValueError: continue
    a,s=int(l[C["AÑO"]]),int(l[C["SEMANA"]])
    k=(a,l[C["PAIS DESTINO"]],p)
    r=R.setdefault(k,[0,0,0]); r[0]+=kg;r[1]+=fob;r[2]+=1
    if fr: v=V.setdefault((a,s),[0,0]); v[0]+=fk; v[1]+=1
for k,r in sorted(R.items(),key=lambda x:-x[1][0]):
    if k[1] in ("UNITED KINGDOM","CHILE","ARGENTINA","URUGUAY") or r[0]>2e6: print("ESP pais",k,round(r[0]/1000),"t",round(r[1]/r[0],3),r[2])
print("ESP media simples fresca",{k:round(v[0]/v[1],3) for k,v in sorted(V.items()) if k[1] in (1,8,12,20,30,40,45,48,51)})
