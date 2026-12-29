"""Exercise export controls in the same isolated Chrome harness as memory management."""

from memory_ui_smoke import run_browser

MOCK = """
<script>
window.confirm=()=>true;
localStorage.profileName="demo";
localStorage.setItem("downloadAfterExport:demo","no");
const locator={request_id:"req",message_index:1};
const example={filename:"日报.md",format:"md",title:"日报",size:30,mode:"quick",created:123,
 id:"test",source:{thread:"session",request:"req",index:1}};
const calls=[];
window.fetch=async(path,req)=>{
 const data=JSON.parse(req.body);
 const responses={
  "/setup/status":{}, "/spaces/list":{active:"one",items:{one:{name:"模拟工作区"}}},
  "/state":{modules:["export"],chats:{session:"日报来源"},messages:[{role:"ai",text:"模拟",html:"模拟",locator}]},
  "/manage/exports":{...example,items:[example],text:"<b>纯文字</b>"}
 };
 if(path==="/manage/exports")calls.push(data);
 return new Response(JSON.stringify(responses[path]||{}));
};
</script>
"""

CHECK = """
<script>
window.addEventListener("load",async()=>{
 const tick=()=>new Promise(r=>setTimeout(r,80));
 async function click(text,scope="body"){
   const b=[...document.querySelectorAll(scope+" button")].find(x=>x.textContent.trim()===text);
   if(!b)throw Error(text);
   b.click(); await tick();
 }
 try{
   await tick();
   await click("导出");
   await click("Markdown","#panel");
   if(calls.length!==1||calls[0].request_id!=="req"||calls[0].format!=="md"||calls[0].content)throw Error("locator");
   await click("智能导出");
   if(calls.length!==1)throw Error("unconfirmed");
   await click("确认调用模型并导出","#panel");
   if(!calls[1].confirm||calls[1].mode!=="smart")throw Error("mode");
   await click("文件中心");
   const root=document.querySelector("#fileCenter");
   if(root.hidden||root.scrollWidth>root.clientWidth+1)throw Error("layout");
   await click("预览","#fileCenter");
   if(document.querySelector(".fc-preview").textContent!=="<b>纯文字</b>")throw Error("preview");
   document.querySelector("dialog").close();
   document.querySelector(".fc-entry input").click();
   if(!root.textContent.includes("打包下载 (1)"))throw Error("batch");
   await click("定位原回答","#fileCenter");
   if(!root.hidden||sessionStorage.thread!=="session")throw Error("jump");
   document.title="PASS";
 }catch(e){document.title="FAIL "+e.message;}
});
</script>
"""

if __name__ == "__main__":
    run_browser(MOCK, CHECK)
