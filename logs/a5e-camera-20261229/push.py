import subprocess,sys,base64,hashlib,os
S=os.path.dirname(os.path.abspath(__file__)); f=sys.argv[1]; n=os.path.basename(f)
d=open(f,'rb').read(); b=base64.b64encode(d).decode()
run=lambda c,t=10: subprocess.run([sys.executable,S+'/ser.py',str(t),c],capture_output=True,text=True).stdout
run('rm -f /tmp/x.b64')
for i in range(0,len(b),600): run('echo %s >> /tmp/x.b64'%b[i:i+600])
o=run('base64 -d /tmp/x.b64 > /tmp/%s; md5sum /tmp/%s'%(n,n))
ok=hashlib.md5(d).hexdigest() in o; print('pushed' if ok else 'BAD '+o); sys.exit(not ok)
