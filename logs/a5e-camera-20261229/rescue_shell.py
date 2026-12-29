# At Radxa's boot menu: Ctrl-C to the prompt, then boot the same files by hand with a shell on the serial port. Nothing is saved.
import serial,time,re,sys
D='/dev/serial/by-id/usb-FTDI_FT232R_USB_UART_AL3CE19M-if00-port0'; V='5.15.147-20-aw2501'
raw=open(sys.argv[1],'wb',buffering=0); p=serial.Serial(D,115200,timeout=.05,exclusive=True)
def wait(rx,to,key=None):
    b=b''; e=time.time()+to; k=0
    while time.time()<e:
        d=p.read(4096).replace(b'\0',b''); raw.write(d); b=(b+d)[-20000:]
        if re.search(rx,b): return b
        if key and time.time()-k>.4: p.write(key); k=time.time()
    return None
def cmd(c,to=20):
    p.write(c.encode()+b'\r'); b=wait(rb'\n=> $',to); return (b or b'TIMEOUT').decode('latin1').replace('\r','')
print(cmd('')); print(cmd('mmc dev 0')); print(cmd('mmc part')[-500:])
a='root=UUID=7cf9f135-82db-4514-af4e-5817cb922fec earlyprintk=sunxi-uart,0x2500000 clk_ignore_unused console=tty1 console=ttyAS0,115200n8 loglevel=7 rw coherent_pool=2M irqchip.gicv3_pseudo_nmi=0 break=premount'
for c in ('setenv bootargs '+a,'load mmc 0:3 ${kernel_addr_r} /boot/vmlinuz-'+V,'load mmc 0:3 ${fdt_addr_r} /usr/lib/linux-image-'+V+'/allwinner/sun55i-a527-cubie-a5e.dtb','load mmc 0:3 ${ramdisk_addr_r} /boot/initrd.img-'+V):
    r=cmd(c); print(r[-160:]);
    if 'bytes read' not in r and not c.startswith('setenv'): (print(r), sys.exit('LOAD FAILED'))
p.write(b'booti ${kernel_addr_r} ${ramdisk_addr_r}:${filesize} ${fdt_addr_r}\r')
b=wait(rb'\(initramfs\) $',90); print('SHELL' if b else 'NO SHELL'); print((b or b'')[-600:].decode('latin1'))
