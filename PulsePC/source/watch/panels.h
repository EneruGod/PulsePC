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
static void load_panel(void){
    center(233,62,"НАГРУЗКА",MINT);
    if(metrics[6]<0)center(233,83,"FPS не получен",FAINT);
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
    center(233,60,"WINDOWS",BLUE);
    center(233,91,!(flags&2)?"Включите на ПК":waiting&&what?"Отправка...":feedback?"Принято":"Блок. держать 1.5 с",flags&2?FAINT:RED);
    button(64,124,163,66,"Окна",TILE,WHITE);
    button(239,124,163,66,"Стол",TILE,WHITE);
    button(44,202,183,66,"< Стол",DARK,BLUE);
    button(239,202,183,66,"Стол >",DARK,BLUE);
    button(63,280,164,66,"Снимок",TILE,WHITE);
    button(239,280,164,66,"Блок.",0x3803,RED);
    if(pressed&&press_x>=239&&press_y>=280&&press_y<346)
        box(262,331,limit((int)(api->now()-pressed_at),1500)*118/1500,4,RED);
    bottom();
}


static void badge(int x,int y,int i,u16 c){
    panel(x-22,y-22,44,44,13,c);
    if(i==APPS){
        for(int j=0;j<4;j++)box(x-12+14*(j%2),y-12+14*(j/2),10,10,BLACK);
    }else if(i==PERF){
        for(int j=0;j<3;j++){int h=10+j*7;box(x-12+j*10,y+12-h,6,h,BLACK);}
    }else if(i==MEDIA){
        for(int j=0;j<10;j++)box(x-7+2*j,y-11+j,2,23-2*j,BLACK);
    }else{
        box(x-14,y-11,28,19,BLACK);box(x-10,y-7,20,11,c);
        box(x-2,y+7,4,5,BLACK);box(x-8,y+12,16,3,BLACK);
    }
}
static void dashboard(void){
    center(233,54,"PULSE  /  ПУЛЬТ",WHITE);
    const char*names[]={"Нагрузка","Запуск","Медиа","Windows"};
    const u16 colors[]={BLUE,MINT,ORANGE,0xCEBF};
    for(int i=0;i<4;i++){
        int x=i%2?323:143,y=i<2?92:229;
        panel(x-84,y,168,124,23,TILE);
        badge(x,y+39,PERF+i,colors[i]);
        center(x,y+81,names[i],WHITE);
        if(i>0)box(x-19,y+108,38,3,flags&(i==1?4:i==2?1:2)?colors[i]:DIM);
    }
    bottom();
}
static void apps_panel(void){
    center(233,48,"ЗАПУСК",MINT);
    if(confirm_app){
        badge(233,120,APPS,MINT);
        center(233,166,confirm_name,WHITE);
        center(233,202,"Открыть на ПК?",FAINT);
        button(80,244,306,65,"ЗАПУСТИТЬ",MINT,BLACK);
        button(117,328,232,54,"ОТМЕНА",DARK,WHITE);return;
    }
    if(!(flags&4)||!total){
        badge(233,141,APPS,MINT);
        center(233,202,"На ПК откройте",WHITE);
        center(233,231,"раздел Программы",WHITE);
        center(233,284,"Добавьте файл",FAINT);
        center(233,311,"и включите запуск",FAINT);
    }else{
        center(233,74,waiting?"Обновление...":feedback?"Команда принята":"Выберите программу",feedback?MINT:FAINT);
        for(int i=0;i<3&&3*shown+i<total;i++){
            int y=106+65*i;
            panel(59,y,348,57,18,TILE);
            box(76,y+20,4,17,MINT);
            center(231,y+21,labels[i],WHITE);
            center(384,y+21,">",MINT);
        }
        int last=(total-1)/3;
        button(86,307,76,51,"<",DARK,shown?WHITE:DIM);
        char pg[]="1 / 1";pg[0]+=shown;pg[4]+=last;
        center(233,325,pg,FAINT);
        button(304,307,76,51,">",DARK,shown<last?WHITE:DIM);
    }
    bottom();
}
static void sensor(int x,int index,const char*name,u16 accent){
    int n=status==OK?temp[index]:-1;
    u16 c=n<0?DIM:n>=90?RED:n>=75?ORANGE:accent;
    panel(x-62,122,124,147,22,TILE);
    center(x,143,name,n<0?FAINT:c);
    number(x-18,177,n,n<0?DIM:WHITE);
    if(n>=0){int k=x+(n>=100?45:30);box(k,174,9,9,c);box(k+2,176,5,5,TILE);}
    for(int j=0;j<10;j++)box(x-44+j*9,243,6,6,j*10<n?c:DARK);
}
static const char*error_line(void){
    switch(status){
    case WAIT:return "Подключение...";
    case PHONE:return "Откройте FMC";
    case PERMIT:return "Разрешите в FMC";
    case DENIED:return "Доступ закрыт";
    case NETWORK:return "ПК недоступен";
    case HEADER:return "Проверьте ключ FMC";
    case KEY:return "Проверьте код";
    case ACCESS:return "Нет доступа";
    case INPUT:return "Ошибка запуска";
    case STALE:return "Запрос устарел";
    case STORAGE:return "Ошибка памяти";
    case BIND:return "Создайте код на ПК";
    case FORMAT:return "Обновите Pulse PC";
    default:return "Команда отклонена";
    }
}
static void keypad(void){
    center(233,42,"КОД С ПК",MINT);
    char digits[20];
    for(int line=0;line<2;line++){
        int k=0;
        for(int j=0;j<16;j++){
            if(j&&!(j%4))digits[k++]=' ';
            int n=16*line+j;
            digits[k++]=n<code_len?HEX[(code[n/2]>>(n%2?0:4))&15]:'-';
        }
        digits[k]=0;center(233,72+25*line,digits,WHITE);
    }
    for(int i=0;i<16;i++){
        char ch[]={HEX[i],0};
        button(82+(i%4)*77,125+(i/4)*55,71,49,ch,i<10?TILE:DARK,i<10?WHITE:BLUE);
    }
    button(103,354,94,53,"<",DARK,WHITE);
    button(205,354,155,53,"ГОТОВО",code_len==32?MINT:TILE,code_len==32?BLACK:DIM);
}
static void draw(void){
    dirty=0;box(0,0,466,466,BLACK);
    if(editing){keypad();api->show();return;}
    if(status==OK&&pending=='-'&&!selected&&page!=HOME){
        if(page==MENU)dashboard();
        if(page==APPS)apps_panel();
        if(page==PERF)load_panel();
        if(page==MEDIA)audio_panel();
        if(page==WIN)windows_panel();
        api->show();return;
    }
    center(233,54,"PULSE  /  PC",WHITE);
    if(status!=OK){
        badge(233,140,WIN,BLUE);
        center(233,197,error_line(),status==WAIT?FAINT:ORANGE);
        if(status!=WAIT){
            center(233,231,status==HEADER?"X-Pulse-Key":status==INPUT?"Проверьте файл на ПК":"Связь с компьютером",FAINT);
            button(76,272,314,58,"ПОВТОРИТЬ",MINT,BLACK);
            button(124,345,218,54,"ВВЕСТИ КОД",DARK,WHITE);
        }
    }else if(pending!='-'){
        center(233,99,mode?"ПИТАНИЕ":"ТЕСТ",ORANGE);
        center(233,151,pending=='s'?"Выключение через":"Перезапуск через",WHITE);
        number(218,192,display_sec,ORANGE);
        center(233,258,"секунд",FAINT);
        button(81,304,304,70,what=='c'&&waiting?"ОТМЕНА...":"ОТМЕНИТЬ",MINT,BLACK);
    }else if(selected){
        center(233,99,mode?"ПИТАНИЕ":"ТЕСТ",ORANGE);
        center(233,148,selected=='s'?"Выключить ПК?":"Перезапустить?",WHITE);
        center(233,190,"Держите 1.5 сек",FAINT);
        button(78,232,310,78,holding?"Держите...":"ПОДТВЕРДИТЬ",selected=='s'?RED:BLUE,BLACK);
        box(118,293,progress,5,WHITE);
        button(108,337,250,59,"ОТМЕНА",DARK,WHITE);
    }else{
        center(233,85,mode?"ПИТАНИЕ  /  E2E":"ТЕСТ  /  E2E",mode?RED:ORANGE);
        sensor(98,0,"CPU",MINT);sensor(233,1,"GPU",BLUE);sensor(368,2,"DISK",ORANGE);
        button(62,282,342,59,waiting&&what?"ОТПРАВКА...":"ПУЛЬТ   >",MINT,BLACK);
        button(100,353,128,50,"Выкл.",0x3803,RED);
        button(237,353,128,50,"Рестарт",DARK,WHITE);
    }
    api->show();
}

