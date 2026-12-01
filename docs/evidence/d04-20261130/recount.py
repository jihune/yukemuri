import json, math
b='/home/user/yukemuri/docs/evidence/'
R='2026-10-15T02:14:00Z'
def load(f): return json.load(open(b+f))['rows']
def wilson(k,n,z=1.96):
    p=k/n; den=1+z*z/n; c=(p+z*z/(2*n))/den; h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return c-h,c+h
def p1f(r): return r['retrievedAt']>=R
files={'NEW':'d04-20261130/trip-years-sample.json','PAIR':'d04-20261130/trip-years-pair.json','OLD':'d04-20261019/trip-years-sample.json'}
rows={k:load(v) for k,v in files.items()}
for k,rs in rows.items():
    print('=====',k)
    print('a total',len(rs),'missing',sum(1 for r in rs if r.get('missing')),'notInSnapshot',sum(1 for r in rs if r.get('notInSnapshot')))
    det=[r for r in rs if r.get('detail') is True]
    print('detail keys other:',[ (r['id'],r.get('detail')) for r in rs if 'detail' in r and r['detail'] not in (True,False)])
    print('b d',len(det))
    mism=[(r['id'],r['retrievedAt'],r['afterRelease'],p1f(r)) for r in det if p1f(r)!=r['afterRelease']]
    print('afterRelease mismatches (detail rows):',mism)
    mism2=[(r['id'],r['retrievedAt'],r['afterRelease']) for r in rs if 'retrievedAt' in r and p1f(r)!=r['afterRelease']]
    print('afterRelease mismatches (all rows w/ retrievedAt):',mism2)
    nodet=[r for r in rs if 'detail' in r and not r['detail']]
    print('detail false rows',len(nodet), 'with retrievedAt',sum(1 for r in nodet if r.get('retrievedAt')))
    p0=[r for r in det if not p1f(r)]; p1=[r for r in det if p1f(r)]
    print('c p0',len(p0),'p1',len(p1))
    fy=lambda r: r.get('facilityYears') is not None
    y1=[r for r in p1 if fy(r)]
    op=[r for r in p1 if fy(r) and 'opened' in r['facilityYears']]
    re_=[r for r in p1 if fy(r) and 'renovated' in r['facilityYears']]
    both=[r for r in op if 'renovated' in r['facilityYears']]
    print('d y1',len(y1),'opened',len(op),'renovated',len(re_),'both',len(both))
    print('  odd keys:',set(k2 for r in rs if r.get('facilityYears') for k2 in r['facilityYears'])), 
    print('  empty-dict facilityYears:',sum(1 for r in rs if r.get('facilityYears')=={}))
    print('e p0 with years',sum(1 for r in p0 if fy(r)))
    if p1:
        lo,hi=wilson(len(y1),len(p1)); print('f y1/p1 %.1f%%'%(100*len(y1)/len(p1)),'Wilson %.1f%%-%.1f%%'%(100*lo,100*hi), lo,hi)
    ids=[r['id'] for r in rs]; print('distinct ids',len(set(ids)))
# union
print('===== UNION NEW+PAIR')
nd={r['id']:r for r in rows['NEW'] if r.get('detail') is True}
pd={r['id']:r for r in rows['PAIR'] if r.get('detail') is True}
u=set(nd)|set(pd); print('union',len(u),'overlap',len(set(nd)&set(pd)))
diff=[(i,nd[i]['retrievedAt'],pd[i]['retrievedAt']) for i in set(nd)&set(pd) if nd[i]['retrievedAt']!=pd[i]['retrievedAt']]
print('retrievedAt differ:',diff)
def ret(i): return (nd.get(i) or pd.get(i))['retrievedAt']
# use 11-30 retrievedAt; if both and differ, use? report; count both ways
p0u=[i for i in u if ret(i)<R]
print('union p0 (NEW value preferred)',len(p0u))
p0u2=[i for i in u if (pd.get(i) or nd.get(i))['retrievedAt']<R]
print('union p0 (PAIR value preferred)',len(p0u2))
print('p0 ids',sorted(p0u))
# paired
print('===== PAIRED')
old0={r['id'] for r in rows['OLD'] if r.get('detail') is True and not p1f(r)}
print('OLD0',len(old0))
pm={r['id']:r for r in rows['PAIR']}
c=dict(p0=0,p1=0,nodetail=0,missing=0,nis=0,absent=0); y=0; yl=[]
for i in old0:
    r=pm.get(i)
    if r is None: c['absent']+=1
    elif r.get('missing'): c['missing']+=1
    elif r.get('notInSnapshot'): c['nis']+=1
    elif not r.get('detail'): c['nodetail']+=1
    elif p1f(r):
        c['p1']+=1
        if r.get('facilityYears') is not None: y+=1
    else: c['p0']+=1
print(c,'sum',sum(c.values()),'=',len(old0)); print('p1 with years',y)
print('pair ids not in OLD set at all:',len(set(pm)-{r['id'] for r in rows['OLD']}), 'OLD ids absent from pair',len({r['id'] for r in rows['OLD']}-set(pm)))
print('notInSnapshot ids',[ (r['id'], r['id'] in old0) for r in rows['PAIR'] if r.get('notInSnapshot')])
# snapshot
print('===== SNAPSHOT')
s=json.load(open(b+'d04-20261130/snapshot-status.json'))
rr=s['fill']['scopes']['trip']['rows']; print('rows object:',json.dumps(rr))
cn=json.load(open(b+'d04-20261130/snapshot-counts.json')); print('tripIdsInCore',cn['tripIdsInCore'])
D=rr['detail']['filled']; Y=rr['years']['filled']; print('D',D,'Y',Y,'Y/D %.1f%%'%(100*Y/D))
nr=rows['NEW']; p1n=[r for r in nr if r.get('detail') is True and p1f(r)]
y1n=[r for r in p1n if r.get('facilityYears') is not None]
lo,hi=wilson(len(y1n),len(p1n)); print('Wilson new',lo,hi,'inside',lo<=Y/D<=hi)
p0n=[r for r in nr if r.get('detail') is True and not p1f(r)]
d=len([r for r in nr if r.get('detail') is True])
print('p0 new',len(p0n),'d',d)
if len(p0n)==0:
    lo0,hi0=wilson(0,d); print('Wilson 0/d upper %.4f%%'%(100*hi0),hi0,'hotels',hi0*D)
