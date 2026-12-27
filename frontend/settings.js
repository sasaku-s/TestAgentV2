// Keep secrets out of the DOM until the user types one. Submit only changed fields.
async function modelSettings() {
  show("模型设置");
  const { values, configured } = await api("manage/models");
  if (!dialog.open) return;
  const fields = {};
  const field = (root, label, key, options) => {
    const box = el(root, "label", label, "field");
    const secret = key.endsWith("API_KEY");
    const input = el(box, options ? "select" : "input");
    if (options)
      for (const [value, text] of Object.entries(options))
        input.add(new Option(text, value));
    if (secret) {
      input.type = "password";
      input.autocomplete = "new-password";
      input.placeholder = configured[key] ? "已配置，留空保留" : "未配置";
    } else input.value = values[key] || "";
    input.name = key;
    fields[key] = input;
  };
  const group = (title, open = false) => {
    const d = el(panel, "details", "", "cfg");
    d.open = open;
    el(d, "summary", title);
    return d;
  };
  const pair = (prefix, title) => {
    const root = group(title, prefix === "LLM");
    field(root, "模型名称", prefix + "_MODEL");
    field(root, "服务地址", prefix + "_BASE_URL");
    field(root, "API 密钥", prefix + "_API_KEY");
  };
  pair("LLM", "对话主模型");
  pair("FAST_LLM", "快速模型 · 留空沿用主模型");
  for (const [k, name] of [
    ["EMBED", "向量检索"],
    ["RERANK", "重排"],
  ]) {
    const root = group(name);
    const opt = {
      onnx: "内置 BGE · 本地 ONNX",
      api: "远程 API",
      local: "本地 Sentence Transformers（需额外依赖）",
    };
    if (k === "EMBED") opt.hash = "离线字符特征";
    else opt.none = "关闭";
    field(root, "推理方式", k + "_PROVIDER", opt);
    field(root, "自定义模型名（内置模式忽略）", k + "_MODEL");
    field(root, "API 服务地址", k + "_API_BASE");
    field(root, "API 密钥", k + "_API_KEY");
  }
  el(
    panel,
    "p",
    "保存后请重启服务。切换服务地址时须提供新密钥。远程向量和重排服务会接收资料文本。",
  );
  btn(
    panel,
    "保存配置",
    async () => {
      const changes = {};
      for (const [key, input] of Object.entries(fields)) {
        const value = input.value.trim();
        if (value !== (values[key] || "")) changes[key] = value;
      }
      if (!Object.keys(changes).length) return note("没有更改");
      if (!confirm("保存到本机配置？重启后生效。")) return;
      await api("manage/models", { changes });
      dialog.close();
      note("已保存，请在启动器中停止并重新启动服务。");
    },
    "primary",
  );
}
