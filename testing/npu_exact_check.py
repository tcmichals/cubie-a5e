#!/usr/bin/env python3
"""Compare every layer of a uint8 model on the NPU, and on the CPU, with exact arithmetic.

TFLite's CPU kernels are not a precise reference: the optimized depthwise kernel rounds
twice and is off by one in 11-14 % of the values of the first depthwise layer of
MobileNetV1/V2, and later layers build on that. This check computes each layer with one
correct rounding instead (2026-12-16: the NPU matches it on every value of MobileNetV1).

  python3 testing/npu_exact_check.py --board root@192.168.1.11 MODEL.tflite

Per-tensor uint8 only; CONV_2D, DEPTHWISE_CONV_2D, ADD, AVERAGE_POOL_2D (global) and
RESHAPE. It stops at the first other operator. Needs numpy on the host.
Exit 0 if the NPU is at least as close to exact as the CPU in every layer.
"""
import argparse
import io
import os
import struct
import subprocess
import sys
import tarfile
import zlib

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "../tools"))
import tflite_outputs as T  # noqa: E402

BOARD = r"""
import sys; sys.path.insert(0,'/tmp/npu-sweep'); import npu_perf_compare as p, tflite_outputs as T, os, zlib
rt=p.TFLiteRuntime('/usr/lib/libtensorflow-lite.so','/usr/lib/libteflon.so'); d=open(sys.argv[1],'rb').read(); _,_,ops,_=T.model_info(d); os.makedirs('dump',exist_ok=True)
for f in os.listdir('dump'): os.remove('dump/'+f)
for i,o in enumerate(ops):
    if o['op'] in('CUSTOM','SOFTMAX','RESHAPE'): continue
    b=T.set_outputs(d,[o['outputs'][0]])
    for n,t in (('c',False),('n',True)): open(f'dump/{i}{n}','wb').write(zlib.compress(rt.run(b,use_teflon=t,warmup=0,iters=1)['outputs'][0],1))
"""


def check(d, layer):
    """d: model bytes. layer(k, 'n' or 'c'): output bytes of operator k on the NPU or the CPU."""
    fb,sg,ops,_=T.model_info(d); ts=fb.tables(sg,0); bufs=fb.tables(fb.u32(0),4); opt=fb.tables(sg,3)
    def q(t):
        o=fb.field(ts[t],4); qt=o+fb.u32(o); s,_=fb.vector(qt,2); z,_=fb.vector(qt,3); return struct.unpack_from('<f',d,s)[0],struct.unpack_from('<q',d,z)[0]
    def shape(t): return fb.ints(ts[t],0)
    def data(t,ty):
        i=fb.u32(fb.field(ts[t],2)); s,n=fb.vector(bufs[i],0); return np.frombuffer(d[s:s+n],ty).astype(np.int64).reshape(shape(t))
    def oi(k,slot,fmt='<i',df=0):
        f=fb.field(opt[k],4); tb=f+fb.u32(f); o=fb.field(tb,slot); return struct.unpack_from(fmt,d,o)[0] if o else df
    V={}; inp=fb.ints(sg,1)[0]; n=int(np.prod(shape(inp))); V[inp]=np.frombuffer((bytes([((i*13+10)%64)+16 for i in range(64)])*(n//64+1))[:n],np.uint8).astype(np.int64).reshape(shape(inp))
    def pad(x,k,s,same):
        if not same: return x
        r=[(0,0)]
        for a in (0,1):
            n=x.shape[a+1]; t=max((-(-n//s)-1)*s+k[a]-n,0); r.append((t//2,t-t//2))
        return np.pad(x,r+[(0,0)])
    rows=[]
    for k,o in enumerate(ops):
        y=o['outputs'][0]
        if o['op'] in ('CONV_2D','DEPTHWISE_CONV_2D'):
            x,w,b=o['inputs']; si,zi=q(x); sw,zw=q(w); so,zo=q(y); W=data(w,np.uint8)-zw; B=data(b,np.int32).ravel(); s=oi(k,1); P=pad(V[x]-zi,W.shape[1:3],s,oi(k,0,'<b')==0); H,Wd=shape(y)[1:3]; acc=0
            for a in range(W.shape[1]):
                for c in range(W.shape[2]):
                    z=P[0,a:a+(H-1)*s+1:s,c:c+(Wd-1)*s+1:s].astype(float)
                    acc=acc+(z*W[0,a,c] if o['op'][0]=='D' else z@W[:,a,c].T.astype(float))
            r=(acc+B)*(si*sw/so)+zo
        elif o['op']=='ADD':
            a,b=o['inputs']; (s1,z1),(s2,z2),(so,zo)=q(a),q(b),q(y); r=((V[a]-z1)*s1+(V[b]-z2)*s2)[0]/so+zo
        elif o['op']=='AVERAGE_POOL_2D':
            (si,zi),(so,zo)=q(o['inputs'][0]),q(y); r=(V[o['inputs'][0]]-zi).mean(axis=(1,2))[0]*si/so+zo
        elif o['op']=='RESHAPE': V[y]=V[o['inputs'][0]].reshape(shape(y)); continue
        else: break
        V[y]=np.clip(np.floor(r+.5),0,255).astype(np.int64).reshape(shape(y)); E=V[y].ravel()
        f=lambda n:np.frombuffer(layer(k,n),np.uint8).astype(int)
        c,n=f('c')-E,f('n')-E; rows.append((abs(n).max(),(n==0).mean(),abs(c).max(),(c==0).mean())); print(k,o['op'],'NPU max %d exact %.4f | CPU max %d exact %.4f'%rows[-1])
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", required=True, help="user@host")
    ap.add_argument("model")
    a = ap.parse_args()
    d = open(a.model, "rb").read()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for n, data in (("exact.tflite", d), ("exact_dump.py", BOARD.encode()),
                        ("npu_perf_compare.py", open(os.path.join(HERE, "../tools/npu_perf_compare.py"), "rb").read()),
                        ("tflite_outputs.py", open(os.path.join(HERE, "../tools/tflite_outputs.py"), "rb").read())):
            ti = tarfile.TarInfo(n)
            ti.size = len(data)
            tar.addfile(ti, io.BytesIO(data))
    run = ("mkdir -p /tmp/npu-sweep; cd /tmp/npu-sweep; tar xf - ; "
           "python3 exact_dump.py exact.tflite >&2 && tar cf - dump")
    out = subprocess.run(["ssh", a.board, run], input=buf.getvalue(), check=True, capture_output=True).stdout
    tar = tarfile.open(fileobj=io.BytesIO(out))
    rows = check(d, lambda k, n: zlib.decompress(tar.extractfile(f"dump/{k}{n}").read()))
    bad = [k for k, r in enumerate(rows) if r[0] > r[2] or r[1] < r[3]]
    print(f"{len(rows)} layers, NPU exact in {sum(r[0] == 0 for r in rows)}, worse than the CPU in {len(bad)}")
    return 1 if bad or not rows else 0


if __name__ == "__main__":
    sys.exit(main())
