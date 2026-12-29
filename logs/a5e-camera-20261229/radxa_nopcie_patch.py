import sys,struct
img,kd=sys.argv[1:]
def nodes(b):
    """yield (path,name,value_offset,len) for FDT properties"""
    off_s,off_str=struct.unpack('>II',b[8:16]); p=off_s; path=[]
    while True:
        t=struct.unpack('>I',b[p:p+4])[0]; p+=4
        if t==1:
            e=b.index(b'\0',p); path.append(b[p:e].decode()); p=(e+4)&~3
        elif t==2: path.pop()
        elif t==3:
            l,n=struct.unpack('>II',b[p:p+8]); p+=8; s=off_str+n
            yield '/'.join(path),b[s:b.index(b'\0',s)].decode(),p,l; p=(p+l+3)&~3
        elif t==9: return
def patch(b):
    c=0
    for path,n,o,l in list(nodes(bytes(b))):
        if n=='status' and path.split('/')[-1] in('pcie@4800000','phy@4f00000'):
            assert bytes(b[o:o+l])==b'okay\0',(path,bytes(b[o:o+l])); b[o:o+4]=b'fail'; print('  off:',path); c+=1
    assert c==2,c
def csum(b):
    n=struct.unpack('<I',b[36:40])[0]; w=struct.unpack('<%dI'%(n//4),b[:n]); return n,(sum(w)-w[5]+0x5F0A6C39)&0xffffffff
with open(img,'r+b') as f:
    h=bytearray(f.read(34_000_000)); orig=bytes(h); i=-1; pk=[]
    while (i:=h.find(b'sunxi-package',i+1))>=0:
        if struct.unpack('<I',h[i+16:i+20])[0]==0x89119800:
            n,s=csum(h[i:i+8_000_000]); st=struct.unpack('<I',h[i+20:i+24])[0]; print('package',hex(i),'len',n,'checksum ok',s==st); assert s==st; pk.append((i,n))
    assert pk; i=-1; done=0
    while (i:=h.find(b'\xd0\r\xfe\xed',i+1))>=0:
        n=struct.unpack('>I',h[i+4:i+8])[0]
        if n in(39427,): print('dtb',hex(i),'in package',any(a<=i<a+l for a,l in pk)); d=h[i:i+n]; patch(d); h[i:i+n]=d; done+=1
    for a,n in pk:
        _,s=csum(h[a:a+8_000_000]); h[a+20:a+24]=struct.pack('<I',s)
    f.seek(0); f.write(h); print('dtbs',done,'bytes changed',sum(x!=y for x,y in zip(orig,h)))
d=bytearray(open(kd,'rb').read()); patch(d); open(kd+'.new','wb').write(d)
