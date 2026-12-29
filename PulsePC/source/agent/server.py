"""Loopback only. Tailscale Serve handles HTTPS and access to the private network."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac, socket
from core import PORT

PAGE="""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pulse PC</title><style>
body{background:#091217;color:#f5fbff;font:17px/1.5 system-ui;max-width:510px;margin:6vh auto;padding:0 22px}
header{color:#56e6c6;letter-spacing:4px;font-weight:800}h1{font-size:30px;line-height:1.13}
section{background:#12232e;border-radius:20px;padding:18px;margin:18px 0}
a,button{display:block;color:#001c1e;background:#60ebc3;text-decoration:none;padding:14px 0;
font:700 17px system-ui;text-align:center;border:0;border-radius:14px;width:100%;margin:12px 0}
code{overflow-wrap:anywhere;color:#90dafe}small{color:#b4cad3}b{color:#81d5ff}</style>
<header>PULSE PC</header><h1>Подключите часы</h1>
<small>Только для вашего ПК. Ссылка действует 5 минут после создания. Не пересылайте эту страницу и файл.</small>
<section><b>1 · Установите приложение</b>
<a href="PATH/app" download="pulse-pc.wp2app">Скачать для часов</a>
В FMC Companion дождитесь «App Loader найден» на вкладке «Часы». Откройте «Приложения» → «Установлено», выйдите из режима редактирования и нажмите «+». Выберите загруженный файл. Откройте pulse-pc на часах.</section>
<section><b>2 · Разрешите доступ</b><p>На телефоне откройте карточку pulse-pc. Включите доступ к <code>HOSTNAME</code>. В разделе Headers добавьте заголовок с именем <code>X-Pulse-Key</code>.</p>
<small>Значение заголовка</small><br><code id="key">SECRET</code>
<button id="copy">Скопировать значение</button>
Сохраните заголовок без кавычек, пробелов и слова Bearer. На ПК откройте «Связь» и создайте код часов. Введите его прямо на часах. Не передавайте этот код на телефон.</section>
<small>Сначала проверьте таймер в тестовом режиме. После настройки закройте страницу и удалите скачанный файл с телефона.</small>
<script>document.getElementById('copy').onclick=async function(){try{
await navigator.clipboard.writeText(document.getElementById('key').textContent);this.textContent='Скопировано';
}catch(e){this.textContent='Выделите значение вручную'}}</script></html>"""

class Handler(BaseHTTPRequestHandler):
    server_version='Pulse'
    sys_version=''
    def log_message(self,*args):pass
    def setup(self):
        super().setup()
        self.connection.settimeout(4)
    def reply(self,code,content=b'',mime='text/plain; charset=utf-8',app=False):
        self.send_response(code)
        self.send_header('Content-Length',str(len(content)))
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','private, no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Connection','close')
        if app:self.send_header('Content-Disposition','attachment; filename="pulse-pc.wp2app"')
        self.end_headers()
        if content:self.wfile.write(content)
        self.close_connection=True
    def route(self):
        state=self.server.state
        if state.funnel_site:return self.reply(404)
        if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))>1:
            return self.reply(400)
        if self.command=='GET' and self.path.startswith('/setup/'):
            output=None
            with state.lock:
                path=state.pair_path
                if path and state.now()<state.pair_until and not state.closed and not state.funnel_site:
                    if hmac.compare_digest(self.path.encode(),path.encode()):
                        html=PAGE.replace('HOSTNAME',state.site.split('/')[2].split(':')[0]).replace('SECRET',state.header).replace('PATH',path)
                        output=(200,html.encode(),'text/html; charset=utf-8')
                    if hmac.compare_digest(self.path.encode(),(path+'/app').encode()):
                        output=(200,state.package,'application/octet-stream',True)
            if output:return self.reply(*output)
            return self.reply(404)
        if self.path!='/e':return self.reply(404)
        if len(self.headers.get_all('X-Pulse-Key',[]))!=1:return self.reply(401)
        length=self.headers.get('Content-Length','0')
        expected=56 if self.command=='POST' else 0
        if length!=str(expected):return self.reply(400)
        body=self.rfile.read(expected)
        if len(body)!=expected:return self.reply(400)
        with state.lock:
            if state.funnel_site:return self.reply(404)
            code,resp=state.request(self.command,self.headers['X-Pulse-Key'],body)
        self.reply(code,resp,'application/octet-stream')
    do_GET=route
    do_POST=route

class Local(ThreadingHTTPServer):
    allow_reuse_address=False
    def server_bind(self):
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()
    def __init__(self,state):
        self.state=state
        super().__init__(('127.0.0.1',PORT),Handler)
    def handle_error(self,*_):pass

