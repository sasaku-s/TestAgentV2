// 工作区操作只在用户确认后提交。原生文件夹选择由本机服务提供。
const spaces = (() => {
  let catalog, poll, tab=0;
  const area=$("workspace");
  const current=()=>catalog.items[catalog.active];
  const call=(op,d={})=>api("spaces/"+op,d);
  const field=(parent,name,value="")=>{
    const label=el(parent,"label",name,"field");
    const box=el(label,"input");
    box.value=value;
    return box;
  };
  function check(parent,text,on){
    const label=el(parent,"label","","wsCheck");
    const box=el(label,"input");
    box.type="checkbox";box.checked=on;
    label.append(text);
    return box;
  }
  function close(){
    clearTimeout(poll);
    area.hidden=true;
    body.classList.remove("workspaceMode");
    $("workspaceBtn").classList.remove("chosen");
  }
  async function commit(op,data){
    if(busy)return note("请等待当前回复完成");
    if(state.active && !confirm("当前有未完成任务。保留进度并继续？"))return;
    const result=await call(op,data);
    sessionStorage.setItem("wsPanel","yes");
    if(result.active!==catalog.active)sessionStorage.removeItem("thread");
    location.reload();
  }
  function rename(create){
    show(create?"新建工作区":"编辑工作区");
    const name=field(panel,"名称",create?"":current().name);
    name.maxLength=32;
    el(panel,"p",create?"独立保存资料索引、对话、记忆和导出。默认没有挂载目录。":"修改名称不移动资料。");
    btn(panel,"保存",()=>commit(create?"create":"rename",{name:name.value}),"primary");
    name.focus();
  }
  function choose(){
    show("切换工作区");
    for(const [id,item] of Object.entries(catalog.items)){
      btn(panel,item.name+(id===catalog.active?" · 当前":""),()=>id===catalog.active?dialog.close():commit("switch",{id}),"row");
    }
    btn(panel,"＋ 新建工作区",()=>rename(true),"primary");
  }
  function mount(m={}){
    show(m.id?"目录规则":"挂载文件夹");
    const row = el(panel, "div", "", "folderPath");
    const path = field(row, "本地绝对路径", m.path);
    path.placeholder = "粘贴路径或选择文件夹";
    const name = field(panel, "显示名称（可选）", m.name);
    const leaf = (value) => value.split(/[\\/]/).filter(Boolean).pop() || "";
    // 预热失败不影响粘贴路径；点击时仍会尝试重新启动选择器。
    call("prepare-picker").catch(() => {});
    const browse = btn(row, "选择文件夹", async () => {
      const label = browse.querySelector("span");
      browse.disabled = preview.disabled = true;
      label.textContent = "正在打开…";
      browse.setAttribute("aria-busy", "true");
      try {
        const { path: picked } = await call("pick");
        if (!picked || !path.isConnected || !dialog.open) return;
        if (!name.value.trim() || name.value === leaf(path.value))
          name.value = leaf(picked);
        path.value = picked;
      } finally {
        browse.disabled = preview.disabled = false;
        label.textContent = "选择文件夹";
        browse.removeAttribute("aria-busy");
      }
    }, "folderBrowse", "folder");
    const deep=check(panel,"包含子目录",m.deep??true);
    const hidden=check(panel,"忽略隐藏文件和目录",m.hidden??true);
    const types=el(panel,"div","","wsTypes");
    const ext=["md","txt","pdf","docx","csv","xlsx"].map(x=>[x,check(types,x,m.types?.includes(x)??true)]);
    const exclude=field(panel,"排除规则（分号分隔，如 *.bak;私人/*）",m.exclude);
    el(panel,"p","始终跳过链接、.git、.obsidian、临时文件和依赖目录。只读取本机文件。");
    const preview = btn(panel,"预览扫描范围",async()=>{
      const d={id:m.id,path:path.value,name:name.value,deep:deep.checked,hidden:hidden.checked,exclude:exclude.value,types:ext.filter(x=>x[1].checked).map(x=>x[0])};
      const r=await call("preview",d);
      show("确认挂载");
      el(panel,"p",d.path);
      el(panel,"strong","匹配 "+r.count+" 份文件，预览前 5 份");
      for(const x of r.sample)el(panel,"p",x);
      el(panel,"p","确认后将启用目录并同步。使用远程向量、重排或对话服务时，相关资料会发送给对应服务。");
      btn(panel,"返回修改",()=>mount(d));
      btn(panel,"确认挂载",()=>commit("mount",d),"primary");
    },"primary");
  }
  async function sync(mount){
    await api("workspace-sync",{mount});
    dialog.close();tab=2;await open();
  }
  function options(m){
    show(m.name);el(panel,"p",m.path);
    btn(panel,"打开文件夹",()=>call("open",{id:m.id}),"row");
    btn(panel,"编辑路径与规则",()=>mount(m),"row");
    btn(panel,m.enabled?"暂停同步与检索":"恢复目录",()=>commit("toggle",{id:m.id}),"row");
    if(m.enabled)btn(panel,"重建本目录索引",()=>sync(m.id),"row");
    btn(panel,"解除挂载",()=>confirm("移除活动索引中的关联？磁盘原文件和历史对话不会删除。")&&commit("detach",{id:m.id}),"row");
  }
  function models(root,w){
    el(root,"p","默认继承全局模型。API 地址与密钥在设置与偏好中管理。");
    const fields={};
    for(const [key,label,last] of [["EMBED","向量检索","hash"],["RERANK","重排","none"]]){
      const wrap=el(root,"label",label,"field");
      const select=el(wrap,"select");
      for(const [v,t] of [["","继承全局"],["onnx","本地 ONNX"],["local","本地 Sentence Transformers"],["api","远程 API"],[last,last==="hash"?"Hash":"关闭"]])select.add(new Option(t,v));
      select.value=w.models[key+"_PROVIDER"]||"";
      fields[key]=select;
      fields[key+"_MODEL"]=field(root,label+"模型名（API 或本地自定义，留空继承）",w.models[key+"_MODEL"]);
    }
    btn(root,"配置全局 API 地址与密钥",modelSettings,"mini");
    btn(root,"保存检索设置",()=>confirm("向量模型变更需要重新索引，远程服务将收到资料片段。确定继续？")&&commit("models",Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,v.value]))),"primary");
  }
  const labels={running:"正在同步",done:"同步完成",partial:"部分资料未索引",idle:"等待同步",cancelled:"已取消"};
  const phases={scan:"扫描目录",hash:"核对文件",parse:"解析文件",split:"文档分块",api:"等待向量 API",embed:"计算向量",schema:"表结构",write:"写入索引",bm25:"构建关键词索引",finish:"校验结果",readers:"等待已有检索完成"};
  const reasons={NoTextLayer:"未提取到文字，疑似扫描件，请先识别文字再重试",missing:"资料目录不可用，已保留旧索引",reconcile:"清单已变化，请点击立即同步",auth:"鉴权失败",quota:"服务额度不足",network:"网络中断或超时",temporary:"服务暂不可用",rate_limit:"API 限流",capacity:"本地配额等待",wait_budget:"超出等待预算",PermissionError:"文件访问被拒绝",FileNotFoundError:"文件已移走，请立即同步",BadZipFile:"文档容器损坏",FileDataError:"文档无法解析",TimeoutError:"请求超时",failed:"处理失败"};
  const reason=key=>reasons[key]||key;
  const moduleName=key=>({knowledge:"文档",database:"表格",scan:"准备"})[key]||key;
  function headline(x){
    if(x.cancelling)return "等待安全停止";
    if(x.stalled)return "疑似停滞 · "+x.progress_age+" 秒无进展";
    if(x.status==="partial"&&x.pages_without_text&&!x.failure_count&&!x.issues?.length)return "部分页面无文字 · 查看同步记录";
    if(x.status!=="running")return labels[x.status]||"未知状态";
    const wait=x.waits?.[0];
    return (moduleName(x.stage)||"同步")+" · "+(wait?reason(wait.reason):phases[x.phase]||"处理中");
  }
  function badge(x){
    const b=$("indexBadge");
    b.dataset.running=x?.status==="running"?"yes":"no";
    b.hidden=!x?.status||x.status==="idle";
    if(b.hidden)return;
    b.classList.toggle("indexWarning",x.stalled||x.status==="partial");
    b.textContent=headline(x)+(x.status==="running"&&x.total_files?"  "+x.processed_files+"/"+x.total_files:"");
    b.title="打开同步记录";
  }
  // 侧栏只取轻量状态，工作区打开后由同一份详情快照更新。
  async function watchIndex(first=true){
    try {
      if(area.hidden&&(first||!document.hidden))badge(await api("manage/index"));
    }catch{$("indexBadge").textContent="同步状态暂不可用";}
    finally{
      const running=area.hidden&&$("indexBadge").dataset.running==="yes";
      setTimeout(()=>watchIndex(false),running?2000:10000);
    }
  }
  async function control(op,x){
    if(op==="cancel"&&!confirm("在安全边界停止？已提交的文件会保留，后续可点击立即同步。"))return;
    if(op==="retry"&&!confirm("重试失败文件？向量服务可能产生调用费用。"))return;
    await api("manage/index-control",{op,job:x.job});
    await open();
  }
  async function downloadReport(){
    const response=await req("manage/index-report");
    const a=document.createElement("a");
    a.href=URL.createObjectURL(await response.blob());
    a.download="TestAgentV2-index-report.json";
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }
  function progress(parent,x){
    const box=el(parent,"section","","indexPanel");
    el(box,"strong",headline(x));
    if(x.job){
      const files=x.processed_files+" / "+x.total_files+" 已发现文件";
      const chunks=x.embedded_chunks+" / "+x.total_chunks+" 向量（已完成 / 已发现）";
      el(box,"p",files+"　·　"+chunks);
      if(x.total_files){
        const bar=el(box,"progress");
        bar.max=x.total_files;bar.value=x.processed_files;
      }
      el(box,"p","耗时 "+x.elapsed+" 秒 · API 超时 "+x.timeouts+" 次 · 重试 "+x.retries+" 次"+(x.status==="running"?" · 最近进展 "+x.progress_age+" 秒前 · 线程活动 "+x.heartbeat_age+" 秒前":""));
      if(x.stalled)el(box,"p","可能在等待大文件、模型或网络响应。当前阶段 "+(phases[x.phase]||x.phase)+"，尚不能确认卡死。");
      for(const wait of x.waits)el(box,"p",reason(wait.reason)+" · 等待 "+wait.seconds+" 秒 · 重试 "+wait.attempt+"/"+wait.maximum);
      if(x.blocked.length)el(box,"p",x.blocked.map(moduleName).join("、")+"检索暂停，普通聊天仍可用。");
      if(x.fallback.length)el(box,"p",x.fallback.map(moduleName).join("、")+"沿用上次完整索引，内容可能过期。");
      if(x.status==="running"&&!x.cancelling)btn(box,"取消同步",()=>control("cancel",x),"mini");
      if(x.retryable)btn(box,"仅重试失败文件",()=>control("retry",x),"primary");
      if(x.pages_without_text)el(box,"p","索引中有 "+x.pages_without_text+" 页未提取到文字，请核对空白页或先做文字识别后重新同步。最多显示 100 份文件，每份显示前 20 个页码。");
      for(const w of x.page_warnings||[])el(box,"p",w.source+" · "+w.count+" 页无文字，已跳过页码 "+w.pages.join("、")+(w.count>w.pages.length?"…":""));
      for(const issue of x.issues||[])el(box,"p",moduleName(issue.stage)+" · "+reason(issue.reason)+(issue.ref?" · 编号 "+issue.ref:""));
      if(x.failure_count)el(box,"p","失败 "+x.failure_count+" 项，最多显示前 100 项");
      for(const f of x.failures)el(box,"p",f.source+" · "+(phases[f.phase]||f.phase)+" · "+reason(f.reason)+(f.ref?" · 编号 "+f.ref:""));
    }
    btn(box,"导出索引诊断报告",downloadReport,"mini");
    btn(box,"导出运行日志",downloadDiagnostics,"mini");
  }
  async function open(){
    if(busy)return note("请先等待当前任务完成");
    clearTimeout(poll);
    fileCenter.close();manager.close();dialog.close();
    if(mobile())body.classList.add("closed");
    body.classList.add("workspaceMode");area.hidden=false;
    $("workspaceBtn").classList.add("chosen");
    area.replaceChildren();
    const root=el(area,"div","","wsRoot");
    const top=el(root,"div","","wsLine");
    btn(top,"← 返回聊天",close);
    el(top,"strong","工作区管理","wsGrow");
    btn(top,"＋ 新建工作区",()=>rename(true),"primary");
    const w=current();
    if(!w){
      el(root,"p","还没有工作区。创建后可以挂载本机资料目录。");
      return;
    }
    const tabs=el(root,"div","","wsTabs");
    ["资料目录","检索模型","同步记录"].forEach((x,i)=>btn(tabs,x,()=>{tab=i;return open()},i===tab?"selected":""));
    const banner=el(root,"div","","wsLine wsBanner");
    const title=el(banner,"div","","wsGrow");
    el(title,"strong",w.name);
    const summary=el(title,"div","正在读取状态…");
    btn(banner,"编辑",()=>rename(false));
    btn(banner,"切换工作区",choose);
    const startButton=state.setup?null:btn(banner,"立即同步",()=>sync(),"primary");
    const rows={};
    if(tab===1)models(root,w);
    if(tab===0){
      const strip=el(root,"div","","wsLine");
      el(strip,"b","挂载目录 · 只读","wsGrow");
      btn(strip,"＋ 挂载文件夹",()=>mount(),"mini");
      for(const path of catalog.legacy_dirs)el(root,"p","原配置目录 · "+path);
      for(const m of w.mounts){
        const row=el(root,"div","","wsLine wsRow");
        el(row,"span","","wsFolder").innerHTML=icon("folder");
        const info=el(row,"div","","wsGrow");
        el(info,"b",m.name);el(info,"div",m.path);
        rows[m.id]=el(row,"small",m.enabled?"已启用":"已暂停");
        btn(row,"管理",()=>options(m),"mini");
      }
      if(!w.mounts.length)el(root,"p","暂无手动挂载的文件夹。");
      const watcher=check(root,"自动监听已启用目录（每 10 秒检查一次）",w.watch);
      watcher.onchange=()=>safe(()=>commit("watch",{enabled:watcher.checked}));
      el(root,"p","暂停后该目录不参与新检索；解除挂载不会修改源文件。已写入对话的内容仍会保留。");
    }
    const logs=el(root,"div");
    async function refresh(){
      if(!root.isConnected||area.hidden)return;
      const s=await api("workspace-status");
      if(!root.isConnected||area.hidden)return;
      if(s.setup){summary.textContent="请先配置对话模型并重启服务";btn(banner,"配置全局模型",modelSettings,"primary");return}
      badge(s.index);
      if(startButton)startButton.disabled=s.index.status==="running";
      summary.textContent=w.mounts.length+" 个挂载目录 · "+headline(s.index)+" "+(s.issue||"");
      for(const [id,node] of Object.entries(rows)){
        const count=s.counts[id];
        node.textContent=count==null?"已暂停":count<0?"目录不可用":count+" 份文件 · 已启用";
      }
      if(tab===2){
        logs.replaceChildren();
        progress(logs,s.index);
        if(!s.logs.length)el(logs,"p","暂无同步记录");
        for(const r of s.logs)el(logs,"p",r.time+"　"+labels[r.status]+" · 更新 "+r.updated+" · 失败 "+r.failed+(r.pages_without_text?" · 无文字页 "+r.pages_without_text:"")+" "+r.errors.join(" "));
      }
      poll=setTimeout(()=>safe(refresh),s.index.status==="running"?1500:10000);
    }
    await refresh();
  }
  async function init(){
    catalog=await call("list");
    window.wsVersion=catalog.version;
    $("spaceSwitch").textContent=(current()?.name||"新建工作区")+"　⌄";
    $("spaceSwitch").onclick=()=>current()?choose():rename(true);
    $("indexBadge").onclick=()=>safe(()=>{tab=2;return open()});
    $("workspaceBtn").onclick=()=>safe(open);
    $("recent").addEventListener("click",close,true);
    for(const key of ["new","files","memories","exports"])$(key).addEventListener("click",close,true);
    const displayPanel=!current()||sessionStorage.wsPanel;
    sessionStorage.removeItem("wsPanel");
    if(displayPanel) {
      body.classList.add("workspaceMode");
      area.hidden=false;
      el(area,"p","正在加载工作区…","wsRoot");
    }
    try { await load(); } finally { if(displayPanel) await open(); }
    if(current()&&!state.setup)watchIndex();
  }
  return {init,close};
})();
safe(async () => {
  const setup = await api("setup/status");
  if (setup.needed) return onboarding(setup);
  await spaces.init();
});
