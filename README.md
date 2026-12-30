<div align="center">

<img src="frontend/star.svg" width="72" height="72" alt="TestAgentV2" />

# TestAgentV2

**把本机资料变成查得到、算得准、说得清、导得出的回答。**

用自然语言检索文档、查询表格，并把结果导出成报告。大模型负责决定调用什么工具，程序负责权限检查、执行和回传结果；每一步调用都可以展开核对。

[![Release](https://img.shields.io/github/v/release/sasaku-s/TestAgentV2?style=flat-square&logo=github&label=release)](https://github.com/sasaku-s/TestAgentV2/releases/latest)
[![Platform](https://img.shields.io/badge/Windows-10%2F11-0078D6?style=flat-square&logo=windows&logoColor=white)](#快速开始)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-MIT-2EA44F?style=flat-square)](LICENSE)
[![Tests](https://img.shields.io/badge/Tests-124%2F124%20passed-2EA44F?style=flat-square)](#验收与验证)
[![Benchmark](https://img.shields.io/badge/Offline%20Benchmark-24%2F24%20hit-2EA44F?style=flat-square)](benchmarks/v2.2.4.md)
[![Local First](https://img.shields.io/badge/Local--first-%E6%9C%AC%E6%9C%BA%E7%B4%A2%E5%BC%95%20%2B%20%E5%8F%AA%E8%AF%BB%20SQL-8B5CF6?style=flat-square)](#核心能力)

[效果预览](#效果预览) · [核心能力](#核心能力) · [架构一览](#架构一览) · [快速开始](#快速开始) · [升级指南](#升级指南) · [功能模块](#功能模块) · [验收与验证](#验收与验证) · [版本记录](#版本记录)

**[⬇ 下载 Windows 干净分发包 · v2.2.4](https://github.com/sasaku-s/TestAgentV2/releases/download/v2.2.4/TestAgentV2-v2.2.4-clean.zip)** · [发布说明与校验值](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.2.4)

</div>

---

## 效果预览

<div align="center">
  <img src="preview/home.png" alt="TestAgentV2 桌面主页" width="88%" />
  <br/>
  <sub>桌面主页 · 浅色主题（截图使用模拟资料与独立临时数据目录）</sub>
</div>

| 知识库与分片预览 | 工具调用过程 |
| :---: | :---: |
| ![知识库](preview/library.png) | ![工具调用过程](preview/trace.png) |
| <sub>检索测试、分块查看与来源定位</sub> | <sub>每轮调用、耗时与用量都可展开核对</sub> |

| 长期记忆与来源 | 移动端深色界面 |
| :---: | :---: |
| ![长期记忆](preview/mem.png) | <img src="preview/mobile.png" width="240" alt="移动端深色界面" /> |
| <sub>记忆可追溯原话，支持停用、编辑与回看</sub> | <sub>窄屏自适应，深浅色主题跟随系统</sub> |

---

## 核心能力

| 能力 | 你可以做什么 | 关键实现 |
| :--- | :--- | :--- |
| 📚 **知识库检索** | 挂载目录或上传资料，直接提问并核对引用片段 | Markdown、TXT、PDF、Word 解析；BM25 + 向量召回 + RRF + 重排；结果偏弱时自动补搜 |
| 🧮 **表格与只读 SQL** | 用自然语言查 CSV、Excel 与配置的外部数据库 | 本机 DuckDB，只读 SQL 校验与受限执行，表结构自动索引 |
| 🧠 **长期记忆** | 记住你的偏好和习惯，跨会话继续生效 | 用户级记忆、自动召回、候选审核、来源回看；按工作区与用户隔离 |
| 📄 **回答导出与文件中心** | 把回答整理成 Word、PDF 或 Markdown，统一管理导出文件 | 快捷导出、智能整理、格式转换、搜索、预览、打包下载与确认删除 |
| 🌐 **受控联网** | 按需搜索网页、读取网页正文 | 15 分钟限时授权、执行前复核、逐跳校验公网地址 |
| 🖥️ **桌面工作区** | 新建或切换工作区，挂载本地目录并自动同步 | 本机网页 + 动态端口、索引进度与停滞提示、失败重试、运行日志与诊断包 |
| 🧩 **模块化扩展** | 用一份 YAML 开关模块，按协议接入新工具 | `modules.yaml` + `Module` 注册协议；禁用模块不会删除已有数据 |

> **角色分工**　大模型决定“下一步做什么”，程序决定“能不能做、怎么做”：写操作与清空记忆等敏感动作需要人工审批，工具结果以程序返回为准。

## 试一个完整任务

将样例表格 `销售.xlsx` 和说明文件 `统计口径.md` 上传到资料库，完成同步后提问。假设表格里有月份、地区和销售额三列。

> 先查统计口径，再按地区汇总 3 月销售额。列出采用的口径和数据来源，把结果导出为 Word。缺少列时先告诉我。

在对话中展开工具记录，检查检索片段和查询结果，再从侧栏下载报告。没有资料时也可以直接聊天。

---

## 架构一览

```mermaid
flowchart TB
    subgraph UI["交互入口"]
        WEB["本机网页<br/>frontend/ · desktop.py"]
        CLI["终端入口<br/>main.py"]
    end

    HOST["工作区宿主<br/>workspace/host.py"]
    APP["应用装配<br/>app.py · registry.py"]
    CORE["AgentCore<br/>agent_core/"]
    MODS["业务模块<br/>modules.yaml 控制启停"]

    subgraph LOOP["一轮对话：predict → gate → execute → finish"]
        direction LR
        P["predict<br/>组装上下文并调用模型"] --> G["gate<br/>校验工具请求与审批"] --> E["execute<br/>并发只读 / 串行写入"] --> F["finish<br/>归档整轮与摘要"]
    end

    LLM["OpenAI 兼容模型服务<br/>主模型 · 快速模型"]
    subgraph BIZ["五个内置模块"]
        direction LR
        K["knowledge<br/>知识库检索"]
        M["memory<br/>长期记忆"]
        D["database<br/>只读 SQL"]
        W["web<br/>限时联网"]
        X["export<br/>文档导出"]
    end

    SHARED["shared/ 共享服务<br/>同步 · 嵌入 · 模型设置 · 诊断"]
    DATA[("本机存储<br/>Chroma · DuckDB · SQLite · .workspace/")]

    WEB --> HOST --> APP
    CLI --> APP
    APP --> CORE
    APP --> MODS
    CORE --> LOOP
    CORE <-->|"对话 / 流式工具调用"| LLM
    LOOP -->|"校验后的工具调用"| MODS
    MODS --- BIZ
    MODS --> SHARED
    BIZ --> DATA
    SHARED --> DATA
    CORE --> DATA
```

### 代码导览

| 入口 | 职责 |
| :--- | :--- |
| [desktop.py](desktop.py) · [main.py](main.py) | 本机网页和终端两种交互入口 |
| [app.py](app.py) · [registry.py](registry.py) | 创建应用，按配置装配模型、服务和工具 |
| [agent_core/](agent_core/) | 管理对话上下文，循环调用模型、校验并执行工具，直至生成回答或暂停等待审批 |
| [modules/](modules/) · [modules.yaml](modules.yaml) | 五个业务模块和启用配置 |
| [shared/](shared/) · [management.py](management.py) | 共享服务、资料同步和管理操作 |
| [workspace/](workspace/) | 工作区宿主、目录挂载与后台同步 |

本项目从 [TestAgent](https://github.com/sasaku-s/TestAgent) 演进而来，内置独立的 AgentCore 源码，无需同时克隆其他仓库。

---

## 快速开始

推荐使用 Windows 和 64 位 Python 3.12。使用 ZIP 包无需安装 Git。请准备支持 OpenAI 兼容 Chat Completions、流式工具调用及 `finish_reason` 的模型服务。

### 1. 获取程序并安装依赖

**直接下载**　从 [v2.2.4 的 Assets](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.2.4) 选择 `TestAgentV2-v2.2.4-clean.zip`。完整解压后，进入内含 `安装说明.txt` 的目录，双击 `TestAgentV2.exe`。若提示缺少运行环境，按窗口说明在当前目录执行安装命令，再点击「重新检测」。完成后进入第 2 步。

> 分发包包含启动器和程序源码，不含 Python 虚拟环境、模型权重、密钥、聊天或工作区资料。分享时请使用原始 ZIP。升级前请先备份 `.env`、`workspace.yaml`、`.workspace/`、`data/` 和自定义存储目录。

**从源码安装**　在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/sasaku-s/TestAgentV2.git
Set-Location TestAgentV2
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

### 2. 首次启动向导（v2.1.2）

双击 `TestAgentV2.exe`。启动器检查 Python、项目虚拟环境、基础包版本及 Tk / SQLite，缺少依赖时会给出安装提示。安装完成后点击重新检测。检查不会自动安装软件。

若项目根目录已有 `.env`，启动时直接沿用，即使是空文件也不会触发创建。若要使用自己的配置，在启动前放入与 EXE 同级的目录。已有配置有问题时请手动检查，或在「设置与偏好」中主动修改。

没有 `.env` 时可以选择全 API、混合或自定义模式。向导只校验格式，不测试在线服务。使用全 API 模式需分别填写对话、向量和重排服务地址、模型名与密钥。混合模式使用对话 API 及本地 ONNX 推理。自定义模式可以单独选择向量与重排方式。选用本地 Sentence Transformers 时请另装 `requirements-local.txt`。

使用本地 ONNX 前先下载权重，纯 API 用户跳过这一步。

```powershell
.\.venv\Scripts\python.exe install_models.py
```

若只想先体验聊天，可将 `EMBED_PROVIDER=hash` 和 `RERANK_PROVIDER=none` 写入 `.env`，跳过权重下载。此模式的语义检索能力有限。

模型配置同时支持项目目录的 `.env` 和进程环境变量，后者优先。分发程序时请排除自己的 `.env`，由使用者在本机配置。

### 3. 启动并导入资料

双击 `TestAgentV2.exe` 打开本机网页，新建工作区后挂载目录或上传资料。运行下方命令则进入使用旧工作区配置的终端。终端中使用 `/sync`。

```powershell
.\.venv\Scripts\python.exe -X utf8 main.py
```

> **隐私提示**　模型服务可能收到对话、文档片段和工具结果。关闭网页搜索只会禁用网页工具。请先用样例数据测试，避免将敏感资料发给未经授权的服务。本机用户切换不提供访问控制。

---

## 升级指南

### 从 v2.2.x 升级到 v2.2.4

使用官方未改代码的 ZIP 版，可直接下载 **[TestAgentV2-v2.2.4-update-from-v2.2.x.zip](https://github.com/sasaku-s/TestAgentV2/releases/download/v2.2.4/TestAgentV2-v2.2.4-update-from-v2.2.x.zip)**，无需先装中间版本。新用户请下载上方完整包。

1. 退出启动器，确认后台服务已停止。备份整个安装目录和外置存储目录，尤其是 `.env`、`.workspace/`、`data/`、`workspace.yaml` 与 `modules.yaml`。
2. 将增量包解压到临时目录，把里面 **TestAgentV2 文件夹内的全部内容** 复制到旧版 EXE 所在目录。合并同名文件夹并替换同名程序文件，保留旧目录中的其他文件。不要多套一层目录。
3. 启动原来的 EXE，刷新页面，确认版本为 **v2.2.4**。检查原工作区、聊天和记忆，再试一次资料同步与旧回答导出。
4. 如需回退，先停止服务，另存升级后新增的资料，再将旧程序和对应数据从同一次备份一并恢复。

此补丁包含 49 个程序文件，依赖清单和启动器未变化，可复用原虚拟环境和本地模型。若改过源码，请先比对差异。Git 安装且工作树干净时，可在备份后执行 `git fetch origin --tags`，再执行 `git merge --ff-only v2.2.4`。更早的版本请使用完整包。

> **v2.2.4 升级注意**
> - 旧索引缺少分块总数信息，首次同步会按文件重新切块；使用远程向量服务时可能产生费用。同步中断后点击「立即同步」，程序会检查每个文件的分块数量、序号、指纹和切块版本，并重新处理不完整的文件。
> - 网页正文读取改为逐跳校验并直连公网地址，不使用系统代理；仅允许代理出网的环境可能无法读取网页。

---

## 更新亮点

### v2.2.4 · 数据可靠性与解析保护

- **短内容不再丢失**　短章节、短句与尾部内容保留原文；修复「有效分块少于阈值即被过滤」导致整段消失的问题。
- **无文字页有迹可循**　PDF 部分页未提取文字时，已解析部分可检索，同步状态显示「部分资料未索引」；缺页记录随索引持久保存，重启后仍可查看，未修改的文件无需重复解析。整份 PDF 无文字或仅有图片的 Word 文档会报错并保留旧块。
- **索引中断可恢复**　同步中断后点击「立即同步」，程序逐文件校验分块数量、序号、指纹和切块版本，自动清理并重建不完整的索引；旧索引只在「上次完整索引已验证且本轮未改写」时才允许带过期提示继续查询。
- **补搜与联网加固**　CRAG 补搜前重新检查索引可用性；网页正文读取逐跳校验并直连公网地址；联网错误增加分类与中文处理建议。
- **日志脱敏**　同步详情仅在本机显示文件名和页码，导出的索引诊断只保留缺页总数；清理底层异常日志中的路径与查询原文。
- 📊 [离线解析与检索基线](benchmarks/v2.2.4.md)：合成 24 份文档的入库块数 12 → **24**，前三条命中 12/24 → **24/24**；全量单测 **124/124** 通过。

### v2.2.3 · 索引监控与恢复

- **查看进展**　点击侧栏状态进入「工作区管理 → 同步记录」。分母随各阶段发现文件和分块而增加，文件进度包含跳过和失败项；连续 120 秒未推进时显示疑似停滞，结合当前阶段、请求等待、超时和重试判断，不会据此自动结束任务。
- **取消与恢复**　取消会等正在执行的请求、解析或写入到达安全边界，已提交的数据保留；部分失败时可只重试失败文件；文件被移除、目录失联或进程重启后使用「立即同步」。失败详情最多显示前 100 项，索引报告排除文件路径。
- **分模块检索控制**　同步期间普通聊天可继续；文档和表格分别控制检索权限。只有本进程已验证且本轮未写入的完整索引，才允许在文件处理失败时继续使用，并提示结果可能过期。
- **运行日志与诊断包**　桌面服务启动后在 EXE 同级 `logs/` 记录本机事件；遇到问题记下操作步骤、时间与界面显示的错误编号，在「设置与偏好 → 导出诊断日志」下载 ZIP 并检查后再私下发送。诊断包只写固定字段：UTC 时间、编号、事件、模块、错误分类、可用的源码文件名/行号及程序、Python、系统版本；不收集请求正文、异常原文、文件名、配置或密钥，也不会自动上传。

---

## 功能模块

修改 `modules.yaml` 中的 `enabled` 并重启。设置为 `modules: {}` 可运行纯聊天。禁用的包不会被注册中心导入。暂停中的审批应先处理完再调整配置。

| 模块 | 工具数 | 行为 |
| :--- | ---: | :--- |
| `knowledge` | 1 | Markdown、TXT、PDF、Word 检索，结合 BM25 和向量召回。结果较弱时结合最近对话和原检索词尝试补搜 |
| `memory` | 3 | 用户级长期记忆、召回与冲突处理。清空须在界面或终端确认 |
| `database` | 3 | CSV、Excel 和配置的外部数据源。列出表、描述结构、只读 SQL 查询 |
| `web` | 2 | 模块默认加载，网络工具默认隐藏。侧栏限时授权或在终端执行 `/web on 15`、`/web off`，执行前再次核验 |
| `export` | 1 | 生成 Markdown、Word、PDF，侧栏下载，终端用 `/files` 查看 |

知识库和数据库同时开启时先同步表格，再通过可选服务索引表结构。关闭数据库时，已索引的资料需重新同步以移除旧表结构。关闭模块不会删除其持久化数据或历史对话。

新安装默认使用 CPU 版 ONNX。缺少模型时运行 `python install_models.py` 下载 BAAI 模型的量化版本 [bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5) 和 [bge-reranker-base](https://huggingface.co/Xenova/bge-reranker-base)。启动时不会自动下载，保留已有 `.env` 的选择。`api` 模式会把待向量化的文档、查询、记忆或待排序片段发给相应服务；`local` 模式另装 `requirements-local.txt`；轻量模式可选 `hash` 和 `none`。

---

## 验收与验证

| 验证项 | v2.2.4 结果 | 说明 |
| :--- | :--- | :--- |
| 隔离单元测试 | **124 / 124 通过** | 模拟模型、模拟网络、临时目录与样例资料 |
| 离线解析与检索基线 | **24 / 24 命中** | 24 份合成 Markdown，三轮查询前三条命中 |
| 桌面后台与界面冒烟 | 通过 | 桌面工作区、宽屏浅色与窄屏深色无头界面 |
| 索引中断恢复 | 通过 | 独立进程模拟写入中断、重开恢复与重复同步 |

离线解析与检索基线（详见 [benchmarks/v2.2.4.md](benchmarks/v2.2.4.md)）：

| 版本 | 入库块数 | 每轮命中 | 首次同步 ms | 72 次查询中位数 ms |
| :--- | ---: | ---: | ---: | ---: |
| v2.2.3 | 12 | 12/24 | 1159 | 5.04 |
| **v2.2.4** | **24** | **24/24** | 1096 | 5.42 |

从仓库根目录运行隔离测试和启动器自检：

```powershell
$env:TESTAGENT_V2_ISOLATED = "1"
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -t . -v
.\TestAgentV2.exe --check
```

tests 使用模拟模型、模拟网络、临时目录和样例资料，覆盖模型协议分片、长对话、工具错误、重复执行、审批恢复、模块开关、真实本地 DuckDB 和 Chroma 操作、Markdown 导出以及 Streamlit 页面初始化。**未使用真实模型凭据、外部数据库、真实网页搜索或神经网络权重**；上述结果不代表真实模型下的问答准确率与费用。

---

## 版本记录

| 版本 | 主要更新 |
| :--- | :--- |
| **v2.2.4** | 短内容索引、无文字页提示、索引中断恢复、补搜读保护、网页直连校验与日志脱敏 |
| v2.2.3 | 索引进度与停滞提示、失败重试、取消同步、分模块检索控制与运行日志 |
| [v2.2.2](#v222--回答导出与文件中心) | 快捷导出、智能整理、文件中心及来源定位、格式转换与批量管理 |
| [v2.2.1](benchmarks/v2.2.1.md) | 结构化记忆向量持久化、批量来源查询、摘要任务合并与旧库清理恢复 |
| [v2.2.0](#v220--记忆中心与上下文) | 记忆中心、跨工作区画像、候选审核、结构化摘要和上下文查看器 |
| [v2.1.2](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.2) | 首次配置向导、Python 环境检测、已有配置保护和干净分发包 |
| [v2.1.1](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.1) | 独立工作区、目录挂载、文件过滤与自动同步 |
| [v2.1.0](benchmarks/v2.1.0.md) | 工具调用优化、限流恢复和用量统计 |

<details>
<summary><b>历史版本详细说明（v2.2.2 → v2.1.0）</b></summary>

### v2.2.2 · 回答导出与文件中心

在桌面版已完成的回答下选择 **导出**，可直接生成 Word、PDF 或 Markdown。后台按当前用户、会话、请求和消息序号读取已保存的回答。快捷导出不请求模型，默认 Markdown 保留原文。在更多选项里可修改标题，附加日期、会话编号，或为 Word、PDF 选择标准或紧凑排版，调整标题、表格与代码样式。

**智能导出** 会在确认后把这条回答和整理要求发送给已配置的快速模型，可能产生调用费用。原对话不变。也可继续在对话里用自然语言要求生成文档。单次正文上限为 30000 字，超限会提示，不静默截断。

**文件中心** 可搜索文件名、标题、来源会话，按格式和时间筛选排序，查看详情、预览正文、定位来源、下载、改名、转换格式或打开本地目录。支持多选打包下载（原件合计最多 128 MiB）和确认后删除。删除只影响选中的导出件及其索引记录。浏览器按本机用户记住是否自动下载。

沿用当前工作区的用户导出目录。在其同级的 `export_index.sqlite` 中按需保存文件元数据、来源、转换所需的 Markdown 副本和待完成操作。请将索引和导出目录一起备份。旧文件按原名登记，不推断来源。预览只显示提取的正文（最多 5 万字），旧版 Word、PDF 转换不含 OCR，可能丢失图片和版式。转换会另存新文件。

### v2.2.1 · 内部优化

沿用现有配置与数据路径。首次使用记忆时按需增加缓存、修订号和待清理表，无需手动重建。模型变化或首次检索可能产生正文编码费用。超长单轮历史压缩可能分多次调用快速模型，当前输入保持完整。见[离线验证与边界](benchmarks/v2.2.1.md)。

### v2.2.0 · 记忆中心与上下文

- 在侧栏打开「记忆中心」。添加画像时默认选择全局，保存前会要求确认。普通偏好、习惯和事实可选择范围。项目与情景只属于当前工作区。固定的记录、画像、当前项目和近期情景可直接参与对话，其余按语义、重要度、时间和召回频率排序。归档、停用或待确认的记录不参与召回。
- 「策略」控制当前用户在本工作区的共享与提取方式。关闭共享会隐藏全局项。「清空本区」只删除本区该用户的记忆与候选。编辑或删除全局项会影响同一用户的其他工作区。已归档的聊天、摘要和模型服务端的历史不会随记忆删除。
- 默认「智能建议」复用后台长对话摘要调用。保留最近四轮，未压缩对话达到约 6000 Token 时尝试整理更早的记录。候选必须能追溯到用户原话，确认前不进入召回。「自动记忆」只自动追加普通事实、习惯和情景，高重要度条目仍需审核。「手动记忆」关闭后台提取。明确要求记住时，工具仍可保存工作区事实。模型不能自行覆盖或删除冲突记录。
- 短对话可点击「整理当前对话」。确认后最多取本会话最近四轮已归档用户输入，跳过疑似凭据，调用快速模型生成待确认建议。使用远程服务会发送相应内容并可能计费。敏感内容检测并非完整脱敏，请勿输入密钥。来源对话只在原工作区打开。
- 在新回复下点击「查看上下文」，逐次查看估算的输入构成、工具折叠、召回分数和复用次数。统计记录仅保存记忆标识与分数等元数据，详情会读取当前可见版本。服务返回的实际主模型用量在回复下方显示。
- 没有分区配额。可选环境变量 `V2_INPUT_TOKENS` 默认沿用总上限 16000，设为 0 关闭应用侧总上限。应用不会裁剪本轮用户输入。模型服务仍有自己的窗口限制。摘要校验失败会保留原摘要和进度，后续再试。

升级时保留已有配置、历史对话和旧版摘要。旧 Chroma 记录继续按原范围读取，手工编辑单条记录时才转入结构化存储，保留标识。桌面版工作区数据目录下的 `memory.sqlite` 保存本区记录和策略，`.workspace/_shared/profiles.sqlite` 保存明确共享的记录。独立命令行默认使用 `data/shared` 作为共享目录。备份时关闭程序，一并保留这些目录和原始 Chroma 库。

### v2.1.1 · 桌面工作区

新安装没有预置工作区、挂载、会话、记忆、示例资料或密钥。先新建工作区，在「设置与偏好」中配置全局服务，保存后重启启动器。使用本地 ONNX 前先下载权重。没有模型凭据时可以登记目录，正式建立索引需要完成配置。

1. 点击左上角工作区选择器创建、切换，或在工作区管理中修改名称。所有浏览器标签页共享当前工作区。切换会重启本机工作进程并刷新页面，旧标签页需刷新。未发送的输入请先自行保存。
2. 点击挂载文件夹，选择 Windows 本机目录或粘贴绝对路径。选择文件类型、是否递归、隐藏文件规则及排除模式。排除模式用分号分隔，例如 `草稿/*;*.bak`。预览只统计文件并显示少量相对路径，确认后才索引。挂载目录只读，应用自己的数据、模型及程序目录不能挂载。
3. 暂停后使用单独的活动索引视图，恢复时重新校准。重建目录会强制处理该目录，其余目录仍按增量同步。解除挂载会从活动索引移除该来源，历史会话、记忆、旧视图和备份并不会被安全擦除。
4. 活动工作区可每 10 秒检查挂载文件的大小和修改时间。同步记录显示模块阶段、更新量、失败数及最近 50 条记录。程序关闭期间不监听。目录脱机时保留原索引，恢复连接后可立即同步。
5. 在检索模型页为当前工作区选择向量化、重排方式和模型名。地址和凭据由全局设置提供。使用远程推理前请确认允许发送资料。工作区隔离仅用于同一台机器上的资料管理，不提供用户鉴权。

旧版的 `.env`、`workspace.yaml`、数据和手工目录仍从原位置加载，进入「原有工作区」访问。手工目录仍由原配置管理。新工作区清单与数据放在本机 `.workspace/`，目录 ID 不随改名变化。命令行与旧 Streamlit 页面仍使用原来的配置。备份须同时覆盖原数据和 `.workspace/`，不要把已使用过的项目文件夹直接分享给别人。

### v2.1.0 · 调用效率与故障恢复

[查看 12 道端到端评测的逐题对照与统计口径](benchmarks/v2.1.0.md)

- **工具选择**　模型结合表清单中的字段直接决定是否需要进一步查结构、读文档。可并行的独立查询可以同轮发出。工具仍须逐次通过权限和参数校验。
- **本轮缓存**　表清单与表结构按工具名和参数复用成功结果。只读工具需显式声明 `Tool(..., cacheable=True)`，写入、审批及未知操作会隔断复用。实时 SQL、记忆和导出默认不缓存。外部结构在同一轮中改变时，请新开一轮刷新。
- **控制上下文**　连续两轮仅重复相同只读结果时，模型根据现有依据总结。默认单条工具消息超过 6,000 字符时给模型显示截断标记和预览，预算紧张时进一步折叠。完整结果保留在会话中。
- **请求恢复**　按服务主机共享进程内配额。限流、临时服务故障和连接错误会退避，优先遵守 Retry-After。鉴权失败、已识别的余额不足和错误参数不会自动重试。重试仅覆盖模型及检索 API，已输出正文的流不会自动重放。
- **桌面交互**　主模型等待时显示倒计时和「停止等待」。等待取消或重试耗尽后，可从检查点继续或终止本轮。取消等待无法撤销已完成的写入，也不会中止已发出的 HTTP 请求。
- **用量统计**　主对话按每次流的最后一份有效累计用量计数。主模型次数统计完成的推理轮，重试和等待时间另列。模型耗时包含等待，工具累计耗时包含并行重叠，不能相加当作总耗时。未包含辅助推理、嵌入和重排的用量。

可选设置写入本机 `.env` 后重启。不同服务商的实际配额可能不同。

| 环境变量 | 默认值 | 作用 |
| :--- | ---: | :--- |
| `V2_API_RPM` | 60 | 每主机滚动 60 秒内的请求上限，0 关闭 |
| `V2_API_CONCURRENCY` | 4 | 每主机同时在途的请求上限，至少 1 |
| `V2_API_TPM` | 0 | 每分钟估算输入 Token 上限，0 关闭。仅用于本地调度，不包含输出，也不等同于账单 |
| `V2_API_RETRIES` | 3 | 主模型、辅助推理和重排的额外尝试次数，范围 0 至 10 |
| `EMBED_MAX_RETRIES` | 3 | 单个嵌入批次的额外尝试次数，范围 0 至 10 |

</details>

---

## 桌面端管理与诊断

- 在模型设置中修改服务和模型。密钥留空沿用原值，换服务地址时请填写对应密钥。保存后重启。切换向量模型会建立独立索引，首次同步可能较慢。
- 启动后后台增量同步，先处理表格再索引资料。知识库支持检索测试、查看分块和重建索引。删除共享上传文件会影响所有用户。
- 长期记忆按用户隔离，可新增、修改、停用或删除。带来源的记录可回看对话，旧记录可能没有来源。
- 对话中可展开工具执行过程。用量按主对话模型本轮调用累计，未含摘要、向量和重排等辅助请求。缓存统计取决于服务商返回值。
- 各模块在 `modules/<模块名>/prompt.txt` 维护提示词。注册时只加载启用模块。工具调度见 `agent_core/execution.py`，管理接口见 `management.py`，索引调度见 `shared/sync.py`。
- 本地推理验收运行 `python tests/neural_smoke.py`，使用独立临时资料。
- 桌面服务启动后自动在 EXE 同级的 `logs/` 记录本机事件；设置与偏好中可导出诊断日志 ZIP。服务无法启动时可查看 `desktop.log` 与 `worker.log`。Python 运行前的启动器环境检查不在日志覆盖范围内。

**数据与备份**　数据默认写入 `data/default`。可在 `workspace.yaml` 设置 `docs_dirs` 和 `storage.storage_dir`，也可用 `V2_WORKSPACE_CONFIG`、`V2_STORAGE_DIR`、`V2_KNOWLEDGE_BASE_DIR`、`V2_CHROMA_DIR`、`V2_DUCKDB_PATH` 覆盖路径。请勿指向旧项目真实库。切换用户仅用于本机分组，不提供登录鉴权。工作区资料、上传目录和数据表共享，聊天、用户记忆、联网时限和导出文件按身份区分。网页只监听本机。联网开关只控制网页工具，模型 API 仍需网络。

---

## 模块开发

<details>
<summary><b>新增一个模块</b></summary>

创建 `modules/example/__init__.py` 和 `modules/example/module.py`，在后者编写以下内容。

```python
from agent_core import tool
from registry import Module

@tool
def double(n: int) -> int:
    """计算整数的双倍。"""
    return n * 2

def register(fast, options):
    return Module(tools=[double])
```

在 `modules.yaml` 的 `modules` 下增加 `example: {enabled: true}`。只注册一次即可，主图不需要添加工具名称。也可以在 Python 中通过 `Application(extra_tools=[double])` 直接传入简单工具。

`registry.py` 定义模块描述。`prompt`、`context`、`sidebar`、`commands`、`extensions`、`sync`、`startup`、`shutdown`、`services` 均可选。`Tool` 可以设置 `visible`、`allowed`、`approval`、`writes` 以及 `after`。后处理接收工具值、调用、当前轮消息和最近两轮中的对话文本消息。工具失败返回 `Result(False, error=...)` 或抛出异常。身份从 `current_session()` 读取。

Agent 采用单进程会话锁，仅显式标记安全的独立读取可并发，按请求顺序返回结果，写入与审批串行执行。写操作需显式标注 `writes`，重要操作还应标注 `approval` 并在业务层实现权限检查和事务。请求去重不能替代外部系统的幂等保证。生产使用前请自行验证目标模型、鉴权及数据保护策略。

</details>

<details>
<summary><b>Windows 启动器、聊天界面与旧版入口</b></summary>

双击 `TestAgentV2.exe` 启动，本地服务准备好后自动打开默认浏览器。重复运行会唤起已有启动器。可以在控制窗口停止或重新启动，关闭控制窗口会等待正在执行的请求结束。服务仅监听本机的动态端口，重启后请使用新打开的页面。当前浏览器中的主题和用户选择按网页地址保存，端口变化后可能需要重新选择。会话原文保存在原来的 SQLite 数据库中。

启动器依赖同目录的 `.venv`、`desktop.py`、`frontend` 和其余项目文件，移动时请保留整个项目。启动失败时可运行 `start_web.bat` 查看诊断。重编译使用 `launcher/build.ps1`。`TestAgentV2.exe --check` 使用无模型模式自动启动本地服务、请求页面并退出，不打开浏览器。

Enter 发送，Shift+Enter 换行。左侧可搜索对话标题、上传共享资料、查看数据表，也可进入文件中心管理导出文件。单个上传文件上限为 20 MB。点击输入框内的联网按钮限时授权 15 分钟。模型配置也可在 `.env` 中维护，更改后请重启服务。旧版 Streamlit 页面仍可使用以下命令启动。

```powershell
.\.venv\Scripts\python.exe -m streamlit run web_ui.py --server.address 127.0.0.1
```

`preview` 中的截图均来自模拟对话和独立临时数据目录。

</details>

<details>
<summary><b>版本管理与 Obsidian 变更日志</b></summary>

首个本地基线为 `v2.0.0`。日常提交使用 Git 短哈希识别，正式版本使用带说明的标签。现有 EXE 与启动器源码一起纳入版本管理。首次克隆后需自行建立虚拟环境、安装锁定依赖、配置本机 `.env` 并准备模型，参见上方启动说明。

本仓库使用 `.githooks`。提交、合并、改写提交和标签变动后，从本地分支、标签及当前 HEAD 的可达历史重建笔记中两个标记之间的记录。未提交的文件编辑不会触发同步。手写补充放在自动区外。每次更新可按以下格式记录。

```text
fix(memory): 修正停用后仍显示旧偏好的问题

变更：解释影响范围和原因
验证：记录测试方法、结果和未验证项
```

钩子在操作完成后运行，失败不会撤销提交。修复路径或笔记标记后可随时执行 `python tools/sync_obsidian.py` 补记，再用 `python tools/sync_obsidian.py --check` 验证。不要把敏感信息写入提交标题或公开的变更和验证行。

这是维护者可选功能，运行助手无需 Obsidian。Git 不会复制本地配置。先准备同名笔记，保留独占一行的 `<!-- TestAgentV2:git:start -->` 和 `<!-- TestAgentV2:git:end -->` 标记，检查已有钩子，再在仓库根目录设置。下面的路径请按本机替换。

```powershell
git config --local testagent.obsidianLog "D:/MyVault/TestAgentV2 变更日志.md"
git config --local testagent.python ((Get-Command python.exe).Source.Replace('\','/'))
git config --local core.hooksPath .githooks
python tools/sync_obsidian.py
python tools/sync_obsidian.py --check
```

</details>

---

## 许可证

Copyright (c) 2026 sasaku-s。项目源码采用 [MIT License](LICENSE)，允许使用、修改及再分发。分发时请保留版权声明和许可文本。第三方依赖及另行下载的模型遵循各自的许可条款。
