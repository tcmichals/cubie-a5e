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
    a=r32(b+0x1c); w32(b+8,r32(b+8)|0x80000000); time.sleep(.003); st('fifo_before=%08x done=%d'%(a,(r32(b+0x14)>>12)&1))
for name,kw in (('firmware-like',{}),('wait after fifo reset',{'delay':.001}),('trigger level set',{'trig':0x300030})):
    print(name); rst(); init(); w32(b+8,r32(b+8)&~0x80); burst(True,1,False,**kw); burst(False,4,True,**kw); burst(True,1,False,**kw)
rst(); w32(b+4,0x83); print('after, Linux xfer',xfer('/dev/spidev2.0',[0]*4,1000000))
