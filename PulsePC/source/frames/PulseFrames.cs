// Pulse PC: read only DXGI/D3D9 presentation events for a single selected PID.
// Windows x64, .NET Framework 4.8. No network, log files, injection or input APIs.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Threading;
using System.ComponentModel;

internal static class Frames {
    static Guid Dxgi=new Guid("ca11c036-0102-4a2d-a6ad-f03cfed5d3c9");
    static Guid D3d9=new Guid("783aca0a-790e-4d7f-8451-aa850511c6b9");
    [StructLayout(LayoutKind.Sequential)] struct Filter {public IntPtr Ptr;public uint Size,Type;}
    [StructLayout(LayoutKind.Sequential)] struct EnableArgs {
        public uint Version,Property,Flags;public Guid Source;public IntPtr Filter;public uint Count;
    }
    // Offsets under the Windows x64 ABI. Only fields used by this reader are exposed.
    [StructLayout(LayoutKind.Explicit,Size=448)] struct Log {
        [FieldOffset(8)]public IntPtr Name;
        [FieldOffset(28)]public uint Mode;
        [FieldOffset(424)]public IntPtr Callback;
    }
    [StructLayout(LayoutKind.Explicit,Size=112)] struct Record {
        [FieldOffset(4)]public ushort Flags;
        [FieldOffset(12)]public int Pid;
        [FieldOffset(16)]public long Stamp;
        [FieldOffset(24)]public Guid Provider;
        [FieldOffset(40)]public ushort Id;
        [FieldOffset(86)]public ushort Size;
        [FieldOffset(96)]public IntPtr Data;
    }
    [UnmanagedFunctionPointer(CallingConvention.Winapi)] delegate void Callback(ref Record e);
    static readonly Callback Reader=Read;
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] static extern uint StartTraceW(out ulong id,string name,IntPtr properties);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] static extern uint ControlTraceW(ulong id,string name,IntPtr properties,uint control);
    [DllImport("advapi32.dll")] static extern uint EnableTraceEx2(ulong id,ref Guid provider,uint action,byte level,ulong any,ulong all,uint timeout,ref EnableArgs args);
    [DllImport("advapi32.dll",SetLastError=true,ExactSpelling=true)] static extern ulong OpenTraceW(ref Log log);
    [DllImport("advapi32.dll")] static extern uint ProcessTrace(ref ulong id,uint n,IntPtr start,IntPtr end);
    [DllImport("advapi32.dll")] static extern uint CloseTrace(ulong id);

    static int pid;
    static readonly Dictionary<long,Queue<long>> samples=new Dictionary<long,Queue<long>>();
    static volatile bool done;
    static int result;
    static long frequency=Stopwatch.Frequency;
    static void Read(ref Record e){
        if(e.Pid!=pid)return;
        bool dx=e.Provider==Dxgi;
        if(dx?(e.Id!=42&&e.Id!=55):(e.Provider!=D3d9||e.Id!=1))return;
        int n=(e.Flags&0x20)!=0?4:8;
        if(e.Data==IntPtr.Zero||e.Size<n+4)return;
        if(dx&&(Marshal.ReadInt32(e.Data,n)&1)!=0)return; // DXGI_PRESENT_TEST
        long swap=n==4?(long)(uint)Marshal.ReadInt32(e.Data):Marshal.ReadInt64(e.Data);
        lock(samples){
            Queue<long> q;
            if(!samples.TryGetValue(swap,out q)){
                if(samples.Count>=64)samples.Clear();
                samples[swap]=q=new Queue<long>();
            }
            if(q.Count!=0&&e.Stamp-q.Peek()>3*frequency)q.Clear();
            q.Enqueue(e.Stamp);
            while(q.Count>512||q.Count>0&&e.Stamp-q.Peek()>frequency)q.Dequeue();
        }
    }
    static int Fps(long now){
        int best=0;
        lock(samples){
            foreach(var q in samples.Values){
                if(q.Count<3)continue;
                long[] a=q.ToArray();
                long end=a[a.Length-1],span=end-a[0];
                if(now-end>frequency*5/2||now<end||span<frequency/12)continue;
                int value=(int)Math.Round((a.Length-1)*(double)frequency/span);
                if(value>best&&value<4095)best=value;
            }
        }
        return best;
    }
    static uint Enable(ulong trace,ref Guid provider){
        IntPtr p=Marshal.AllocHGlobal(4), f=Marshal.AllocHGlobal(16);
        try{
            Marshal.WriteInt32(p,pid);
            Marshal.StructureToPtr(new Filter{Ptr=p,Size=4,Type=0x80000004},f,false);
            var args=new EnableArgs{Version=2,Filter=f,Count=1};
            return EnableTraceEx2(trace,ref provider,1,5,0,0,1500,ref args);
        }finally{Marshal.FreeHGlobal(f);Marshal.FreeHGlobal(p);}
    }
    static int Run(MemoryMappedViewAccessor view,Process game,string name){
        IntPtr props=Marshal.AllocHGlobal(2048), logger=Marshal.StringToHGlobalUni(name);
        ulong trace=0,consumer=ulong.MaxValue;
        bool own=false;
        Thread worker=null;
        try{
            Marshal.Copy(new byte[2048],0,props,2048);
            Marshal.WriteInt32(props,0,2048);
            Marshal.WriteInt32(props,40,1);             // WNODE_HEADER.ClientContext: QPC
            Marshal.WriteInt32(props,44,0x20000);       // WNODE_FLAG_TRACED_GUID
            Marshal.WriteInt32(props,48,32);
            Marshal.WriteInt32(props,64,0x100);         // EVENT_TRACE_REAL_TIME_MODE
            Marshal.WriteInt32(props,68,1);
            Marshal.WriteInt32(props,116,120);          // LoggerNameOffset
            uint err=StartTraceW(out trace,name,props);
            if(err!=0)return (int)err;
            own=true;
            var log=new Log{Name=logger,Mode=0x10001100,Callback=Marshal.GetFunctionPointerForDelegate(Reader)};
            consumer=OpenTraceW(ref log);
            if(consumer==ulong.MaxValue)return Marshal.GetLastWin32Error();
            uint dx=Enable(trace,ref Dxgi),d9=Enable(trace,ref D3d9);
            if(dx!=0&&d9!=0)return (int)dx;
            ulong handle=consumer;
            worker=new Thread(delegate(){
                result=(int)ProcessTrace(ref handle,1,IntPtr.Zero,IntPtr.Zero);
                done=true;
            });
            worker.IsBackground=true;
            worker.Start();
            int last=view.ReadInt32(0);
            Stopwatch timer=Stopwatch.StartNew();
            view.Write(8,1);
            while(!done){
                int beat=view.ReadInt32(0);
                if(beat<=0||game.HasExited||timer.ElapsedMilliseconds>12000)return 0;
                if(last!=beat){last=beat;timer.Restart();}
                view.Write(4,Fps(Stopwatch.GetTimestamp()));
                view.Write(12,beat);
                Thread.Sleep(200);
            }
            return result==0?995:result;
        }finally{
            if(own)ControlTraceW(trace,null,props,1);
            if(consumer!=ulong.MaxValue)CloseTrace(consumer);
            if(worker!=null&&worker.IsAlive)worker.Join(1500);
            view.Write(4,0);view.Write(8,0);
            Marshal.FreeHGlobal(logger);Marshal.FreeHGlobal(props);
        }
    }
    static int Test(){
        if(Marshal.SizeOf(typeof(EnableArgs))!=48||Marshal.SizeOf(typeof(Record))!=112||IntPtr.Size!=8)return 91;
        pid=123;frequency=60000;
        IntPtr ptr=Marshal.AllocHGlobal(16);
        try{
            Marshal.Copy(new byte[16],0,ptr,16);
            Record r=new Record{Pid=pid,Provider=Dxgi,Data=ptr,Size=16,Id=42};
            for(int i=0;i<121;i++){r.Stamp=500*i;Read(ref r);}
            if(Fps(60000)!=120||Fps(240000)!=0)return 92;
            samples.Clear();
            r.Pid=124;Read(ref r);
            r.Pid=123;Marshal.WriteInt32(ptr,8,1);Read(ref r);
            if(samples.Count!=0)return 93;
            r.Provider=D3d9;r.Flags=0x20;r.Id=1;
            for(int i=0;i<61;i++){r.Stamp=1000*i;Read(ref r);}
            return Fps(60000)==60?0:94;
        }finally{Marshal.FreeHGlobal(ptr);}
    }
    static int Main(string[] args){
        try{
            if(args.Length==1&&args[0]=="--self-test")return Test();
            Guid id;
            if(args.Length!=2||!int.TryParse(args[0],out pid)||pid<=4||
               !Guid.TryParseExact(args[1],"N",out id))return 87;
            string name="PulseFrames-"+id.ToString("N");
            using(var game=Process.GetProcessById(pid))
            using(var mem=MemoryMappedFile.OpenExisting("Local\\"+name,MemoryMappedFileRights.ReadWrite))
            using(var view=mem.CreateViewAccessor(0,32)){
                if(game.SessionId!=Process.GetCurrentProcess().SessionId||view.ReadInt32(0)<=0)return 87;
                return Run(view,game,name);
            }
        }catch(UnauthorizedAccessException){return 5;}
        catch(Win32Exception e){return e.NativeErrorCode;}
        catch(ArgumentException){return 1168;}
        catch(Exception){return 13;}
    }
}

