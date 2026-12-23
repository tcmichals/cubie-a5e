import fcntl,struct,ctypes,os,sys,time
def xfer(dev,tx,hz,mode=0):
    fd=os.open(dev,os.O_RDWR)
    fcntl.ioctl(fd,0x40016b01,struct.pack('B',mode))
    t=ctypes.create_string_buffer(bytes(tx),len(tx)); r=ctypes.create_string_buffer(len(tx))
    m=struct.pack('QQIIHBBBBBB',ctypes.addressof(t),ctypes.addressof(r),len(tx),hz,0,8,0,0,0,0,0)
    try: fcntl.ioctl(fd,0x40206b00,m); return r.raw.hex()
    except OSError as e: return 'ERR %s'%e
    finally: os.close(fd)
for hz in (1000000,10000000):
    for mode in (0,3):
        print('IMU who_am_i',hz,'mode',mode,[xfer('/dev/spidev0.0',[0xF5,0],hz,mode) for _ in range(3)],flush=True)
print('IMU 16 regs from 0x75',xfer('/dev/spidev0.0',[0xF5]+[0]*3,1000000))
print('FPGA single-lane',[xfer('/dev/spidev2.0',[0,0,0,0,0],1000000) for _ in range(2)],flush=True)
