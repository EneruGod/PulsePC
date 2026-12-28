"""Pulse PC • Windows 10/11 UI. Optional current-user startup and automatic reconnect."""
import os,sys,threading,queue,secrets,webbrowser,time,ctypes
from pathlib import Path
import tkinter as tk
from tkinter import messagebox,filedialog,ttk
import capture
from core import State,keys
from controls import MEDIA,DESKTOP,execute
from performance import monitor
from server import Local
from windows import Tunnel,power,poll
from sensor_log import load_folder,save_folder,NONE
from startup import Startup,Reconnect,ARG
from qrencoder import QRCode,QRErrorCorrectLevel
BG='#0b131b';CARD='#132330';ACC='#64e7c2';BLUE='#89cafa';WARN='#ffbf73';RED='#ff8891'
FG='#f1f8fe';DIM='#a4b9c9';QUIET='#243b4d'

def label(frame,text,fg=FG,size=11,bold=False,**kw):
    return tk.Label(frame,text=text,fg=fg,bg=frame['bg'],font=('Segoe UI',size,'bold' if bold else 'normal'),**kw)
def button(frame,text,cmd,primary=False):
    return tk.Button(frame,text=text,command=cmd,fg=BG if primary else FG,
        bg=ACC if primary else QUIET,activebackground=BLUE,activeforeground=BG,
        disabledforeground='#6c8495',relief='flat',bd=0,padx=15,pady=8,highlightthickness=0,
        font=('Segoe UI',11,'bold'),cursor='hand2')
def qr_matrix(url):
    qr=QRCode(None,QRErrorCorrectLevel.M)
    qr.addData(url);qr.make()
    return qr.modules

class App:
    def __init__(self,root,state,startup=None):
        self.root=root;self.s=state;self.stop=threading.Event()
        self.netready=False;self.tunnel=None;self.popup=None;self.netready=False;self.tick_id=None;self.alerted=False
        self.startup=startup
        self.retry=Reconnect()
        self.deadline=None
        self.started=time.monotonic()
        self.last_site=None
        self.autostart=tk.BooleanVar(value=False)
        self.keep=tk.BooleanVar(value=False)
        self.start_error=''
        self.legacy=False
        self.capture=None
        self.fps_info=''
        self.last_game=None
        try:
            if startup:
                self.autostart.set(startup.enabled())
                self.legacy=not self.autostart.get() and startup.owned()
                state.funnel_site=startup.funnel_site(state)
        except Exception:
            self.start_error='Не удалось прочитать ярлык автозапуска.'
            self.startup=None
        self.restore_once=self.autostart.get()
        self.public=tk.BooleanVar(value=bool(state.funnel_site))
        state.folder=load_folder() if '--self-test' not in sys.argv else None
        state.sensor_msg='Проверяю датчики…'
        root.title('Pulse PC 2.0 beta 4   ·   CMF Watch Pro 2')
        root.configure(bg=BG);root.resizable(False,False)
        root.protocol('WM_DELETE_WINDOW',self.close)
        # A second line of network status or a large Windows font can make the
        # last two settings unreachable on a laptop. Only scroll when necessary.
        self.view=view=tk.Canvas(root,bg=BG,highlightthickness=0,bd=0,width=535,height=420)
        scroll=tk.Scrollbar(root,orient='vertical',command=view.yview)
        view.config(yscrollcommand=scroll.set)
        view.pack(side='left',fill='both',expand=True)
        body=tk.Frame(view,bg=BG,padx=22,pady=12)
        panel=view.create_window(0,0,anchor='nw',window=body)
        usable=max(300,root.winfo_screenheight()-round(root.winfo_fpixels('1i')))
        def resize(event=None):
            w=max(535,body.winfo_reqwidth())
            h=body.winfo_reqheight()
            view.itemconfigure(panel,width=w)
            view.config(width=w,height=min(h,usable),scrollregion=(0,0,w,h))
            if h>usable:
                if not scroll.winfo_manager():scroll.pack(side='right',fill='y')
            elif scroll.winfo_manager():
                scroll.pack_forget()
                view.yview_moveto(0)
        def wheel(event):
            if event.delta and scroll.winfo_manager():
                view.yview_scroll(-1 if event.delta>0 else 1,'units')
        root.bind('<MouseWheel>',wheel)
        body.bind('<Configure>',resize)
        head=tk.Frame(body,bg=BG);head.pack(fill='x')
        label(head,'PULSE PC   2.0 β4',ACC,20,True).pack(side='left')
        self.link=label(head,'Ожидание часов',DIM,10,True);self.link.pack(side='right')
        row=tk.Frame(body,bg=BG);row.pack(fill='x',pady=(8,3))
        self.tiles=[]
        for i,(tag,c) in enumerate([('CPU',ACC),('GPU',BLUE),('ДИСК',WARN)]):
            tile=tk.Frame(row,bg=CARD,pady=6);tile.grid(row=0,column=i,sticky='nsew',padx=(0,8 if i<2 else 0))
            row.grid_columnconfigure(i,weight=1,uniform='t')
            label(tile,tag,c,10,True).pack()
            v=label(tile,'—',FG,24,True)
            v.pack();self.tiles.append(v)
        self.metrics=label(body,'',FG,10,True,wraplength=505,justify='left')
        self.metrics.pack(anchor='w',pady=(3,1))
        sensor_bar=tk.Frame(body,bg=BG)
        sensor_bar.pack(fill='x',pady=(3,10))
        button(sensor_bar,'Папка LHM',self.select_folder).pack(side='right')
        self.sensors=label(sensor_bar,'',DIM,10,wraplength=345,justify='left')
        self.sensors.pack(side='left',anchor='w')
        form=tk.Frame(body,bg=CARD,padx=16,pady=12);form.pack(fill='x')
        label(form,'01    Подключение Android',FG,12,True).pack(anchor='w')
        self.mode_box=tk.Checkbutton(form,text='Без Tailscale на телефоне · Funnel',variable=self.public,command=self.change_mode,
            bg=CARD,fg=FG,activebackground=CARD,activeforeground=FG,selectcolor=QUIET,highlightthickness=0,
            disabledforeground='#7891a1',font=('Segoe UI',11),pady=2,padx=0)
        self.mode_box.pack(anchor='w')
        self.mode_note=label(form,'',DIM,10,anchor='w',justify='left',wraplength=485)
        self.mode_note.pack(anchor='w')
        self.mode_text()
        self.net=label(form,'Войдите в Tailscale на ПК и телефоне.',DIM,10,anchor='w',justify='left',wraplength=485)
        self.net.pack(anchor='w',pady=(4,9))
        r=tk.Frame(form,bg=CARD);r.pack(fill='x')
        self.start=button(r,'Подключить',self.connect,True);self.start.pack(side='left')
        self.setup=button(r,'QR-код для часов',self.pair)
        self.setup.pack(side='left',padx=8);self.setup.config(state='disabled')
        self.save=button(r,'Файл',self.export)
        self.save.pack(side='right');self.save.config(state='disabled')
        self.allow=button(form,'Открыть настройки Tailscale',self.allow_url)
        form=tk.Frame(body,bg=CARD,padx=16,pady=12);form.pack(fill='x',pady=(10,0))
        label(form,'02    Управление питанием',FG,12,True).pack(anchor='w')
        self.live=tk.BooleanVar(value=False)
        self.box=tk.Checkbutton(form,text='Разрешить выключение и перезапуск',variable=self.live,command=self.change,
            bg=CARD,fg=FG,activebackground=CARD,activeforeground=FG,selectcolor=QUIET,highlightthickness=0,
            font=('Segoe UI',11),pady=6,padx=0)
        self.box.pack(anchor='w')
        self.note=label(form,'',WARN,10,anchor='w',justify='left');self.note.pack(anchor='w')
        self.abort=button(form,'Отменить таймер',state.cancel,True)
        self.abort.pack(fill='x',pady=(10,0))
        form=tk.Frame(body,bg=CARD,padx=16,pady=9);form.pack(fill='x',pady=(10,0))
        label(form,'03    После входа в Windows',FG,12,True).pack(anchor='w')
        def option(title,var,cmd):
            widget=tk.Checkbutton(form,text=title,variable=var,command=cmd,
                bg=CARD,fg=FG,activebackground=CARD,activeforeground=FG,selectcolor=QUIET,
                disabledforeground='#7891a1',highlightthickness=0,font=('Segoe UI',11),pady=2,padx=0)
            widget.pack(anchor='w')
            return widget
        self.auto_box=option('Запускать свёрнутым и подключаться',self.autostart,self.change_auto)
        if self.legacy:self.auto_box.config(text='Обновить автозапуск до 2.0 beta 4')
        self.keep_box=option('Запомнить разрешение на управление питанием',self.keep,self.change_keep)
        self.auto_note=label(form,'',DIM,10,wraplength=460,justify='left')
        self.auto_note.pack(anchor='w')
        extra=tk.Frame(body,bg=CARD,padx=16,pady=10)
        extra.pack(fill='x',pady=(10,0),before=self.box.master)
        top=tk.Frame(extra,bg=CARD);top.pack(fill='x')
        label(top,'Пульт с часов',ACC,12,True).pack(side='left')
        button(top,'CSV',self.pick_fps).pack(side='right')
        self.fps_btn=button(top,'FPS · игра',self.game_fps)
        self.fps_btn.pack(side='right',padx=6)
        self.toggles={}
        for flag,caption in [(MEDIA,'Мультимедиа'),(DESKTOP,'Тачпад и команды Windows')]:
            var=tk.BooleanVar(value=False)
            box=tk.Checkbutton(extra,text=caption,variable=var,command=lambda f=flag:self.change_input(f),
                bg=CARD,fg=FG,activebackground=CARD,activeforeground=FG,selectcolor=QUIET,highlightthickness=0,
                disabledforeground='#7891a1',font=('Segoe UI',11),pady=2,padx=0)
            box.pack(anchor='w');self.toggles[flag]=(box,var)
        self.control_note=label(extra,'',DIM,10,wraplength=456,justify='left')
        self.control_note.pack(anchor='w')
        self.perf_note=label(extra,'',DIM,10,wraplength=458,justify='left')
        self.perf_note.pack(anchor='w')
        bottom=tk.Frame(body,bg=BG);bottom.pack(fill='x',pady=(12,0))
        label(bottom,'Закрытие окна останавливает связь до запуска.',DIM,10).pack(side='left')
        helpbtn=label(bottom,'Инструкция',BLUE,10,True,cursor='hand2');helpbtn.pack(side='right')
        helpbtn.bind('<Button-1>',lambda e:self.help())
        self.refresh()
        root.update_idletasks()
        resize()
        root.update_idletasks()
    def reset_fps(self):
        with self.s.lock:
            self.s.frames=None
            if self.capture:
                self.capture.close()
                self.capture=None
            self.s.fps_path=None;self.s.fps_note=''
            self.s.performance=(*self.s.performance[:-1],None)
        self.fps_info=''
    def game_fps(self):
        if self.capture or self.s.fps_path:
            self.reset_fps()
            return
        games=capture.windows()
        if not games:
            messagebox.showinfo('FPS','Запустите саму игру и дождитесь её окна. Одного лаунчера HoYoPlay недостаточно.',parent=self.root)
            return
        dlg=tk.Toplevel(self.root,bg=CARD)
        dlg.title('FPS · выбор игры');dlg.transient(self.root);dlg.resizable(False,False)
        body=tk.Frame(dlg,bg=CARD,padx=22,pady=20);body.pack()
        label(body,'Выбери запущенную игру',FG,15,True).pack(anchor='w')
        names=[f'{g[0]}   ·   PID {g[1]}' for g in games]
        game=ttk.Combobox(body,values=names,state='readonly',width=43,font=('Segoe UI',11))
        game.pack(anchor='w',fill='x',pady=12)
        if self.last_game in games:game.current(games.index(self.last_game))
        elif games[0][0].lower() in capture.HONKAI or len(games)==1:game.current(0)
        label(body,'Для Honkai: Star Rail выберите StarRail.exe. Встроенный счётчик PulseFrames читает события DirectX до закрытия игры или нажатия «Стоп FPS». Журнал не создаётся.',DIM,10,wraplength=403,justify='left').pack(anchor='w')
        elevated=tk.BooleanVar(value=False)
        tk.Checkbutton(body,text='Запросить права Windows для PulseFrames',variable=elevated,bg=CARD,fg=FG,activebackground=CARD,activeforeground=FG,selectcolor=QUIET,font=('Segoe UI',10)).pack(anchor='w',pady=(12,3))
        label(body,'Попробуйте обычный запуск. При ошибке 5 Windows может потребовать отдельное подтверждение для чтения событий. Оставьте основной Pulse PC с обычными правами.',WARN,10,wraplength=400,justify='left').pack(anchor='w')
        def start():
            idx=game.current()
            if idx<0:
                messagebox.showinfo('FPS','Выберите игру из списка.',parent=dlg);return
            self.last_game=games[idx]
            use_admin=elevated.get()
            dlg.destroy()
            if use_admin and not messagebox.askyesno('Подтверждение Windows','Разрешить отдельному счётчику PulseFrames.exe доступ к трассировке событий DirectX? Программа без цифровой подписи. Подтверждайте только для доверенной сборки. Основной Pulse PC останется с обычными правами.',parent=self.root,default='no'):return
            try:job=capture.Capture(self.last_game,use_admin)
            except Exception as exc:
                self.fps_info='FPS · запуск отменён или недоступен.'
                messagebox.showwarning('FPS',str(exc),parent=self.root);return
            self.capture=job;self.fps_info=''
            with self.s.lock:
                self.s.frames=job
                self.s.fps_note='Запускаю PulseFrames…'
        row=tk.Frame(body,bg=CARD);row.pack(fill='x',pady=(15,0))
        button(row,'Отмена',dlg.destroy).pack(side='left')
        button(row,'Начать',start,True).pack(side='right')
        dlg.grab_set();game.focus_set()
    def fps_status(self,rate):
        job=self.capture
        if job:
            code=job.result()
            if code is not None:
                self.reset_fps()
                self.fps_info=('FPS · ' if not code else f'PulseFrames · код {code}. ')+capture.explanation(code)
        running=bool(self.capture or self.s.fps_path)
        self.fps_btn.config(text='Стоп FPS' if running else 'FPS · игра')
        if running:
            name=self.capture.name if self.capture else 'CSV'
            note=self.s.fps_note or ('идёт измерение' if rate is not None else 'ожидаю кадры игры')
            self.perf_note.config(text=f'FPS · {name} · {note}',fg=ACC if rate is not None else WARN)
        else:self.perf_note.config(text=self.fps_info or 'Для FPS выберите игру или журнал PresentMon.',fg=WARN if self.fps_info else DIM)
    def pick_fps(self):
        if self.capture:
            messagebox.showinfo('FPS','Сначала нажмите «Стоп FPS».',parent=self.root);return
        if self.s.fps_path and messagebox.askyesno('FPS','Отключить выбранный журнал PresentMon?',parent=self.root):
            self.reset_fps();return
        p=filedialog.askopenfilename(parent=self.root,title='Выберите обновляемый CSV PresentMon для одной игры',filetypes=[('PresentMon CSV','*.csv')])
        if not p:return
        if p.startswith(('\\\\','//')) or Path(p).suffix.lower()!='.csv':
            messagebox.showwarning('FPS','Нужен локальный файл CSV.',parent=self.root);return
        self.reset_fps()
        self.s.fps_path=Path(p)
    def change_input(self,flag):
        on=self.toggles[flag][1].get()
        if not on:
            self.s.enable(flag,False);return
        msg=('Управление громкостью, воспроизведением и треками.' if flag==MEDIA else
             'Перемещение мыши, клики, прокрутка, переключение окон, снимок экрана и блокировка ПК. Клики могут менять или удалять данные.')
        if self.s.funnel_site:msg+=' Активен публичный режим Funnel.'
        msg+='\n\nЭти команды выполняются сразу, даже в тестовом режиме питания. Доступ без таймера, до отключения, блокировки ПК или переподключения агента. Разрешить управление с привязанных часов?'
        if self.netready and messagebox.askyesno('Включить без таймера?',msg,default='no',parent=self.root):
            if self.netready and self.s.pending=='-':self.s.enable(flag,True)
        self.toggles[flag][1].set(bool(self.s.access()&flag))
    def mode_text(self):
        if self.s.funnel_site:
            self.mode_note.config(text='Публичный HTTPS · доступ по ключам. Можно включить свой VPN.',fg=WARN)
        else:
            self.mode_note.config(text='Частная сеть · для смены режима сначала нажмите «Подключить».',fg=DIM)
    def change_mode(self):
        public=self.public.get()
        old=bool(self.s.funnel_site)
        if public==old:return
        if public and not self.netready:
            self.public.set(old);return
        if public:
            prompt=('Funnel сделает адрес '+str(self.s.site)+' (пути /p и /v) доступным из интернета. '
                    'Температуры защищены ключом телефона, команды дополнительно требуют подписи часов. '
                    'Ссылка привязки и файл часов останутся закрыты.\n\n'
                    'При первом запуске Tailscale может запросить изменение политики сети. '
                    'После подтверждения в браузере разрешение Funnel может получить вся сеть. '
                    'Закрытие Pulse PC остановит публикацию, но оставит политику Tailscale.\n\n'
                    'Выбор сохранится для этого адреса, в том числе при автозапуске. '
                    'Управление питанием будет сброшено до тестового режима.\n\nВключить Funnel?')
            if not messagebox.askyesno('Включить доступ из интернета?',prompt,default='no',parent=self.root):
                self.public.set(False);return
        try:
            if public and (not self.startup or not self.netready):raise ValueError('Нужны постоянные ключи и подключение на ПК.')
            if self.startup:self.startup.set_funnel(self.s,public)
            else:self.s.switch(None)
        except Exception as exc:
            self.public.set(old)
            messagebox.showerror('Настройка подключения',str(exc),parent=self.root)
            return
        self.restore_once=False
        self.keep.set(False);self.live.set(False)
        self.mode_text()
        self.close_pair()
        if self.tunnel:self.tunnel.stop()
        self.tunnel=None
        self.netready=False;self.deadline=None
        self.setup.config(state='disabled');self.save.config(state='disabled')
        self.start.config(state='disabled',text='Подключить')
        self.allow.pack_forget()
        self.net.config(text='Переключаю режим подключения…',fg=DIM)
        self.retry.ready()
        self.retry.due=time.monotonic()+1.2
    def change_auto(self):
        on=self.autostart.get()
        if not self.startup:
            self.autostart.set(False);return
        if on:
            if not messagebox.askokcancel('Автозапуск Pulse PC',
                ('Ярлык предыдущей версии Pulse PC будет заменён. Разрешение на питание потребуется сохранить заново.\n\n' if self.legacy else '')+
                'После входа в Windows Pulse PC запустится свёрнутым и подключится в выбранном режиме. Если включён Funnel, адрес станет доступен из интернета. Программа сохранит копию в %LOCALAPPDATA%\\PulsePC\\app-2.0-beta4 и создаст ярлык в вашей папке автозагрузки.\n\nВ Libre Hardware Monitor включите Options → Run On Windows Startup и Log Sensors.',parent=self.root):
                self.autostart.set(False);return
        elif self.keep.get() and not messagebox.askokcancel('Отключить автозапуск?',
            'Запомненное разрешение на команды питания тоже будет снято.',parent=self.root):
            self.autostart.set(True);return
        try:
            if on:self.startup.install(sys.executable)
            else:self.startup.disable()
            self.legacy=False
            self.auto_box.config(text='Запускать свёрнутым и подключаться')
            self.restore_once=False
            self.start_error=''
            if not on:
                self.retry.ready()
                if self.keep.get():self.s.set_live(False)
                self.keep.set(False)
            elif not self.netready and self.deadline is None and not self.allow.winfo_manager():
                self.connect()
        except Exception as exc:
            self.autostart.set(not on)
            messagebox.showerror('Автозапуск','Не удалось изменить ярлык. '+str(exc),parent=self.root)
    def change_keep(self):
        on=self.keep.get()
        self.restore_once=False
        if on and not messagebox.askyesno('Сохранить разрешение?',
                ('Включён публичный режим Funnel.\n\n' if self.s.funnel_site else '')+
                'При каждом запуске Pulse PC после подключения к этому адресу Tailscale ваши часы смогут выключать и перезапускать ПК. Подтверждение на часах и 30 секунд на отмену сохраняются.\n\nРазрешить сейчас и при следующих запусках?',parent=self.root):
            self.keep.set(False);return
        try:
            if on:
                if not self.netready or not self.autostart.get():raise ValueError('Сначала подключитесь и включите автозапуск.')
                self.startup.remember(self.s)
                self.s.set_live(True)
            else:
                self.startup.forget()
                self.s.set_live(False)
        except Exception as exc:
            self.keep.set(not on)
            messagebox.showerror('Разрешение',str(exc),parent=self.root)
    def select_folder(self):
        chosen=filedialog.askdirectory(parent=self.root,mustexist=True,
            title='Выберите папку с LibreHardwareMonitor.exe и журналом CSV')
        if not chosen:return
        folder=Path(chosen)
        if str(folder).startswith(('\\\\','//')):
            messagebox.showwarning('Выбор папки','Выберите локальную папку на этом компьютере.',parent=self.root)
            return
        if not (folder/'LibreHardwareMonitor.exe').is_file() and not next(folder.glob('LibreHardwareMonitorLog-*.csv'),None):
            messagebox.showwarning('Папка LHM','Здесь нет LibreHardwareMonitor.exe или его журнала CSV. Выберите папку, где лежит программа.',parent=self.root)
            return
        with self.s.lock:
            self.s.folder=folder
            self.s.sensor_msg='Ищу свежий журнал CSV…'
            self.s.sample(NONE)
        try:save_folder(folder)
        except OSError:
            messagebox.showwarning('Папка LHM','При следующем запуске папку придётся выбрать заново.',parent=self.root)
    def help(self):
        guide=(Path(sys.executable).parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[2])/'START.html'
        if guide.is_file() and webbrowser.open(guide.as_uri()):return
        messagebox.showinfo('Как настроить Pulse PC',
            '1. Установите Tailscale на телефон и компьютер. Используйте одну сеть. Нажмите «Подключить». Если потребуется, разрешите Serve и HTTPS в Tailscale.\n\n'
            '2. В Libre Hardware Monitor включите Options → Log Sensors и Logging Interval → 5s. Кнопкой «Папка LHM» выберите папку с LibreHardwareMonitor.exe.\n\n'
            '3. Покажите QR-код и откройте ссылку на телефоне. Скачайте файл часов и следуйте указаниям. В FMC Companion нужен заголовок X-Pulse-Key.\n\n'
            '4. Для другого VPN на телефоне после привязки включите «Без Tailscale на телефоне · Funnel» и подтвердите настройку. Отключите Tailscale на Android. Проверьте температуры в своём VPN.\n\n'
            '5. При обновлении установите новый файл часов через «Файл». На часах откройте «Пульт». Для управления в разделе «Пульт с часов» на ПК дайте нужное разрешение до конца сеанса. Ввод действует сразу, даже при проверке питания.\n\n'
            '6. Проверьте питание в тестовом режиме. В разделе 03 включите автозапуск и при желании сохраните разрешение на питание. В Libre Hardware Monitor включите Options → Run On Windows Startup.',parent=self.root)
    def change(self):
        enable=self.live.get()
        if not enable and self.keep.get():
            self.keep.set(False)
            self.change_keep()
            return
        if enable and not messagebox.askyesno('Включить управление?',
            'Часы смогут выключить или перезапустить этот компьютер после подтверждения на экране часов. На отмену будет 30 секунд. Сохраните работу.\n\nРазрешить до закрытия Pulse PC?',parent=self.root):
            self.live.set(False);return
        self.restore_once=False
        self.s.set_live(enable)
    def connect(self):
        self.s.reset_controls()
        if self.tunnel:self.tunnel.stop()
        self.netready=False
        self.deadline=time.monotonic()+50
        self.retry.due=None
        self.close_pair()
        self.allow.pack_forget();self.start.config(state='disabled')
        self.net.config(text='Проверяю Tailscale…',fg=DIM)
        self.tunnel=Tunnel(self.s)
        threading.Thread(target=self.tunnel.start,daemon=True).start()
    def allow_url(self):
        webbrowser.open(self.url)
    def network_error(self,text):
        self.s.reset_controls()
        self.netready=False;self.deadline=None
        if self.tunnel:self.tunnel.stop()
        if (self.autostart.get() or (self.s.funnel_site and self.retry.failures<3)) and not self.allow.winfo_manager():
            delay=self.retry.failed(time.monotonic())
            text+=f' Повтор через {delay} с.'
        self.net.config(text=text,fg=RED)
        self.start.config(text='Повторить',state='normal')
        self.setup.config(state='disabled');self.save.config(state='disabled')
        self.close_pair()
    def network_ready(self,site):
        self.retry.ready()
        self.deadline=None
        self.allow.pack_forget();self.netready=True
        if self.last_site and self.last_site!=site:
            self.keep.set(False)
            self.s.set_live(False)
            self.s.note='Адрес изменился. Повторите привязку часов.'
        self.last_site=site
        if self.restore_once:
            self.restore_once=False
            if self.startup and self.s.pending=='-' and self.startup.allowed(self.s):
                self.s.set_live(True)
                self.keep.set(True)
        self.net.config(text=site,fg=ACC)
        self.mode_note.config(text='Публичный HTTPS · можно включить свой VPN. Обновление DNS до 10 минут.' if self.s.funnel_site else 'Частная сеть · Tailscale на телефоне нужен для доступа.',fg=WARN if self.s.funnel_site else DIM)
        self.setup.config(state='normal',text='Ключ FMC' if self.s.funnel_site else 'QR-код для часов')
        self.save.config(state='normal')
        self.start.config(text='Подключено',state='disabled')
    def net_events(self):
        now=time.monotonic()
        if self.retry.take(now):self.connect()
        if not self.tunnel:return
        if self.deadline is not None and now>=self.deadline:
            self.network_error('Нет ответа Tailscale.')
            return
        if self.tunnel.stopped.is_set():return
        while True:
            try:kind,text=self.tunnel.logs.get_nowait()
            except queue.Empty:return
            if kind=='url':
                self.deadline=None
                self.url=text;self.allow.pack(anchor='w',pady=(8,0))
                self.net.config(text='Подтвердите Funnel в браузере.' if self.s.funnel_site else 'Включите HTTPS для Tailscale Serve в браузере.',fg=WARN)
                self.root.deiconify()
            elif kind=='ready':
                self.network_ready(text)
            elif kind=='failed':
                self.network_error(text)
                return
            else:self.net.config(text=text,fg=DIM)
    def export(self):
        p=filedialog.asksaveasfilename(parent=self.root,initialfile='pulse-pc.wp2app',defaultextension='.wp2app',
            filetypes=[('Приложение FMC','*.wp2app')])
        if not p:return
        try:Path(p).write_bytes(self.s.package)
        except OSError as err:
            messagebox.showerror('Не удалось сохранить файл',str(err),parent=self.root);return
        messagebox.showinfo('Файл готов','Файл содержит персональный ключ часов. Не публикуйте его. Передайте на телефон через USB. Заголовок X-Pulse-Key доступен по кнопке «Ключ FMC» или «QR-код для часов».',parent=self.root)
    def pair(self):
        self.close_pair()
        offline=bool(self.s.funnel_site)
        if offline:
            link=self.s.header
            self.s.pair_until=self.s.now()+300
        else:link=self.s.pairing()
        p=self.popup=tk.Toplevel(self.root)
        p.title('Привязка часов');p.configure(bg=BG,padx=22,pady=18);p.resizable(False,False)
        p.protocol('WM_DELETE_WINDOW',self.close_pair)
        label(p,'Ключ FMC · только для вас' if offline else 'Откройте камеру Android',FG,15,True).pack()
        label(p,'QR содержит значение X-Pulse-Key. Файл передайте по USB.' if offline else 'Tailscale должен быть включён на телефоне.',DIM,10).pack(pady=(2,12))
        matrix=qr_matrix(link);n=len(matrix);scale=max(3,298//(n+8));side=scale*(n+8)
        canvas=tk.Canvas(p,width=side,height=side,bg='white',highlightthickness=0);canvas.pack()
        for y,row in enumerate(matrix):
            for x,on in enumerate(row):
                if on:canvas.create_rectangle((x+4)*scale,(y+4)*scale,(x+5)*scale,(y+5)*scale,fill='black',outline='')
        self.qrtime=label(p,'Окно закроется через 5 минут' if offline else 'Ссылка действует 5 минут',ACC,11,True);self.qrtime.pack(pady=(10,2))
        label(p,'Не пересылайте QR-код или файл приложения.',WARN,10).pack()
        label(p,'Для ручной настройки нажмите на ключ, чтобы скопировать.',DIM,9).pack(pady=(12,1))
        h=label(p,'X-Pulse-Key    '+self.s.header,BLUE,10,True,cursor='hand2')
        h.pack()
        def copy(_):
            p.clipboard_clear();p.clipboard_append(self.s.header)
            h.config(text='Значение скопировано')
        h.bind('<Button-1>',copy)
        button(p,'Закрыть' if offline else 'Закрыть ссылку',self.close_pair).pack(fill='x',pady=(15,0))
    def close_pair(self):
        with self.s.lock:self.s.pair_path=None
        if self.popup:
            self.popup.destroy();self.popup=None
    def refresh(self):
        self.net_events()
        s=self.s
        with s.lock:
            data=s.readings()
            for item,value in zip(self.tiles,data):
                item.config(text='—' if value is None else f'{value} °C',fg=RED if value and value>=90 else FG)
            self.sensors.config(text=s.sensor_msg,fg=ACC if data!=NONE else DIM)
            seen=s.now()-s.last_seen<15
            self.link.config(text='●  Часы на связи' if seen else 'Ожидание часов',fg=ACC if seen else DIM)
            active=s.pending!='-'
            cpu,gpu,ram,vram,bat,vol,fps=s.metrics()
            def value(v):return '—' if v is None else str(v)+'%'
            self.metrics.config(text=f'CPU {value(cpu)}    GPU {value(gpu)}    RAM {value(ram)}    VRAM {value(vram)}    FPS {fps if fps is not None else "—"}')
            notes=[]
            for flag,(item,var) in self.toggles.items():
                allowed=bool(s.access()&flag)
                item.configure(state='normal' if allowed or (self.netready and not active) else 'disabled')
                var.set(allowed)
                if allowed:
                    notes.append('Звук включён' if flag==MEDIA else 'Ввод включён')
            self.control_note.config(text='  ·  '.join(notes+([s.last_action] if s.last_action else [])) if notes else
                'Без таймера. Отключается при блокировке ПК или снятии галочки.',fg=WARN if notes else DIM)
            self.fps_status(fps)
            if active and not self.alerted:
                self.root.deiconify()
                self.root.lift()
                self.root.bell()
            self.alerted=active
            if active:
                title='Выключение' if s.pending=='s' else 'Перезапуск'
                desc=title+' через '+str(s.remaining())+' с'
                if not s.live:desc='Тест  ·  '+desc
            else:desc=s.note
            self.note.config(text=desc,fg=RED if s.live else WARN)
            self.abort.config(state='normal' if active else 'disabled',bg=ACC if active else QUIET)
            self.box.config(state='disabled' if active else 'normal')
            self.mode_box.config(state='normal' if not active and (s.funnel_site or (self.netready and self.startup)) else 'disabled')
            self.live.set(s.live)
            self.auto_box.config(state='normal' if self.startup and not active else 'disabled')
            can_keep=self.keep.get() or (self.autostart.get() and self.netready)
            self.keep_box.config(state='normal' if self.startup and can_keep and not active else 'disabled')
            hint=self.start_error
            if not hint and not self.startup:hint='Для автозапуска нужны постоянные ключи и PulsePC.exe.'
            if not hint and self.legacy:hint='Сейчас при входе запускается предыдущая версия.'
            if not hint and not self.autostart.get():hint='Можно включить автозапуск в тестовом режиме.'
            if not hint and data==NONE and time.monotonic()-self.started>35:hint='Проверьте запуск LHM и запись журнала датчиков.'
            if not hint:hint='В LHM включите Options → Run On Windows Startup.'
            self.auto_note.config(text=hint)
            if self.popup:
                t=int(s.pair_until-s.now())
                if t<=0:self.close_pair()
                else:self.qrtime.config(text=('Окно' if s.funnel_site else 'Ссылка')+f' закроется через {t//60}:{t%60:02}')
            s.tick(power)
        self.tick_id=self.root.after(200,self.refresh)
    def close(self):
        self.reset_fps()
        self.s.close();self.stop.set()
        if self.tunnel:self.tunnel.stop()
        if self.tick_id:self.root.after_cancel(self.tick_id)
        self.root.destroy()

def main():
    test='--self-test' in sys.argv
    try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:pass
    root=tk.Tk();root.withdraw()
    if test:
        import tempfile
        capture.self_test()
        import psutil
        from pycaw.pycaw import AudioUtilities
        if not psutil.virtual_memory().total or not hasattr(AudioUtilities,'GetSpeakers'):
            raise RuntimeError('Performance dependencies')
        s=State(secrets.token_bytes(32),'TEST-ONLY')
        s.configure('demo.test.ts.net')
        with tempfile.TemporaryDirectory() as td:
            local=Path(td)
            # Use a private test shortcut. Never touch the actual startup folder in self-test.
            setup=Startup(local/'Local',local/'TestShortcuts')
            exe=Path(sys.executable) if getattr(sys,'frozen',False) else local/'PulsePC.exe'
            if not getattr(sys,'frozen',False):exe.write_bytes(b'MZ-test-only')
            setup.install(exe)
            setup.remember(s)
            app=App(root,s,setup)
            if s.live or not app.autostart.get():raise RuntimeError('Startup state')
            app.network_ready(s.site)
            app.pair();app.popup.withdraw()
            if not (len(s.package)>30000 and len(s.status())==71 and s.live and app.keep.get()):
                raise RuntimeError('Restore state')
            app.close_pair()
            setup.set_funnel(s,True)
            if setup.funnel_site(s)!=s.site or s.live or s.pair_path or setup.allowed(s):
                raise RuntimeError('Mode change')
            app.pair();app.popup.withdraw()
            if s.pair_path:raise RuntimeError('Pairing route must be closed')
            from funnel import dispatch
            from types import SimpleNamespace
            import io,win32job,win32api,win32con
            endpoint=SimpleNamespace(state=s,site=s.site,armed=threading.Event())
            endpoint.armed.set()
            request=io.BytesIO(b'GET /p HTTP/1.1\r\nHost: test.host\r\nX-Pulse-Key: TEST-ONLY\r\n\r\n')
            result,body=dispatch(endpoint,SimpleNamespace(recv=request.read,settimeout=lambda _:None))
            if result!=200 or len(body)!=71:raise RuntimeError('Funnel API')
            if len(s.status(True))!=87:raise RuntimeError('P2 record')
            if s.access() or s.executor:raise RuntimeError('Unexpected permissions')
            setup.set_funnel(s,False)
            app.close()
            setup.disable()
            if setup.enabled():raise RuntimeError('Remove test shortcut')
        print('Pulse PC self-test OK')
        return
    startup=None
    try:
        try:
            s=State(*keys(Path(os.environ['LOCALAPPDATA'])/'PulsePC'))
            if getattr(sys,'frozen',False):
                try:startup=Startup()
                except Exception:pass
        except Exception:
            if ARG in sys.argv:
                messagebox.showerror('Pulse PC','Ключи Windows недоступны. Подключение остановлено. Откройте Pulse PC вручную.');return
            if not messagebox.askyesno('Не удалось открыть ключи Windows',
                'Windows не дала доступа к сохранённым ключам. Можно использовать временную пару. Часы придётся привязать заново после закрытия программы.\n\nПродолжить с временными ключами?'):return
            s=State(secrets.token_bytes(32),secrets.token_hex(16))
        server=Local(s)
    except OSError:
        messagebox.showerror('Pulse PC','Порт 17452 занят. Проверьте, не запущена ли ещё одна копия Pulse PC.');return
    s.executor=execute
    app=App(root,s,startup)
    threading.Thread(target=monitor,args=(s,app.stop),daemon=True).start()
    threading.Thread(target=server.serve_forever,daemon=True).start()
    threading.Thread(target=poll,args=(s,app.stop),daemon=True).start()
    if ARG in sys.argv and app.autostart.get():root.iconify()
    else:root.deiconify()
    if app.autostart.get():root.after(300,app.connect)
    try:root.mainloop()
    finally:
        s.close();app.stop.set()
        if app.tunnel:app.tunnel.stop()
        server.shutdown();server.server_close()
if __name__=='__main__':main()

