import serial,time,re,sys
D='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_AL3CE19M-if00-port0'
out=open(sys.argv[1],'wb',buffering=0); end=time.time()+1800; p=None; buf=b''; st='wait'; k=0; first=last=None
while time.time()<end:
    try:
        if p is None: p=serial.Serial(D,115200,timeout=0.05,exclusive=True)
        d=p.read(4096)
    except Exception: p=None; time.sleep(0.3); continue
    n=time.time()
    if d.strip(b'\0'): out.write(d); buf=(buf+d)[-6000:]; last=n
    if st=='wait' and b'BOOT0' in buf: st='uboot'; first=n; end=n+240
    if st=='uboot' and b'U-Boot 2018' in buf:
        if re.search(rb'(=>|sunxi#) ?$',buf): st='prompt'; time.sleep(.5); p.reset_input_buffer(); buf=b''; p.write(b'run bootcmd_mmc0\r')
        elif n-k>.1: p.write(b'\r'); k=n
        if n-last>45: st='HUNG (45 s silent in U-Boot)'; break
    if re.search(rb'login: *$',buf): st='LOGIN'; break
print('final state:',st)
