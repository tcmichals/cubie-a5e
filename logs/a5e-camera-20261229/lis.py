import serial,time,sys,string
D='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_AL3CE19M-if00-port0'; ok=set(string.printable.encode())|{27,0}
raw=open(sys.argv[1],'wb',buffering=0); idx=open(sys.argv[1]+'.idx','w',buffering=1); end=time.time()+1800; t0=None; p=None; tail=b''; n=0
while time.time()<end:
    try:
        if p is None: p=serial.Serial(D,115200,timeout=0.2,exclusive=True)
        d=p.read(2048)
    except Exception: p=None; time.sleep(.3); continue
    if not d: continue
    tail=(tail+d)[-4000:]
    if t0 is None:
        if b'BOOT0' in tail or b'U-Boot SPL' in tail: t0=time.time(); end=t0+100; raw.write(tail); n+=len(tail)
        continue
    raw.write(d); n+=len(d); idx.write('%.2f %d %d%%\n'%(time.time()-t0,n,100*sum(c in ok for c in d)//len(d)))
print('boot recorded' if t0 else 'no boot start seen')
