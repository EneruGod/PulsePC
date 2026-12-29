"""Pulse PC • Windows 10/11 UI. Optional current-user startup and automatic reconnect."""
import os,sys,threading,queue,secrets,webbrowser,time,ctypes
from pathlib import Path
import tkinter as tk
import channel,programs,dataclasses
from tkinter import simpledialog,messagebox,filedialog,ttk
import capture
from core import State,keys
from controls import MEDIA,DESKTOP,APPS,execute
from performance import monitor
from server import Local
from windows import Tunnel,power,poll
from sensor_log import load_folder,save_folder,NONE
from startup import Startup,Reconnect,ARG
from qrencoder import QRCode,QRErrorCorrectLevel
BG='#101114';CARD='#1c1e23';ACC='#c5f863';BLUE='#79dcff';WARN='#ffb574';RED='#ff8781'
FG='#f5f6f7';DIM='#afb2bd';QUIET='#30333a'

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
        self.netready=False;self.tunnel=None;self.popup=None;self.tick_id=None;self.alerted=False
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
        self.launch_mode=programs.desktop_mode()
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
        # Pulse PC desktop
        root.title('Pulse PC 2.0   ·   CMF Watch Pro 2')
        root.configure(bg=BG);root.protocol('WM_DELETE_WINDOW',self.close)
        scale=max(1,root.winfo_fpixels('1i')/96)
        w=min(round(830*scale),root.winfo_screenwidth()-36)
        h=min(round(665*scale),root.winfo_screenheight()-round(102*scale))
        root.geometry(f'{w}x{h}');root.minsize(min(w,round(680*scale)),min(h,360))
        def row(parent):
            bar=tk.Frame(parent,bg=parent['bg']);bar.pack(fill='x')
            return bar
        def block(parent,title=None):
            tile=tk.Frame(parent,bg=CARD,padx=18,pady=14);tile.pack(fill='x',pady=(0,12))
            if title:label(tile,title,FG,13,True).pack(anchor='w',pady=(0,5))
            return tile
        def note(parent,text,fg=DIM):
            item=label(parent,text,fg,10,wraplength=int(600*scale),justify='left')
            item.pack(anchor='w',pady=(3,0))
            return item
        def option(parent,title,var,cmd):
            widget=tk.Checkbutton(parent,text=title,variable=var,command=cmd,
                bg=CARD,fg=FG,activebackground=CARD,activeforeground=FG,selectcolor=QUIET,
                disabledforeground='#83858e',highlightthickness=0,font=('Segoe UI',11),pady=3,padx=0)
            widget.pack(anchor='w')
            return widget
        def toggle(parent,title,flag):
            var=tk.BooleanVar(value=False)
            self.toggles[flag]=(option(parent,title,var,lambda:self.change_input(flag)),var)
        top=tk.Frame(root,bg=BG,padx=22,pady=13);top.pack(fill='x')
        logo=tk.Canvas(top,width=42,height=38,bg=BG,highlightthickness=0);logo.pack(side='left')
        logo.create_line(0,20,10,20,16,6,23,32,29,16,33,20,41,20,width=3,fill=ACC,joinstyle='round')
        label(top,'Pulse PC',FG,20,True).pack(side='left',padx=(10,8))
        label(top,'v2.0',DIM,10,True).pack(side='left')
        self.start=button(top,'Подключить',self.connect,True);self.start.pack(side='right')
        self.link=label(top,'',DIM,10,True);self.link.pack(side='right',padx=14)
        tabs=tk.Frame(root,bg=BG,padx=22);tabs.pack(fill='x')
        self.nav={}
        for name in ('Обзор','Программы','Связь','Доступ'):
            b=button(tabs,name,lambda n=name:self.page(n));b.pack(side='left',padx=(0,5))
            self.nav[name]=b
        button(tabs,'Помощь',self.help).pack(side='right')
        status=tk.Frame(root,bg=BG,padx=21,pady=7);status.pack(side='bottom',fill='x')
        self.net=label(status,'Нажмите «Подключить», затем откройте «Связь».',DIM,10,justify='left',wraplength=round(593*scale))
        self.net.pack(side='left',anchor='w')
        self.security=label(status,'',ACC,10,True);self.security.pack(side='right')
        self.allow=button(root,'Открыть настройки Tailscale',self.allow_url)
        holder=tk.Frame(root,bg=BG);holder.pack(fill='both',expand=True,pady=(16,0))
        self.view=view=tk.Canvas(holder,bg=BG,highlightthickness=0,bd=0)
        scroll=tk.Scrollbar(holder,orient='vertical',command=view.yview)
        scroll.pack(side='right',fill='y')
        view.config(yscrollcommand=scroll.set)
        view.pack(side='left',fill='both',expand=True)
        self.body=body=tk.Frame(view,bg=BG,padx=22)
        panel=view.create_window(0,0,anchor='nw',window=body)
        def resize(event=None):
            view.itemconfigure(panel,width=view.winfo_width())
            view.configure(scrollregion=(0,0,view.winfo_width(),max(view.winfo_height(),body.winfo_reqheight())))
        body.bind('<Configure>',resize);view.bind('<Configure>',resize)
        def wheel(e):
            if e.widget.winfo_toplevel()==root and not isinstance(e.widget,tk.Listbox):
                view.yview_scroll(-int(e.delta/120),'units')
        root.bind('<MouseWheel>',wheel)
        self.pages={n:tk.Frame(body,bg=BG) for n in self.nav}
        dash,apps,network,access=self.pages.values()
        self.toggles={}
        self.code_window=None
        strip=row(dash)
        self.tiles=[]
        for i,(tag,c) in enumerate([('CPU    /    ПРОЦЕССОР',ACC),('GPU    /    ВИДЕОКАРТА',BLUE),('SSD    /    ДИСК',WARN)]):
            tile=tk.Frame(strip,bg=CARD,pady=10);tile.grid(row=0,column=i,sticky='nsew',padx=(0,10 if i<2 else 0),pady=(0,12))
            strip.grid_columnconfigure(i,weight=1,uniform='t')
            label(tile,tag,c,10,True).pack()
            v=label(tile,'—',FG,24,True)
            v.pack();self.tiles.append(v)
        health=block(dash)
        line=row(health)
        button(line,'Папка LHM',self.select_folder).pack(side='right')
        label(line,'Датчики',FG,13,True).pack(side='left')
        self.sensors=note(health,'')
        perf=block(dash)
        line=row(perf)
        label(line,'Нагрузка',FG,13,True).pack(side='left')
        button(line,'CSV',self.pick_fps).pack(side='right')
        self.fps_btn=button(line,'FPS · игра',self.game_fps);self.fps_btn.pack(side='right',padx=7)
        self.metrics=label(perf,'',BLUE,12,True,wraplength=round(590*scale),justify='left');self.metrics.pack(anchor='w',pady=(7,2))
        self.perf_note=note(perf,'')
        self.control_note=note(dash,'')
        lib=block(apps)
        line=row(lib)
        self.count=label(line,'',FG,14,True);self.count.pack(side='left')
        self.add=button(line,'+   Добавить .exe',self.add_program,True);self.add.pack(side='right')
        note(lib,'На часах откройте Пульт → Запуск. На каждой странице по три программы.')
        area=row(lib)
        self.listbox=lb=tk.Listbox(area,exportselection=False,height=6,activestyle='none',bg=BG,fg=FG,
            highlightthickness=0,relief='flat',bd=8,font=('Segoe UI',12),selectbackground=ACC,selectforeground=BG)
        sy=tk.Scrollbar(area,orient='vertical',command=lb.yview)
        lb.configure(yscrollcommand=sy.set);lb.pack(side='left',fill='both',expand=True,pady=(10,4));sy.pack(side='right',fill='y',pady=(10,4))
        lb.bind('<<ListboxSelect>>',self.selection)
        self.path_label=note(lib,'')
        line=row(lib);line.configure(pady=7)
        self.editbuttons=[]
        for caption,action in [('Вверх',-1),('Вниз',1),('Имя',0),('Убрать',None)]:
            b=button(line,caption,lambda a=action:self.edit_program(a));b.pack(side='left',padx=(0,7))
            self.editbuttons.append(b)
        self.try_program=button(line,'Открыть на ПК',self.open_selected,True)
        self.try_program.pack(side='right')
        toggle(lib,'Разрешить запуск программ с часов',APPS)
        self.app_note=note(lib,'')
        self.show_programs(0)
        net=block(network,'01    /    Телефон и часы')
        line=row(net)
        self.setup=button(line,'QR-код для часов',self.pair)
        self.save=button(line,'Сохранить .wp2app',self.export)
        for b in (self.setup,self.save):b.config(state='disabled');b.pack(side='left',padx=(0,8))
        note(net,'Установите файл через FMC Companion. На телефоне задайте заголовок X-Pulse-Key из окна QR-кода.')
        e2e=block(network,'02    /    Сквозное шифрование')
        self.code_button=button(e2e,'Создать код',self.new_code,True);self.code_button.pack(anchor='w')
        self.code_note=note(e2e,'')
        route=block(network,'03    /    Маршрут')
        self.mode_box=option(route,'Без Tailscale на телефоне · Funnel',self.public,self.change_mode)
        self.mode_note=note(route,'');self.mode_text()
        powerpanel=block(access,'Питание')
        self.live=tk.BooleanVar(value=False)
        self.box=option(powerpanel,'Разрешить выключение и перезапуск',self.live,self.change)
        line=row(powerpanel)
        self.abort=button(line,'Отменить таймер',state.cancel,True);self.abort.pack(side='right')
        self.note=label(line,'',WARN,10,wraplength=round(383*scale),justify='left');self.note.pack(side='left')
        controls=block(access,'Управление с часов')
        toggle(controls,'Звук, воспроизведение и треки',MEDIA)
        toggle(controls,'Окна, рабочие столы, снимок экрана и блокировка',DESKTOP)
        note(controls,'Эти действия работают сразу, даже при проверке питания. Разрешение на запуск приложений находится в разделе «Программы».')
        auto=block(access,'После входа в Windows')
        self.auto_box=option(auto,'Обновить автозапуск до 2.0' if self.legacy else 'Запускать свёрнутым и подключаться',self.autostart,self.change_auto)
        self.keep_box=option(auto,'Запомнить разрешение на управление питанием',self.keep,self.change_keep)
        self.auto_note=note(auto,'')
        self.page('Обзор')
        self.refresh()
        root.update_idletasks()
    def page(self,tab):
        for name,frame in self.pages.items():
            b=self.nav[name]
            if name==tab:
                b.configure(bg=QUIET,fg=ACC)
                frame.pack(fill='x')
            else:
                b.configure(bg=BG,fg=DIM)
                frame.pack_forget()
        self.view.yview_moveto(0)
    def selection(self,event=None):
        idx=self.listbox.curselection()
        i=idx[0] if idx else -1
        items=self.s.programs
        self.path_label.configure(text=items[i].path if 0<=i<len(items) else 'Выберите доверенную программу на локальном диске.')
        for b,ok in zip(self.editbuttons,(i>0,0<=i<len(items)-1,i>=0,i>=0)):
            b.configure(state='normal' if ok else 'disabled')
        self.try_program.configure(state='normal' if 0<=i<len(items) and self.launch_mode!=programs.ELEVATED else 'disabled')
    def open_selected(self):
        indexes=self.listbox.curselection()
        if not indexes or self.s.pending!='-':return
        app=self.s.programs[indexes[0]]
        if not messagebox.askyesno('Открыть на этом ПК?',
            f'{app.name}\n{app.path}\n\nЭто настоящий запуск. Приложение получит права текущего сеанса. Если Windows запросит подтверждение, проверьте издателя и путь.',
            parent=self.root,default='no'):return
        if app not in self.s.programs or self.s.pending!='-':return
        try:
            programs.open_here(app)
            msg='Запуск с ПК · '+app.name
            failed=False
        except (OSError,ValueError,RuntimeError) as err:
            msg=app.name+' · '+programs.launch_error(err)
            failed=True
        with self.s.lock:
            self.s.app_message=msg;self.s.app_failed=failed
    def choose_session_apps(self,items):
        """Only explicit local selections can grant access on a full administrator desktop."""
        dlg=tk.Toplevel(self.root,bg=CARD)
        dlg.title('Программы на этот сеанс');dlg.transient(self.root)
        dlg.resizable(True,False)
        panel=tk.Frame(dlg,bg=CARD,padx=18,pady=14);panel.pack(fill='both',expand=True)
        label(panel,'Что можно запускать с часов?',FG,15,True).pack(anchor='w')
        width=min(int(self.root.winfo_fpixels('1i')/96*560),self.root.winfo_screenwidth()-100)
        warning='Контроль учётных записей (UAC) отключён. Выбранные программы получат права администратора без запроса Windows. Отметьте только доверенные файлы.'
        if self.s.funnel_site:warning+=' Включён публичный режим Funnel.'
        label(panel,warning,WARN,10,wraplength=width,justify='left').pack(anchor='w',pady=(6,10))
        area=tk.Frame(panel,bg=BG);area.pack(fill='x')
        boxes=tk.Listbox(area,selectmode=tk.MULTIPLE,exportselection=False,height=min(7,len(items)),
            bg=BG,fg=FG,highlightthickness=0,relief='flat',bd=6,font=('Segoe UI',11),
            selectbackground=ACC,selectforeground=BG,activestyle='none',width=38)
        sy=tk.Scrollbar(area,orient='vertical',command=boxes.yview)
        sx=tk.Scrollbar(area,orient='horizontal',command=boxes.xview)
        boxes.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        sy.pack(side='right',fill='y');sx.pack(side='bottom',fill='x');boxes.pack(fill='x',expand=True)
        for app in items:boxes.insert('end',f'  {app.name}    ·    {app.path}')
        label(panel,'Нажимайте на строки для выбора. Разрешение снимается при блокировке, переподключении и изменении списка.',DIM,10,wraplength=width,justify='left').pack(anchor='w',pady=(9,12))
        result=[]
        def finish():
            result.extend(items[i] for i in boxes.curselection())
            dlg.destroy()
        line=tk.Frame(panel,bg=CARD);line.pack(fill='x')
        button(line,'Отмена',dlg.destroy).pack(side='left')
        accept=button(line,'Разрешить выбранные',finish,True)
        accept.pack(side='right');accept.config(state='disabled')
        boxes.bind('<<ListboxSelect>>',lambda _:accept.config(state='normal' if boxes.curselection() else 'disabled'))
        dlg.bind('<Escape>',lambda _:dlg.destroy())
        dlg.grab_set();boxes.focus_set()
        self.root.wait_window(dlg)
        return tuple(result)
    def show_programs(self,idx):
        lb=self.listbox
        lb.delete(0,tk.END)
        items=self.s.programs
        for n,p in enumerate(items):lb.insert(tk.END,f'  {n+1:02}      {p.name}')
        if items:
            idx=max(0,min(idx,len(items)-1))
            lb.selection_set(idx);lb.see(idx)
        self.count.config(text=f'В списке    /    {len(items)} из {programs.LIMIT}')
        self.add.config(state='normal' if len(items)<programs.LIMIT else 'disabled')
        self.selection()
    def save_list(self,items,idx):
        programs.validate(items)
        if self.startup:programs.store(self.startup.home/'programs.dpapi',items)
        self.s.set_programs(items)
        self.show_programs(idx)
    def ask_name(self,name):
        return simpledialog.askstring('Pulse PC','Имя на часах, до 16 знаков',initialvalue=name,parent=self.root)
    def add_program(self):
        path=filedialog.askopenfilename(parent=self.root,title='Выберите программу',filetypes=[('Приложение Windows','*.exe')])
        if not path:return
        name=self.ask_name(programs.suggested(path))
        if name is None:return
        try:
            item=programs.inspect_program(path,name)
            self.save_list((*self.s.programs,item),len(self.s.programs))
        except Exception as e:messagebox.showerror('Программы',str(e),parent=self.root)
    def edit_program(self,action):
        sel=self.listbox.curselection()
        if not sel:return
        i=sel[0];items=list(self.s.programs)
        if action is None:del items[i]
        elif not action:
            name=self.ask_name(items[i].name)
            if name is None:return
            items[i]=dataclasses.replace(items[i],name=name.strip())
        else:
            j=i+action
            if j<0 or j>=len(items):return
            items[i],items[j]=items[j],items[i];i=j
        try:self.save_list(items,i)
        except Exception as e:messagebox.showerror('Программы',str(e),parent=self.root)
    def new_code(self):
        if self.code_window is not None and self.code_window.winfo_exists():
            self.code_window.lift();return
        if self.s.channel_key and not messagebox.askyesno('Заменить ключ часов?',
            'Старый ключ сразу перестанет работать. Все разрешения сбросятся. Для повторной привязки введите новый код на часах.',default='no',parent=self.root):return
        secret=secrets.token_bytes(16)
        key=channel.derive(secret)
        try:
            with self.s.lock:
                if self.s.pending!='-' or self.s.closed:raise ValueError('Сначала отмените таймер.')
                if self.startup:
                    self.startup.forget()
                    channel.save_key(self.startup.home/'e2e.dpapi',key)
                self.s.change_key(key)
                self.restore_once=False;self.keep.set(False)
        except Exception as e:
            messagebox.showerror('Привязка',str(e),parent=self.root);return
        self.close_pair()
        win=self.code_window=tk.Toplevel(self.root,bg=CARD,padx=24,pady=22)
        win.title('Код часов');win.transient(self.root);win.resizable(False,False)
        label(win,'Введите код прямо на часах',FG,16,True).pack(anchor='w')
        label(win,'Слева направо, начиная с верхней строки',DIM,11).pack(anchor='w',pady=(2,16))
        text=secret.hex().upper()
        for start in (0,16):
            line='  '.join(text[i:i+4] for i in range(start,start+16,4))
            tk.Label(win,text=line,bg=BG,fg=ACC,font=('Consolas',20,'bold'),padx=16,pady=7).pack(fill='x')
        label(win,'Не вводите код на телефоне. Не делайте снимок экрана.',WARN,10).pack(pady=(15,3))
        label(win,'Окно закроется через 5 минут. Если потеряете код, создайте новый.',DIM,10).pack()
        button(win,'Закрыть',win.destroy).pack(fill='x',pady=(15,0))
        win.after(300000,win.destroy)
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
        label(body,'Выберите запущенную игру',FG,15,True).pack(anchor='w')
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
        if flag==APPS:
            self.launch_mode=programs.desktop_mode()
            if self.launch_mode!=programs.STANDARD:
                self.toggles[flag][1].set(False)
                if self.launch_mode!=programs.FULL_DESKTOP or not self.netready:return
                original=self.s.programs
                selected=self.choose_session_apps(original)
                if selected and self.netready and programs.interactive():
                    with self.s.lock:
                        if self.s.pending=='-' and original==self.s.programs and self.s.channel_key and not self.s.closed:
                            self.s.approve_session(selected)
                            self.toggles[flag][1].set(True)
                return
        msg={MEDIA:'Управление громкостью, воспроизведением и треками.',
             DESKTOP:'Переключение окон и рабочих столов, снимок экрана и блокировка ПК.',
             APPS:'Запуск приложений из списка на ПК, включая те, которые вы добавите позже. Добавляйте только доверенные программы.'}[flag]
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
            prompt=('Funnel сделает адрес '+str(self.s.site)+' (путь /e) доступным из интернета. '
                    'Данные и команды зашифрованы между ПК и часами. На телефоне остаётся заголовок доступа. '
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
                'После входа в Windows Pulse PC запустится свёрнутым и подключится в выбранном режиме. Если включён Funnel, адрес станет доступен из интернета. Программа сохранит копию в %LOCALAPPDATA%\\PulsePC\\app-2.0-stable и создаст ярлык в вашей папке автозагрузки.\n\nВ Libre Hardware Monitor включите Options → Run On Windows Startup и Log Sensors.',parent=self.root):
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
            '4. Откройте «Связь» и создайте код. Введите его прямо на часах. После привязки для другого VPN на телефоне можно включить Funnel.\n\n'
            '5. Задайте список .exe в «Программах» и разрешите запуск. В разделе «Доступ» настройте остальные разрешения и автозапуск. Проверьте питание в тестовом режиме.',parent=self.root)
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
                self.url=text;self.allow.pack(side='bottom',pady=(2,0),before=self.view.master)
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
        messagebox.showinfo('Файл готов','Файл содержит адрес вашего ПК. Ключ шифрования задаётся отдельно. Не публикуйте его. Передайте на телефон через USB. Заголовок X-Pulse-Key доступен по кнопке «Ключ FMC» или «QR-код для часов».',parent=self.root)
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
            configured=s.channel_key is not None
            self.security.config(text='E2E   /   ключ задан' if configured else 'E2E   /   нужен код',fg=ACC if configured else WARN)
            self.code_button.config(text='Заменить код' if configured else 'Создать код',state='disabled' if active else 'normal')
            self.code_note.config(text=(('Ключ сохранён. Если часы уже подключены, новый код не нужен.' if configured else 'Создайте код и введите его прямо на часах. Телефону он не нужен.') if self.startup else 'Временный сеанс. Код и список программ не сохранятся после выхода.'))
            msg=s.app_message
            color=RED if s.app_failed else DIM
            if self.launch_mode==programs.ELEVATED:
                msg='Pulse PC запущен с повышенными правами. Закройте его и откройте обычным способом.'
                color=WARN
            elif not msg:
                if not configured:msg='Создайте код в разделе «Связь».'
                elif not self.netready:msg='Для запуска с часов нажмите «Подключить».'
                elif s.approved is not None:
                    msg=f'На часах доступно {len(s.approved)} из {len(s.programs)}. Для смены выбора снимите и верните галочку.'
                    color=ACC
                elif self.launch_mode==programs.FULL_DESKTOP:
                    msg='UAC отключён. Включите запуск и отметьте доверенные программы на этот сеанс.'
                    color=WARN
                elif s.access()&APPS:msg='Выберите на часах программу и подтвердите запуск.'
                else:msg='Добавляйте только доверенные программы. После обновления файла добавьте его заново.'
            self.app_note.config(text=msg,fg=color)
            notes=[]
            for flag,(item,var) in self.toggles.items():
                allowed=bool(s.access()&flag)
                can_enable=flag!=APPS or (s.programs and self.launch_mode!=programs.ELEVATED)
                item.configure(state='normal' if allowed or (self.netready and configured and not active and can_enable) else 'disabled')
                var.set(allowed)
                if allowed:
                    notes.append({MEDIA:'Медиа',DESKTOP:'Windows',APPS:'Программы'}[flag])
            self.control_note.config(text='  ·  '.join(notes+([s.last_action] if s.last_action else [])) if notes else
                'Настройте управление в разделах «Программы» и «Доступ».',fg=WARN if notes else DIM)
            self.fps_status(fps)
            if active and not self.alerted:
                self.root.deiconify()
                self.page('Доступ')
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
            self.box.config(state='disabled' if active or not configured else 'normal')
            self.mode_box.config(state='normal' if not active and (s.funnel_site or (self.netready and self.startup)) else 'disabled')
            self.live.set(s.live)
            self.auto_box.config(state='normal' if self.startup and not active else 'disabled')
            can_keep=self.keep.get() or (self.autostart.get() and self.netready)
            self.keep_box.config(state='normal' if self.startup and configured and can_keep and not active else 'disabled')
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
        with programs.external_process():
            if getattr(sys,'frozen',False):
                dll_dir=ctypes.create_unicode_buffer(32768)
                if ctypes.windll.kernel32.GetDllDirectoryW(len(dll_dir),dll_dir):
                    raise RuntimeError('External DLL search path')
        capture.self_test()
        import psutil
        from pycaw.pycaw import AudioUtilities
        if not psutil.virtual_memory().total or not hasattr(AudioUtilities,'GetSpeakers'):
            raise RuntimeError('Performance dependencies')
        s=State(secrets.token_bytes(32),'TEST-ONLY')
        s.configure('demo.test.ts.net')
        s.change_key(channel.derive(secrets.token_bytes(16)))
        with tempfile.TemporaryDirectory() as td:
            local=Path(td)
            # Use a private test shortcut. Never touch the actual startup folder in self-test.
            setup=Startup(local/'Local',local/'TestShortcuts')
            exe=Path(sys.executable) if getattr(sys,'frozen',False) else local/'PulsePC.exe'
            if not getattr(sys,'frozen',False):exe.write_bytes(b'MZ-test-only')
            setup.install(exe)
            import win32crypt
            if not hasattr(win32crypt,'CryptProtectData'):raise RuntimeError('DPAPI')
            setup.remember(s)
            app=App(root,s,setup)
            if s.live or not app.autostart.get():raise RuntimeError('Startup state')
            app.network_ready(s.site)
            app.pair();app.popup.withdraw()
            if not (len(s.package)>30000 and len(s.request('GET',s.header,b'')[1])==120 and s.live and app.keep.get()):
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
            request=io.BytesIO(b'GET /e HTTP/1.1\r\nHost: test.host\r\nX-Pulse-Key: TEST-ONLY\r\n\r\n')
            result,body=dispatch(endpoint,SimpleNamespace(recv=request.read,settimeout=lambda _:None))
            if result!=200 or len(body)!=120:raise RuntimeError('Funnel API')
            if not body.startswith(b'H'):raise RuntimeError('Missing hello')
            nonce=b'W'+body[1:16]+bytes(7)+b'1'
            query=nonce+channel.encrypt(b'v'+bytes(15),channel.REQUEST,nonce,s.channel_key)
            code,reply=s.request('POST',s.header,query)
            if code!=200 or channel.decrypt(reply[24:],nonce,reply[:24],s.channel_key)[0]!=3:
                raise RuntimeError('Encrypted status')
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
        if startup:
            try:
                key=channel.load_key(startup.home/'e2e.dpapi')
                if key:s.change_key(key)
                s.set_programs(programs.load(startup.home/'programs.dpapi'))
            except Exception:
                messagebox.showerror('Pulse PC','Не удалось прочитать ключ или список программ из %LOCALAPPDATA%\\PulsePC. Проверьте профиль Windows и восстановите файлы .dpapi из резервной копии. Связь остановлена.')
                return
        server=Local(s)
    except OSError:
        messagebox.showerror('Pulse PC','Порт 17452 занят. Проверьте, не запущена ли ещё одна копия Pulse PC.');return
    s.executor=execute
    s.launcher=programs.start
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

