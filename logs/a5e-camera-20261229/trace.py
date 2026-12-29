# Records one boot. At the U-Boot prompt adds one-time kernel options through ${mac1} (nothing is saved).
import serial,time,re,sys
D='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_AL3CE19M-if00-port0'
OPT=b'setenv mac1 ${mac1} keep_bootcon ignore_loglevel initcall_debug initcall_blacklist=sunxi_uart_init\r'
raw=open(sys.argv[1],'wb',buffering=0); end=time.time()+1800; p=None; buf=b''; st='wait'; k=0; last=time.time(); t0=None
def text(b): return sum(32<=c<127 or c in (9,10,13,27) for c in b)/max(1,len(b))
while time.time()<end:
    try:
        if p is None: p=serial.Serial(D,115200,timeout=0.05,exclusive=True)
        d=p.read(4096).replace(b'\0',b'')
    except Exception: p=None; time.sleep(.3); continue
    n=time.time()
    if d: buf=(buf+d)[-6000:]; last=n
    if st=='wait':
        if b'BOOT0' in buf: st='uboot'; t0=n; end=n+240; raw.write(buf)
        continue
    raw.write(d)
    if st=='uboot' and b'U-Boot 2018' in buf:
        if re.search(rb'(=>|sunxi#) ?$',buf):
            time.sleep(.5); p.reset_input_buffer(); p.write(OPT); time.sleep(1); r=p.read(4096); raw.write(r)
            p.write(b'printenv mac1\r'); time.sleep(1); r=p.read(4096); raw.write(r); buf=b''
            if b'initcall_debug' not in r: st='OPTIONS NOT SET'; break
            p.write(b'run bootcmd_mmc0\r'); st='boot'; last=n=time.time()
        elif b'Starting kernel' in buf: st='missed prompt'
        elif n-k>.1: p.write(b'\r'); k=n
    if t0 and n-last>45: st+=' then 45 s silent'; break
    if st in('boot','missed prompt') and len(buf)>=6000 and text(buf)<.5: st+=' then garbage'; break
    if re.search(rb'login: *$',buf): st='LOGIN'; break
print('final state:',st,'after %.0f s'%(time.time()-(t0 or time.time())))
