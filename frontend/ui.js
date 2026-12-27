"use strict";
const $ = (id) => document.getElementById(id),
  body = document.body;
const paths = {
  menu: "M4 6h16M4 12h16M4 18h16",
  search: "M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0M16 16l5 5",
  edit: "M13 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7M10 14l1-4 8-8 3 3-8 8z",
  folder: "M3 7v12h18V7H11L9 4H3zM3 10h18",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  plus: "M12 4v16M4 12h16",
  close: "M6 6l12 12M6 18 18 6",
  settings:
    "M10 3h4l.7 2.4 2 .9 2.3-1.1 2 3.5-2 1.9v2.8l2 1.9-2 3.5-2.3-1.1-2 .9L14 21h-4l-.7-2.4-2-.9L5 18.8l-2-3.5 2-1.9v-2.8L3 8.7l2-3.5 2.3 1.1 2-.9zM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  moon: "M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z",
  globe:
    "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-8 10 0 20 8-10 0-20",
  down: "M6 9l6 6 6-6",
  up: "M12 20V4M5 11l7-7 7 7",
  chat: "M4 4h16v13H9l-5 4z",
  chart: "M4 19V9m6 10V4m6 15v-7m5 7H2",
  book: "M12 7Q7 4 2 5v14q5-1 10 2 5-3 10-2V5Q17 4 12 7v14",
  copy: "M9 9h11v12H9zM15 6V3H4v12h2",
  bulb: "M9 17c0-3-4-4-4-8a7 7 0 1 1 14 0c0 4-4 5-4 8zM10 21h4",
};
function icon(name) {
  return (
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="' +
    paths[name] +
    '"/></svg>'
  );
}
document
  .querySelectorAll("[data-icon]")
  .forEach((n) => n.insertAdjacentHTML("afterbegin", icon(n.dataset.icon)));
for (let i = 0; i < 38; i++) {
  const t = i / 37;
  const d =
    "M0 " +
    (85 - 35 * t) +
    " C150 " +
    110 * t +
    ",215 " +
    (155 - 115 * t) +
    ",325 " +
    (67 + 15 * t) +
    " S525 " +
    (14 + 110 * t) +
    ",620 " +
    (61 - 10 * t) +
    " S740 " +
    (105 - 95 * t) +
    ",820 70";
  $("waves").insertAdjacentHTML(
    "beforeend",
    '<path d="' + d + '" opacity="' + (0.12 + 0.19 * t) + '" />',
  );
}
const mobile = () => matchMedia("(max-width:850px)").matches;
body.classList.toggle("closed", mobile() || localStorage.fold === "yes");
body.classList.toggle("dark", localStorage.mode === "dark");
const dialog = document.querySelector("dialog"),
  panel = $("panel"),
  input = $("text"),
  feed = $("feed");
let user = localStorage.profileName || "local",
  thread = sessionStorage.thread || crypto.randomUUID(),
  state = {},
  busy = false,
  stamp = 0,
  timer;
const names = {
  knowledge: "知识库",
  database: "数据库",
  memory: "长期记忆",
  web: "联网搜索",
  export: "文档导出",
};
function el(parent, tag, text = "", cls = "") {
  const n = document.createElement(tag);
  n.className = cls;
  n.textContent = text;
  parent.append(n);
  return n;
}
function btn(parent, text, fn, cls = "", sym = "") {
  const n = el(parent, "button", "", cls);
  if (sym) n.innerHTML = icon(sym);
  if (text) el(n, "span", text);
  n.onclick = () => safe(fn);
  return n;
}
function show(title) {
  panel.replaceChildren();
  document.querySelector("h2").textContent = title;
  if (!dialog.open) dialog.showModal();
}
function note(text) {
  clearTimeout(timer);
  (dialog.open ? dialog : body).append($("toast"));
  $("toast").textContent = text;
  timer = setTimeout(() => ($("toast").textContent = ""), 3600);
}
async function safe(fn) {
  try {
    await fn();
  } catch (e) {
    note(e.message || "操作失败，请检查服务状态");
  }
}
async function req(path, data = {}) {
  const r = await fetch("/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-TestAgent": "1" },
    body: JSON.stringify({ user, thread, ...data }),
  });
  if (!r.ok) throw Error((await r.json()).error || "服务请求失败");
  return r;
}
async function api(path, data) {
  return (await req(path, data)).json();
}
function toggle() {
  body.classList.toggle("closed");
  if (!mobile())
    localStorage.fold = body.classList.contains("closed") ? "yes" : "no";
}
document.querySelectorAll(".menu,#shade").forEach((n) => (n.onclick = toggle));
$("close").onclick = () => dialog.close();
dialog.onclose = () => {
  body.append($("toast"));
  $("toast").textContent = "";
};
dialog.onclick = (e) => {
  if (e.target === dialog) {
    const r = dialog.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      dialog.close();
  }
};
$("theme").onclick = () => {
  body.classList.toggle("dark");
  localStorage.mode = body.classList.contains("dark") ? "dark" : "light";
};
function openThread(next) {
  manager.close();
  if (busy) return note("请等待当前任务完成");
  thread = next;
  sessionStorage.thread = next;
  dialog.close();
  if (mobile()) body.classList.add("closed");
  input.value = "";
  $("chips").textContent = "";
  resize();
  safe(load);
}
$("new").onclick = () => openThread(crypto.randomUUID());
function list(target, filter = "") {
  target.replaceChildren();
  for (const [id, title] of Object.entries(state.chats || {})) {
    if (!title.toLowerCase().includes(filter.toLowerCase())) continue;
    const item = btn(
      target,
      title,
      () => openThread(id),
      (target === panel ? "row " : "") + (id === thread ? "on" : ""),
      "chat",
    );
    item.title = title;
  }
  if (!target.childElementCount)
    el(target, "p", filter ? "没有匹配的对话" : "还没有对话");
}
$("search").onclick = () => {
  show("搜索对话");
  const q = el(panel, "input");
  q.placeholder = "搜索对话标题";
  const l = el(panel, "nav");
  q.oninput = () => list(l, q.value);
  q.oninput();
  q.focus();
};
function settings() {
  show("设置与偏好");
  el(panel, "p", "本机用户 · 切换仅用于区分本机记录");
  const who = el(panel, "input");
  who.value = user;
  btn(
    panel,
    "切换用户",
    () => {
      if (busy || !who.value.trim()) return;
      localStorage.profileName = user = who.value.trim();
      openThread(crypto.randomUUID());
    },
    "primary",
  );
  el(panel, "p", "当前模型");
  el(panel, "div", state.model || "未配置");
  btn(panel, "模型设置", modelSettings, "primary", "settings");
  el(
    panel,
    "p",
    "已启用模块 · " +
      (state.modules || []).map((x) => names[x] || x).join("、"),
  );
  btn(panel, "切换浅色 / 深色", () => $("theme").click(), "row", "moon");
}
$("settings").onclick = $("profile").onclick = settings;
$("model").onclick = () => safe(modelSettings);
function resize() {
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
  $("send").disabled =
    input.disabled ||
    busy ||
    !!state.active ||
    !!state.setup ||
    !input.value.trim();
}
input.oninput = resize;
window.addEventListener("resize", resize);
// When a desktop window narrows, never leave the mobile overlay covering the page.
matchMedia("(max-width:850px)").addEventListener("change", (event) => {
  body.classList.toggle("closed", event.matches || localStorage.fold === "yes");
});
input.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("send").click();
  }
};
function scroll() {
  feed.scrollTop = feed.scrollHeight;
}
function display(msg) {
  const node = el($("log"), "div", "", msg.role);
  if (msg.role === "tool") {
    activity.update(node, {
      name: msg.text,
      kind: msg.cached ? "tool_cached" : msg.status === "success" ? "tool_succeeded" : "tool_failed",
      elapsed_ms: msg.ms,
    });
    return node;
  }
  if (msg.role === "ai") {
    node.classList.add("md");
    node.innerHTML = msg.html;
    node.querySelectorAll("a").forEach((a) => {
      a.target = "_blank";
      a.rel = "noreferrer noopener";
    });
    btn(
      node,
      "",
      async () => {
        await navigator.clipboard.writeText(msg.text);
        note("已复制");
      },
      "icon",
      "copy",
    ).title = "复制回复";
    if (msg.metrics) activity.metrics(node, msg.metrics);
  } else node.textContent = msg.text;
  return node;
}
function ideas() {
  const root = $("ideas");
  root.replaceChildren();
  for (const [name, sym, color, start, cap] of [
    [
      "查找资料",
      "book",
      "#4786e9",
      "请帮我从资料库查找并标明出处：",
      "knowledge",
    ],
    [
      "分析数据",
      "chart",
      "#1aa17c",
      "请先列出可查询的数据表，帮我分析",
      "database",
    ],
    ["帮我写作", "edit", "#ab68df", "请帮我起草一份"],
    ["头脑风暴", "bulb", "#e89032", "请围绕这个主题提出三个不同的想法："],
  ]) {
    if (cap && !state.modules?.includes(cap)) continue;
    btn(
      root,
      name,
      () => {
        input.value = start;
        resize();
        input.focus();
      },
      "",
      sym,
    ).style.setProperty("--ink", color);
  }
}
async function load() {
  const ver = ++stamp;
  input.disabled = true;
  $("send").disabled = true;
  const result = await api("state");
  if (ver !== stamp) return;
  state = result;
  $("memories").hidden = !state.modules?.includes("memory");
  $("profile").textContent = Array.from(user)[0].toUpperCase();
  $("profile").title = user;
  $("model").firstElementChild.textContent = state.model || "配置模型";
  $("online").hidden = state.online == null;
  $("online").classList.toggle("on", !!state.online);
  $("online").title = state.online ? "点击关闭联网" : "允许联网 15 分钟";
  $("add").hidden = $("files").hidden = !state.extensions?.length;
  $("exports").hidden = !state.modules?.includes("export");
  $("upload").accept = (state.extensions || []).map((s) => "." + s).join(",");
  list($("recent"));
  ideas();
  $("log").replaceChildren();
  (state.messages || []).forEach(display);
  const p = $("pending");
  p.replaceChildren();
  body.classList.toggle("empty", !state.messages?.length && !state.active);
  if (state.setup) {
    el(p, "div", "点击下方「配置模型」填写服务地址和密钥，保存后重启服务。");
  }
  if (state.pending) {
    const a = state.pending;
    el(p, "strong", "确认执行 " + a.name + "？");
    el(p, "pre", JSON.stringify(a.args, null, 2));
    for (const allow of [false, true])
      btn(
        p,
        allow ? "确认执行" : "拒绝",
        () => run("resume", { allow, id: a.approval_id }),
        allow ? "primary" : "",
      );
  } else if (state.active) {
    el(p, "div", "当前任务尚未完成。");
    btn(p, "继续执行", () => run("retry", {}), "primary");
    btn(p, "终止本轮", async () => {
      if (confirm("结束本轮？已完成的操作不会回滚。")) {
        await api("abandon", { id: state.request_id });
        await load();
      }
    });
  }
  input.disabled = !!(state.active || state.setup);
  resize();
  scroll();
}
// 仅停止当前等待。已经提交的工具结果保留，继续执行由用户决定。
function waitPanel(output, e) {
  const box = document.createElement("div");
  box.className = "tool";
  box.setAttribute("role", "status");
  output.before(box);
  const label = el(box, "span");
  const until = Date.now() + e.seconds * 1000;
  const update = () => {
    const seconds = Math.max(0, Math.ceil((until - Date.now()) / 1000));
    const title = e.reason === "capacity" ? "等待可用额度" :
      (e.reason === "rate_limit" ? "模型服务限流" : "服务暂时不可用") +
      " · 重试 " + e.attempt + "/" + e.maximum;
    label.textContent = title + " · " + seconds + " 秒 ";
  };
  update();
  const timer = setInterval(update, 500);
  btn(box, "停止等待", () => api("cancel-wait", { ticket: e.ticket }), "mini");
  return () => { clearInterval(timer); box.remove(); };
}

const failures = {
  auth: "请核对模型地址、密钥和访问权限。",
  quota: "服务额度不足，请检查账户余额。",
  rate_limit: "服务仍在限流，稍后可继续执行。",
  wait_budget: "等待超出本轮预算，稍后可继续执行。",
  cancelled: "已停止等待，任务进度已保存。",
  network: "网络请求中断，请检查连接后继续。",
  invalid_request: "模型请求参数有误，请核对模型配置。",
};

async function run(action, data) {
  if (busy) return;
  busy = true;
  stamp++;
  $("pending").replaceChildren();
  body.classList.remove("empty");
  if (data.text) {
    display({ role: "human", text: data.text });
    input.value = "";
    $("chips").textContent = "";
  }
  resize();
  let output = el($("log"), "div", "正在思考…", "ai"),
    answer = "";
  let finishWait = () => {};
  scroll();
  try {
    const trace = activity.live(output);
    const res = await req(action, data);
    let buffer = "";
    for await (const part of res.body.pipeThrough(new TextDecoderStream())) {
      buffer += part;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines) {
        const e = JSON.parse(line);
        if (e.kind === "request_wait") {
          finishWait();
          finishWait = waitPanel(output, e);
        }
        if (e.kind === "wait_finished") finishWait();
        if (e.kind === "no_progress") note("重复查询未获得新信息，将根据已有结果回答。");
        if (e.kind === "text_delta") {
          answer += e.text;
          output.textContent = answer;
        }
        if (e.kind.startsWith("tool_")) trace(e);
        if (e.kind === "tool_started" || e.kind === "tool_cached") {
          output.textContent = "处理中…";
          answer = "";
        }
        if (e.kind === "turn_failed") note(failures[e.error] || "回复中断，请检查模型配置或重试。");
        if (e.kind === "tool_failed") note("工具执行未完成：" + e.name);
      }
      scroll();
    }
  } finally {
    finishWait();
    busy = false;
    await load();
  }
}
$("send").onclick = () => safe(() => run("chat", { text: input.value.trim() }));
$("online").onclick = () =>
  safe(async () => {
    const r = await api("online", { enabled: !state.online });
    state.online = r.online;
    $("online").classList.toggle("on", r.online);
    $("online").title = r.online ? "点击关闭联网" : "允许联网 15 分钟";
    note(r.online ? "已开启联网，15 分钟后自动关闭" : "已关闭联网");
  });
function report(r) {
  note(
    Object.values(r.stats).some((x) => x.failed_files)
      ? "部分资料同步失败，请检查文件"
      : "资料已同步",
  );
}
async function downloads() {
  show("导出文件");
  const data = await api("files");
  if (!data.exports.length) el(panel, "p", "暂无文件");
  for (const name of data.exports) {
    const n = el(panel, "div", name, "file");
    btn(n, "下载", async () => {
      const blob = await (await req("download", { name })).blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    });
  }
}
$("files").onclick = () => safe(() => manager.open(false));
$("memories").onclick = () => safe(() => manager.open(true));
$("exports").onclick = () => safe(downloads);
$("add").onclick = () => $("upload").click();
$("upload").onchange = () =>
  safe(async () => {
    const selected = [...$("upload").files];
    $("upload").value = "";
    if (!selected.length || !confirm("将所选文件加入共享资料库并建立索引？"))
      return;
    for (const f of selected) {
      if (f.size > 20 * 1024 * 1024) throw Error("单个文件限 20 MB");
      const content = await new Promise((resolve, reject) => {
        const r = new FileReader();
        r.onload = () => resolve(r.result.split(",")[1]);
        r.onerror = reject;
        r.readAsDataURL(f);
      });
      note("正在同步 " + f.name);
      report(await api("upload", { name: f.name, body: content }));
      el($("chips"), "div", "已加入共享资料库 · " + f.name);
    }
    if (!$("manager").hidden) await manager.refresh();
  });
safe(load);
