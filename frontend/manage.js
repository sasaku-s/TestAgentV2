// Shared list/detail layout. All content from files and memories goes through textContent.
const manager = (() => {
  let policy = {};
  const states = {active:"生效中", pending:"待办", completed:"已完成", deferred:"暂缓", archived:"已归档"};
  const modes = {manual:"手动记忆", suggest:"智能建议", auto:"自动记忆"};
  let memory = false,
    selected = "",
    tab = 0,
    items = [],
    enabled = true,
    poll,
    epoch = 0,
    searchable = false;
  const root = $("manager"),
    tabs = $("filters"),
    rows = $("records"),
    detail = $("inspector");
  const time = (n) =>
    n
      ? new Date(n * 1000).toLocaleString("zh-CN", {
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
        })
      : "—";
  const size = (n) =>
    n >= 1048576
      ? (n / 1048576).toFixed(1) + " MB"
      : Math.ceil(n / 1024) + " KB";
  const typeName = (k) =>
    ({ preference: "回答偏好", habit: "工作习惯", fact: "长期事实", profile:"用户画像", project:"项目记忆", episode:"情景记忆" })[k] || k;
  function close() {
    epoch++;
    clearTimeout(poll);
    root.hidden = true;
    body.classList.remove("managing");
    for (const id of ["files", "memories"]) $(id).classList.remove("chosen");
  }
  function action(parent, label, fn, cls = "", sym = "") {
    const button = btn(
      parent,
      label,
      async () => {
        button.disabled = true;
        try {
          await fn();
        } finally {
          button.disabled = false;
        }
      },
      cls,
      sym,
    );
    return button;
  }
  async function open(isMemory) {
    if (busy) return note("请等待本轮完成");
    close();
    fileCenter.close();
    memory = isMemory;
    selected = "";
    tab = 0;
    $("filter").value = "";
    if (mobile()) body.classList.add("closed");
    root.hidden = false;
    body.classList.add("managing");
    $(memory ? "memories" : "files").classList.add("chosen");
    $("managerTitle").textContent = memory ? "记忆中心" : "知识库";
    $("managerInfo").textContent = memory
      ? "仅对 " + user + " 生效，跨会话保留。"
      : "共享资料 · 管理工作区文档、数据表与检索索引。";
    $("filter").placeholder = memory
      ? "搜索记忆或来源对话"
      : "搜索文件名或来源路径";
    rows.replaceChildren();
    detail.replaceChildren();
    tabs.replaceChildren();
    $("commands").replaceChildren();
    $("quick").replaceChildren();
    await refresh();
  }
  function syncLabel(sync) {
    if (!sync) return "";
    return sync.status === "running"
      ? "正在增量同步…"
      : sync.status === "partial"
        ? "部分资料处理失败，请检查需处理项"
        : sync.finished
          ? "上次同步 " + time(sync.finished)
          : "尚未同步";
  }
  async function refresh() {
    const version = ++epoch;
    clearTimeout(poll);
    const result = await api(memory ? "manage/memory" : "manage/library");
    if (version !== epoch) return;
    renderResult(result);
  }
  function renderResult(result) {
    const bar = $("commands"),
      quick = $("quick");
    bar.replaceChildren();
    quick.replaceChildren();
    if (memory) {
      enabled = result.enabled;
      policy = {shared:result.shared, mode:result.mode};
      action(bar, "策略 · " + modes[result.mode], settings, "outline");
      items = result.items.map((x) => ({
        ...x,
        key: x.id,
        title: x.content,
        subtitle: typeName(x.kind),
        date: x.updated || x.created_at,
        status: x.review ? "待确认" : x.active === false ? "已停用" :
          ["episode","project"].includes(x.kind) ? states[x.state] : "已启用",
      }));
      action(
        bar,
        enabled ? "自动召回 · 开" : "自动召回 · 关",
        () => change({ op: "preference", enabled: !enabled }),
        enabled ? "primary" : "outline",
      );
      action(bar, "整理当前对话", async () => {
        if (!confirm("调用快速模型整理当前对话最近四轮的用户输入？可能产生费用。结果仅进入待确认列表。")) return;
        const result = await api("manage/propose", {confirm:true});
        tab = 1;
        $("filter").value = "";
        await refresh();
        note(result.added ? "新增 " + result.added + " 条建议" : "没有新的可用建议");
      }, "outline");
      action(bar, "添加记忆", () => edit(), "solid", "plus");
      action(
        quick,
        "清空本区",
        () => {
          if (confirm("确认清空 " + user + " 在当前工作区的全部记忆和候选？全局记忆及历史对话将保留。"))
            return change({ op: "clear", confirm: true });
        },
        "outline danger",
      );
      $("syncInfo").textContent = enabled
        ? (policy.shared ? "本区可使用全局记忆。" : "本区已关闭全局记忆。") + " 待确认和已归档记录不参与召回。"
        : "已暂停记忆召回，现有记录和历史对话保留。";
    } else {
      searchable = result.search;
      items = result.items.map((x) => ({
        ...x,
        key: x.source,
        title: x.name,
        date: x.modified,
        subtitle: x.type + " · " + size(x.size),
      }));
      action(bar, "同步资料", () => sync(), "outline");
      action(bar, "上传资料", () => $("upload").click(), "solid", "plus");
      if (searchable)
        action(quick, "检索测试", () => test(), "outline", "search");
      if (state.modules.includes("database"))
        action(bar, "表清单", async () => {
          const x = await api("files", { tables: true });
          show("数据表");
          el(panel, "p", x.tables.join("、") || "暂无数据表");
        });
      $("syncInfo").textContent = syncLabel(result.sync);
      if (result.sync.status === "running")
        poll = setTimeout(() => safe(refresh), 1400);
    }
    draw();
  }
  async function change(data) {
    const version = ++epoch;
    const result = await api("manage/memory", data);
    // 写接口已经返回了完整列表。切换页面后不再绘制旧请求的结果。
    if (version === epoch && memory) renderResult(result);
  }
  async function sync(source) {
    $("syncInfo").textContent = "正在同步，请稍候…";
    const r = source
      ? await api("manage/reindex", { source })
      : await api("sync");
    report(r);
    await refresh();
  }
  function badge(parent, x) {
    const span = el(parent, "span", "", "tile");
    span.innerHTML = icon(
      memory
        ? x.kind === "habit"
          ? "chat"
          : "bulb"
        : x.kind === "table"
          ? "chart"
          : "book",
    );
    span.dataset.tint = memory ? x.kind : x.type;
  }
  function status(parent, x) {
    el(
      parent,
      "span",
      x.status,
      "status " +
        (["已索引", "已启用"].includes(x.status)
          ? "good"
          : x.status === "已停用"
            ? "muted"
            : "warn"),
    );
  }
  function draw() {
    const categories = memory
      ? ["全部", "待确认", "用户画像", "长期记忆", "项目记忆", "情景记忆", "全局", "已停用"]
      : ["全部", "文档", "表格", "需处理"];
    const match = (x, i) =>
      !i ||
      (memory
        ? [true, x.review, x.kind==="profile", ["fact","preference","habit"].includes(x.kind),
           x.kind==="project", x.kind==="episode", x.scope==="global", x.active===false][i]
        : i === 3
          ? x.status !== "已索引"
          : x.kind === (i === 1 ? "doc" : "table"));
    tabs.replaceChildren();
    rows.replaceChildren();
    categories.forEach((name, i) =>
      btn(
        tabs,
        name + " " + items.filter((x) => match(x, i)).length,
        () => {
          tab = i;
          draw();
        },
        i === tab ? "selected" : "",
      ),
    );
    const query = $("filter").value.trim().toLowerCase();
    const visible = items.filter(
      (x) =>
        match(x, tab) &&
        [x.title, x.source, x.evidence, x.thread]
          .join(" ")
          .toLowerCase()
          .includes(query),
    );
    if (!visible.length) {
      el(
        rows,
        "p",
        query || tab
          ? "没有匹配的记录。"
          : memory
            ? "还没有长期记忆。点击「添加记忆」，或在聊天中告诉我需要记住什么。"
            : "还没有资料。上传文件，或把文档放入 docs 后同步。",
        "nothing",
      );
      detail.replaceChildren();
      return;
    }
    if (!visible.some((x) => x.key === selected)) selected = visible[0].key;
    const head = el(rows, "div", "", "record head");
    for (const t of [memory ? "记忆内容" : "资料名称", "状态", "最近更新"])
      el(head, "span", t);
    for (const x of visible) {
      const row = el(
        rows,
        "button",
        "",
        "record" + (x.key === selected ? " selected" : ""),
      );
      row.title = x.title;
      const entry = el(row, "div", "", "entry");
      badge(entry, x);
      const label = el(entry, "div");
      el(label, "b", x.title);
      el(
        label,
        "small",
        x.subtitle + (memory ? (x.scope==="global" ? " · 全局" : " · 本区") + (x.pinned ? " · 已固定" : "") : ""),
      );
      status(row, x);
      el(row, "small", time(x.date));
      row.onclick = () => {
        selected = x.key;
        draw();
        if (innerWidth < 1060) detail.scrollIntoView({ behavior: "smooth" });
      };
    }
    safe(() => inspect(visible.find((x) => x.key === selected)));
  }
  function line(name, value) {
    const r = el(detail, "div", "", "line");
    el(r, "small", name);
    el(r, "span", value);
  }
  async function inspect(x) {
    detail.replaceChildren();
    const title = el(detail, "div", "", "line");
    badge(title, x);
    status(title, x);
    el(detail, "h2", x.title);
    el(detail, "p", x.subtitle);
    if (memory) {
      line(
        "来源",
        x.external ? "其他工作区" : x.manual ? "手动维护" : x.thread ? "对话记录" : "旧版记录 · 来源未知",
      );
      line("最近更新", time(x.date));
      line("范围",x.scope==="global" ? "当前用户的所有共享工作区" : "仅当前工作区");
      line("重要度", Math.round(100*x.importance)+"%"+(x.pinned ? " · 已固定" : ""));
      if (x.external) el(detail,"p","来源在其他工作区，切换回原工作区可核对。");
      if (x.review) {
        el(detail,"p","这条建议尚未参与召回。请核对原文和适用范围。");
        action(detail,"确认保存",()=>change({op:"approve",id:x.id,confirm:true}),"solid");
      }
      if (x.evidence) {
        el(detail, "h3", "原始依据");
        el(detail, "div", x.evidence, "quote");
        btn(detail, "查看来源对话", () => openThread(x.thread), "mini", "chat");
      }
      const toggle = el(detail, "div", "", "line");
      el(toggle, "b", "允许在对话中使用");
      action(
        toggle,
        x.active === false ? "已停用" : "已启用",
        () => change({ op: "toggle", id: x.id, enabled: x.active === false }),
        x.active === false ? "outline" : "primary",
      );
      el(
        detail,
        "p",
        enabled && !x.review && x.state!=="archived" && x.active !== false
          ? "与当前问题相关时，可作为个人偏好或背景提供给模型。"
          : "此条当前不会被召回。",
      );
      const a = el(detail, "div", "", "actions");
      btn(a, "编辑记忆", () => edit(x), "outline", "edit");
      action(
        a,
        x.review ? "拒绝建议" : "忘记",
        () => {
          if (confirm(x.scope==="global" ? "从所有工作区删除这条全局记忆？原有聊天记录保留。" : "忘记这条记忆？原有聊天记录保留。"))
            return change({ op: "delete", id: x.id, confirm: true });
        },
        "danger",
      );
      return;
    }
    line("来源", x.source);
    line("索引内容", x.count + (x.kind === "doc" ? " 个片段" : " 张表"));
    if (x.error)
      el(
        detail,
        "p",
        "上次处理失败 · " +
          x.error +
          "。请检查文件格式、密码及模型配置后重新索引。",
        "danger",
      );
    if (x.status === "无有效内容")
      el(
        detail,
        "p",
        "没有可提取的文本或数据行。请检查文件是否过短、为空或为扫描件。",
      );
    const preview = el(detail, "section");
    el(preview, "p", "正在读取索引…");
    if (searchable && x.kind === "doc")
      btn(detail, "测试这份资料", () => test(x.source), "mini", "search");
    const a = el(detail, "div", "", "actions");
    action(a, "重新索引", () => sync(x.source), "outline");
    if (x.uploaded)
      action(
        a,
        "移除",
        async () => {
          if (confirm("永久移除共享上传文件 " + x.name + " 并同步？")) {
            report(await api("remove", { name: x.name }));
            await refresh();
          }
        },
        "danger",
      );
    const { items: parts } = await api("manage/preview", {
      source: x.source,
      kind: x.kind,
    });
    preview.replaceChildren();
    if (!parts.length) return;
    const select = el(preview, "select");
    const content = el(preview, "div", "", "quote");
    parts.forEach((part, i) =>
      select.add(
        new Option(
          part.table_name || "片段 " + (i + 1) + " · " + part.section,
          i,
        ),
      ),
    );
    select.onchange = () => {
      const part = parts[select.selectedIndex];
      content.textContent =
        part.text ||
        [
          part.row_count + " 行",
          part.columns.map((c) => c.name + " (" + c.type + ")").join(" · "),
          JSON.stringify(part.samples, null, 2),
        ].join("\n\n");
    };
    select.onchange();
  }
  function choice(label, values, value) {
    const field = el(panel,"label",label,"field");
    const select = el(field,"select");
    for (const [key,text] of Object.entries(values)) select.add(new Option(text,key));
    select.value=value;
    return select;
  }
  function settings(){
    show("记忆策略");
    const mode = choice("后台提取",modes,policy.mode);
    el(panel,"p","整理长对话摘要时提取用户原话。智能建议需确认。自动模式只追加普通事实、习惯和情景。手动模式关闭后台提取，仍可明确要求记住。");
    const shared = choice("当前工作区的全局记忆", {yes:"允许查看与召回",no:"关闭共享"},policy.shared?"yes":"no");
    el(panel,"p","关闭后隐藏全局记录。已写入的历史聊天和摘要仍保留。");
    action(panel,"保存策略",async()=>{
      await change({op:"policy",mode:mode.value,shared:shared.value==="yes"});
      dialog.close();
    },"primary");
  }
  function edit(x) {
    show(x ? "编辑记忆" : "添加个人记忆");
    const memo = el(panel, "textarea");
    memo.value = x?.content || "";
    memo.placeholder = "希望助手记住什么？";
    memo.maxLength = 2000;
    const kind = el(el(panel,"label","分类","field"), "select");
    for (const key of new Set(
      ["profile","preference", "habit", "fact","project","episode", x?.kind].filter(Boolean),
    ))
      kind.add(new Option(typeName(key), key));
    kind.value = x?.kind || "preference";
    const scope = choice("生效范围",{workspace:"仅本工作区",global:"全局 · 共享到其他工作区"},x?.scope||"workspace");
    const state = choice("项目或情景状态",states,x?.state||"active");
    const pin = choice("固定到上下文",{no:"按相关性和类型召回",yes:"固定"},x?.pinned?"yes":"no");
    const weight = el(el(panel,"label","重要度（0 至 100）","field"),"input");
    weight.type="number";
    weight.min=0;
    weight.max=100;
    weight.value=Math.round((x?.importance??.5)*100);
    function adjust(){
      const local = ["project","episode"].includes(kind.value);
      state.parentElement.hidden=!local;
      scope.disabled=local || !policy.shared || !!x?.review;
      if(scope.disabled) scope.value="workspace";
    }
    kind.onchange=()=>{
      if(!x && kind.value==="profile") scope.value="global";
      adjust();
    };
    adjust();
    action(
      panel,
      "保存",
      async () => {
        if(!weight.value || !weight.checkValidity()) return note("请填写 0 至 100 的整数");
        if(scope.value==="global" && x?.scope!=="global" && !confirm("共享给当前用户的其他工作区？原始对话不会跨区展示。")) return;
        if (!memo.value.trim()) return note("请输入记忆内容");
        tab = 0;
        $("filter").value = "";
        await change({
          op: x ? "edit" : "add",
          id: x?.id,
          type: kind.value, scope:scope.value, pinned:pin.value==="yes",
          importance:Number(weight.value)/100, state:state.parentElement.hidden ? "active" : state.value,
          content: memo.value,
        });
        dialog.close();
      },
      "primary",
    );
  }
  function test(source) {
    show("检索测试");
    el(panel, "p", source || "已索引的工作区资料 · 只检索，不调用聊天模型");
    const q = el(panel, "input");
    q.placeholder = "输入一个问题";
    const hits = el(panel, "div");
    const submit = action(
      panel,
      "开始检索",
      async () => {
        if (!q.value.trim()) return;
        hits.textContent = "检索中…";
        const result = await api("manage/search", { query: q.value, source });
        hits.replaceChildren();
        if (!result.hits.length) el(hits, "p", "未命中资料。");
        for (const hit of result.hits) {
          el(hits, "b", hit.source + " · " + hit.section);
          el(
            hits,
            "p",
            "关键词得分 " +
              (hit.bm25_score ?? "—") +
              " · 向量距离 " +
              (hit.distance ?? "—") +
              " · 重排 " +
              (hit.rerank_score ?? "未执行"),
          );
          el(hits, "div", hit.content, "quote");
        }
      },
      "primary",
    );
    q.onkeydown = (e) => {
      if (e.key === "Enter" && !e.isComposing) submit.click();
    };
    q.focus();
  }
  $("filter").oninput = draw;
  $("back").onclick = close;
  return { open, close, refresh };
})();
