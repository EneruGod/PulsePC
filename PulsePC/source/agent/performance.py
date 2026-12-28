"""Windows totals, LHM GPU counters and an optional single-game PresentMon log."""
import csv,math,time
from pathlib import Path
import psutil
from sensor_log import current_log,MAX_LINE
from controls import interactive

def percent(v):
    try:
        v=float(str(v).replace(',','.'))
        if math.isfinite(v) and 0<=v<=100:return round(v)
    except (ValueError,TypeError):pass
    return None

def gpu(folder):
    if not folder:return None,None
    log=current_log(folder,time.time())
    if not log:return None,None
    with log.open('rb') as f:
        ids,names=[next(csv.reader([f.readline(MAX_LINE).decode('utf-8-sig').strip()])) for _ in range(2)]
        start=f.tell()
        size=f.seek(0,2)
        f.seek(max(start,size-MAX_LINE))
        rows=f.read(MAX_LINE).split(b'\n')[:-1]
    if len(ids)!=len(names) or not rows:return None,None
    for line in reversed(rows[-3:]):
        row=line.decode('utf-8').strip().split(',')
        if len(row)==len(ids)+1:row=row[1:]
        if len(row)!=len(ids):continue
        boards={}
        for uid,name,raw in zip(ids,names,row):
            ident=uid.lower()
            if '/gpu' not in ident or '/load/' not in ident:continue
            val=percent(raw)
            if val is None:continue
            board=ident.split('/load/')[0]
            counters=boards.setdefault(board,{})
            label=name.lower().strip()
            if label in ('gpu core','gpu total','gpu load','gpu utilization','ядро гп'):counters['gpu']=val
            elif label.startswith('d3d 3d'):counters['3d']=max(val,counters.get('3d',0))
            elif label in ('gpu memory','gpu memory used','gpu memory load','vram','память гп'):counters['vram']=val
        ranked=[(int('integrated' not in key),int('gpu' in c),c.get('gpu',c.get('3d')),key,c.get('vram'))
                for key,c in boards.items() if 'gpu' in c or '3d' in c]
        if ranked:
            board=max(ranked)
            return board[2],board[4]
    return None,None

def read_csv(path):
    with path.open('rb') as f:
        line=f.readline(32768).decode('utf-8-sig','replace').strip()
        if line.lower().startswith('sep='):line=f.readline(32768).decode('utf-8-sig','replace').strip()
        if not line:return None,'жду первые кадры'
        delim=max(',;\t',key=line.count)
        head=next(csv.reader([line],delimiter=delim))
        names=[''.join(c for c in n.lower() if c.isalnum()) for n in head]
        field=next((x for x in ('msbetweenpresents','frametime','frametimems','cpuframetime','cpuframetimems','fps') if x in names),None)
        if not field:return None,'в CSV нет интервалов кадров или FPS'
        index=names.index(field)
        keys=[names.index(x) for x in ('processid','swapchainaddress') if x in names]
        start=f.tell()
        size=f.seek(0,2)
        pos=max(start,size-131072)
        f.seek(pos)
        lines=f.read(131072).split(b'\n')[:-1]
    if pos>start:lines=lines[1:]
    series={}
    for line in lines[-480:]:
        try:
            values=next(csv.reader([line.decode('utf-8','replace')],delimiter=delim))
            value=float(values[index].strip().replace(',','.'))
            if not math.isfinite(value) or value<=0:continue
            ms=1000/value if field=='fps' else value
            if not 0.1<ms<5000:continue
            series.setdefault(tuple(values[n] for n in keys),[]).append(ms)
        except (IndexError,ValueError,csv.Error):continue
    sample=max(series.values(),key=len,default=[])[-120:]
    if len(sample)<3:return None,'жду кадры, разверните игру'
    return round(1000*len(sample)/sum(sample)),''

class FrameReader:
    """A writer can keep the same Windows modification timestamp until it closes."""
    def __init__(self):
        self.previous=None
        self.last_change=-1e9
        self.latest=(None,'')
    def read(self,path,wall=None,clock=None):
        if not path:
            self.previous=None
            return None,''
        now=time.monotonic() if clock is None else clock
        try:
            stat=path.stat()
            key=path,stat.st_size,stat.st_mtime_ns
            if key!=self.previous:
                same=self.previous and path==self.previous[0]
                age=(time.time() if wall is None else wall)-stat.st_mtime
                self.last_change=now if same or -3<=age<6 else -1e9
                self.latest=read_csv(path)
                self.previous=key
            if now-self.last_change>=6:return None,'CSV не обновляется, разверните игру или проверьте запись'
            return self.latest
        except FileNotFoundError:return None,'жду CSV, разверните игру'
        except PermissionError:return None,'нет доступа к CSV'
        except (OSError,csv.Error,ValueError,StopIteration):return None,'не удалось прочитать CSV'

def fps(path,now=None):
    return FrameReader().read(path,wall=now)[0]

def optional(fn,default=None):
    try:return fn()
    except Exception:return default

def volume():
    from pycaw.pycaw import AudioUtilities
    endpoint=AudioUtilities.GetSpeakers().EndpointVolume
    return 0 if endpoint.GetMute() else percent(endpoint.GetMasterVolumeLevelScalar()*100)

def monitor(state,stop):
    import pythoncom
    pythoncom.CoInitialize()
    try:
        reader=FrameReader()
        psutil.cpu_percent()
        while not stop.wait(1):
            with state.lock:
                folder,log=state.folder,state.fps_path
            cpu=optional(lambda:percent(psutil.cpu_percent()))
            ram=optional(lambda:percent(psutil.virtual_memory().percent))
            bat=optional(lambda:percent(psutil.sensors_battery().percent))
            g,vram=optional(lambda:gpu(folder),(None,None))
            sound=optional(volume)
            rate,note=reader.read(log)
            unlocked=optional(interactive,False)
            with state.lock:
                if state.closed:return
                if state.access() and not unlocked:state.reset_controls()
                if state.folder!=folder:g=vram=None
                if state.fps_path!=log:rate,note=None,''
                if state.frames:rate,note=optional(state.frames.sample,(None,'Счётчик недоступен'))
                state.performance=(cpu,g,ram,vram,bat,sound,rate)
                state.perf_time=state.now()
                state.fps_note=note
    finally:pythoncom.CoUninitialize()

