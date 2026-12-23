import mmap,os,ctypes,time
_fd=os.open('/dev/mem',os.O_RDWR|os.O_SYNC); _m={}
def _b(a):
    p=a&~0xfff
    if p not in _m: _m[p]=mmap.mmap(_fd,4096,offset=p)
    return _m[p],a&0xfff
def r32(a): m,o=_b(a); return ctypes.c_uint32.from_buffer(m,o).value
def w32(a,v): m,o=_b(a); ctypes.c_uint32.from_buffer(m,o).value=v&0xffffffff
def r8(a): m,o=_b(a); return ctypes.c_uint8.from_buffer(m,o).value
def w8(a,v): m,o=_b(a); ctypes.c_uint8.from_buffer(m,o).value=v
