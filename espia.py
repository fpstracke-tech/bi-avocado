import pandas as pd
import etl_qeneto as q
from collections import Counter
from python_calamine import CalamineWorkbook
F=q.do_sharepoint(); vis=set(); B=[]
for n,f in F:
    b=q.le_planilha(f,n)
    if b is None: continue
    B.append((n,b))
    print("ESP base",n,{int(a):(len(g),int(g.semana.nunique()),int(g.semana.min()),int(g.semana.max())) for a,g in b.groupby("ano")})
    if "2026" in n:
        f.seek(0); wb=CalamineWorkbook.from_filelike(f)
        rows=wb.get_sheet_by_name("DETALLE").iter_rows(); cab=None; C=Counter(); W={}
        for l in rows:
            if cab is None:
                c=[str(x).strip() for x in l]
                if "AÑO" in c and "VARIEDAD" in c: cab={k:c.index(k) for k in c}
                continue
            pr,va=str(l[cab["PRODUCTO"]]),str(l[cab["VARIEDAD"]])
            if "PALTA" in pr.upper() or "HASS" in va.upper(): C[(l[cab["AÑO"]],pr,va,l[cab["TRANSPORTE"]])]+=1
            if "PALTA" in pr.upper() and "HASS" in va.upper():
                k=(int(l[cab["AÑO"]]),int(l[cab["SEMANA"]])); w=W.setdefault(k,[0,0,0,0,0])
                for i,c in enumerate(("FCL","CANTIDAD")):
                    try: w[i]+=float(l[cab[c]] or 0)
                    except ValueError: pass
                try: w[2]+=float(l[cab["FOB/KG."]]); w[3]+=1
                except ValueError: pass
        for k,v in C.most_common(40): print("ESP var",k,v)
        for l in wb.get_sheet_by_name("PALTA HASS").iter_rows():
            l=list(l); s=l[0] if l else None
            print("ESP piv",[x if not isinstance(x,float) else round(x,3) for x in l], [tuple(round(x,2) for x in W[(a,int(s))][:2])+(round(W[(a,int(s))][2]/max(W[(a,int(s))][3],1),3),) for a in (2025,2026) if (a,int(s)) in W] if isinstance(s,float) else "")
novo=next(b for n,b in B if "2026" in n); velho=max((b for n,b in B if "2021" in n),key=len)
def S(b): return q.semanal(b[b.ano==2025]).set_index(["mercado","semana"])
a,c=S(novo),S(velho)
for m in ("Reino Unido","Chile","Argentina","Uruguai","Holanda","Espanha"):
    for nome,x in (("novo",a),("velho",c)):
        if m in x.index.get_level_values(0):
            y=x.loc[m]; z=y[y.index<=40]
            print("ESP 2025 ate S40",m,nome,round(z.peso_kg.sum()/1000),"t",round(z.fob_usd.sum()/z.peso_kg.sum(),4),"| ano",round(y.peso_kg.sum()/1000),"sem",int(y.index.min()),int(y.index.max()))
