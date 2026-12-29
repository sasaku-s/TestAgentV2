// Render activity separately from the Markdown answer. A request is not a successful call.
const activity = {
  names: {
    search_knowledge_base: "检索知识库",
    list_data_tables: "查找数据表",
    describe_table: "读取表结构",
    query_data_table: "执行只读查询",
    remember_user_fact: "更新长期记忆",
    recall_user_facts: "召回记忆",
    clear_my_memories: "清空记忆",
    export_document_tool: "导出文档",
    web_search_tool: "搜索网页",
    fetch_webpage_tool: "读取网页",
  },
  status: {
    tool_requested: "等待执行",
    tool_cached: "复用本轮结果",
    tool_started: "执行中",
    tool_succeeded: "已完成",
    tool_failed: "未完成",
    tool_cancelled: "已取消",
    tool_waiting_approval: "等待确认",
  },
  update(node, event) {
    node.className = "tool " + event.kind;
    const name = this.names[event.name] || event.name;
    node.textContent =
      name +
      " · " +
      this.status[event.kind] +
      (event.elapsed_ms != null ? " · " + event.elapsed_ms + " ms" : "");
    if (event.kind === "tool_succeeded" && event.name === "remember_user_fact")
      btn(node, "查看记忆", () => manager.open(true), "mini");
  },
  live(before) {
    const rows = new Map();
    return (e) => {
      if (!this.status[e.kind]) return;
      if (!rows.has(e.id) || e.kind === "tool_requested") {
        const row = document.createElement("div");
        before.before(row);
        rows.set(e.id, row);
      }
      this.update(rows.get(e.id), e);
    };
  },
  metrics(node, m) {
    const box = el(node, "details", "", "metrics");
    const known = (n) => (n == null ? "未返回" : n.toLocaleString());
    const duration = (n) =>
      n == null ? "未记录" : (n / 1000).toFixed(2) + " 秒";
    const rate =
      m.input && m.cached != null
        ? ((100 * m.cached) / m.input).toFixed(1) + "%"
        : "未返回";
    el(
      box,
      "summary",
      duration(m.elapsed_ms) +
        " · " +
        (m.input == null || m.output == null
          ? "查看用量"
          : known(m.input + m.output) + " Tokens"),
    );
    el(
      box,
      "div",
      "主模型 " +
        m.requests +
        " 次 · 推理 " +
        duration(m.model_ms) +
        " · 输入 " +
        known(m.input) +
        " · 输出 " +
        known(m.output) +
        " · 缓存命中 " +
        known(m.cached) +
        " / " +
        rate,
    );
    if (m.contexts?.length) btn(node,"查看上下文",()=>inspectContext(m),"mini");
    if (m.retries != null) {
      el(box, "div",
        "重试 " + m.retries + " 次 · 等待 " + duration(m.wait_ms) +
        " · 工具请求 " + m.tool_calls + " 次 · 复用 " + m.tool_hits +
        " 次 · 工具累计 " + duration(m.tool_ms));
    }
  },
};

// Persist counts and references only. Resolve text under the current privacy settings.
async function inspectContext(metrics) {
  show("上下文与用量");
  const view=el(panel,"div");
  const steps=metrics.contexts;
  const count=(key)=>steps.reduce((n,c)=>n+c[key],0);
  el(view,"p","本轮自动检索 "+count("lookups")+" 次 · 复用 "+count("hits")+" 次 · 工具结果折叠 "+count("folded")+" 次");
  el(view,"p","下方为各次模型请求的估算值，含消息格式开销。当前输入完整保留。");
  const records=new Map();
  if(steps.some(c=>c.references.length) && state.modules.includes("memory")){
    try {
      const ids = [...new Set(steps.flatMap(step => step.references.map(ref => ref.id)))];
      const result = await api("manage/memory", {op:"references", ids});
      if(result.enabled) for(const x of result.items) if(x.active && !x.review && x.state!=="archived") records.set(x.id,x);
    } catch { el(view,"p","记忆详情暂不可用"); }
  }
  steps.forEach((c,index)=>{
    const section=el(view,"details","","cfg");
    section.open=index===steps.length-1;
    el(section,"summary","第 "+(index+1)+" 次请求 · 约 "+c.estimated.toLocaleString()+" Tokens");
    for(const [name,value] of [["系统说明",c.system],["工具定义",c.tools],...c.blocks,
      ["近期对话",c.history],["当前输入",c.user],["本轮推理与工具消息",c.loop]]){
      const row=el(section,"div","","line");
      el(row,"span",name);
      el(row,"b",value.toLocaleString());
    }
    if(c.skipped) el(section,"p","已跳过 "+c.skipped+" 个可选来源");
    for(const ref of c.references){
      const x=records.get(ref.id);
      el(section,"p",ref.kind+" · "+(ref.scope==="global"?"全局":"本区")+" · 得分 "+ref.score+(ref.pinned?" · 已固定":""));
      el(section,"div",x ? "当前内容 · "+x.content : "记录已不可用","quote");
    }
  });
}
