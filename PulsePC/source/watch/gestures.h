// Watch navigation and actions.


static _Bool inside(Event e,int x,int y,int w,int h){
    return e.x>=x&&e.y>=y&&e.x<x+w&&e.y<y+h;
}
static void begin_code(void){
    reset_selection();editing=1;code_len=0;connected=waiting=0;
    crypto_wipe(code,sizeof(code));navigate(HOME);
}
static void enter_code(Event e,u32 now){
    if(e.kind!=DOWN)return;
    for(int i=0;i<16;i++){
        if(code_len<32&&inside(e,82+(i%4)*77,125+(i/4)*55,71,49)){
            if(code_len&1)code[code_len/2]|=i;
            else code[code_len/2]=i<<4;
            code_len++;dirty=1;return;
        }
    }
    if(inside(e,103,354,94,53)&&code_len){
        code_len--;
        if(code_len&1)code[code_len/2]&=240;else code[code_len/2]=0;
        dirty=1;
    }
    if(code_len==32&&inside(e,205,354,155,53)){
        crypto_blake2b(record.key,32,code,16);
        crypto_wipe(code,16);code_len=0;editing=0;has_key=fresh=1;
        fail(WAIT,now);due=now;
    }
}
static void touch(Event e,u32 now){
    if(editing){enter_code(e,now);return;}
    if(status!=OK){
        if(!waiting&&e.kind==DOWN){
            if(inside(e,124,345,218,54))begin_code();
            else if(inside(e,76,272,314,58)){fail(WAIT,now);due=now;}
        }
        return;
    }
    if(holding){
        if((e.kind==MOVE||e.kind==UP)&&!inside(e,78,232,310,78)){reset_selection();return;}
        if(e.kind==UP){
            byte op=selected;reset_selection();
            if(op&&!waiting&&now-hold_start>=1500&&now-hold_start<5000)send_request(op,now);
        }
        return;
    }
    if(pending!='-'){
        if(e.kind==DOWN&&inside(e,81,304,304,70)&&!what)send_request('c',now);
        return;
    }
    if(selected){
        if(e.kind==DOWN&&inside(e,78,232,310,78)&&now-chosen>=350){
            if(now-updated>=9000){reset_selection();due=now;return;}
            holding=1;hold_start=now;progress=0;dirty=1;
        }else if(e.kind==DOWN&&inside(e,108,337,250,59))reset_selection();
        return;
    }
    if(e.kind==CROWN&&e.delta&&!waiting){
        if(page==MEDIA&&(flags&1))send_request(e.delta>0?'+':'-',now);
        if(page==APPS&&!confirm_app){
            if(e.delta>0&&(shown+1)*3<total){want=shown+1;due=now;}
            if(e.delta<0&&shown){want=shown-1;due=now;}
        }
        return;
    }
    if(e.kind==DOWN){
        press_x=e.x;press_y=e.y;pressed_at=now;pressed=1;dirty=1;return;
    }
    if(e.kind!=UP||!pressed)return;
    pressed=0;dirty=1;
    if(abs_i(e.x-press_x)+abs_i(e.y-press_y)>30)return;
    if(page==HOME){
        if(inside(e,62,282,342,59)){navigate(MENU);return;}
        if(waiting)return;
        if(inside(e,100,353,128,50))selected='s';
        if(inside(e,237,353,128,50))selected='r';
        chosen=now;return;
    }
    if(page==APPS&&confirm_app){
        if(inside(e,117,328,232,54))reset_selection();
        else if(inside(e,80,244,306,65)&&!waiting&&now-chosen>=250){
            if(now-updated>=5500){reset_selection();due=now;return;}
            slot=chosen_slot;reset_selection();send_request('o',now);
        }
        return;
    }
    if(inside(e,128,372,210,48)){navigate(page==MENU?HOME:MENU);return;}
    if(page==MENU){
        for(int i=0;i<4;i++)if(inside(e,i%2?239:59,i<2?92:229,168,124)){
            navigate(PERF+i);due=now;return;
        }
    }
    if(waiting)return;
    byte op=0;
    if(page==APPS&&(flags&4)){
        if(inside(e,86,307,76,51)&&shown){want=shown-1;due=now;return;}
        if(inside(e,304,307,76,51)&&(shown+1)*3<total){want=shown+1;due=now;return;}
        for(int i=0;i<3&&3*shown+i<total;i++)if(inside(e,59,106+65*i,348,57)){
            if(now-updated>=4800){due=now;return;}
            chosen_slot=i;chosen=now;confirm_app=1;
            for(int j=0;j<33;j++)confirm_name[j]=labels[i][j];
            return;
        }
    }else if(page==MEDIA&&(flags&1)){
        if(inside(e,48,205,102,71))op='p';
        if(inside(e,161,205,144,71))op='t';
        if(inside(e,316,205,102,71))op='n';
        if(inside(e,63,290,92,60))op='-';
        if(inside(e,166,290,134,60))op='u';
        if(inside(e,311,290,92,60))op='+';
    }else if(page==WIN&&(flags&2)){
        if(inside(e,64,124,163,66))op='a';
        if(inside(e,239,124,163,66))op='d';
        if(inside(e,44,202,183,66))op='h';
        if(inside(e,239,202,183,66))op='k';
        if(inside(e,63,280,164,66))op='f';
        if(inside(e,239,280,164,66)&&press_x>=239&&press_y>=280&&now-pressed_at>=1500&&now-pressed_at<5000)op='z';
    }
    if(op)send_request(op,now);
}

