"""Build the portable template with clang + LLD and the original FMC packer."""
import os, sys, struct, tempfile, subprocess, math
from pathlib import Path
src=Path(__file__).resolve().parent
sdk=Path(os.environ['WP2_SDK'])
sys.path.insert(0,str(sdk/'src'))
from wp2apps import package
llvm=Path(os.environ.get("LLVM_BIN",""))
zig=os.environ.get('ZIG_EXE')
cc=[zig,'clang','-isystem',str(Path(zig).parent/'lib/include')] if zig else [str(llvm/'clang')]
ld=[zig,'ld.lld'] if zig else [str(llvm/'lld'),'-flavor','gnu']
def icon():
    # WP2I RGB565 + alpha. Monitor and a rising temperature trace.
    data=bytearray(struct.pack("<4sBBHHHI",b"WP2I",1,5,96,96,0,96*96*3))
    def dist(x,y,a,b,c,d):
        t=max(0,min(1,((x-a)*(c-a)+(y-b)*(d-b))/((c-a)**2+(d-b)**2)))
        return math.hypot(x-a-t*(c-a),y-b-t*(d-b))
    trace=[(29,48),(38,48),(43,38),(51,54),(56,44),(66,44)]
    for y in range(96):
        for x in range(96):
            radius=math.hypot(x-47.5,y-47.5)
            alpha=int(255*min(1,max(0,48.1-radius)))
            lcd=math.hypot(max(0,abs(x-47.5)-20),max(0,abs(y-45)-11))
            if 4<lcd<9 or (45<=x<=50 and 63<=y<=70) or (35<=x<=60 and 69<=y<=72):
                r,g,b=243,252,255
            elif min(dist(x,y,*a,*b) for a,b in zip(trace,trace[1:]))<=2:
                r,g,b=197,248,99
            else:
                r,g,b=16+(96-y)//6,17+(96-y)//6,20+(96-y)//5
            data.extend(struct.pack('<HB',((r>>3)<<11)|((g>>2)<<5)|(b>>3),alpha))
    data+=b'WP2F\x00\x01\x00\x00'
    return data
def build():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)
        info=path/'icon.c'
        info.write_text('__attribute__((section(".wp2info"))) const unsigned char icon[]={' + ','.join(map(str,icon()))+'};')
        objs=[]
        for unit in (info, src/'watch'/'pulse.c',src/'watch'/'monocypher.c'):
            obj=path/(unit.stem+'.o')
            subprocess.run([*cc,'-target','thumbv7em-none-eabi','-mcpu=cortex-m4','-mthumb','-mfloat-abi=soft','-mno-movt','-ffreestanding','-ffunction-sections','-fdata-sections','-fno-builtin','-Oz','-Wall','-Wextra','-Werror','-c',str(unit),'-o',str(obj)],check=True)
            objs.append(str(obj))
        out=path/'pulse.elf'
        subprocess.run([*ld,'--emit-relocs','--gc-sections','--undefined=WP2_ABI_MINOR','-T',str(sdk/'sdk/cmf-wp2-app/app.ld'),*objs,'-o',str(out)],check=True)
        elf=out.read_bytes()
        image=bytearray()
        for _,typ,flags,addr,off,size,*_ in package._sections(elf):
            if flags&2:
                if len(image)<addr+size:image.extend(bytes(addr+size-len(image)))
                if typ!=8:image[addr:addr+size]=elf[off:off+size]
        entry=package.check_elf(image,elf)
        relocs=package.relocations(elf)
        minor=package.abi_minor(image,elf)
        assert minor==1 and image.count(b'PULSEPC_CFG_001\0')==1
        data=package.pack(bytes(image),name="pulse-pc",version=2097156,entry=entry,relocs=relocs,abi_minor=minor)
        p=package.parse(data)
        assert package.models(p.image)==['wp2'] and len(data)<=131072
        (src/'agent'/'watch.tpl').write_bytes(data)
        print(f'{p.name} {len(data)} bytes, entry {entry}, {len(relocs)} relocations, ABI 1.{minor}, model {package.models(p.image)}')
if __name__=="__main__":build()

