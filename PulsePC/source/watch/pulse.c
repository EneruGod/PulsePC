// Pulse PC / CMF Watch Pro 2. C ABI of cmf-wp2-app 1.1, Thumb-2, no libc.
typedef unsigned char byte;
typedef unsigned short u16;
typedef signed short i16;
typedef unsigned int u32;
typedef struct {byte kind,pad; i16 x,y,delta;} Event;
typedef struct {
    u16 abi,minor,w,h;
    void (*rect)(i16,i16,u16,u16,u16);
    void (*text)(i16,i16,const char*,u32,u16);
    void (*show)(void);
    _Bool (*event)(Event*,u32);
    int (*motor)(u16,u16);
    u32 (*now)(void);
    void (*exit)(int);
    int (*send)(const byte*,u32);
    int (*recv)(byte*,u32);
    void *reserved[5];
    int (*submit)(const byte*,u32);
    void (*own_back)(_Bool);
} Api;
_Static_assert(sizeof(Event)==8 && sizeof(Api)==72,"WP2 ABI");
__attribute__((used)) const u16 WP2_ABI_MINOR=1;
static const Api *api;
static const volatile struct { byte marker[16], key[32], url[120]; }
    config = {"PULSEPC_CFG_001", {0}, {0}};
#include "auth.h"
void __aeabi_memcpy(void *dst,const void *src,u32 size){
    byte *d=dst;const byte *s=src;while(size--)*d++=*s++;
}
void __aeabi_memcpy4(void *d,const void *s,u32 n){__aeabi_memcpy(d,s,n);}
void __aeabi_memclr4(void *dst,u32 n){byte *d=dst;while(n--)*d++=0;}

enum {BLACK=0,WHITE=0xFFFF, FAINT=0x9D15, TILE=0x10E4, DARK=0x1946,
      MINT=0x4F98, BLUE=0x653F, RED=0xFAEF, ORANGE=0xFDA6, DIM=0x528A};
enum {DOWN=1,UP=2,CROWN=3,BACK=4,PAUSE=5,RESUME=6,MOVE=12};
enum {WAIT,PHONE,PERMIT,DENIED,NETWORK,HEADER,FORMAT,KEY,STALE,REJECT,ACCESS,INPUT,OK};
static int temp[3],status,seconds,display_sec;
static byte mode,pending,nonce[24],request,what,selected;
static _Bool waiting,header,paused,dirty,holding;
static u32 sent,due,hold_start,chosen,updated;
static int progress;
static void box(int x,int y,int w,int h,u16 c){if(w>0 && h>0)api->rect(x,y,w,h,c);}
static void panel(int x,int y,int w,int h,int r,u16 c){
    box(x,y+r,w,h-2*r,c);
    int dx=0;
    for(int i=0;i<r;i++){
        while((dx+1)*(dx+1)+(r-i-1)*(r-i-1)<=r*r)dx++;
        box(x+r-dx,y+i,w-2*r+2*dx,1,c);
        box(x+r-dx,y+h-i-1,w-2*r+2*dx,1,c);
    }
}
static void center(int x,int y,const char*s,u16 color){
    int n=0,cells=0;
    while(s[n]){if(((byte)s[n]&192)!=128)cells++;n++;}
    api->text(x-8*cells,y,s,n,color);
}
// 26 x 48 numeric display with hand-drawn segments.
static void digit(int x,int y,int n,u16 c){
    static const byte seg[]={63,6,91,79,102,109,125,7,127,111,64};
    int m=seg[n];
    if(m&1)box(x+4,y,18,5,c);
    if(m&2)box(x+21,y+4,5,18,c);
    if(m&4)box(x+21,y+26,5,18,c);
    if(m&8)box(x+4,y+43,18,5,c);
    if(m&16)box(x,y+26,5,18,c);
    if(m&32)box(x,y+4,5,18,c);
    if(m&64)box(x+4,y+22,18,5,c);
}
static void number(int x,int y,int n,u16 c){
    if(n>=100){x+=16;digit(x-45,y,1,c);}
    digit(x-14,y,n<0?10:n/10%10,c);
    digit(x+17,y,n<0?10:n%10,c);
}
static void sensor(int x,int index,const char*name,u16 accent){
    int n=status==OK?temp[index]:-1;
    u16 c=n<0?DIM:n>=90?RED:n>=75?ORANGE:accent;
    panel(x-62,124,124,143,18,TILE);
    center(x,143,name,n<0?FAINT:WHITE);
    number(x-18,175,n,n<0?DIM:WHITE);
    if(n>=0){int k=x+(n>=100?45:30);box(k,174,9,9,c);box(k+2,176,5,5,TILE);}
    box(x-41,242,82,5,DARK);
    if(n>=0)box(x-41,242,(n>100?100:n)*82/100,5,c);
}
static void title(const char*line, u16 color){
    center(233,60,"PULSE PC",WHITE);
    center(233,91,line,color);
}
static const char*error_line(void){
    switch(status){
    case WAIT:return "Подключение...";
    case PHONE:return "Откройте FMC";
    case PERMIT:return "Разрешите в FMC";
    case DENIED:return "Доступ закрыт";
    case NETWORK:return "ПК недоступен";
    case HEADER:return "Ключ в FMC";
    case FORMAT:return "Ошибка ответа";
    case KEY:return "Обновите пакет";
    case ACCESS:return "Доступ на ПК";
    case INPUT:return "Ввод недоступен";
    case STALE:return "Запрос устарел";
    default:return "Команда отклонена";
    }
}
#include "panels.h"
static void draw(void){
    dirty=0;
    box(0,0,466,466,BLACK);
    _Bool live=status==OK;
    if(live&&pending=='-'&&!selected&&page!=HOME){
        if(page==MENU)dashboard();
        if(page==CHECK)link_panel();
        if(page==PERF)load_panel();
        if(page==PAD)pad_panel();
        if(page==MEDIA)audio_panel();
        if(page==WIN)windows_panel();
        api->show();return;
    }
    title(live?(mode=='T'?"ТЕСТОВЫЙ РЕЖИМ":"ПК В СЕТИ"):error_line(),live&&mode=='L'?MINT:ORANGE);
    if(live && pending!='-'){
        center(233,157,pending=='s'?"Выключение через":"Перезапуск через",WHITE);
        number(218,198,display_sec,ORANGE);
        center(233,261,"секунд",FAINT);
        panel(81,305,304,70,30,MINT);
        center(233,332,what=='c'&&waiting?"Отмена...":"ОТМЕНИТЬ",BLACK);
        center(233,392,"Таймер на ПК",FAINT);
    }else if(live && selected){
        center(233,148,selected=='s'?"Выключить ПК?":"Перезапустить?",WHITE);
        center(233,190,"Держите 1.5 сек",FAINT);
        u16 c=selected=='s'?RED:BLUE;
        panel(78,232,310,78,32,c);
        center(233,260,holding?"Держите...":"ПОДТВЕРДИТЬ",BLACK);
        box(118,293,progress,5,WHITE);
        panel(108,337,250,59,25,DARK);
        center(233,359,"Отмена",WHITE);
    }else{
        sensor(98,0,"CPU",MINT);sensor(233,1,"GPU",BLUE);sensor(368,2,"DISK",ORANGE);
        if(live){
            _Bool busy=what&&waiting;
            panel(51,292,177,70,28,busy?TILE:0x4804);
            panel(238,292,177,70,28,busy?TILE:0x08EE);
            center(140,319,"Выкл.",busy?DIM:RED);center(326,319,"Рестарт",busy?DIM:BLUE);
            button(128,372,210,48,busy?"Отправка...":"ПУЛЬТ  >",MINT,BLACK);
        }else{
            center(233,300,(status==HEADER)?"Проверьте X-Pulse-Key":
                   (status==NETWORK)?"Проверьте Tailscale":
                   (status==KEY)?"Снова свяжите часы":
                   status==ACCESS?"Разрешите в Pulse PC":
                   status==INPUT?"Проверьте Windows":
                   status==WAIT?"Жду данные ПК":"Телефон рядом с часами",FAINT);
            panel(108,342,250,56,25,DARK);
            center(233,362,"Обновить",WHITE);
        }
    }
    api->show();
}
static void reset_selection(void){holding=0;selected=0;progress=0;dirty=1;}
static void fail(int why,u32 now){
    if(page==CHECK)checks=0;
    discard();reset_selection();probe=0;status=why;waiting=0;what=0;due=now+4000;
}
static void hexword(byte*p,int v){
    const char digits[]="0123456789abcdef";
    for(int i=0;i<4;i++)p[i]=digits[((u16)v>>(12-4*i))&15];
}
static int unhex(const byte*p,int n){
    int value=0;
    for(int i=0;i<n;i++){
        int v=p[i]>='a'&&p[i]<='f'?p[i]-'a'+10:p[i]>='0'&&p[i]<='9'?p[i]-'0':-1;
        if(v<0)return -1;
        value=(value<<4)|v;
    }
    return value;
}
// Relative, absolute and diagnostic requests use the same compact transport.
static void send_motion(int x,int y,u32 now){
    byte args[156],b[128],digest[32];
    int n=0;
    while(n<119&&config.url[n])n++;
    if(n<15||n>118||flights>=2){fail(KEY,now);return;}
    args[0]=1;args[1]=(byte)n;
    for(int i=0;i<n;i++)args[2+i]=config.url[i];
    byte *data=args+2+n;
    data[0]=page==CHECK?'T':(point_mode?'P':'M');
    for(int i=0;i<12;i++)data[1+i]=(byte)unhex(nonce+2*i,2);
    ++move_serial;
    data[13]=(byte)(move_serial>>8);data[14]=(byte)move_serial;
    data[15]=(byte)((u16)x>>8);data[16]=(byte)x;
    data[17]=(byte)((u16)y>>8);data[18]=(byte)y;
    mac(data,19,digest);
    for(int i=0;i<16;i++)data[19+i]=(byte)unhex(digest+2*i,2);
    b[0]='R';b[1]='1';b[2]='Q';b[3]=++request;b[4]=0x41;
    int size=n+37;
    b[6]=(size+120)/121;
    for(int p=0;p<b[6];p++){
        int len=size-p*121;if(len>121)len=121;
        b[5]=p;
        for(int i=0;i<len;i++)b[7+i]=args[p*121+i];
        if(api->send(b,len+7)!=0){fail(PHONE,now);return;}
    }
    flight_ids[flights]=request;flight_times[flights++]=now;
}
static void send_cmd(byte action,int x,int y,u32 now){
    byte b[128],args[192];
    int n=0;
    while(n<119&&config.url[n])n++;
    if(n<15||n>118){fail(KEY,now);return;}
    b[0]='R';b[1]='1';b[2]='Q';b[3]=++request;
    waiting=1;header=0;what=action;sent=now;
    if(!action){
        b[4]=0x40;
        for(int i=0;i<n;i++)b[i+5]=config.url[i];
        if(api->send(b,5+n)!=0)fail(PHONE,now);
        return;
    }
    // FMC http.request, POST. The phone adds its own header. No key on the wire.
    b[4]=0x41;args[0]=1;args[1]=(byte)n;
    for(int i=0;i<n;i++)args[2+i]=config.url[i];
    byte *body=args+n+2;
    body[0]=action;
    for(int i=0;i<24;i++)body[i+1]=nonce[i];
    hexword(body+25,x);hexword(body+29,y);mac(body,33,body+33);
    int size=n+67;
    b[6]=(size+120)/121;
    for(int p=0;p<b[6];p++){
        int len=size-p*121;if(len>121)len=121;
        b[5]=p;
        for(int i=0;i<len;i++)b[7+i]=args[p*121+i];
        if(api->send(b,len+7)!=0){fail(PHONE,now);return;}
    }
    dirty=1;
}
static void send_request(byte action,u32 now){
    // Each sample uses local capabilities, signed PC status and a zero-input POST.
    if(!action&&page==CHECK&&checks<CHECK_DONE&&pending=='-'&&status==OK){
        if(checks%3==2){send_motion(0,0,now);return;}
        if(checks%3==1){send_cmd(0,0,0,now);return;}
        byte b[5]={'R','1','Q',++request,1}; // FMC capabilities, no HTTP
        probe=waiting=1;what=0;sent=now;
        if(api->send(b,5)!=0)fail(PHONE,now);
    }else send_cmd(action,0,0,now);
}
static int decimal(const byte *p,int n){
    int x=0;
    while(n--){if(*p<'0'||*p>'9')return -2;x=x*10+(*p++-'0');}
    return x;
}
static void receive(const byte *b,int n,u32 now){
    if(n<3||b[0]!='R'||b[1]!='1')return;
    if(b[2]=='C'&&n==3){if(!waiting)due=now;return;}
    if(n<7||b[2]!='A')return;
    for(int i=0;i<flights;i++)if(b[3]==flight_ids[i]){
        if(b[4]){fail(b[4]==4?PERMIT:b[4]==2?DENIED:NETWORK,now);return;}
        if(n!=11||b[5]){fail(FORMAT,now);return;}
        int code=b[7]+256*b[8];
        if(code==400&&page==CHECK){navigate(MENU);fail(FORMAT,now);return;}
        if(code==400){legacy_pad=1;fail(STALE,now);due=now;return;}
        if(code!=204||b[6]!=1||b[9]||b[10]){
            fail(code==401?HEADER:code==403?KEY:code==423?ACCESS:code==422?INPUT:code==409?STALE:NETWORK,now);
            return;
        }
        if(page==CHECK){
            if(checks>=CHECK_DONE||checks%3!=2){fail(FORMAT,now);return;}
            pad_times[checks/3]=now-flight_times[i];checks++;
            if(checks==CHECK_DONE)adapt_pad(median3(pad_times));
            flights=0;dirty=1;due=now+(checks==CHECK_DONE?5000:100);return;
        }
        elapsed_ms=now-flight_times[i];
        adapt_pad(elapsed_ms);
        if(i==0&&flights==2){flight_times[0]=flight_times[1];flight_ids[0]=flight_ids[1];}
        flights--;
        if(!finger||now-last_paint>=120){dirty=1;last_paint=now;}
        return;
    }
    if(!waiting||b[3]!=request)return;
    if(probe){
        probe=waiting=0;
        if(page==CHECK&&checks<CHECK_DONE&&checks%3==0){
            if(b[4]||b[5]||b[6]!=1){navigate(MENU);due=now;return;}
            phone_times[checks/3]=now-sent;checks++;dirty=1;
        }
        due=now;return;
    }
    if(b[4]){fail(b[4]==4?PERMIT:b[4]==2?DENIED:b[4]==3?NETWORK:FORMAT,now);return;}
    if(!b[5]&&n==11){
        int http=b[7]+256*b[8];
        if(http!=200){fail(http==401?HEADER:http==403?KEY:http==423?ACCESS:http==422?INPUT:http==409?STALE:http==502||http==503?NETWORK:REJECT,now);return;}
        if(b[6]!=2 || b[9]!=87 || b[10]){fail(FORMAT,now);return;}
        header=1;return;
    }
    if(!header||b[5]!=1||b[6]!=2||n!=94){fail(FORMAT,now);return;}
    const byte *d=b+7;byte tag[32];int diff=0;
    mac(d,55,tag);for(int i=0;i<32;i++)diff|=tag[i]^d[i+55];
    if(diff){fail(KEY,now);return;}
    int s=decimal(d+13,2);
    if(d[0]!='P'||d[1]!='2'||(d[11]!='T'&&d[11]!='L')||
        (d[12]!='-'&&d[12]!='r'&&d[12]!='s')||s<0||s>30){fail(FORMAT,now);return;}
    for(int i=0;i<3;i++){
        int t=decimal(d+2+i*3,3);temp[i]=t<0||t>125?-1:t;
    }
    for(int i=0;i<6;i++){
        int v=unhex(d+39+i*2,2);
        metrics[i]=v>=0&&v<=100?v:-1;
    }
    int fps=unhex(d+51,3),access=unhex(d+54,1);
    if(access<0||access>3){fail(FORMAT,now);return;}
    metrics[6]=fps>=0&&fps<4095?fps:-1;
    if(page==CHECK&&checks<CHECK_DONE&&checks%3==1&&!what){
        total_times[checks/3]=now-sent;checks++;
    }
    if(flags!=(byte)access)discard();
    flags=(byte)access;
    if(what&&page==WIN)feedback=now;
    if(d[12]!='-'&&page!=HOME)navigate(HOME);
    if(mode!=d[11]||pending!=d[12]||what)reset_selection();
    mode=d[11];pending=d[12];seconds=display_sec=s;
    for(int i=0;i<24;i++)nonce[i]=d[15+i];
    waiting=0;what=0;updated=now;move_serial=0;status=OK;dirty=1;
    due=now+(pending!='-'?1800:page==CHECK?(checks<CHECK_DONE?100:5000):page==HOME?5000:page==MEDIA?1200:page==PAD?3700:2000);
}
static _Bool inside(Event e,int x,int y,int w,int h){
    return e.x>=x&&e.y>=y&&e.x<x+w&&e.y<y+h;
}
#include "gestures.h"
static void touch(Event e,u32 now){
    if(status==OK&&page!=HOME&&pending=='-'&&!selected){remote_touch(e,now);return;}
    if(holding){
        if(e.kind==MOVE&&!inside(e,78,232,310,78)){reset_selection();return;}
        if(e.kind==UP){
            byte action=selected;reset_selection();
            if(action && !waiting && now-hold_start>=1500 && now-hold_start<5000
               && status==OK && now-updated<14000)send_request(action,now);
        }
        return;
    }
    if(e.kind!=DOWN||(what&&waiting))return;
    if(status!=OK){if(!waiting&&inside(e,108,342,250,56))due=now;return;}
    if(pending!='-'){
        if(inside(e,81,305,304,70))send_request('c',now);
        return;
    }
    if(selected){
        if(inside(e,78,232,310,78)&&now-chosen>=350){
            if(now-updated>=9000){reset_selection();due=now;return;}
            holding=1;hold_start=now;progress=0;dirty=1;
        }else if(inside(e,108,337,250,59))reset_selection();
        return;
    }
    if(inside(e,128,372,210,48)){navigate(MENU);return;}
    if(inside(e,51,292,177,70))selected='s';
    else if(inside(e,238,292,177,70))selected='r';
    if(selected){chosen=now;dirty=1;}
}
__attribute__((section(".entry"),used)) int _start(const Api *a){
    if(a->abi!=1||a->minor<1||a->w!=466||a->h!=466)return -2;
    api=a;if(a->minor>=3)a->own_back(1);due=a->now();request=(byte)due;dirty=1;
    for(;;){
        u32 now=a->now();
        if(!paused){
            byte b[128];int n;
            while((n=a->recv(b,128))>0)receive(b,n,now);
            if(flights&&now-flight_times[0]>=2600)fail(PHONE,now);
            flush_queue(now);
            if(feedback&&now-feedback>900){feedback=0;dirty=1;}
            if(finger&&page==WIN&&press_x>=239&&press_y>=280)dirty=1;
            if(finger&&now-pressed_at>7000){stop_finger();dirty=1;}
            if(waiting&&now-sent>=8500)fail(PHONE,now);
            if(holding){
                u32 elapsed=now-hold_start;
                if(elapsed>=5000)reset_selection();
                else {int p=elapsed>=1500?230:(int)(elapsed*230/1500);if(progress!=p){dirty=1;progress=p;}}
            }
            if(selected&&!holding&&now-chosen>=8500)reset_selection();
            if(status==OK&&pending!='-'){
                int left=seconds-(int)((now-updated)/1000);
                if(left<0)left=0;
                if(left!=display_sec){display_sec=left;dirty=1;}
            }
            // Give short gestures a chance to finish before starting a status refresh.
            if(!waiting&&!flights&&!holding&&!selected&&(!finger||(page==PAD&&now-updated>=4200))&&(int)(now-due)>=0)send_request(0,now);
            if(dirty)draw();
        }else{
            byte drop[128];while(a->recv(drop,128)>0){}
        }
        Event e;
        _Bool polling=(page==PAD&&(flights||waiting||finger||unsent_x||unsent_y||point_pending))||
                      (page==CHECK&&(flights||waiting));
        if(!a->event(&e,paused?~0u:polling?12:waiting?24:(holding||finger)?50:page==CHECK&&checks<CHECK_DONE?40:200))continue;
        if(e.kind==BACK){
            if(a->minor<3||page==HOME){if(page==PAD)navigate(HOME);return 0;}
            if(page==PAD&&finger&&e.x==1)continue;
            navigate(page==MENU?HOME:MENU);continue;
        }
        if(e.kind==PAUSE){paused=1;waiting=probe=0;discard();reset_selection();continue;}
        if(e.kind==RESUME){paused=0;fail(WAIT,a->now());due=a->now();continue;}
        if(!paused)touch(e,a->now());
    }
}

