// Stream only relative movement. Coalesce while FMC serializes requests on Android.
// Actions wait for movement acknowledgements, expire quickly and are never retried.
static void drain_motion(u32 now){
    if(point_pending){
        if(page!=PAD||!point_mode||!(flags&2)||status!=OK||paused||pending!='-'||now-point_at>=1500){
            point_pending=0;queued=0;return;
        }
        if(waiting||flights||finger)return;
        if(now-updated>=4200){due=now;return;}
        point_pending=0;send_motion(target_x,target_y,now);return;
    }
    if(waiting||flights>=2||(!unsent_x&&!unsent_y))return;
    if(now-move_age>480||page!=PAD||!(flags&2)||status!=OK||pending!='-'||paused){
        unsent_x=unsent_y=0;queued=0;return;
    }
    if(now-updated>=4200){due=now;return;}
    // On slow serial links keep a fresh delta locally instead of filling the phone's queue.
    if(flights&&(use_swipe()||elapsed_ms>=320||
        (elapsed_ms>80&&now-flight_times[0]<elapsed_ms-48)))return;
    if(finger&&now-last_move<36)return;
    int x=unsent_x,y=unsent_y;
    unsent_x=unsent_y=0;last_move=now;
    if(legacy_pad)send_cmd('m',x,y,now);
    else send_motion(x,y,now);
}
static void command(byte op,int x,int y,u32 now){
    if(status!=OK||pending!='-'||selected||paused)return;
    if(page==MEDIA?!(flags&1):!(flags&2))return;
    if((op=='m'||op=='g'||op=='w')&&!x&&!y)return;
    if(op=='m'){
        if(queued)return;
        if(now-move_age>480)unsent_x=unsent_y=0;
        unsent_x=limit(unsent_x+x,1024);unsent_y=limit(unsent_y+y,1024);
        move_age=now;drain_motion(now);return;
    }
    if(page==PAD&&point_mode&&(point_pending||flights))return;
    if(waiting||flights||unsent_x||unsent_y){
        if(op=='w'&&queued=='w')queued_y=limit(queued_y+y,5);
        else if(queued=='l'&&op=='l')op='b';
        else if(!queued){queued_x=x;queued_y=y;}
        else return;
        queued=op;queued_at=now;return;
    }
    if(now-updated>=5500){due=now;return;}
    send_cmd(op,x,y,now);
}
static void flush_queue(u32 now){
    drain_motion(now);
    if(waiting||flights||point_pending||unsent_x||unsent_y||!queued)return;
    int x=queued_x,y=queued_y;
    byte op=queued;queued=0;queued_x=queued_y=0;
    if(now-queued_at<850)command(op,x,y,now);
}
static void aim(int x,int y){
    x=x<68?68:x>398?398:x;y=y<126?126:y>270?270:y;
    target_x=(x-68)*10000/330;target_y=(y-126)*10000/144;have_point=1;
}
static void pad_motion(Event e,u32 now){
    if(point_mode){
        aim(e.x,e.y);
        if(now-last_paint>=60){dirty=1;last_paint=now;}
        if(e.kind==UP){
            stop_finger();dirty=1;
            if((flags&2)&&!queued){
                point_pending=1;point_at=now;drain_motion(now);
            }
        }
        return;
    }
    int dx=e.x-last_x,dy=e.y-last_y;
    if(!moving&&abs_i(e.x-press_x)+abs_i(e.y-press_y)>5){
        moving=1;dragging=now-pressed_at>=450 && (stream||now-pressed_at>=850);
    }
    if(moving){
        if(!dragging){
            // Freeze the mode at DOWN so an ACK cannot split one swipe across modes.
            if(!batch_gesture)command('m',limit(dx*2,1024),limit(dy*2,1024),now);
            else if(e.kind==UP)command('m',limit((e.x-press_x)*2,1024),limit((e.y-press_y)*2,1024),now);
        }
        last_x=e.x;last_y=e.y;
        if(now-last_paint>=100){last_paint=now;dirty=1;}
    }
    if(e.kind!=UP)return;
    if(!moving)command(now-pressed_at>=550?'j':'l',0,0,now);
    else if(dragging)command('g',limit((e.x-press_x)*2,1024),limit((e.y-press_y)*2,1024),now);
    stop_finger();drain_motion(now);dirty=1;
}
static void remote_touch(Event e,u32 now){
    if(e.kind==CROWN && e.delta){
        if(page==MEDIA)command(e.delta>0?'+':'-',0,0,now);
        else if(page==PAD)command('w',0,limit(e.delta,5),now);
        return;
    }
    if(e.kind==DOWN){
        stop_finger();
        batch_gesture=use_swipe();
        press_x=last_x=e.x;press_y=last_y=e.y;pressed_at=now;last_move=now-36;finger=1;
        if(page==PAD&&point_mode&&inside(e,47,116,372,165)){
            point_pending=0;aim(e.x,e.y);dirty=1;
        }
        if(page!=PAD)dirty=1;
        return;
    }
    if(!finger||!(e.kind==UP||e.kind==MOVE))return;
    Event start={DOWN,0,press_x,press_y,0};
    if(page==PAD&&inside(start,47,116,372,165)){
        pad_motion(e,now);return;
    }
    if(e.kind!=UP)return;
    stop_finger();dirty=1;
    if(abs_i(e.x-press_x)+abs_i(e.y-press_y)>32)return;
    if(inside(e,128,372,210,48)){navigate(page==MENU?HOME:MENU);return;}
    if(page==CHECK){
        if(checks>=CHECK_DONE){
            if(inside(e,80,266,148,45))force_swipe=0;
            if(inside(e,238,266,148,45))force_swipe=1;
            if(inside(e,114,319,238,45)&&!waiting&&!flights){checks=0;due=now;}
        }
        return;
    }
    if(page==MENU){
        if(inside(e,232,49,121,48)){navigate(CHECK);due=now;return;}
        if(inside(e,61,105,166,107))navigate(PERF);
        if(inside(e,239,105,166,107))navigate(PAD);
        if(inside(e,61,224,166,107))navigate(MEDIA);
        if(inside(e,239,224,166,107))navigate(WIN);
        if(page!=PAD||now-updated>1800)due=now;
        else due=updated+3700;
        return;
    }
    byte op=0;
    if(page==PAD){
        if(inside(e,104,35,258,45)){
            if(!flights&&!point_pending&&!queued&&!what){
                point_mode=e.x>=237;have_point=0;elapsed_ms=0;unsent_x=unsent_y=0;
            }
            return;
        }
        if(inside(e,60,295,111,58))op='l';
        if(inside(e,179,295,108,58))op='b';
        if(inside(e,295,295,111,58))op='j';
    }else if(page==MEDIA){
        if(inside(e,48,205,102,71))op='p';
        if(inside(e,161,205,144,71))op='t';
        if(inside(e,316,205,102,71))op='n';
        if(inside(e,63,290,92,60))op='-';
        if(inside(e,166,290,134,60))op='u';
        if(inside(e,311,290,92,60))op='+';
    }else if(page==WIN){
        if(inside(e,64,124,163,66))op='a';
        if(inside(e,239,124,163,66))op='d';
        if(inside(e,44,202,183,66))op='h';
        if(inside(e,239,202,183,66))op='k';
        if(inside(e,63,280,164,66))op='f';
        if(inside(e,239,280,164,66)&&inside(start,239,280,164,66)&&now-pressed_at>=1500&&now-pressed_at<5000)op='z';
    }
    if(op)command(op,0,0,now);
}

