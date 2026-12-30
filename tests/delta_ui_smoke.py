"""隔离浏览器中确认 DOM 增量更新和游标不连续时的全量回退。"""
from memory_ui_smoke import run_browser

MOCK = """
<script>
window.confirm=()=>true;
let states=0, turns=0;
window.fetch=async(path,req)=>{
 const data=JSON.parse(req.body);
 if(path==="/state"){
   states++;
   return new Response(JSON.stringify({modules:[],chats:{},messages:[{role:"human",text:"历史"}],revision:"old"}));
 }
 if(path==="/chat"){
   const previous=turns++?"wrong":"old";
   const delta={previous,revision:"new",messages:[
     {role:"human",text:data.text},
     {role:"ai",text:"完成",html:"<strong>完成</strong>",locator:{request_id:"new",message_index:1}}]};
   return new Response(JSON.stringify({kind:"turn_completed",delta})+"\\n");
 }
 return new Response(JSON.stringify(({"/setup/status":{},"/spaces/list":{active:"one",items:{one:{name:"模拟"}}},"/manage/index":{status:"idle"}})[path]||{}));
};
</script>
"""
CHECK = """
<script>
window.addEventListener("load",async()=>{
 try {
   await new Promise(r=>setTimeout(r,200));
   const el=document.getElementById("log"), first=el.firstElementChild, before=states;
   await run("chat",{text:"问题"});
   if(!first||first!==el.firstElementChild||states!==before||!el.querySelector("strong"))throw Error("delta");
   await run("chat",{text:"第二轮"});
   if(states!==before+1||el.firstElementChild===first)throw Error("fallback");
   document.title="PASS";
 }catch(e){document.title="FAIL "+e.message}
});
</script>
"""

if __name__ == "__main__":
    run_browser(MOCK, CHECK)
