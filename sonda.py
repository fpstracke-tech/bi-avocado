import sys,runpy
sys.argv=["x","--desde","2024-01-01","--dry-run"]
import etl_atacado_europa as e
a=e.supabase_upsert.upsert
o=e.coletar
def c(d,ag):
    l,r=o(d,ag)
    for x in l: print("ATA;"+";".join(str(x[k]) for k in ("data","variedade","origem","calibre","unidade","preco")))
    return l,r
e.coletar=c
sys.exit(e.main())
