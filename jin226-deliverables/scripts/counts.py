import json, sys, collections
def tally(p):
    d=json.load(open(p)); c=collections.Counter(); where=collections.defaultdict(list)
    for w in d['widths']:
        for f in w['findings']:
            c[(f['check'],f['sev'])]+=1; where[(f['check'],f['sev'])].append(w['width'])
    for k in ('reduced','hidden','slow','sweep','narrow'):
        v=d.get(k)
        if isinstance(v,dict):
            for f in v.get('findings',[]) or []:
                c[(f['check'],f['sev'])]+=1; where[(f['check'],f['sev'])].append(k)
    return d, c, where
b,bc,bw=tally(sys.argv[1]); a,ac,aw=tally(sys.argv[2])
print('top-level counts before:', b['counts'], '\nafter:', a['counts'])
print('| check | sev | before | after | where (after) |\n|---|---|---|---|---|')
for k in sorted(set(bc)|set(ac)):
    flag = ' **↑**' if ac[k]>bc[k] else (' ↓' if ac[k]<bc[k] else '')
    print(f'| {k[0]} | {k[1]} | {bc[k]} | {ac[k]}{flag} | {",".join(map(str,aw[k]))} |')
