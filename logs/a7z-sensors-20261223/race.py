import sys; sys.path.insert(0,'/tmp'); from mm import *
exec(open('/tmp/spi.py').read().split('for hz')[0])
b=0x02542000; print('10MHz xfer',xfer('/dev/spidev2.0',[0]*4,10000000),'ccr',hex(r32(0x02002f10)))
def rst(): w32(b+4,0); w32(b+4,1<<31); time.sleep(.002)
def st(t): print(' ',t,'TCR=%08x ISR=%08x FSR=%08x FCR=%08x MBC=%x MTC=%x BCC=%x'%tuple(r32(b+o) for o in (8,0x14,0x1c,0x18,0x30,0x34,0x38)),flush=True)
def init(): w32(b+4,0x83); w32(b+8,0x20c0); w32(b+0x18,0x80008000); w32(b+0x14,0xffffffff); w32(b+0x10,0)
def burst(tx,n,dual,delay=0,trig=None):
    w32(b+0x14,0xffffffff); w32(b+0x18,0x80008000)
    if delay: time.sleep(delay)
    if trig is not None: w32(b+0x18,trig)
    w32(b+0x30,n); w32(b+0x34,n if tx else 0); w32(b+0x38,(1<<28) if dual else n)
    if tx:
        for _ in range(n): w8(b+0x200,0)
    a=r32(b+0x1c); w32(b+8,r32(b+8)|0x80000000); time.sleep(.03); st('fifo_before=%08x done=%d'%(a,(r32(b+0x14)>>12)&1))

C=0x02002f10; c0=r32(C)
for label,c in (('10 MHz',c0),('23 kHz',0x80001f1f)):
    w32(C,c); time.sleep(.01); rst(); init(); time.sleep(.01)
    w32(b+0x18,0x80008000); t=time.perf_counter_ns(); n=0
    while r32(b+0x18)&0x80008000 and time.perf_counter_ns()-t<50e6: n+=1
    print(label,'ccr',hex(r32(C)),'fifo reset bits stay set for %.1f us, %d reads'%((time.perf_counter_ns()-t)/1e3,n))
    for name,d in (('no wait after reset',0),('wait 5 ms after reset',.005)):
        rst(); init(); time.sleep(.01); print(label,name)
        for _ in range(3): burst(True,1,False,delay=d)
w32(C,c0); rst(); w32(b+4,0x83); print('Linux xfer after',xfer('/dev/spidev2.0',[0]*4,1000000))
