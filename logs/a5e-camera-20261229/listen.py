# Listen only. Ends at a login prompt, at noise (board off), or after 40 s of silence once Linux started.
import serial,time,re,sys
D='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_AL3CE19M-if00-port0'
raw=open(sys.argv[1],'wb',buffering=0); end=time.time()+1800; p=None; buf=b''; t0=None; last=time.time(); st='no boot seen in 30 min'; k=None
ok=lambda b: sum(32<=c<127 or c in(9,10,13,27) for c in b)/max(1,len(b))
while time.time()<end:
    try:
        if p is None: p=serial.Serial(D,115200,timeout=.05,exclusive=True)
        d=p.read(4096).replace(b'\0',b'')
    except Exception: p=None; time.sleep(.3); continue
    n=time.time()
    if d: buf=(buf+d)[-8000:]; last=n
    if t0 is None:
        if b'BOOT0' in buf: t0=n; end=n+200; st='200 s over'; raw.write(buf)
        continue
    raw.write(d)
    if b'Booting Linux' in buf: k=k or n
    if re.search(rb'login: *$',buf): st='LOGIN'; break
    if k and len(buf)>=4000 and ok(buf[-3000:])<.5: st='NOISE'; break
    if k and n-last>40: st='SILENT 40 s'; break
print('END:',st,'after %.0f s'%(time.time()-(t0 or time.time())),'Linux started' if k else 'Linux not started')
