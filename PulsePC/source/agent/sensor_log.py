"""Read the latest Libre Hardware Monitor CSV locally, without a network API."""
import csv
import os
from pathlib import Path
import time
from core import select_sensors

NONE=(None,None,None)
MAX_LINE=262144
def settings_file():
    return Path(os.environ['LOCALAPPDATA'])/'PulsePC'/'sensors.txt'

def load_folder():
    try:
        v=settings_file().read_text(encoding='utf-8').strip()
        if v and Path(v).is_absolute() and not v.startswith(('\\\\','//')):
            return Path(v)
    except (OSError,ValueError,KeyError):
        pass
    return None

def save_folder(folder):
    f=settings_file()
    f.parent.mkdir(parents=True,exist_ok=True)
    f.write_text(str(folder) if folder else '',encoding='utf-8')

def current_log(folder,now):
    best=None
    for p in folder.glob('LibreHardwareMonitorLog-*.csv'):
        try:
            if p.is_symlink() or not p.is_file():continue
            ts=p.stat().st_mtime
            if -3<=now-ts<=15 and (best is None or ts>best[0]):best=(ts,p)
        except OSError:
            continue
    return best[1] if best else None

def last_values(path):
    # Only the two header rows and a short tail are read, even for daily logs.
    with path.open('rb') as f:
        ids=f.readline(MAX_LINE)
        names=f.readline(MAX_LINE)
        if not ids.endswith(b'\n') or not names.endswith(b'\n'):return NONE
        offset=f.tell()
        size=f.seek(0,2)
        start=max(offset,size-MAX_LINE)
        f.seek(start)
        tail=f.read(size-start)
    if start!=offset:tail=tail.partition(b'\n')[2]
    fields=next(csv.reader([ids.decode('utf-8-sig').strip()]))
    labels=next(csv.reader([names.decode('utf-8-sig').strip()]))
    if len(fields)!=len(labels) or not fields or labels[0].lower()!='time':return NONE
    # Ignore the last row while the writer is still appending to it.
    for raw in reversed(tail.split(b'\n')[:-1][-3:]):
        if not raw.strip():continue
        values=raw.decode('utf-8').strip().split(',')
        # Some Windows locales include a comma in the timestamp.
        if len(values)==len(fields)+1:values=values[1:]
        if len(values)!=len(fields):continue
        nodes=[]
        for uid,label,v in zip(fields[1:],labels[1:],values[1:]):
            if '/temperature/' not in uid.casefold() or not v:continue
            nodes.append(dict(SensorId=uid,Text=label,Value=v,Type='Temperature'))
        return select_sensors({'Children':nodes})
    return NONE

def read_local(folder,now=None):
    if not folder.is_dir():return NONE,'Папка не найдена. Выберите папку LHM.'
    p=current_log(folder,time.time() if now is None else now)
    if not p:return NONE,'Нет свежего CSV. Включите Log Sensors и интервал 5s.'
    data=last_values(p)
    return data,('Журнал CSV  ·  Libre Hardware Monitor' if data!=NONE else 'В CSV пока нет температур. Проверьте датчики.')

