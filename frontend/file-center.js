"use strict";
// Export requests carry a turn locator only. The server owns the archived text.
const fileCenter = (() => {
  const root = $("fileCenter");
  const formats = {docx:"Word", pdf:"PDF", md:"Markdown"};
  const modes = {quick:"快捷导出", smart:"智能导出", convert:"格式转换", legacy:"已有文件"};
  const call = (op, data={}) => api("manage/exports",{op,...data});
  const preference = () => "downloadAfterExport:" + user;
  const auto = () => localStorage.getItem(preference()) !== "no";
  const row = parent => el(parent,"div","","fc-row");
  const hint = (parent,text) => el(parent,"small",text,"fc-hint");
  let saving = false, revision = 0;

  function check(parent,text,value) {
    const label=el(parent,"label","","fc-check");
    const input=el(label,"input");
    input.type="checkbox";
    input.checked=value;
    el(label,"span",text);
    return input;
  }
  function autoSetting(parent) {
    const box=check(parent,"完成后自动下载",auto());
    box.onchange=()=>localStorage.setItem(preference(),box.checked?"yes":"no");
  }
  function choice(parent,label,items) {
    const select=el(parent,"select","","fc-select");
    select.setAttribute("aria-label",label);
    for(const [key,name] of Object.entries(items)) el(select,"option",name).value=key;
    return select;
  }
  async function download(name,ids) {
    const response=ids ? await req("manage/file-zip",{ids}) : await req("download",{name});
    const a=document.createElement("a");
    a.href=URL.createObjectURL(await response.blob());
    a.download=name;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }

  // Use a single in-flight submission even when the user closes and reopens the dialog.
  async function save(op,data,after) {
    if(saving) return note("正在生成文档，请稍候");
    const current=panel.firstChild, profile=user, shouldDownload=auto();
    saving=true;
    try {
      note(data.mode==="smart"?"模型正在整理正文…":"正在本地生成…");
      const result=await call(op,data);
      if(profile!==user) return;
      if(current===panel.firstChild && dialog.open) dialog.close();
      if(after) await after(result.id);
      if(shouldDownload) {
        try { await download(result.filename); }
        catch { return note("文件已保存，请到文件中心重新下载"); }
      }
      setTimeout(()=>note("已保存到文件中心 · "+result.filename),80);
    } finally {saving=false;}
  }

  function options(locator,smart) {
    show(smart?"智能导出":"快捷导出选项");
    const form=el(panel,"div","","fc-form");
    hint(form,smart?"将这条回答和要求发给已配置的快速模型，可能产生费用和内容变化。":"仅在本地排版，默认保留原文。");
    let instruction;
    if(smart) {
      instruction=el(form,"textarea");
      instruction.placeholder="整理要求，例如改成包含行动清单的会议纪要";
      instruction.maxLength=1000;
    }
    const title=el(form,"input");
    title.placeholder="文档标题（留空自动提取）";
    title.maxLength=100;
    const line=row(form);
    const format=choice(line,"格式",formats);
    const style=choice(line,"排版",{standard:"标准排版",compact:"紧凑排版"});
    const layout=row(form);
    const headings=check(layout,"标题层级",true);
    const tables=check(layout,"表格样式",true);
    const code=check(layout,"代码样式",true);
    format.onchange=()=>layout.hidden=style.hidden=format.value==="md";
    const extra=row(form);
    const date=check(extra,"附生成日期",false);
    const source=check(extra,"附来源会话编号",false);
    autoSetting(form);
    btn(form,smart?"确认调用模型并导出":"本地导出",()=>save("generate",{
      ...locator,mode:smart?"smart":"quick",confirm:smart,format:format.value,
      title:title.value,instruction:instruction?.value,
      options:{style:style.value,headings:headings.checked,tables:tables.checked,
        code:code.checked,date:date.checked,source:source.checked}
    }),"primary","download");
  }

  function attach(node,{locator}) {
    node.dataset.request=locator.request_id;
    node.dataset.index=locator.message_index;
    btn(node,"导出",()=>{
      show("快捷导出");
      hint(panel,"原文直接生成文件，无需请求模型。");
      const line=row(panel);
      for(const [format,name] of Object.entries(formats))
        btn(line,name,()=>save("generate",{...locator,format,mode:"quick"}),"fc-pill");
      btn(panel,"更多导出选项",()=>options(locator,false),"row","settings");
      autoSetting(panel);
    },"fc-link","download");
    btn(node,"智能导出",()=>options(locator,true),"fc-link","edit");
  }

  function focus(source) {
    const target=[...$("log").querySelectorAll("[data-request]")].find(node=>
      node.dataset.request===source.request &&
      (source.index==null || node.dataset.index===String(source.index)));
    if(!target) return note("来源回答已不可用");
    target.scrollIntoView({block:"center"});
    target.animate([{background:"var(--active)"},{background:"transparent"}],1600);
  }

  function close() {
    revision++;
    root.hidden=true;
    root.replaceChildren();
    body.classList.remove("filesMode");
    $("exports").classList.remove("chosen");
  }

  async function open() {
    if(busy) return note("请等待本轮完成");
    manager.close();
    spaces.close();
    dialog.close();
    close();
    const version=revision;
    if(mobile()) body.classList.add("closed");
    root.hidden=false;
    body.classList.add("filesMode");
    $("exports").classList.add("chosen");
    const header=el(root,"header");
    btn(header,"",toggle,"icon menu","menu").title="展开侧栏";
    el(header,"strong","文件中心");
    el(header,"div","","fill");
    btn(header,"",()=>$("theme").click(),"icon","moon").title="切换主题";
    btn(header,"返回对话",close,"fc-pill","chat");
    const wrap=el(root,"div","","fc-wrap");
    const tools=row(wrap);
    const search=el(tools,"input","","fc-search");
    search.placeholder="搜索文件名、标题或来源对话";
    const kind=choice(tools,"文件格式",{all:"全部格式",...formats});
    const sort=choice(tools,"生成时间",{desc:"最新在前",asc:"最早在前"});
    btn(tools,"打开目录",()=>call("open"),"fc-pill","folder");
    btn(tools,"刷新",()=>refresh());
    const batch=row(wrap);
    const grid=el(wrap,"div","","fc-grid");
    const list=el(grid,"div","","fc-list");
    const detail=el(grid,"div","","fc-detail");
    hint(list,"正在读取文件…");
    const selected=new Set();
    let items=[],active="",serial=0;
    const origin=x=>x.source && state.chats?.[x.source.thread];
    const valid=()=>version===revision;
    const stamp=x=>new Date(x.created*1000).toLocaleString();
    function update(data,id) {
      if(!valid()) return;
      items=data.items;
      selected.clear();
      active=id||active;
      render();
    }
    async function refresh(id) {
      const n=++serial;
      const data=await call("list");
      if(n===serial) update(data,id);
    }
    async function remove(ids) {
      if(!confirm("确认永久删除所选 "+ids.length+" 个文件？聊天记录将保留。")) return;
      ++serial;
      update(await call("delete",{ids,confirm:true}));
    }
    function rename(x) {
      show("重命名文件");
      const field=el(panel,"input");
      field.value=x.filename.slice(0,x.filename.lastIndexOf("."));
      field.maxLength=100;
      hint(panel,"保留原扩展名，不修改文档正文。");
      btn(panel,"保存",async()=>{
        ++serial;
        const data=await call("rename",{id:x.id,title:field.value});
        if(panel.contains(field)) dialog.close();
        update(data,x.id);
      },"primary");
    }
    async function preview(x) {
      const data=await call("preview",{id:x.id});
      if(!valid()) return;
      show("正文预览");
      hint(panel,x.filename+(data.truncated?" · 仅前 50000 字":""));
      el(panel,"pre",data.text||"未提取到文字，请下载原文件。","fc-preview");
    }
    function convert(x) {
      show("转换为新文件");
      hint(panel,x.mode==="legacy"?"从旧文件提取文字，可能丢失图片和版式。":"使用保存的正文重新排版，不调用模型。");
      const line=row(panel);
      for(const [format,name] of Object.entries(formats))
        if(format!==x.format) btn(line,name,()=>save("convert",{id:x.id,format},refresh),"fc-pill");
      autoSetting(panel);
    }
    function details(x) {
      detail.replaceChildren();
      detail.hidden=!x;
      if(!x) return;
      hint(detail,formats[x.format]+"  ·  "+modes[x.mode]);
      el(detail,"h2",x.title);
      el(detail,"div",x.filename);
      hint(detail,[stamp(x),Math.ceil(x.size/1024)+" KB",x.chars==null?"":x.chars+" 字"].filter(Boolean).join(" · "));
      if(origin(x)) {
        hint(detail,"来源对话 · "+origin(x));
        btn(detail,"定位原回答",()=>openThread(x.source.thread,x.source),"fc-link","chat");
      } else hint(detail,x.source?"来源对话已不可用":"无来源记录");
      const line=row(detail);
      btn(line,"下载",()=>download(x.filename),"primary","download");
      btn(line,"预览",()=>preview(x),"fc-pill");
      btn(line,"转换格式",()=>convert(x),"fc-pill");
      btn(line,"重命名",()=>rename(x),"fc-pill");
      btn(line,"删除",()=>remove([x.id]),"fc-delete");
    }
    function render() {
      const q=search.value.trim().toLowerCase();
      const visible=items.filter(x=>(kind.value==="all"||x.format===kind.value) &&
        [x.filename,x.title,origin(x),x.source?.thread].some(v=>v?.toLowerCase().includes(q)));
      if(sort.value==="asc") visible.reverse();
      const current=visible.find(x=>x.id===active)||visible[0];
      active=current?.id;
      list.replaceChildren();
      if(!visible.length) hint(list,items.length?"没有匹配的文件":"暂无文件。在回答下点击「导出」即可保存到这里。");
      function actions() {
        batch.replaceChildren();
        const all=check(batch,"全选 · "+visible.length,!!visible.length&&selected.size===visible.length);
        all.indeterminate=selected.size>0&&selected.size<visible.length;
        all.onchange=()=>{
          for(const x of visible) all.checked?selected.add(x.id):selected.delete(x.id);
          render();
        };
        if(selected.size) {
          btn(batch,"打包下载 ("+selected.size+")",()=>download("TestAgent-files.zip",[...selected]),"fc-pill");
          btn(batch,"删除所选",()=>remove([...selected]),"fc-delete");
        }
      }
      for(const x of visible) {
        const entry=el(list,"div","","fc-entry"+(x===current?" chosen":""));
        const box=check(entry,"",selected.has(x.id));
        box.setAttribute("aria-label","选择 "+x.filename);
        box.onchange=()=>{box.checked?selected.add(x.id):selected.delete(x.id);actions();};
        const b=btn(entry,"",()=>{
          active=x.id;
          list.querySelector(".chosen")?.classList.remove("chosen");
          entry.classList.add("chosen");
          details(x);
          if(grid.clientWidth<680) detail.scrollIntoView({block:"nearest"});
        });
        el(b,"b",x.format.toUpperCase());
        const info=el(b,"span");
        el(info,"span",x.filename);
        hint(info,modes[x.mode]+" · "+stamp(x));
      }
      actions();
      details(current);
    }
    search.oninput=kind.onchange=sort.onchange=()=>{selected.clear();render();};
    await refresh();
  }
  return {attach,focus,open,close};
})();
