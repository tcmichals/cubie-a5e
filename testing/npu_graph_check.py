#!/usr/bin/env python3
"""Compare whole graphs on the NPU with the CPU, output by output.

The op probes run one operator each and a model is judged on one cosine; both missed
wrong output (fused CONV+SiLU, 2026-12-16). This check runs combinations and looks at
the largest difference of every output. Two inputs alternate, so that stale data of the
invoke before is not taken for a right result. Run it before every Mesa NPU commit.

  python3 testing/npu_graph_check.py --board root@192.168.1.11
  python3 testing/npu_graph_check.py --board ... --suite random --first 1000 --count 300
  python3 testing/npu_graph_check.py --board ... --lib /tmp/npu-sweep/libteflon.so --env ETNA_ML_NO_SP_LUT=1

Suites: fused  = CONV_2D + LOGISTIC / SiLU over channels, kernels, strides, weight types
        pool   = MAX_POOL_2D over windows, strides, paddings and sizes, every byte equal
        tiles  = convolutions of many lines, for the tile size the driver picks
        random = random graphs, reproducible from the seed; from seed 1000 on also
                 per-channel weights and SiLU; from 20000 on also channel
                 slices, max pooling and 2x resize
Exit 0 only if every graph ran, was the same on every invoke and stayed in tolerance.
TFLite's CPU kernels round twice, and their error grows over several layers. A graph
that is out of tolerance only against the CPU is therefore calculated again with exact
arithmetic, on the same inputs (needs numpy). It passes only if every NPU output is in
tolerance of the exact values and the CPU is further from them; a NOTE line names it.
It stops at the first new "recover hung" in the kernel log.
"""
import argparse
import base64
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import npu_op_probes as N  # noqa: E402

REMOTE = "/tmp/npu-sweep"

BOARD_ONE = r"""
import sys,json; sys.path.insert(0,'/tmp/npu-sweep'); import npu_perf_compare as p
rt=p.TFLiteRuntime('/usr/lib/libtensorflow-lite.so',sys.argv[2]); d=open(sys.argv[1],'rb').read()
a=rt.run(d,use_teflon=False,warmup=0,iters=2,patterns=2); b=rt.run(d,use_teflon=True,warmup=1,iters=5,patterns=2); A,B=a['invoke_outputs'],b['invoke_outputs']
o=[]
for i,t in enumerate(a['output_types']):
    f='b' if t==9 else 'B'; md=ne=span=0
    for n,inv in enumerate(B):
        x=memoryview(A[n%2][i]).cast(f); y=memoryview(inv[i]).cast(f); span=max(span,max(x)-min(x)); e=[abs(q-r) for q,r in zip(x,y)]; md=max(md,max(e)); ne=max(ne,sum(v>0 for v in e))
    o.append([md,round(1-ne/len(x),4),span])
print('RESULT '+json.dumps(dict(out=o,same=all(v==B[n%2] for n,v in enumerate(B)),irq=b['irq_delta'],ms=round(min(b['latencies_ms']),3))))
"""
BOARD_RAW = r"""
import sys,json,base64; sys.path.insert(0,'/tmp/npu-sweep'); import npu_perf_compare as p
rt=p.TFLiteRuntime('/usr/lib/libtensorflow-lite.so',sys.argv[2]); d=open(sys.argv[1],'rb').read()
print('RAW '+json.dumps([[[base64.b64encode(bytes(t)).decode() for t in o] for o in rt.run(d,use_teflon=u,warmup=0,iters=2,patterns=2)['invoke_outputs']] for u in (True,False)]))
"""
BOARD_ALL = r"""
import sys,os,subprocess
os.sched_setaffinity(0,{max(os.sched_getaffinity(0))}); hung=lambda: subprocess.run(['dmesg'],capture_output=True,text=True,errors='replace').stdout.count('recover hung')
h=hung()
for m in open('/tmp/npu-sweep/gc/list').read().split():
    try:
        r=subprocess.run(['python3','/tmp/npu-sweep/gc_one.py','/tmp/npu-sweep/gc/'+m+'.tflite',sys.argv[1]],capture_output=True,text=True,timeout=90)
        l=[x for x in r.stdout.splitlines() if x.startswith('RESULT ')]
        print(m,l[0][7:] if l else 'ERROR rc=%d %s'%(r.returncode,r.stderr.strip().replace('\n',' ')[-160:]),flush=True)
    except subprocess.TimeoutExpired: print(m,'ERROR timeout',flush=True)
    if hung()!=h: print(m,'ERROR NPU hung, stopped',flush=True); break
"""


def fused_graph(k=3, s=1, hw=(16, 16), cin=8, cout=64, mz=0, ms=0.04, f="log", pc=True):
    """int8 CONV_2D followed by LOGISTIC, or by LOGISTIC and MUL (SiLU)."""
    g, dt = N.Graph(), N.INT8
    x = N.act(g, "input", [1, hw[0], hw[1], cin], dt, 0.0235, 0)
    ws = [cout, k, k, cin]
    raw = bytes((v - 128) & 255 for v in N.lcg_bytes(cout * k * k * cin, 7, 96, 161))
    sc = [0.01 * (0.6 + 0.1 * (i % 8)) for i in range(cout)] if pc else 0.01
    w = g.tensor("w", ws, dt, sc, [0] * cout, raw, qdim=0) if pc else g.tensor("w", ws, dt, sc, 0, raw)
    b = g.tensor("b", [cout], N.INT32, [0.0235 * a for a in sc] if pc else 0.000235,
                 [0] * cout if pc else 0, struct.pack("<%di" % cout, *[0] * cout))
    shape = [1, (hw[0] + s - 1) // s, (hw[1] + s - 1) // s, cout]
    m = N.act(g, "m", shape, dt, ms, mz)
    ops = [dict(op="CONV_2D", inputs=[x, w, b], outputs=[m], opt="Conv2DOptions", vectors=(),
                fields=[(0, "B", N.SAME), (1, "i", s), (2, "i", s), (3, "B", 0), (4, "i", 1), (5, "i", 1)])]
    y = N.act(g, "l", shape, dt, 1 / 256, -128) if f else None
    if f:
        ops.append(dict(op="LOGISTIC", inputs=[m], outputs=[y], opt=None, fields=[], vectors=()))
    else:
        y = m
    if f == "silu":
        l, y = y, N.act(g, "y", shape, dt, ms * .55, -118)
        ops.append(dict(op="MUL", inputs=[m, l], outputs=[y], opt="MulOptions", fields=[(0, "B", 0)], vectors=()))
    return g.build_ops(ops, [y])


def suite_fused():
    var = [dict(cout=c) for c in (1, 2, 5, 8, 12, 16, 24, 40, 64, 80)]
    var += [dict(k=1), dict(k=1, cout=5), dict(k=5, cout=32), dict(k=7, cout=16), dict(s=2), dict(s=2, cout=24),
            dict(mz=-40), dict(mz=37), dict(hw=(40, 56)), dict(hw=(17, 9)), dict(ms=0.012), dict(ms=0.09)]
    for f in ("log", "silu"):
        for pc in (False, True):
            for v in var:
                n = "_".join([f, "pc" if pc else "pt"] + [k + str(x).replace(", ", "x").strip("()") for k, x in v.items()])
                yield n.replace(".", "p").replace("-", "m"), fused_graph(f=f, pc=pc, **v), 2, n


def pool_graph(k, s, hw, c, same, dt):
    g = N.Graph()
    x = N.act(g, "input", [1, *hw, c], dt)
    o = [(i + s - 1) // s if same else (i - k) // s + 1 for i in hw]
    y = N.act(g, "output", [1, *o, c], dt)
    return g.build("MAX_POOL_2D", [x], [y], "Pool2DOptions",
                   [(0, "B", N.SAME if same else N.VALID), (1, "i", s), (2, "i", s), (3, "i", k), (4, "i", k), (5, "B", 0)])


def suite_pool():
    """MAX_POOL_2D alone. It does not round, so every byte has to be right."""
    shapes = [((112, 112), 64), ((56, 56), 192), ((28, 28), 480), ((14, 14), 832), ((16, 16), 8), ((15, 15), 8),
              ((4, 4), 16), ((5, 5), 3), ((3, 3), 24), ((40, 56), 24), ((56, 40), 24), ((17, 9), 40), ((8, 33), 5),
              ((64, 64), 16), ((66, 66), 16), ((80, 80), 2), ((160, 160), 16), ((130, 130), 12), ((16, 16), 1),
              # 66x40x3 hung the NPU (2026-12-17); around it, with one and more kernels per core
              ((66, 40), 3), ((66, 40), 8), ((66, 40), 24), ((66, 41), 8), ((72, 20), 16), ((80, 48), 8),
              ((90, 34), 24), ((100, 100), 8), ((120, 68), 8), ((160, 48), 8)]
    for k, s in ((3, 2), (2, 2), (3, 1), (5, 1)):
        for hw, c in shapes:
            for same in (True, False):
                if min(hw) < k or (c * hw[0] > 8000 and not same):
                    continue
                dt = N.INT8 if c % 3 else N.UINT8
                n = f"max{k}s{s}_{hw[0]}x{hw[1]}x{c}_{'same' if same else 'valid'}"
                yield n, pool_graph(k, s, hw, c, same, dt), 0, n


def suite_tiles():
    """Convolutions of many lines, where the driver picks the tallest tile it may. Its
    tiles are w pixels wide along the first dimension of the image.

    A tile over the size of the input buffer gives wrong output only with enough rows
    and some widths: 644 of at most 640 pixels passed 432 smaller cases (2026-12-17)."""
    for s, ks in ((1, (3, 5, 7)), (2, (2, 3, 5, 7))):
        for k in ks:
            for w in (20, 24, 28, 32, 36, 40, 44, 48, 56, 64, 80):
                n = f"tile_k{k}s{s}_w{w}"
                yield n, fused_graph(k=k, s=s, hw=(w * s, 72 * s), cin=16, cout=16, ms=0.04 * k / 3, f=None), 3, n


def gen(seed):
    """Random graph -> (model, tolerance, description). None if it came out empty."""
    R = random.Random(seed); ext = seed >= 1000; tol = [3]; g=N.Graph(); dt=R.choice([N.UINT8,N.INT8]); zpm=128 if dt==N.UINT8 else 0
    h,w=R.choice([8,15,16,20,32,33]),R.choice([8,15,16,20,32,33]); c=R.choice([3,8,16,24])
    k=[0]; desc=[]
    T={}  # id -> (h,w,c,std,scale,zp,uses)
    def act(h,w,c,std,q=None,name=None):
        sc,zp=q or (max(std*6/256,1e-4),zpm+R.choice([0,0,-9,14])); k[0]+=1
        t=N.act(g,name or f"t{k[0]}",[1,h,w,c],dt,sc,zp); T[t]=[h,w,c,std,sc,zp,0]; return t
    x=act(h,w,c,1.7,(0.0235,zpm),"input"); ops=[]
    def use(t): T[t][6]+=1; return t
    def conv(t,kk,s,cout,dw=False,relu=False):
        H,W,C,sd,sc,zp,_=T[t]
        if dw: cout=C
        ws=[1,kk,kk,cout] if dw else [cout,kk,kk,C]; n=ws[0]*ws[1]*ws[2]*ws[3]; seed2=R.randrange(1,9999)
        raw=N.lcg_bytes(n,seed2,96,161); wsc=0.01
        pc=ext and dt==N.INT8 and R.random()<.5; wss=[wsc*(.6+.1*(i%8)) for i in range(cout)] if pc else wsc
        wt=g.tensor(f"w{len(ops)}",ws,dt,wss,[0]*cout if pc else zpm,raw if dt==N.UINT8 else bytes((v-128)&255 for v in raw),**({"qdim":3 if dw else 0} if pc else {}))
        fan=kk*kk*(1 if dw else C); out=math.sqrt(fan)*18.6*wsc*sd
        b=g.tensor(f"b{len(ops)}",[cout],N.INT32,[sc*v for v in wss] if pc else sc*wsc,[0]*cout if pc else 0,struct.pack("<%di"%cout,*[R.randrange(-400,400) for _ in range(cout)]))
        same=R.random()<.7 or min(H,W)<kk; f=(lambda i:(i+s-1)//s) if same else (lambda i:(i-kk)//s+1)
        y=act(f(H),f(W),cout,out*(.6 if relu else 1),(out*3/256,0 if dt==N.UINT8 else -128) if relu else None)
        p=N.SAME if same else N.VALID; a=N.ACT_RELU if relu else 0
        F=[(0,"B",p),(1,"i",s),(2,"i",s)]+([(3,"i",1),(4,"B",a),(5,"i",1),(6,"i",1)] if dw else [(3,"B",a),(4,"i",1),(5,"i",1)])
        ops.append(dict(op="DEPTHWISE_CONV_2D" if dw else "CONV_2D",inputs=[use(t),wt,b],outputs=[y],opt="DepthwiseConv2DOptions" if dw else "Conv2DOptions",fields=F,vectors=()))
        desc.append(f"{'dw' if dw else 'cv'}{kk}s{s}{'r' if relu else ''}{'' if same else 'v'}({t}>{y})"); return y
    for _ in range(R.randrange(2,8)):
        live=list(T); t=R.choice(live[-3:] if R.random()<.7 else live); H,W,C,sd,sc,zp,_u=T[t]; r=R.random()
        if seed >= 20000 and R.random() < .35:
            # channel slice, max pooling, 2x nearest resize
            kind=R.choice("sssmmr")
            if kind=="s" and C>1:
                a=R.randrange(0,C-1) if R.random()<.4 else R.choice([0,C//2]); b=R.randrange(a+1,C+1) if R.random()<.4 else (C//2 if a==0 else C)
                y=act(H,W,b-a,sd,(sc,zp)); n=k[0]
                ops.append(dict(op="STRIDED_SLICE",inputs=[use(t)]+[N.i32_const(g,f"{q}{n}",v) for q,v in (("sb",[0,0,0,a]),("se",[0,0,0,b]),("ss",[1]*4))],outputs=[y],opt="StridedSliceOptions",fields=[(0,"i",7),(1,"i",7)],vectors=())); desc.append(f"slice{a}:{b}({t}>{y})"); continue
            if kind=="m":
                f,s=R.choice([(2,2),(3,1),(3,2),(5,1)]); same=R.random()<.6; o=(lambda i:(i+s-1)//s) if same else (lambda i:(i-f)//s+1)
                if min(H,W)>=f:
                    y=act(o(H),o(W),C,sd,(sc,zp)); ops.append(dict(op="MAX_POOL_2D",inputs=[use(t)],outputs=[y],opt="Pool2DOptions",fields=[(0,"B",N.SAME if same else N.VALID),(1,"i",s),(2,"i",s),(3,"i",f),(4,"i",f),(5,"B",0)],vectors=())); desc.append(f"max{f}s{s}{'' if same else 'v'}({t}>{y})"); continue
            if kind=="r" and max(H,W)<=33:
                y=act(2*H,2*W,C,sd,(sc,zp)); ops.append(dict(op="RESIZE_NEAREST_NEIGHBOR",inputs=[use(t),N.i32_const(g,f"rs{k[0]}",[2*H,2*W])],outputs=[y],opt="ResizeNearestNeighborOptions",fields=[(0,"B",0),(1,"B",R.choice([0,1]))],vectors=())); desc.append(f"up({t}>{y})"); continue
        mates=[u for u in live if u!=t and T[u][:2]==[H,W]]
        if r<.16 and [u for u in mates if T[u][2]==C]:
            u=R.choice([u for u in mates if T[u][2]==C]); sub=R.random()<.3
            y=act(H,W,C,math.hypot(sd,T[u][3])); ops.append(dict(op="SUB" if sub else "ADD",inputs=[use(t),use(u)],outputs=[y],opt="SubOptions" if sub else "AddOptions",fields=[(0,"B",0)],vectors=())); desc.append(f"{'sub' if sub else 'add'}({t},{u}>{y})")
        elif r<.40 and mates:
            ins=[t]+R.sample(mates,min(len(mates),R.choice([1,1,2]))); R.shuffle(ins)
            if dt==N.INT8: ins=[i for i in ins if T[i][4:6]==T[t][4:6]]
            if len(ins)<2: continue
            q=max(ins,key=lambda i:T[i][4]); y=act(H,W,sum(T[i][2] for i in ins),max(T[i][3] for i in ins),(T[q][4],T[q][5])); ops.append(dict(op="CONCATENATION",inputs=[use(i) for i in ins],outputs=[y],opt="ConcatenationOptions",fields=[(0,"i",3),(1,"B",0)],vectors=())); desc.append(f"cat({ins}>{y})")
        elif r<.47:
            tol[0]=max(tol[0],3+math.ceil(64*sc*3)); silu=ext and R.random()<.6
            y=act(H,W,C,.25,(1/256,0 if dt==N.UINT8 else -128)); ops.append(dict(op="LOGISTIC",inputs=[use(t)],outputs=[y],opt=None,fields=[],vectors=())); desc.append(f"log({t}>{y})")
            if silu: l=y; y=act(H,W,C,sd*.6); ops.append(dict(op="MUL",inputs=[use(t),use(l)],outputs=[y],opt="MulOptions",fields=[(0,"B",0)],vectors=())); desc.append(f"mul({t},{l}>{y})")
        elif r<.54 and min(H,W)>=3:
            y=act(H-2,W-2,C,sd,(sc,zp)); ops.append(dict(op="AVERAGE_POOL_2D",inputs=[use(t)],outputs=[y],opt="Pool2DOptions",fields=[(0,"B",N.VALID),(1,"i",1),(2,"i",1),(3,"i",3),(4,"i",3),(5,"B",0)],vectors=())); desc.append(f"avg({t}>{y})")
        elif r<.60 and min(H,W)>=3 and R.random()<.8:
            m=N.act(g,f"pad{k[0]}",[1,H+2,W+2,C],dt,sc,zp); T[m]=[H+2,W+2,C,sd,sc,zp,1]
            pd=N.i32_const(g,f"pads{k[0]}",[0,0,1,1,1,1,0,0],[4,2]); ops.append(dict(op="PAD",inputs=[use(t),pd],outputs=[m],opt="PadOptions",fields=[],vectors=())); desc.append(f"pad({t}>{m})"); conv(m,3,R.choice([1,2]),R.choice([8,16]))
        elif r<.75: conv(t,R.choice([3,5]),R.choice([1,1,2]),0,dw=True,relu=R.random()<.3)
        else:
            kk=R.choice([1,1,3,3,5,7]); conv(t,kk,1 if kk==1 else R.choice([1,1,2]),R.choice([1,5,8,16,24,40]),relu=R.random()<.3)
    outs=[t for t in T if T[t][6]==0 and t!=x]
    extra=[t for t in T if T[t][6]>0 and t!=x]
    if extra and R.random()<.2: outs.append(R.choice(extra))
    if not ops: return None
    return g.build_ops(ops,outs), tol[0], f"{'u8' if dt==N.UINT8 else 'i8'} {h}x{w}x{c} outs={outs} "+' '.join(desc)


def suite_random(first, count):
    for seed in range(first, first + count):
        r = gen(seed)
        if r:
            yield (f"r{seed:05d}",) + r


def judge(line, tol):
    """Result text of one graph -> (ok, text); ok is None for a graph that tests nothing."""
    if not line or line.startswith("ERROR"):
        return False, line or "ERROR not run"
    r = json.loads(line)
    bad = [] if r["same"] else ["output changes between invokes"]
    flat = 0
    for i, (md, exact, span) in enumerate(r["out"]):
        if md > tol:
            bad.append(f"output {i}: max_diff {md} > {tol}, exact {exact}")
        if span < 4:
            flat += 1
    if flat == len(r["out"]) and not bad:
        return None, "every reference output is nearly constant, the graph tests nothing"
    return not bad, "; ".join(bad) or f"max_diff {max(o[0] for o in r['out'])} irq {r['irq']} {r['ms']} ms"


def judge_exact(model, npu, cpu, tol):
    """Outputs of both invokes against exact arithmetic -> (ok, text)."""
    import numpy as np
    import npu_exact_check as X
    worst = [0, 0]
    for variant in (0, 1):
        m = X.Model(model)
        shape, dtype = m.shape(m.inp), m.dtype(m.inp)
        # The input of npu_perf_compare.run(patterns=2).
        raw = random.Random(1000 * variant).randbytes(math.prod(shape))
        m.v[m.inp] = np.frombuffer(raw, dtype).astype(np.int64).reshape(shape)
        for k in range(len(m.ops)):
            if not m.step(k):
                return False, f"no exact result: {m.ops[k]['op']} is not known"
        for i, t in enumerate(m.fb.ints(m.sg, 2)):
            for who, o in enumerate((npu, cpu)):
                e = np.abs(np.frombuffer(o[variant][i], m.dtype(t)).astype(int) - m.v[t].ravel())
                worst[who] = max(worst[who], int(e.max()))
    return worst[0] <= tol and worst[0] < worst[1], f"against exact arithmetic: NPU max_diff {worst[0]}, CPU {worst[1]}"


def recheck(a, name, model, tol):
    """judge_exact() of a graph that is still on the board."""
    cmd = " ".join(a.env) + f" python3 {REMOTE}/gc_raw.py {REMOTE}/gc/{name}.tflite {a.lib}"
    out = subprocess.run(["ssh", a.board, cmd], capture_output=True, text=True).stdout
    raw = [x for x in out.splitlines() if x.startswith("RAW ")]
    if not raw:
        return False, "no output in the exact check"
    npu, cpu = ([[base64.b64decode(t) for t in o] for o in u] for u in json.loads(raw[0][4:]))
    try:
        return judge_exact(model, npu, cpu, tol)
    except Exception as e:  # an operator form the exact interpreter cannot do: stays a failure
        return False, f"no exact result: {type(e).__name__} {e}"


def only_out_of_tolerance(line):
    return bool(line) and not line.startswith("ERROR") and json.loads(line)["same"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--board", required=True, help="user@host")
    ap.add_argument("--lib", default="/usr/lib/libteflon.so", help="path on the board")
    ap.add_argument("--suite", choices=("fused", "pool", "tiles", "random", "all"), default="all")
    ap.add_argument("--only", help="regular expression on the graph name")
    ap.add_argument("--first", type=int)
    ap.add_argument("--count", type=int)
    ap.add_argument("--env", action="append", default=[], metavar="NAME=VALUE")
    ap.add_argument("--keep", help="directory to keep the failing models in")
    a = ap.parse_args()
    graphs = list(suite_fused()) if a.suite in ("fused", "all") else []
    if a.suite in ("pool", "all"):
        graphs += suite_pool()
    if a.suite in ("tiles", "all"):
        graphs += suite_tiles()
    if a.suite in ("random", "all"):
        if a.first is None:
            graphs += list(suite_random(0, 150)) + list(suite_random(1000, 150)) + list(suite_random(20000, 300))
            # 27441: a concat alone in its graph part, its input written in the scale of its output
            graphs += list(suite_random(27441, 1))
        else:
            graphs += list(suite_random(a.first, a.count or 100))
    if a.only:
        graphs = [g for g in graphs if re.search(a.only, g[0])]
    with tempfile.TemporaryDirectory() as d:
        os.mkdir(d + "/gc")
        for n, model, _, _ in graphs:
            with open(f"{d}/gc/{n}.tflite", "wb") as f:
                f.write(model)
        for n, t in (("gc/list", "\n".join(g[0] for g in graphs)), ("gc_one.py", BOARD_ONE), ("gc_raw.py", BOARD_RAW),
                     ("gc_all.py", BOARD_ALL)):
            with open(f"{d}/{n}", "w") as f:
                f.write(t)
        subprocess.run(["cp", os.path.join(HERE, "../tools/npu_perf_compare.py"), d], check=True)
        tar = subprocess.run(["tar", "-C", d, "-cf", "-", "."], check=True, capture_output=True).stdout
        subprocess.run(["ssh", a.board, f"mkdir -p {REMOTE}; rm -f {REMOTE}/gc/*; tar -C {REMOTE} -xf -"], input=tar, check=True)
    out = subprocess.run(["ssh", a.board, f"rm -f {REMOTE}/cache/*; ETNA_ML_CACHE_DIR={REMOTE}/cache " + " ".join(a.env) + f" python3 {REMOTE}/gc_all.py {a.lib}"],
                         capture_output=True, text=True).stdout
    res = dict(x.split(" ", 1) for x in out.splitlines() if " " in x)
    failed = weak = 0
    for n, model, tol, desc in graphs:
        ok, text = judge(res.get(n), tol)
        if ok is False and only_out_of_tolerance(res.get(n)):
            ok, exact = recheck(a, n, model, tol)
            text += "; " + exact
            if ok:
                print(f"NOTE {n}: the CPU reference is off: {text}  [{desc}]")
        if ok is None:
            weak += 1
        elif not ok:
            failed += 1
            print(f"FAIL {n}: {text}  [{desc}]")
            if a.keep:
                os.makedirs(a.keep, exist_ok=True)
                with open(os.path.join(a.keep, n + ".tflite"), "wb") as f:
                    f.write(model)
    print(f"{len(graphs)} graphs, {failed} failed, {weak} without a useful reference")
    return 1 if failed or not graphs else 0


if __name__ == "__main__":
    sys.exit(main())
