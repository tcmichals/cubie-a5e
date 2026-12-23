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

p=P('J24'); p.mux(0); p.pull(1); m,o=__import__('mm')._b(p.b+0x10); reg=ctypes.c_uint32.from_buffer(m,o); bit=1<<24
T=time.perf_counter_ns; txt=b''; bad=0; e=time.time()+8; bt=1e9/9600
while time.time()<e:
    t1=T()
    while reg.value&bit:
        if T()-t1>1.5e9: break
    t0=T(); v=0
    for n in range(10):
        x=t0+(n+.5)*bt
        while T()<x: pass
        if reg.value&bit: v|=1<<n
    if v&1 or not v>>9: bad+=1
    else: txt+=bytes([(v>>1)&255])
print('GPS on PJ24/pin16: bytes',len(txt),'framing errors',bad); print(txt[:700].decode('ascii','replace'))
# leave PJ24 an input: UART4 TX would fight the GPS output until the wires are swapped
p.mux(0); p.pull(0)
