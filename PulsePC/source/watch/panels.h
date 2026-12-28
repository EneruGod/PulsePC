// Compact pixel UI. All touch targets stay inside the 466px round display.
enum {HOME,MENU,PERF,PAD,MEDIA,WIN,CHECK};
static byte page,flags;
static int metrics[7],press_x,press_y,last_x,last_y,move_x,move_y,queued_x,queued_y;
static byte queued;
static int unsent_x,unsent_y,flights;
static u32 move_age,last_paint,elapsed_ms,move_serial,flight_times[2];
static byte flight_ids[2];
static _Bool legacy_pad,point_mode,have_point,point_pending,probe;
static int target_x,target_y;
enum {CHECK_DONE=9,SWIPE_ON=480,SWIPE_OFF=300};
static u32 point_at,phone_times[3],total_times[3],pad_times[3],checks;
static _Bool batch_next,batch_gesture,force_swipe;
static _Bool use_swipe(void){return !legacy_pad&&(batch_next||force_swipe);}
static void adapt_pad(u32 ms){
    if(ms>=SWIPE_ON)batch_next=1;
    else if(ms<=SWIPE_OFF)batch_next=0;
}
static u32 pressed_at,last_move,queued_at,feedback;
static _Bool finger,moving,dragging,stream;
static const byte moves_on[5]={32,1,0,0,1},moves_off[5]={32,1,0,0,0};
static int abs_i(int a){return a<0?-a:a;}
static int limit(int a,int v){return a>v?v:a< -v?-v:a;}
static void stop_finger(void){
    finger=0;moving=0;dragging=0;move_x=0;move_y=0;
}
static void discard(void){
    stop_finger();point_pending=0;unsent_x=unsent_y=flights=0;queued=0;queued_x=0;queued_y=0;
}
static void navigate(int p){
    discard();feedback=0;elapsed_ms=0;have_point=0;
    if(p==CHECK)checks=0;
    if(api->minor>=2 && (p==PAD || page==PAD))
        stream=api->submit(p==PAD?moves_on:moves_off,5)==0;
    page=(byte)p;dirty=1;
}
static void button(int x,int y,int w,int h,const char*s,u16 bg,u16 fg){
    panel(x,y,w,h,18,bg);center(x+w/2,y+(h-16)/2,s,fg);
}
static void bottom(void){
    button(128,372,210,48,page==MENU?"К ДАТЧИКАМ":"МЕНЮ",DARK,WHITE);
}
static void tagtext(int x,int y,int value,_Bool pc,u16 color){
    char v[7];int n=0;
    if(value<0){center(x,y,"--",DIM);return;}
    if(value>=1000)v[n++]='0'+value/1000%10;
    if(value>=100)v[n++]='0'+value/100%10;
    if(value>=10)v[n++]='0'+value/10%10;
    v[n++]='0'+value%10;
    if(pc)v[n++]='%';
    v[n]=0;center(x,y,v,color);
}
static void bars(int x,int y,int w,int v,u16 col){
    box(x,y,w,7,DIM);if(v>0)box(x,y,(v>100?100:v)*w/100,7,col);
}
static void menu_tile(int x,int y,int kind,const char *label,u16 color){
    panel(x-83,y,166,107,21,TILE);
    int a=x-23,b=y+24;
    if(kind==PERF){
        for(int i=0;i<4;i++){int h=i==2?22:14+8*i; box(a+13*i,b+36-h,8,h,color);}
    }else if(kind==PAD){
        panel(a-3,b,52,36,6,color);panel(a,b+3,46,30,4,TILE);
        box(a,b+24,46,3,color);box(a+22,b+25,3,10,color);
    }else if(kind==MEDIA){
        box(a+12,b,32,6,color);box(a+12,b+3,5,24,color);box(a+39,b+2,5,21,color);
        panel(a-1,b+22,18,14,7,color);panel(a+26,b+18,18,14,7,color);
    }else{
        for(int i=0;i<4;i++)box(a+3+(i%2)*23,b+(i/2)*20,19,16,color);
    }
    center(x,y+72,label,WHITE);
}
static void dashboard(void){
    center(167,66,"ПУЛЬТ",WHITE);
    button(232,49,121,48,"СВЯЗЬ",DARK,BLUE);
    menu_tile(144,105,PERF,"НАГРУЗКА",MINT);
    menu_tile(322,105,PAD,"ТАЧПАД",BLUE);
    menu_tile(144,224,MEDIA,"МЕДИА",ORANGE);
    menu_tile(322,224,WIN,"WINDOWS",0xCEBF);
    bottom();
}
static void load_panel(void){
    center(233,62,"НАГРУЗКА",MINT);
    if(metrics[6]<0)center(233,83,"FPS включи на ПК",FAINT);
    panel(58,103,350,151,23,TILE);
    for(int i=0;i<3;i++){
        int y=126+i*45;
        u16 c=i==0?MINT:i==1?BLUE:ORANGE;
        center(112,y,i==0?"CPU":i==1?"GPU":"RAM",WHITE);
        bars(151,y+5,150,metrics[i],c);tagtext(352,y,metrics[i],1,c);
    }
    for(int i=0;i<3;i++){
        int x=114+i*119;
        panel(x-55,266,110,80,15,TILE);
        center(x,281,i==0?"VRAM":i==1?"FPS":"АКБ",FAINT);
        tagtext(x,311,metrics[i==0?3:i==1?6:4],i!=1,WHITE);
    }
    bottom();
}
static void audio_panel(void){
    center(233,62,"МЕДИА",ORANGE);
    center(233,96,!(flags&1)?"Включите на ПК":waiting&&what?"Отправка...":"Коронка = звук",flags&1?FAINT:RED);
    panel(69,128,328,62,20,TILE);
    bars(93,155,185,metrics[5],ORANGE);tagtext(338,150,metrics[5],1,WHITE);
    button(48,205,102,71,"<<",DARK,WHITE);
    button(161,205,144,71,"> / II",ORANGE,BLACK);
    button(316,205,102,71,">>",DARK,WHITE);
    button(63,290,92,60,"-",TILE,WHITE);
    button(166,290,134,60,"MUTE",TILE,ORANGE);
    button(311,290,92,60,"+",TILE,WHITE);
    bottom();
}
static void windows_panel(void){
    center(233,60,"WINDOWS",0xCEBF);
    center(233,91,!(flags&2)?"Включите на ПК":waiting&&what?"Отправка...":feedback?"Принято":"Блок. держать 1.5 с",flags&2?FAINT:RED);
    button(64,124,163,66,"Окна",TILE,WHITE);
    button(239,124,163,66,"Стол",TILE,WHITE);
    button(44,202,183,66,"< Стол",DARK,BLUE);
    button(239,202,183,66,"Стол >",DARK,BLUE);
    button(63,280,164,66,"Снимок",TILE,WHITE);
    button(239,280,164,66,"Блок.",0x4804,RED);
    if(finger&&press_x>=239&&press_y>=280&&press_y<346)
        box(262,331,limit((int)(api->now()-pressed_at),1500)*118/1500,4,RED);
    bottom();
}
static u32 median3(const u32*v){
    u32 a=v[0],b=v[1],c=v[2];
    if(a>b){u32 t=a;a=b;b=t;}
    if(c<a)return a;
    return c<b?c:b;
}
static void timing(int y,u32 ms,u16 color){
    char label[]="0000 ms";
    int v=limit(ms,9999);
    for(int i=3;i>=0;i--){label[i]='0'+v%10;v/=10;}
    for(int i=0;i<3&&label[i]=='0';i++)label[i]=' ';
    center(318,y,label,color);
}
static void link_panel(void){
    center(233,63,"СВЯЗЬ",WHITE);
    center(233,94,checks>=CHECK_DONE?"Медиана 3 замеров":"Измеряю...",FAINT);
    panel(52,119,362,139,22,TILE);
    center(150,137,"Телефон",WHITE);
    center(150,181,"До ПК",WHITE);
    center(150,225,"Тачпад",WHITE);
    if(checks>=CHECK_DONE){
        u32 a=median3(phone_times),b=median3(total_times),c=median3(pad_times);
        timing(137,a,a>240?ORANGE:MINT);
        timing(181,b,b>350?ORANGE:MINT);
        timing(225,c,c>=SWIPE_ON?ORANGE:MINT);
        button(80,266,148,45,"АВТО",force_swipe?TILE:BLUE,force_swipe?WHITE:BLACK);
        button(238,266,148,45,"СВАЙП",force_swipe?BLUE:TILE,force_swipe?BLACK:WHITE);
        button(114,319,238,45,"ПОВТОРИТЬ",DARK,BLUE);
    }else{
        box(113,276,240,6,DARK);if(checks)box(113,276,240*checks/CHECK_DONE,6,BLUE);
    }
    bottom();
}
static void pad_panel(void){
    _Bool swipe=finger?batch_gesture:use_swipe();
    button(104,35,131,45,swipe?"СВАЙП":"ТАЧПАД",point_mode?TILE:BLUE,point_mode?FAINT:BLACK);
    button(240,35,122,45,"ЭКРАН",point_mode?MINT:TILE,point_mode?BLACK:WHITE);
    if((flags&2)&&point_mode&&(finger||point_pending||flights)){
        center(233,88,finger?"Отпусти для сдвига":"Отправка...",MINT);
    }else if((flags&2)&&!point_mode&&!dragging&&swipe&&(finger||!elapsed_ms)){
        center(233,87,"Сдвиг при отпускании",BLUE);
    }else if((flags&2)&&!dragging&&(stream||point_mode||swipe)&&elapsed_ms){
        int ms=limit(elapsed_ms,9999);
        char hint[]="RTT 0000 ms";
        for(int i=7;i>=4;i--){hint[i]='0'+ms%10;ms/=10;}
        for(int i=4;i<7&&hint[i]=='0';i++)hint[i]=' ';
        center(233,87,hint,elapsed_ms>350?ORANGE:FAINT);
    }else center(233,87,!(flags&2)?"Включите на ПК":point_mode?"Выбери точку":dragging?"Перетаскивание":stream?"Коронка = прокрутка":"Сдвиг при отпускании",flags&2?FAINT:RED);
    panel(47,116,372,165,27,TILE);
    if(point_mode){
        for(int i=1;i<=3;i++)box(68+82*i,126,2,145,DARK);
        for(int i=1;i<=2;i++)box(68,126+48*i,330,2,DARK);
        if(have_point){
            int x=68+target_x*330/10000,y=126+target_y*144/10000;
            box(x-11,y-1,23,3,MINT);box(x-1,y-10,3,21,MINT);
        }
    }else for(int y=137;y<=262;y+=24)for(int x=77;x<400;x+=24)box(x,y,3,3,DIM);
    if(!point_mode&&finger&&press_y<281){
        int x=233+limit(last_x-233,175),y=198+limit(last_y-198,70);
        panel(x-9,y-9,18,18,9,dragging?ORANGE:MINT);
    }
    button(60,295,111,58,"ЛКМ",DARK,WHITE);
    button(179,295,108,58,"2x",DARK,MINT);
    button(295,295,111,58,"ПКМ",DARK,WHITE);
    bottom();
}

