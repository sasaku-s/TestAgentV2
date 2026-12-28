// 在应用及其依赖可用之前运行。只检查，不执行安装或修改已有环境。
using System;
using System.IO;
using System.Diagnostics;
using System.Text;
using System.Windows.Forms;

internal static class EnvironmentCheck {
    static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
    const string Install = @".\.venv\Scripts\python.exe -m pip install -r requirements.lock";

    static string Probe(string file, string args) {
        var info = new ProcessStartInfo(file,args) {
            WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardOutput=true, RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8
        };
        try {
            using(var p=Process.Start(info)){
                p.BeginErrorReadLine();
                var output=p.StandardOutput.ReadToEndAsync();
                if(!p.WaitForExit(15000)){p.Kill();return "环境检查超时。";}
                if(p.ExitCode==0)return "";
                string text=output.Result.Trim();
                return text.Length>0 ? text : "Python 环境无法运行。";
            }
        } catch(Exception) {return "未找到可用的 Python。";}
    }

    public static string Diagnose(string python) {
        foreach(string name in new[]{"desktop.py","requirements.txt","requirements.lock",@"launcher\preflight.py"})
            if(!File.Exists(Path.Combine(Root,name)))return "程序文件不完整，请完整解压安装包。缺少 "+name;
        string start="请在解压目录打开 PowerShell，执行以下命令后点击「重新检测」。\r\n\r\n";
        if(!File.Exists(python)){
            const string probe=" -I -c \"import sys;sys.exit(0 if sys.version_info[:2]==(3,12) and sys.maxsize>2**32 else 1)\"";
            string command="py -3.12";
            string hint="项目尚未创建虚拟环境。";
            if(Probe("py.exe","-3.12"+probe)!=""){
                if(Probe("python.exe",probe)=="")command="python";
                else hint="未检测到 64 位 Python 3.12。请从 https://www.python.org/downloads/windows/ 安装，包含 Python Launcher、pip 与 Tcl/Tk。";
            }
            return hint+"\r\n\r\n"+start+command+" -m venv .venv\r\n"+Install;
        }
        string issue=Probe(python,@"-I -B -X utf8 launcher\preflight.py");
        if(issue=="")return "";
        return issue+"\r\n\r\n"+start+Install+
            "\r\n\r\n若虚拟环境已损坏，请先将 .venv 改名备份，再用 py -3.12 -m venv .venv 重建。请保留 .env 配置文件。";
    }

    public static void Explain(IWin32Window owner,string message){
        using(var box=new Form()){
            box.Text="TestAgent V2 · 环境检查";
            box.StartPosition=FormStartPosition.CenterParent;
            box.ClientSize=new System.Drawing.Size(600,345);
            box.Font=new System.Drawing.Font("Microsoft YaHei UI",10);
            var text=new TextBox{Text=message, ReadOnly=true,Multiline=true,ScrollBars=ScrollBars.Vertical};
            text.SetBounds(18,18,564,255);
            var copy=new Button{Text="复制说明"};
            copy.SetBounds(310,288,120,40);
            copy.Click+=(s,e)=>{try{Clipboard.SetText(message);copy.Text="已复制";}catch{copy.Text="请手动复制";}};
            var close=new Button{Text="返回启动器",DialogResult=DialogResult.OK};
            close.SetBounds(444,288,138,40);
            box.Controls.AddRange(new Control[]{text,copy,close});
            box.AcceptButton=close;
            box.ShowDialog(owner);
        }
    }
}
