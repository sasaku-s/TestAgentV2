using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Windows.Forms;
using System.Threading;
using System.Net;
using System.Text;

class Launcher:Form {
    static readonly string Root=AppDomain.CurrentDomain.BaseDirectory;
    static string Python=Path.Combine(Root,@".venv\Scripts\python.exe");
    static EventWaitHandle activate;
    readonly Label state=new Label(),detail=new Label();
    readonly Button open=new Button(),power=new Button();
    Process server;
    string url;
    bool quitting,stopping;
    readonly System.Windows.Forms.Timer poll=new System.Windows.Forms.Timer();
    Launcher(){
        Text="TestAgent V2"; Font=new Font("Microsoft YaHei UI",10);
        BackColor=Color.FromArgb(246,248,253);
        ForeColor=Color.FromArgb(29,40,66);
        ClientSize=new Size(466,254); FormBorderStyle=FormBorderStyle.FixedSingle;
        MaximizeBox=false;StartPosition=FormStartPosition.CenterScreen;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        PictureBox logo=new PictureBox{Image=Icon.ToBitmap(),SizeMode=PictureBoxSizeMode.Zoom};
        logo.SetBounds(28,26,38,38);Controls.Add(logo);
        Label name=new Label{Text="TestAgent V2",Font=new Font("Segoe UI",18,FontStyle.Bold)};
        name.SetBounds(78,23,310,44);Controls.Add(name);
        state.SetBounds(30,84,412,27);Controls.Add(state);
        detail.SetBounds(30,113,414,56);detail.ForeColor=Color.SlateGray;Controls.Add(detail);
        Setup(open,"打开对话",30,Color.RoyalBlue,Color.White);
        Setup(power,"停止服务",244,Color.FromArgb(227,234,249),Color.FromArgb(44,72,146));
        open.Click+=(s,e)=>Browse();
        power.Click+=(s,e)=>{if(server==null) StartServer();else StopServer();};
        Shown+=(s,e)=>StartServer();
        FormClosing+=(s,e)=>{if(server!=null){e.Cancel=true;quitting=true;StopServer();}};
        poll.Interval=220;poll.Tick+=(s,e)=>{
            if(activate.WaitOne(0)){
                WindowState=FormWindowState.Normal;Activate();
                if(url!=null)Browse();else if(server==null)StartServer();
            }
            if(server!=null&&server.HasExited){
                bool expected=stopping;
                server.Dispose();server=null;url=null;stopping=false;
                if(quitting){Close();return;}
                Idle(expected?"服务已停止":"服务启动失败或意外退出",expected?"可重新启动，聊天记录保存在本机。":"请检查 .env、modules.yaml 和依赖，运行 start_web.bat 可查看诊断。");
            }
        };
        poll.Start();
    }
    void Setup(Button b,string title,int x,Color bg,Color fg){
        b.Text=title;b.BackColor=bg;b.ForeColor=fg;b.FlatStyle=FlatStyle.Flat;
        b.FlatAppearance.BorderSize=0;b.SetBounds(x,182,192,44);Controls.Add(b);
    }
    void Idle(string msg,string hint){
        state.Text=msg;detail.Text=hint;open.Enabled=false;power.Text="启动服务";power.Enabled=true;
    }
    static Process Spawn(bool check){
        var info=new ProcessStartInfo(Python,"-B -X utf8 desktop.py --managed"){
            WorkingDirectory=Root,UseShellExecute=false,CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
        };
        if(check){
            info.EnvironmentVariables["TESTAGENT_V2_ISOLATED"]="1";
            info.EnvironmentVariables["LLM_API_KEY"]="";
            info.EnvironmentVariables["V2_WORKSPACE_CONFIG"]="";
        }
        var p=new Process{StartInfo=info};p.Start();p.BeginErrorReadLine();return p;
    }
    static string GetUrl(string line){
        Uri u;
        if(line!=null&&line.StartsWith("READY ")&&Uri.TryCreate(line.Substring(6),UriKind.Absolute,out u)&&u.Scheme=="http"&&u.Host=="127.0.0.1")return u.GetLeftPart(UriPartial.Authority);
        return null;
    }
    bool checking;
    async void StartServer(){
        if(server!=null||checking)return;
        checking=true;
        state.Text="正在检查 Python 与项目依赖…";
        open.Enabled=power.Enabled=false;
        string issue=await System.Threading.Tasks.Task.Run(()=>EnvironmentCheck.Diagnose(Python));
        if(IsDisposed)return;
        checking=false;
        if(issue!=""){
            Idle("需要准备运行环境","完成安装后，点击重新检测。");
            power.Text="重新检测";
            EnvironmentCheck.Explain(this,issue);
            return;
        }
        state.Text="正在启动本地服务…";detail.Text="准备就绪后将自动打开浏览器。";
        open.Enabled=false;power.Enabled=true;power.Text="停止服务";
        try{
            var p=Spawn(false);server=p;
            p.OutputDataReceived+=(s,e)=>{
                string next=GetUrl(e.Data);
                if(next!=null&&!IsDisposed)BeginInvoke((Action)delegate{
                    if(server!=p||stopping)return;
                    url=next;state.Text="●  服务运行中";detail.Text=url+"\r\n关闭此窗口将停止服务。";open.Enabled=true;
                    Browse();
                });
            };
            p.BeginOutputReadLine();
        }catch(Exception){Idle("无法启动 Python","请检查项目目录和虚拟环境。");}
    }
    void Browse(){try{Process.Start(new ProcessStartInfo(url){UseShellExecute=true});}catch{detail.Text="请在浏览器打开 "+url;}}
    void StopServer(){
        if(stopping||server==null)return;
        stopping=true;url=null;state.Text="正在停止，等待当前请求完成…";
        detail.Text="服务将安全关闭。";open.Enabled=false;power.Enabled=false;
        try{server.StandardInput.Close();}catch(IOException){}
    }
    static int Check(){
        using(var p=Spawn(true)){
            try{
                var t=p.StandardOutput.ReadLineAsync();
                if(!t.Wait(60000))return 2;
                string address=GetUrl(t.Result);
                if(address==null)return 3;
                using(var wc=new WebClient()){wc.Proxy=null;if(!wc.DownloadString(address).Contains("TestAgent"))return 4;}
                p.StandardInput.Close();
                return p.WaitForExit(15000)?p.ExitCode:5;
            }finally{if(!p.HasExited)p.StandardInput.Close();}
        }
    }
    [STAThread] static int Main(string[] args){
        if(args.Length==1&&args[0]=="--diagnose"){
            string result=EnvironmentCheck.Diagnose(Python);
            using(var stream=Console.OpenStandardOutput()){var bytes=Encoding.UTF8.GetBytes(result);stream.Write(bytes,0,bytes.Length);}
            return result==""?0:1;
        }
        if(args.Length==1&&args[0]=="--check"){try{return Check();}catch{return 6;}}
        bool first;
        using(activate=new EventWaitHandle(false,EventResetMode.AutoReset,"Local\\TestAgentV2Launcher",out first)){
            if(!first){activate.Set();return 0;}
            Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Launcher());
        }
        return 0;
    }
}

