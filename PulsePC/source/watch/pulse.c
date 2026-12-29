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
    int (*load)(byte*,u32);
    int (*save)(const byte*,u32);
    void *reserved[3];
    int (*submit)(const byte*,u32);
    void (*own_back)(_Bool);
} Api;
_Static_assert(sizeof(Event)==8 && sizeof(Api)==72,"WP2 ABI");
__attribute__((used)) const u16 WP2_ABI_MINOR=1;
static const Api *api;
static const volatile struct { byte marker[16], reserved[32], url[120]; }
    config = {"PULSEPC_CFG_001", {0}, {0}};
#include "monocypher.h"
void __aeabi_memcpy(void *dst,const void *src,u32 size){
    byte *d=dst;const byte *s=src;while(size--)*d++=*s++;
}
void __aeabi_memcpy4(void *d,const void *s,u32 n){__aeabi_memcpy(d,s,n);}
void __aeabi_memclr4(void *dst,u32 n){byte *d=dst;while(n--)*d++=0;}

enum {BLACK=0,WHITE=0xFFFF, FAINT=0xAD75, TILE=0x10A3, DARK=0x2145,
      MINT=0xCFE8, BLUE=0x761F, RED=0xFB2B, ORANGE=0xFE28, DIM=0x528A};
enum {DOWN=1,UP=2,CROWN=3,BACK=4,PAUSE=5,RESUME=6,MOVE=12};
enum {WAIT,PHONE,PERMIT,DENIED,NETWORK,HEADER,FORMAT,KEY,STALE,REJECT,ACCESS,INPUT,STORAGE,BIND,OK};
static int temp[3],status,seconds,display_sec;
static byte mode,pending,challenge[12],request,what,selected;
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

enum { HOME,MENU,PERF,APPS,MEDIA,WIN };
static byte page,flags,total,shown,want,slot,code_len,code[16],session[15],rid[24];
static byte chosen_slot,pressed,confirm_app;
static int metrics[7],press_x,press_y;
static char labels[3][33],confirm_name[33];
static u32 serial,pressed_at,feedback;
static _Bool editing,fresh,connected,handshake,has_key;
typedef struct {u32 magic,boot;byte key[32];} Record;
static Record record;
static const char HEX[]="0123456789ABCDEF";
static const byte hello_ad[]="PulsePC3",call_ad[]="WatchPC3";
static void reset_selection(void){
    holding=selected=progress=pressed=confirm_app=0;dirty=1;
}
static void navigate(int p){
    reset_selection();page=p;feedback=0;want=shown;
}
static void fail(int why,u32 now){
    reset_selection();status=why;waiting=0;what=0;connected=0;due=now+4500;
}
static int abs_i(int i){return i<0?-i:i;}
static int limit(int a,int v){return a>v?v:a< -v?-v:a;}


#include "panels.h"
#define MAGIC 0x33505045u
static void be(byte *p,u32 n){for(int i=0;i<4;i++)p[i]=(byte)(n>>(24-8*i));}
static void send_request(byte action,u32 now){
    byte args[180],b[128],plain[16];
    int n=0;
    while(n<119&&config.url[n])n++;
    if(n<15||n>118){fail(FORMAT,now);return;}
    b[0]='R';b[1]='1';b[2]='Q';b[3]=++request;
    waiting=1;header=0;what=action;sent=now;
    handshake=!connected;
    if(handshake){
        b[4]=0x40;
        for(int i=0;i<n;i++)b[i+5]=config.url[i];
        if(api->send(b,5+n)!=0)fail(PHONE,now);
        return;
    }
    if(++serial==0){fail(STORAGE,now);has_key=0;return;}
    args[0]=1;args[1]=(byte)n;
    for(int i=0;i<n;i++)args[2+i]=config.url[i];
    byte *data=args+2+n;
    rid[0]='W';
    for(int i=0;i<15;i++)rid[1+i]=session[i];
    be(rid+16,record.boot);be(rid+20,serial);
    for(int i=0;i<24;i++)data[i]=rid[i];
    plain[0]=action?action:'v';plain[1]=want;plain[2]=action=='o'?slot:0;plain[3]=0;
    for(int i=0;i<12;i++)plain[4+i]=action?challenge[i]:0;
    crypto_aead_lock(data+24,data+40,record.key,rid,call_ad,8,plain,16);
    crypto_wipe(plain,16);
    b[4]=0x41;
    int size=n+58;
    b[6]=(size+120)/121;
    for(int p=0;p<b[6];p++){
        int len=size-p*121;if(len>121)len=121;
        b[5]=p;
        for(int i=0;i<len;i++)b[7+i]=args[p*121+i];
        if(api->send(b,len+7)!=0){fail(PHONE,now);return;}
    }
    if(action)dirty=1;
}
static void decode_name(char *out,const byte *p){
    for(int i=0;i<16&&p[i];i++){
        if(p[i]>=192){
            int c=p[i]+848;
            *out++=(char)(192|(c>>6));*out++=(char)(128|(c&63));
        }else *out++=(char)(p[i]>=32&&p[i]<=126?p[i]:'?');
    }
    *out=0;
}
static void receive(const byte *b,int n,u32 now){
    if(n<3||b[0]!='R'||b[1]!='1')return;
    if(b[2]=='C'&&n==3){if(!waiting)due=now;return;}
    if(!waiting||n<7||b[2]!='A'||b[3]!=request)return;
    if(b[4]){fail(b[4]==4?PERMIT:b[4]==2?DENIED:NETWORK,now);return;}
    if(!b[5]&&n==11){
        int http=b[7]+256*b[8];
        if(http!=200){fail(http==401?HEADER:http==403?KEY:http==428?BIND:http==409?STALE:http==404?FORMAT:NETWORK,now);return;}
        if(b[6]!=2||b[9]!=120||b[10]){fail(FORMAT,now);return;}
        header=1;return;
    }
    if(!header||b[5]!=1||b[6]!=2||n!=127){fail(FORMAT,now);return;}
    const byte *wire=b+7;
    byte d[80];
    if(wire[0]!=(handshake?'H':'S')||crypto_aead_unlock(d,wire+104,record.key,wire,
             handshake?hello_ad:rid,handshake?8:24,wire+24,80)!=0){
        fail(KEY,now);return;
    }
    if(handshake){
        if(fresh){
            if(record.boot==0xffffffffu){fail(STORAGE,now);has_key=0;return;}
            record.magic=MAGIC;record.boot++;
            if(api->save((const byte*)&record,sizeof(record))!=0){fail(STORAGE,now);has_key=0;return;}
            fresh=0;
        }
        for(int i=0;i<15;i++)session[i]=wire[1+i];
        connected=1;waiting=0;due=now;what=0;return;
    }
    if(d[0]!=3||d[1]>7||d[2]>1||(d[3]!='-'&&d[3]!='r'&&d[3]!='s')||d[4]>30||
       d[28]>24||d[29]>=8||d[29]*3>=((int)d[28]+(d[28]==0))||d[79]){
        fail(FORMAT,now);return;
    }
    if(d[78]){
        fail(d[78]==2?STALE:d[78]==3?ACCESS:d[78]==4?INPUT:REJECT,now);
        due=now+1800;return;
    }
    // Keep the new challenge on every reply. Avoid a full screen redraw for unchanged readings.
    _Bool redraw=status!=OK||what||mode!=d[2]||flags!=d[1]||
        pending!='-'||d[3]!='-'||page==APPS;
    if(d[3]!='-'&&page!=HOME)navigate(HOME);
    if(mode!=d[2]||pending!=d[3]||what||flags!=d[1])reset_selection();
    mode=d[2];pending=d[3];flags=d[1];display_sec=seconds=d[4];
    for(int i=0;i<3;i++){
        int v=d[5+i]>125?-1:d[5+i];
        if(page==HOME&&v!=temp[i])redraw=1;
        temp[i]=v;
    }
    for(int i=0;i<6;i++){
        int v=d[8+i]>100?-1:d[8+i];
        if((page==PERF||(page==MEDIA&&i==5))&&v!=metrics[i])redraw=1;
        metrics[i]=v;
    }
    int fps=d[14]*256+d[15];if(fps==65535)fps=-1;
    if(page==PERF&&fps!=metrics[6])redraw=1;
    metrics[6]=fps;
    for(int i=0;i<12;i++)challenge[i]=d[16+i];
    total=d[28];shown=want=d[29];
    for(int i=0;i<3;i++)decode_name(labels[i],d+30+16*i);
    if(what&&(page==WIN||page==APPS))feedback=now;
    waiting=what=0;updated=now;status=OK;dirty|=redraw;
    due=now+(pending!='-'?1700:page==HOME||page==MENU?5000:page==MEDIA?1500:2500);
}
#include "gestures.h"
__attribute__((section(".entry"),used)) int _start(const Api *a){
    if(a->abi!=1||a->minor<1||a->w!=466||a->h!=466)return -2;
    api=a;if(a->minor>=3)a->own_back(1);
    due=a->now();request=(byte)due;dirty=1;
    int size=api->load((byte*)&record,sizeof(record));
    if(size==(int)sizeof(record)&&record.magic==MAGIC){fresh=has_key=1;}
    else{record.boot=0;begin_code();}
    for(;;){
        u32 now=a->now();
        if(!paused){
            byte b[128];int n;
            while((n=a->recv(b,128))>0)receive(b,n,now);
            if(feedback&&now-feedback>1600){feedback=0;dirty=1;}
            if(pressed&&page==WIN&&press_x>=239&&press_y>=280)dirty=1;
            if(pressed&&now-pressed_at>7000){reset_selection();}
            if(waiting&&now-sent>=8500)fail(PHONE,now);
            if(holding){
                u32 elapsed=now-hold_start;
                if(elapsed>=5000)reset_selection();
                else {int p=elapsed>=1500?230:(int)(elapsed*230/1500);if(progress!=p){dirty=1;progress=p;}}
            }
            if(selected&&!holding&&now-chosen>=8500)reset_selection();
            if(confirm_app&&now-updated>=5500){reset_selection();due=now;}
            if(status==OK&&pending!='-'){
                int left=seconds-(int)((now-updated)/1000);
                if(left<0)left=0;
                if(left!=display_sec){display_sec=left;dirty=1;}
            }
            if(has_key&&!editing&&!waiting&&!holding&&!selected&&!pressed&&!confirm_app&&(int)(now-due)>=0)send_request(0,now);
            if(dirty)draw();
        }else{
            byte drop[128];while(a->recv(drop,128)>0){}
        }
        Event e;
        if(!a->event(&e,paused?~0u:waiting?30:(holding||pressed)?50:200))continue;
        if(e.kind==BACK){
            if(a->minor<3||page==HOME||editing){crypto_wipe(&record,sizeof(record));crypto_wipe(code,sizeof(code));return 0;}
            if(confirm_app)reset_selection();else navigate(page==MENU?HOME:MENU);continue;
        }
        if(e.kind==PAUSE){
            paused=1;waiting=0;reset_selection();
            if(editing)begin_code();
            continue;
        }
        if(e.kind==RESUME){paused=0;fail(WAIT,a->now());due=a->now();continue;}
        if(!paused)touch(e,a->now());
    }
}


// ARM EABI helpers for the freestanding toolchain.
typedef unsigned long long wide;
wide __aeabi_llsl(wide x,u32 n){
    u32 a=x,b=x>>32;
    if(!n)return x;
    if(n>=32)return n<64?(wide)(a<<(n-32))<<32:0;
    return (wide)((b<<n)|(a>>(32-n)))<<32|(a<<n);
}
wide __aeabi_llsr(wide x,u32 n){
    u32 a=x,b=x>>32;
    if(!n)return x;
    if(n>=32)return n<64?b>>(n-32):0;
    return (wide)(b>>n)<<32|((a>>n)|(b<<(32-n)));
}
