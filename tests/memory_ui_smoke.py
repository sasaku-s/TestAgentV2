"""Exercise the real desktop scripts against synthetic, offline responses in Chrome."""

import shutil
import subprocess
import tempfile
from pathlib import Path

MOCK = """
<script>
window.confirm=()=>true;
const item={id:"demo",kind:"episode",content:"模拟审核",active:true,scope:"workspace",
            state:"pending",importance:0.5,review:true};
const step={lookups:1,hits:0,folded:0,estimated:345,system:100,user:200,tools:0,history:0,
            loop:0,blocks:[["情景记忆",45]],references:[{id:item.id,kind:"情景记忆",score:0.9}]};
const responses={
 "/setup/status":{}, "/spaces/list":{active:"one",items:{one:{name:"模拟工作区"}}},
 "/state":{modules:["memory"],messages:[{role:"ai",text:"模拟",html:"模拟",metrics:{contexts:[step]}}]},
 "/manage/memory":{enabled:true,shared:true,mode:"suggest",items:[item]}
};
let memoryLoads=0;
window.fetch=async (path,req)=>{
 const data=JSON.parse(req.body);
 if(path==="/manage/memory" && !data.op) memoryLoads++;
 if(data.op==="references" && data.ids.join()!==item.id) throw Error("unexpected references");
 if(data.op==="approve" && data.confirm) item.review=false;
 if(data.op==="add" && data.scope==="global") responses[path].items.push({...item,id:"two",kind:data.type,scope:data.scope,content:data.content});
 return new Response(JSON.stringify(responses[path]||{}));
};
</script>
"""
CHECK = """
<script>
window.addEventListener("load",async()=>{
 const tick=()=>new Promise(r=>setTimeout(r,60));
 function click(text){
   const b=[...document.querySelectorAll("button")].find(x=>x.textContent.trim()===text);
   if(!b)throw Error(text);
   b.click();
 }
 try{
   await tick();
   click("记忆中心");await tick();
   click("确认保存");await tick();
   click("添加记忆");await tick();
   const kind=document.querySelector("#panel select");
   kind.value="profile";kind.onchange();
   document.querySelector("#panel textarea").value="模拟画像";
   click("保存");await tick();
   if(!document.querySelector("#records").textContent.includes("模拟画像"))throw Error("add");
   click("策略 · 智能建议");await tick();
   if(!document.querySelector("dialog").open)throw Error("policy");
   document.querySelector("dialog").close();
   document.querySelector("#back").click();
   click("查看上下文");await tick();
   if(!document.querySelector("#panel").textContent.includes("模拟审核"))throw Error("context");
   if(memoryLoads!==1)throw Error("duplicate lists "+memoryLoads);
   document.title="PASS";
 }catch(e){document.title="FAIL "+e.message;}
});
</script>
"""


def run_browser(mock,check):
    chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        web = base / "frontend"
        shutil.copytree("frontend", web)
        index = web / "index.html"
        page = (
            index.read_text("utf8")
            .replace('src="/', 'src="')
            .replace('href="/', 'href="')
        )
        for width, theme in [(1300, "light"), (390, "dark")]:
            before = mock.replace(
                "window.confirm", f'localStorage.mode="{theme}";window.confirm'
            )
            index.write_text(
                page.replace("<head>", "<head>" + before).replace(
                    "</body>", check + "</body>"
                ),
                "utf8",
            )
            result = subprocess.run(
                [
                    str(chrome),
                    "--headless",
                    "--disable-gpu",
                    "--disable-background-networking",
                    "--no-first-run",
                    "--no-default-browser-check",
                    f"--user-data-dir={base / theme}",
                    f"--window-size={width},840",
                    "--virtual-time-budget=3500",
                    "--dump-dom",
                    index.as_uri(),
                ],
                check=True,
                capture_output=True,
                timeout=35,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            dom = result.stdout.decode("utf8", "replace")
            title = dom.partition("<title>")[2].partition("</title>")[0]
            assert title == "PASS", (title, dom.partition('id="toast"')[2][:100])
            print("PASS", theme, width, flush=True)


if __name__ == "__main__":
    run_browser(MOCK,CHECK)
