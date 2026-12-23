import sys; sys.path.insert(0,'/tmp'); from mm import *
for d,n in (('sun6i-spi','7092000.spi'),('dw-apb-uart','2504000.serial')):
    try: open('/sys/bus/platform/drivers/%s/unbind'%d,'w').write(n)
    except Exception as e: print('unbind',n,e)
PIO=0x02000000; RP=0x07025000
# bank base, pull offset
B={'B':(PIO+0x100,0x30),'J':(PIO+0x500,0x30),'L':(RP,0x24),'M':(RP+0x30,0x24)}
def f(a,sh,w,v): w32(a,(r32(a)&~(((1<<w)-1)<<sh))|(v<<sh))
class P:
    def __init__(s,n): s.n=n; s.b,s.po=B[n[0]]; s.i=int(n[1:]); s.c=s.b+(s.i//8)*4; s.mux0=(r32(s.c)>>((s.i%8)*4))&15; s.p=s.b+s.po+(s.i//16)*4; s.pull0=(r32(s.p)>>((s.i%16)*2))&3
    def mux(s,v): f(s.c,(s.i%8)*4,4,v)
    def pull(s,v): f(s.p,(s.i%16)*2,2,v)
    def get(s): return (r32(s.b+0x10)>>s.i)&1
    def set(s,v): f(s.b+0x10,s.i,1,v)
    def restore(s): s.pull(s.pull0); s.mux(s.mux0)
print('pin: mux0, pulled-up level, pulled-down level  (1,0 = nothing drives it)')
for n in ('L5','L6','L7','M3','J24','J25'):
    p=P(n); p.mux(0); p.pull(1); time.sleep(.005); u=p.get(); p.pull(2); time.sleep(.005); d=p.get()
    print(n,p.mux0,u,d); p.restore()
for n in ('J24','J25'):
    p=P(n); p.mux(0); p.pull(2); time.sleep(.01); l=p.get(); t=hi=c=0; e=time.time()+4
    while time.time()<e:
        v=p.get(); c+=1; hi+=v; t+=v!=l; l=v
    print('GPS line',n,'samples',c,'high%%=%.1f'%(100*hi/c),'edges',t,flush=True); p.restore()
cs=P('B4'); cs.set(1); cs.mux(1)
def bang(sck,mo,mi,reg=0x75,n=2):
    k,o,i=P(sck),P(mo),P(mi); k.set(1); k.mux(1); o.set(0); o.mux(1); i.mux(0); i.pull(1); time.sleep(.001)
    out=[]; cs.set(0)
    for b in [0x80|reg]+[0]*n:
        r=0
        for x in range(7,-1,-1): k.set(0); o.set((b>>x)&1); k.set(1); r=(r<<1)|i.get()
        out.append(r)
    cs.set(1)
    for q in (k,o,i): q.restore()
    return bytes(out[1:]).hex()
import itertools
for a in itertools.permutations(('L5','L6','L7')): print('IMU sck,mosi,miso =',a,[bang(*a) for _ in range(3)],flush=True)
cs.set(1)
