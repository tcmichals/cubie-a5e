import serial,time,re,sys
D='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_AL3CE19M-if00-port0'
raw=open(sys.argv[1],'wb',buffering=0); p=serial.Serial(D,115200,timeout=.05,exclusive=True)
def cmd(c,w=1):
    p.reset_input_buffer(); p.write(c+b'\r'); e=time.time()+w; r=b''
    while time.time()<e: r+=p.read(4096)
    raw.write(r); return r
cmd(b''); cmd(b'setenv mac1 ${mac1} keep_bootcon ignore_loglevel initcall_debug initcall_blacklist=sunxi_uart_init')
r=cmd(b'printenv mac1 bootcmd_mmc0'); print(r.decode('latin1').replace('\r',''))
if r.count(b'initcall_debug')<1 or b'bootcmd_mmc0=' not in r: sys.exit('options not set, not booting')
p.write(b'run bootcmd_mmc0\r'); t0=last=time.time(); buf=b''; st='4 minutes over'
ok=lambda b: sum(32<=c<127 or c in(9,10,13,27) for c in b)/max(1,len(b))
while time.time()<t0+240:
    d=p.read(4096).replace(b'\0',b''); n=time.time()
    if d: raw.write(d); buf=(buf+d)[-4000:]; last=n
    if n-last>30: st='30 s silent'; break
    if len(buf)>=4000 and ok(buf)<.5: st='noise'; break
    if re.search(rb'login: *$',buf): st='LOGIN'; break
print('END:',st,'after %.0f s'%(time.time()-t0))
