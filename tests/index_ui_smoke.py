"""Offline UI smoke for the status badge and job-scoped controls."""
from memory_ui_smoke import run_browser

MOCK = """
<script>
window.confirm=()=>true;
const indexFixture={status:"running",job:"job1",stage:"knowledge",phase:"api",processed_files:3,total_files:8,embedded_chunks:6,total_chunks:10,elapsed:150,heartbeat_age:2,progress_age:130,stalled:true,retries:1,timeouts:1,waits:[{reason:"rate_limit",seconds:4,attempt:1,maximum:3}],blocked:["knowledge"],fallback:[],failures:[]};
let calls=[];
window.fetch=async(path,req)=>{
 const data=JSON.parse(req.body);
 if(path==="/manage/index-control"){
   calls.push([data.job,data.op]);
   Object.assign(indexFixture,{status:"partial",stalled:false,retryable:true,job:"job2",waits:[],pages_without_text:1,page_warnings:[{source:"模拟.pdf",count:1,pages:[2]}],failure_count:1,failures:[{source:"模拟.txt",phase:"parse",reason:"PermissionError",ref:"1234"}]});
 }
 const responses={
  "/setup/status":{}, "/spaces/list":{active:"one",items:{one:{name:"模拟工作区",mounts:[]}}},
  "/state":{modules:["knowledge"],chats:{},messages:[]},
  "/manage/index":indexFixture,"/workspace-status":{index:indexFixture,counts:{},logs:[]}
 };
 return new Response(JSON.stringify(responses[path]||{}));
};
</script>
"""
CHECK = """
<script>
window.addEventListener("load",async()=>{
 const tick=()=>new Promise(r=>setTimeout(r,100));
 const click=async text=>{
   const button=[...document.querySelectorAll("button")].find(b=>b.textContent.trim()===text);
   if(!button)throw Error(text);
   button.click();await tick();
 };
 try{
   await tick();
   const badge=document.querySelector("#indexBadge");
   if(badge.hidden||!badge.textContent.includes("疑似停滞"))throw Error("badge "+badge.outerHTML);
   badge.click();await tick();
   const panel=()=>document.querySelector(".indexPanel");
   if(!panel().textContent.includes("API 限流")||panel().scrollWidth>panel().clientWidth+1)throw Error("progress");
   await click("取消同步");
   if(!panel().textContent.includes("模拟.txt"))throw Error("detail");
   if(!panel().textContent.includes("模拟.pdf")||!panel().textContent.includes("页码 2"))throw Error("PDF warning");
   await click("仅重试失败文件");
   if(calls.flat().join()!=="job1,cancel,job2,retry")throw Error("job");
   document.title="PASS";
 }catch(e){document.title="FAIL "+e.message;}
});
</script>
"""

if __name__=="__main__":
    run_browser(MOCK,CHECK)
