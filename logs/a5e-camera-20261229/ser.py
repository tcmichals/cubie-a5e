#!/usr/bin/env python3
"""ser.py TIMEOUT 'cmd' : run cmd on the serial console, print output"""
import serial,sys,time,re
t=float(sys.argv[1]); cmd=sys.argv[2]
p=serial.Serial('/dev/ttyUSB0',115200,timeout=0.2,exclusive=True)
p.reset_input_buffer()
def rd(until,to):
    b='';e=time.time()+to
    while time.time()<e:
        b+=p.read(4096).decode('utf8','replace')
        if re.search(until,b): break
    return b
p.write(b'\r'); b=rd(r'(login: |[#$] )$',3)
if 'login: ' in b:
    p.write(b'root\r'); b+=rd(r'([#$] |assword: )$',6)
    if b.endswith('assword: '): print(b,'\nNEEDS PASSWORD'); sys.exit(2)
if not re.search(r'[#$] $',b): print('NO PROMPT:',repr(b)); sys.exit(3)
if cmd=='id': print(b)
p.write(("%s; echo __E''ND__$?\r"%cmd).encode())
o=rd(r'__END__\d+',t); print(o.replace('\r',''))
