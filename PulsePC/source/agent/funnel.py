"""A bounded API-only loopback target for an explicitly enabled HTTPS Funnel.
No pairing routes, templates, file-serving code, redirects or diagnostics here.
"""
import hmac
import socket
import socketserver
import threading
import time
import h11

MAX_WIRE=16384
TIMEOUT=4

def dispatch(server,conn):
    protocol=h11.Connection(h11.SERVER,max_incomplete_event_size=MAX_WIRE)
    deadline=time.monotonic()+TIMEOUT
    total=0
    body=bytearray()
    method=None
    state=server.state
    while True:
        event=protocol.next_event()
        if event is h11.NEED_DATA:
            left=deadline-time.monotonic()
            if left<=0 or total>=MAX_WIRE:return 400,b''
            conn.settimeout(left)
            data=conn.recv(min(4096,MAX_WIRE-total))
            if not data:return 400,b''
            total+=len(data)
            protocol.receive_data(data)
        elif isinstance(event,h11.Request):
            if event.target not in (b'/p',b'/v') or event.method not in (b'GET',b'POST'):return 404,b''
            v2=event.target==b'/v'
            keys=[v for k,v in event.headers if k==b'x-pulse-key']
            if len(keys)!=1 or not hmac.compare_digest(keys[0],state.header.encode('ascii')):
                return 401,b''
            method=event.method.decode('ascii')
            expected=(65 if v2 else 57) if method=='POST' else 0
            headers=dict(event.headers)
            if v2 and method=='POST' and headers.get(b'content-length')==b'35':expected=35
            if b'transfer-encoding' in headers or b'expect' in headers:return 400,b''
            if headers.get(b'content-length',b'0')!=str(expected).encode('ascii'):return 400,b''
        elif isinstance(event,h11.Data):
            body.extend(event.data)
            if len(body)>expected:return 400,b''
        elif isinstance(event,h11.EndOfMessage):
            if not method or len(body)!=expected or event.headers:return 400,b''
            with state.lock:
                if (not server.armed.is_set() or not server.site or state.closed
                        or server.site!=state.funnel_site or server.site!=state.site):
                    return 404,b''
                return state.request(method,keys[0].decode('ascii'),bytes(body),v2)
        else:return 400,b''

class APIHandler(socketserver.BaseRequestHandler):
    def handle(self):
        try:
            code,body=dispatch(self.server,self.request)
        except (h11.ProtocolError,ValueError,OSError):
            code,body=400,b''
        if code!=200:body=b''
        header=(f'HTTP/1.1 {code} Response\r\nContent-Length: {len(body)}\r\n'
                'Cache-Control: no-store\r\nContent-Type: text/plain; charset=utf-8\r\n'
                'X-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n')
        self.request.settimeout(1)
        self.request.sendall(header.encode('ascii')+body)

class API(socketserver.ThreadingMixIn,socketserver.TCPServer):
    daemon_threads=True
    allow_reuse_address=False
    request_queue_size=16
    def __init__(self,state):
        self.state=state
        self.site=state.funnel_site
        if not self.site or self.site!=state.site:raise ValueError('Funnel не подтверждён для этого ПК.')
        self.armed=threading.Event()
        self.slots=threading.BoundedSemaphore(12)
        super().__init__(('127.0.0.1',0),APIHandler)
    def server_bind(self):
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()
    def process_request(self,request,address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        try:super().process_request(request,address)
        except Exception:
            self.slots.release()
            raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.slots.release()
    def handle_error(self,*_):pass

def lifetime_job(proc):
    """Tie the foreground Funnel CLI to this GUI's lifetime, even on abnormal exit."""
    import win32job,win32api,win32con,uuid
    job=win32job.CreateJobObject(None,'PulsePC-'+uuid.uuid4().hex)
    info=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
    info['BasicLimitInformation']['LimitFlags']|=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,info)
    handle=win32api.OpenProcess(win32con.PROCESS_SET_QUOTA|win32con.PROCESS_TERMINATE,False,proc.pid)
    try:win32job.AssignProcessToJobObject(job,handle)
    finally:handle.Close()
    return job

