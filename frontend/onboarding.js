// 三步向导只在页面内存中暂存输入。关闭或保存后清除所有字段。
function onboarding(env) {
  let mode = "api";
  const values = {};
  const names = { EMBED: "向量检索", RERANK: "重排序" };
  const modes = [
    ["api", "全 API", "三个服务通过 API 调用，无需下载模型权重。"],
    ["hybrid", "混合模式", "对话用 API，向量检索和重排序用本地 ONNX。"],
    ["custom", "自定义", "分别选择 API、本地推理或轻量模式。"],
  ];
  dialog.classList.add("onboarding");
  dialog.addEventListener("close", () => {
    panel.replaceChildren();
    for (const k of Object.keys(values)) delete values[k];
    dialog.classList.remove("onboarding");
    safe(spaces.init);
  }, { once: true });

  function step(n, title) {
    show(title);
    el(panel, "small", "首次配置　" + n + " / 3　 ·　 Python " + env.python);
    panel.scrollTop = 0;
  }
  function actions(back, text, next) {
    const row = el(panel, "div", "", "wsLine");
    btn(row, back ? "上一步" : "稍后配置", back || (() => dialog.close()));
    const go = btn(row, text, async () => {
      go.disabled = true;
      try { await next(); } finally { go.disabled = false; }
    }, "primary");
  }
  function choose() {
    step(1, "选择模型运行方式");
    el(panel,"p","配置只保存在本机。已有 .env 时，请将它放到 EXE 同级目录后重新启动。");
    for (const [id, title, description] of modes) {
      const item = btn(panel, "", () => { mode = id; choose(); }, "modeOption");
      item.setAttribute("aria-pressed", String(mode === id));
      el(item,"b", (mode === id ? "✓　" : "") + title);
      el(item,"small", description);
    }
    actions(null, "下一步", primary);
  }
  function field(root, label, key) {
    const input = el(el(root,"label",label,"field"),"input");
    input.name=key;
    input.autocomplete="off";
    input.spellcheck=false;
    if (key.endsWith("_KEY")) {
      input.type="password";
      input.autocomplete="new-password";
    }
    input.value=values[key] || "";
    input.oninput=()=> { values[key]=input.value.trim(); };
    return input;
  }
  function primary() {
    step(2, "配置对话模型");
    field(panel,"OpenAI 兼容服务地址","LLM_BASE_URL").placeholder="https://…/v1";
    field(panel,"模型名称","LLM_MODEL");
    field(panel,"API 密钥","LLM_API_KEY");
    el(panel,"p","使用 HTTPS 或本机回环地址。远程对话模型可能收到检索命中的资料片段。");
    actions(choose,"下一步",()=>{
      if(!values.LLM_BASE_URL || !values.LLM_MODEL || !values.LLM_API_KEY)
        return note("请完整填写对话模型的地址、名称与密钥。");
      retrieval();
    });
  }
  function retrieval() {
    step(3,"配置检索与重排");
    const custom=mode==="custom";
    for (const [prefix,title] of Object.entries(names)) {
      const key=prefix+"_PROVIDER";
      const group=el(panel,"div","","setupGroup");
      el(group,"b",title);
      const options={api:"远程 API",onnx:"本地 ONNX",local:"本地 Sentence Transformers"};
      if(prefix==="EMBED") options.hash="Hash 轻量检索";
      else options.none="关闭重排";
      values[key]=custom ? values[key] || "onnx" : mode==="api" ? "api" : "onnx";
      const select=el(group,"select");
      for(const [v,label] of Object.entries(options)) select.add(new Option(label,v));
      select.value=values[key];
      select.disabled=!custom;
      const inputs=el(group,"div");
      function render() {
        inputs.replaceChildren();
        const provider=values[key]=select.value;
        if(provider==="api"){
          field(inputs,"服务地址",prefix+"_API_BASE");
          field(inputs,"模型名称",prefix+"_MODEL");
          field(inputs,"API 密钥",prefix+"_API_KEY");
        }
        if(provider==="onnx")
          el(inputs,"p",env.onnx[prefix]?"已找到本地模型文件。":"缺少本地权重。在项目目录运行 .\\.venv\\Scripts\\python.exe install_models.py 后再同步资料。");
        if(provider==="local"){
          field(inputs,"本地模型名称或路径",prefix+"_MODEL");
          el(inputs,"p",(env.local?"已检测到可选依赖。":"请运行 .\\.venv\\Scripts\\python.exe -m pip install -r requirements-local.txt。")+"请自行准备本地模型。");
        }
      }
      select.onchange=render;
      render();
    }
    el(panel,"p","远程检索服务会接收资料或查询。保存只检查配置格式，不发起收费请求。");
    actions(primary,"保存并开始",async()=>{
      await api("setup/create",{values});
      dialog.close();
      note("已保存本机配置。");
    });
  }
  choose();
}
