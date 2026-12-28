"""Build the separate, offline Windows x64 frame counter. Run before PyInstaller."""
from pathlib import Path
import hashlib,os,subprocess
root=Path(__file__).resolve().parent
csc=Path(os.environ['SystemRoot'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
out=root/'agent/PulseFrames.exe'
subprocess.run([str(csc),'/nologo','/target:winexe','/platform:x64','/optimize+','/debug-',
                '/out:'+str(out),str(root/'frames/PulseFrames.cs')],check=True)
subprocess.run([str(out),'--self-test'],check=True,timeout=10)
(root/'agent/frames_hash.py').write_text("EXPECTED='"+hashlib.sha256(out.read_bytes()).hexdigest()+"'\n",encoding='ascii')
print('Frame counter built and tested')
