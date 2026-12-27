"""Windows adapters. External processes receive constants only."""
import http.client,json,os,re,subprocess,threading,queue
from pathlib import Path
from core import select_sensors, PORT, SITE_PORT
from sensor_log import NONE,read_local
from funnel import API,lifetime_job
NO_WINDOW=0x08000000
TAILSCALE=Path(os.environ.get("ProgramFiles",r"C:\Program Files"))/'Tailscale'/'tailscale.exe'
def power(op):
    # The countdown lives here, never in shutdown.exe. Windows implies /f for /t > 0.
    exe=Path(os.environ['SystemRoot'])/'System32'/'shutdown.exe'
    args={'s':'/s','r':'/r'}
    subprocess.run([str(exe),args[op],'/t','0'],check=True,timeout=5,
                   creationflags=NO_WINDOW,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def legacy():
    conn=http.client.HTTPConnection('127.0.0.1',8085,timeout=2)
    try:
        conn.request('GET','/data.json',headers={'Connection':'close'})
        r=conn.getresponse()
        if r.status!=200:raise ValueError('sensor endpoint')
        raw=r.read(3_000_001)
        if len(raw)>3_000_000:raise ValueError('sensor payload')
        return select_sensors(json.loads(raw))
    finally:conn.close()

def poll(state,stop):
    while not stop.is_set():
        with state.lock:folder=state.folder
        if folder:
            try:values,msg=read_local(folder)
            except Exception:values,msg=NONE,'Не удалось прочитать CSV. Проверьте папку LHM.'
        else:
            try:values=legacy()
            except Exception:values=NONE
            msg='Датчики  ·  127.0.0.1' if values!=NONE else 'Включите Log Sensors и выберите папку LHM.'
        with state.lock:
            if folder==state.folder:
                state.sample(values)
                state.sensor_msg=msg
        stop.wait(2 if folder else 4)

def cli(*args):
    res=subprocess.run([str(TAILSCALE),*args],capture_output=True,timeout=8,creationflags=NO_WINDOW,stdin=subprocess.DEVNULL)
    if res.returncode:
        raise RuntimeError('Проверьте вход и подключение Tailscale.')
    return json.loads(res.stdout or b'{}')

def occupied(config):
    if not isinstance(config,dict):return False
    if str(SITE_PORT) in (config.get('TCP') or {}):return True
    for part in ('Web','AllowFunnel'):
        if any(s.endswith(':'+str(SITE_PORT)) for s in config.get(part) or {}):return True
    return any(occupied(sub) for sub in (config.get('Foreground') or {}).values())

class Tunnel:
    def __init__(self,state):
        self.state=state
        self.proc=None
        self.logs=queue.SimpleQueue()
        self.stopped=threading.Event()
        self.lock=threading.Lock()
        self.public=state.funnel_site
        self.api=None
        self.job=None
    def start(self):
        worker=None
        try:
            if not TAILSCALE.is_file():raise RuntimeError('Установите Tailscale для Windows и войдите в аккаунт.')
            s=cli('status','--json')
            if s.get('BackendState')!='Running':
                raise RuntimeError('Включите Tailscale и войдите в аккаунт.')
            name=(s.get('Self') or {}).get('DNSName','')
            if occupied(cli('serve','status','--json')):
                raise RuntimeError('Порт 8443 занят в Tailscale. Проверьте tailscale serve status.')
            with self.lock:
                if self.stopped.is_set() or self.public!=self.state.funnel_site:return
                self.state.configure(name)
                port=PORT
                command='serve'
                if self.public:
                    self.api=API(self.state)
                    port=self.api.server_address[1]
                    worker=threading.Thread(target=self.api.serve_forever,args=(.1,),daemon=True)
                    worker.start()
                    command='funnel'
                self.proc=subprocess.Popen([str(TAILSCALE),command,f'--https={SITE_PORT}',f'http://127.0.0.1:{port}'],
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                    creationflags=NO_WINDOW,encoding='utf-8',errors='replace')
                if self.public:
                    try:self.job=lifetime_job(self.proc)
                    except Exception:
                        raise RuntimeError('Не удалось связать время работы Funnel с Pulse PC. Подключение остановлено.')
            self.logs.put(('starting','Ожидаю разрешения Funnel…' if self.public else 'Ожидаю HTTPS в Tailscale…'))
            reason='Соединение завершено. Проверьте Tailscale '+('Funnel и права доступа.' if self.public else 'Serve и HTTPS.')
            ready=False
            for line in self.proc.stdout:
                if self.stopped.is_set():break
                line=line.strip()
                url=re.search(r'https://(?:login|admin)\.tailscale\.com/[a-zA-Z0-9._?=&/%+:~-]+',line)
                if url:self.logs.put(('url',url[0]))
                if self.public and any(x in line.lower() for x in ('denied','administrator','not permitted','permission')):
                    reason='Tailscale не дал доступ к Funnel. Проверьте разрешение Funnel и права Windows.'
                if self.public and 'available within your tailnet' in line.lower():
                    raise RuntimeError('Tailscale запустил только частный доступ. Проверьте разрешение Funnel.')
                site=line.strip().split()[0].rstrip('/').lower() if line else ''
                if not ready and (site==self.state.site.lower() or (not self.public and 'available within your tailnet' in line.lower())):
                    with self.lock:
                        if self.stopped.is_set():return
                        if self.api:self.api.armed.set()
                    ready=True
                    self.logs.put(('ready',self.state.site))
            self.proc.wait()
            if not self.stopped.is_set():self.logs.put(('failed',reason))
        except (RuntimeError,ValueError) as err:
            self.logs.put(('failed',str(err)))
        except Exception:
            self.logs.put(('failed','Tailscale не ответил. Обновите клиент и повторите.'))
        finally:
            with self.lock:self._end()
            if self.api:
                if worker and worker.is_alive():self.api.shutdown()
                self.api.server_close()
    def _end(self):
        if self.api:self.api.armed.clear()
        if self.proc and self.proc.poll() is None:
            try:self.proc.terminate()
            except OSError:pass
        if self.job:
            self.job.Close()
            self.job=None
    def stop(self):
        self.stopped.set()
        with self.lock:self._end()

