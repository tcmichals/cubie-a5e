import os,termios,time,sys
for b in (9600,38400,115200):
    fd=os.open('/dev/ttyS1',os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK)
    a=termios.tcgetattr(fd); sp=getattr(termios,'B%d'%b)
    a[0]=a[1]=a[3]=0; a[2]=termios.CS8|termios.CREAD|termios.CLOCAL; a[4]=a[5]=sp
    termios.tcsetattr(fd,termios.TCSANOW,a); termios.tcflush(fd,termios.TCIFLUSH)
    d=b'';e=time.time()+6
    while time.time()<e:
        try: d+=os.read(fd,4096)
        except BlockingIOError: pass
        time.sleep(.05)
    print('GPS',b,'bytes',len(d),d[:160],flush=True); os.close(fd)
print(open('/proc/tty/driver/serial').read())
