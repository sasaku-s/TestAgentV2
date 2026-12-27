// Shared list/detail layout. All content from files and memories goes through textContent.
const manager = (() => {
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
    ({ preference: "回答偏好", habit: "工作习惯", fact: "个人信息" })[k] || k;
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
    memory = isMemory;
    selected = "";
    tab = 0;
    $("filter").value = "";
    if (mobile()) body.classList.add("closed");
    root.hidden = false;
    body.classList.add("managing");
    $(memory ? "memories" : "files").classList.add("chosen");
    $("managerTitle").textContent = memory ? "长期记忆" : "知识库";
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
    const bar = $("commands"),
      quick = $("quick");
    bar.replaceChildren();
    quick.replaceChildren();
    if (memory) {
      enabled = result.enabled;
      items = result.items.map((x) => ({
        ...x,
        key: x.id,
        title: x.content,
        subtitle: typeName(x.kind),
        date: x.updated || x.created_at,
        status: x.active === false ? "已停用" : "已启用",
      }));
      action(
        bar,
        enabled ? "自动召回 · 开" : "自动召回 · 关",
        () => change({ op: "preference", enabled: !enabled }),
        enabled ? "primary" : "outline",
      );
      action(bar, "添加记忆", () => edit(), "solid", "plus");
      action(
        quick,
        "清空记忆",
        () => {
          if (confirm("确认清空 " + user + " 的全部长期记忆？历史对话将保留。"))
            return change({ op: "clear", confirm: true });
        },
        "outline danger",
      );
      $("syncInfo").textContent = enabled
        ? "只召回已启用的相关记忆。"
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
    await api("manage/memory", data);
    await refresh();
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
      ? ["全部", "回答偏好", "工作习惯", "已停用"]
      : ["全部", "文档", "表格", "需处理"];
    const match = (x, i) =>
      !i ||
      (memory
        ? i === 3
          ? x.active === false
          : x.subtitle === categories[i]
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
        x.subtitle + (memory ? (x.manual ? " · 手动" : " · 对话") : ""),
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
        x.manual ? "手动维护" : x.thread ? "对话记录" : "旧版记录 · 来源未知",
      );
      line("最近更新", time(x.date));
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
        enabled && x.active !== false
          ? "与当前问题相关时，可作为个人偏好或背景提供给模型。"
          : "此条当前不会被召回。",
      );
      const a = el(detail, "div", "", "actions");
      btn(a, "编辑记忆", () => edit(x), "outline", "edit");
      action(
        a,
        "忘记",
        () => {
          if (confirm("忘记这条记忆？原有聊天记录保留。"))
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
  function edit(x) {
    show(x ? "编辑记忆" : "添加个人记忆");
    const memo = el(panel, "textarea");
    memo.value = x?.content || "";
    memo.placeholder = "希望助手记住什么？";
    memo.maxLength = 2000;
    const kind = el(panel, "select");
    for (const key of new Set(
      ["preference", "habit", "fact", x?.kind].filter(Boolean),
    ))
      kind.add(new Option(typeName(key), key));
    kind.value = x?.kind || "preference";
    action(
      panel,
      "保存",
      async () => {
        if (!memo.value.trim()) return note("请输入记忆内容");
        tab = 0;
        $("filter").value = "";
        await change({
          op: x ? "edit" : "add",
          id: x?.id,
          type: kind.value,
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
