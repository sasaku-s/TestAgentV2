# TestAgentV2

**用自然语言检索文档、查询表格，并把结果导出成报告。** TestAgentV2 是一个在本机运行的 Python 桌面助手。大模型根据对话选择工具，程序负责权限检查、执行和回传结果。你可以展开调用记录，查看回答用到了哪些资料和工具。

**[下载 Windows 干净分发包 · v2.1.2](https://github.com/sasaku-s/TestAgentV2/releases/download/v2.1.2/TestAgentV2-v2.1.2-clean.zip)** · [发布说明与校验值](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.2)

[快速开始](#快速开始) · [功能开关](#功能开关) · [新增模块](#新增模块) · [MIT 许可](LICENSE)

![TestAgentV2 桌面对话界面，使用模拟资料](preview/chat.png)

## 试一个完整任务

将样例表格 `销售.xlsx` 和说明文件 `统计口径.md` 上传到资料库，完成同步后提问。假设表格里有月份、地区和销售额三列。

> 先查统计口径，再按地区汇总 3 月销售额。列出采用的口径和数据来源，把结果导出为 Word。缺少列时先告诉我。

在对话中展开工具记录，检查检索片段和查询结果，再从侧栏下载报告。没有资料时也可以直接聊天。

| 资料库与检索 | 工具调用过程 |
| --- | --- |
| ![资料库](preview/library.png) | ![调用过程](preview/trace.png) |

## 快速开始

推荐使用 Windows 和 64 位 Python 3.12。使用 ZIP 包无需安装 Git。请准备支持 OpenAI 兼容 Chat Completions、流式工具调用及 `finish_reason` 的模型服务。启动器依赖项目目录和虚拟环境。

### 1. 获取程序并安装依赖

**直接下载**　从 [v2.1.2 的 Assets](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.2) 选择 `TestAgentV2-v2.1.2-clean.zip`。完整解压后，进入内含 `安装说明.txt` 的目录，双击 `TestAgentV2.exe`。若提示缺少运行环境，按窗口说明在当前目录执行安装命令，再点击「重新检测」。完成后进入第 2 步。

分发包包含启动器和程序源码，不含 Python 虚拟环境、模型权重、密钥、聊天或工作区资料。分享时请使用原始 ZIP。升级前请先备份 `.env`、`workspace.yaml`、`.workspace/`、`data/` 和自定义存储目录。

**从源码安装**　也可以在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/sasaku-s/TestAgentV2.git
Set-Location TestAgentV2
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

### 2. 首次启动向导（v2.1.2）

双击 `TestAgentV2.exe`。启动器检查 Python、项目虚拟环境、基础包版本及 Tk / SQLite，缺少依赖时会给出安装提示。安装完成后点击重新检测。检查不会自动安装软件。

若项目根目录已有 `.env`，启动时直接沿用，即使是空文件也不会触发创建。若要使用自己的配置，在启动前放入与 EXE 同级的目录。已有配置有问题时请手动检查，或在设置与偏好中主动修改。

没有 `.env` 时可以选择全 API、混合或自定义模式。向导只校验格式，不测试在线服务。使用全 API 模式需分别填写对话、向量和重排服务地址、模型名与密钥。混合模式使用对话 API 及本地 ONNX 推理。自定义模式可以单独选择向量与重排方式。选用本地 Sentence Transformers 时请另装 `requirements-local.txt`。

使用本地 ONNX 前先下载权重，纯 API 用户跳过这一步。

```powershell
.\.venv\Scripts\python.exe install_models.py
```

若只想先体验聊天，可将 `EMBED_PROVIDER=hash` 和 `RERANK_PROVIDER=none` 写入 `.env`，跳过权重下载。此模式的语义检索能力有限。

### 3. 启动并导入资料

双击 `TestAgentV2.exe` 打开本机网页，新建工作区后挂载目录或上传资料。运行下方命令则进入使用旧工作区配置的终端。终端中使用 `/sync`。

```powershell
.\.venv\Scripts\python.exe -X utf8 main.py
```

> **隐私提示**　模型服务可能收到对话、文档片段和工具结果。关闭网页搜索只会禁用网页工具。请先用样例数据测试，避免将敏感资料发给未经授权的服务。本机用户切换不提供访问控制。

## 代码导览

| 入口 | 职责 |
| --- | --- |
| [desktop.py](desktop.py) · [main.py](main.py) | 本机网页和终端两种交互入口 |
| [app.py](app.py) · [registry.py](registry.py) | 创建应用，按配置装配模型、服务和工具 |
| [agent_core/](agent_core/) | 管理对话上下文，循环调用模型、校验并执行工具，直至生成回答或暂停等待审批 |
| [modules/](modules/) · [modules.yaml](modules.yaml) | 五个业务模块和启用配置 |
| [shared/](shared/) · [management.py](management.py) | 共享服务、资料同步和管理操作 |

本项目从 [TestAgent](https://github.com/sasaku-s/TestAgent) 演进而来，内置独立的 AgentCore 源码，无需同时克隆其他仓库。

## 版本记录

| 版本 | 主要更新 |
|---|---|
| [v2.2.1](benchmarks/v2.2.1.md) | 结构化记忆向量持久化、批量来源查询、摘要任务合并与旧库清理恢复 |
| v2.2.0 | 记忆中心、跨工作区画像、候选审核、结构化摘要和上下文查看器 |
| [v2.1.2](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.2) | 首次配置向导、Python 环境检测、已有配置保护和干净分发包 |
| [v2.1.1](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.1) | 独立工作区、目录挂载、文件过滤与自动同步 |
| [v2.1.0](https://github.com/sasaku-s/TestAgentV2/releases/tag/v2.1.0) | 工具调用优化、限流恢复和用量统计 |

## v2.2.1 · 内部优化

沿用现有配置与数据路径。首次使用记忆时按需增加缓存、修订号和待清理表，无需手动重建。模型变化或首次检索可能产生正文编码费用。超长单轮历史压缩可能分多次调用快速模型，当前输入保持完整。见[离线验证与边界](benchmarks/v2.2.1.md)。

## v2.2.0 · 记忆中心与上下文

- 在侧栏打开「记忆中心」。添加画像时默认选择全局，保存前会要求确认。普通偏好、习惯和事实可选择范围。项目与情景只属于当前工作区。固定的记录、画像、当前项目和近期情景可直接参与对话，其余按语义、重要度、时间和召回频率排序。归档、停用或待确认的记录不参与召回。
- 「策略」控制当前用户在本工作区的共享与提取方式。关闭共享会隐藏全局项。「清空本区」只删除本区该用户的记忆与候选。编辑或删除全局项会影响同一用户的其他工作区。已归档的聊天、摘要和模型服务端的历史不会随记忆删除。
- 默认「智能建议」复用后台长对话摘要调用。保留最近四轮，未压缩对话达到约 6000 Token 时尝试整理更早的记录。候选必须能追溯到用户原话，确认前不进入召回。「自动记忆」只自动追加普通事实、习惯和情景，高重要度条目仍需审核。「手动记忆」关闭后台提取。明确要求记住时，工具仍可保存工作区事实。模型不能自行覆盖或删除冲突记录。
- 短对话可点击「整理当前对话」。确认后最多取本会话最近四轮已归档用户输入，跳过疑似凭据，调用快速模型生成待确认建议。使用远程服务会发送相应内容并可能计费。敏感内容检测并非完整脱敏，请勿输入密钥。来源对话只在原工作区打开。
- 在新回复下点击「查看上下文」，逐次查看估算的输入构成、工具折叠、召回分数和复用次数。统计记录仅保存记忆标识与分数等元数据，详情会读取当前可见版本。服务返回的实际主模型用量在回复下方显示。
- 没有分区配额。可选环境变量 `V2_INPUT_TOKENS` 默认沿用总上限 16000，设为 0 关闭应用侧总上限。应用不会裁剪本轮用户输入。模型服务仍有自己的窗口限制。摘要校验失败会保留原摘要和进度，后续再试。

升级时保留已有配置、历史对话和旧版摘要。旧 Chroma 记录继续按原范围读取，手工编辑单条记录时才转入结构化存储，保留标识。桌面版工作区数据目录下的 `memory.sqlite` 保存本区记录和策略，`.workspace/_shared/profiles.sqlite` 保存明确共享的记录。独立命令行默认使用 `data/shared` 作为共享目录。备份时关闭程序，一并保留这些目录和原始 Chroma 库。

## v2.1.1 · 桌面工作区

新安装没有预置工作区、挂载、会话、记忆、示例资料或密钥。先新建工作区，在设置与偏好中配置全局服务，保存后重启启动器。使用本地 ONNX 前先下载权重。没有模型凭据时可以登记目录，正式建立索引需要完成配置。

1. 点击左上角工作区选择器创建、切换，或在工作区管理中修改名称。所有浏览器标签页共享当前工作区。切换会重启本机工作进程并刷新页面，旧标签页需刷新。未发送的输入请先自行保存。
2. 点击挂载文件夹，选择 Windows 本机目录或粘贴绝对路径。选择文件类型、是否递归、隐藏文件规则及排除模式。排除模式用分号分隔，例如 `草稿/*;*.bak`。预览只统计文件并显示少量相对路径，确认后才索引。挂载目录只读，应用自己的数据、模型及程序目录不能挂载。
3. 暂停后使用单独的活动索引视图，恢复时重新校准。重建目录会强制处理该目录，其余目录仍按增量同步。解除挂载会从活动索引移除该来源，历史会话、记忆、旧视图和备份并不会被安全擦除。
4. 活动工作区可每 10 秒检查挂载文件的大小和修改时间。同步记录显示模块阶段、更新量、失败数及最近 50 条记录。程序关闭期间不监听。目录脱机时保留原索引，恢复连接后可立即同步。
5. 在检索模型页为当前工作区选择向量化、重排方式和模型名。地址和凭据由全局设置提供。使用远程推理前请确认允许发送资料。工作区隔离仅用于同一台机器上的资料管理，不提供用户鉴权。

旧版的 `.env`、`workspace.yaml`、数据和手工目录仍从原位置加载，进入“原有工作区”访问。手工目录仍由原配置管理。新工作区清单与数据放在本机 `.workspace/`，目录 ID 不随改名变化。命令行与旧 Streamlit 页面仍使用原来的配置。备份须同时覆盖原数据和 `.workspace/`，不要把已使用过的项目文件夹直接分享给别人。

## v2.1.0 · 调用效率与故障恢复

[查看 12 道端到端评测的逐题对照与统计口径](benchmarks/v2.1.0.md)

- **工具选择**　模型结合表清单中的字段直接决定是否需要进一步查结构、读文档。可并行的独立查询可以同轮发出。工具仍须逐次通过权限和参数校验。
- **本轮缓存**　表清单与表结构按工具名和参数复用成功结果。只读工具需显式声明 `Tool(..., cacheable=True)`，写入、审批及未知操作会隔断复用。实时 SQL、记忆和导出默认不缓存。外部结构在同一轮中改变时，请新开一轮刷新。
- **控制上下文**　连续两轮仅重复相同只读结果时，模型根据现有依据总结。默认单条工具消息超过 6,000 字符时给模型显示截断标记和预览，预算紧张时进一步折叠。完整结果保留在会话中。
- **请求恢复**　按服务主机共享进程内配额。限流、临时服务故障和连接错误会退避，优先遵守 Retry-After。鉴权失败、已识别的余额不足和错误参数不会自动重试。重试仅覆盖模型及检索 API，已输出正文的流不会自动重放。
- **桌面交互**　主模型等待时显示倒计时和“停止等待”。等待取消或重试耗尽后，可从检查点继续或终止本轮。取消等待无法撤销已完成的写入，也不会中止已发出的 HTTP 请求。
- **用量统计**　主对话按每次流的最后一份有效累计用量计数。主模型次数统计完成的推理轮，重试和等待时间另列。模型耗时包含等待，工具累计耗时包含并行重叠，不能相加当作总耗时。未包含辅助推理、嵌入和重排的用量。

可选设置写入本机 `.env` 后重启。不同服务商的实际配额可能不同。

| 环境变量 | 默认值 | 作用 |
|---|---:|---|
| `V2_API_RPM` | 60 | 每主机滚动 60 秒内的请求上限，0 关闭 |
| `V2_API_CONCURRENCY` | 4 | 每主机同时在途的请求上限，至少 1 |
| `V2_API_TPM` | 0 | 每分钟估算输入 Token 上限，0 关闭。仅用于本地调度，不包含输出，也不等同于账单 |
| `V2_API_RETRIES` | 3 | 主模型、辅助推理和重排的额外尝试次数，范围 0 至 10 |
| `EMBED_MAX_RETRIES` | 3 | 单个嵌入批次的额外尝试次数，范围 0 至 10 |

## 功能开关

修改 modules.yaml 中的 enabled 并重启。设置为 modules: {} 可运行纯聊天。禁用的包不会被注册中心导入。暂停中的审批应先处理完再调整配置。

| 模块 | 工具数 | 行为 |
|---|---:|---|
| knowledge | 1 | Markdown、TXT、PDF、Word 检索，结合 BM25 和向量召回。结果较弱时结合最近对话和原检索词尝试补搜 |
| memory | 3 | 用户级长期记忆、召回与冲突处理。清空须在界面或终端确认 |
| database | 3 | CSV、Excel 和配置的外部数据源。列出表、描述结构、只读 SQL 查询 |
| web | 2 | 模块默认加载，网络工具默认隐藏。侧栏限时授权或在终端执行 /web on 15、/web off，执行前再次核验 |
| export | 1 | 生成 Markdown、Word、PDF，侧栏下载，终端用 /files 查看 |

知识库和数据库同时开启时先同步表格，再通过可选服务索引表结构。关闭数据库时，已索引的资料需重新同步以移除旧表结构。关闭模块不会删除其持久化数据或历史对话。

新安装默认使用 CPU 版 ONNX。缺少模型时运行 python install_models.py 下载 BAAI 模型的量化版本 [bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5) 和 [bge-reranker-base](https://huggingface.co/Xenova/bge-reranker-base)。启动时不会自动下载。保留已有 .env 的选择。api 模式会把待向量化的文档、查询、记忆或待排序片段发给相应服务。local 模式另装 requirements-local.txt。轻量模式可选 hash 和 none。

## 桌面端管理与诊断

- 在模型设置中修改服务和模型。密钥留空沿用原值，换服务地址时请填写对应密钥。保存后重启。切换向量模型会建立独立索引，首次同步可能较慢。
- 启动后后台增量同步，先处理表格再索引资料。知识库支持检索测试、查看分块和重建索引。删除共享上传文件会影响所有用户。
- 长期记忆按用户隔离，可新增、修改、停用或删除。带来源的记录可回看对话，旧记录可能没有来源。
- 对话中可展开工具执行过程。用量按主对话模型本轮调用累计，未含摘要、向量和重排等辅助请求。缓存统计取决于服务商返回值。
- 各模块在 modules/<模块名>/prompt.txt 维护提示词。注册时只加载启用模块。工具调度见 agent_core/execution.py，管理接口见 management.py，索引调度见 shared/sync.py。
- 本地推理验收运行 python tests/neural_smoke.py，使用独立临时资料。

数据默认写入 data/default。可在 workspace.yaml 设置 docs_dirs 和 storage.storage_dir。也可用 V2_WORKSPACE_CONFIG、V2_STORAGE_DIR、V2_KNOWLEDGE_BASE_DIR、V2_CHROMA_DIR、V2_DUCKDB_PATH 覆盖路径。请勿指向旧项目真实库。切换用户仅用于本机分组，不提供登录鉴权。工作区资料、上传目录和数据表共享，聊天、用户记忆、联网时限和导出文件按身份区分。网页只监听本机。联网开关只控制网页工具，模型 API 仍需网络。

## 新增模块

创建 modules/example/__init__.py 和 modules/example/module.py，在后者编写以下内容。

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

在 modules.yaml 的 modules 下增加 example: {enabled: true}。只注册一次即可，主图不需要添加工具名称。也可以在 Python 中通过 Application(extra_tools=[double]) 直接传入简单工具。

registry.py 定义模块描述。prompt、context、sidebar、commands、extensions、sync、startup、shutdown、services 均可选。Tool 可以设置 visible、allowed、approval、writes 以及 after。后处理接收工具值、调用、当前轮消息和最近两轮中的对话文本消息。工具失败返回 Result(False, error=...) 或抛出异常。身份从 current_session() 读取。

Agent 采用单进程会话锁，仅显式标记安全的独立读取可并发，按请求顺序返回结果，写入与审批串行执行。写操作需显式标注 writes，重要操作还应标注 approval 并在业务层实现权限检查和事务。请求去重不能替代外部系统的幂等保证。生产使用前请自行验证目标模型、鉴权及数据保护策略。

## 验收范围

从仓库根目录运行隔离测试和启动器自检。

```powershell
$env:TESTAGENT_V2_ISOLATED = "1"
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -t . -v
.\TestAgentV2.exe --check
```

tests 使用模拟模型、模拟网络、临时目录和样例资料。覆盖模型协议分片、长对话、工具错误、重复执行、审批恢复、模块开关、真实本地 DuckDB 和 Chroma 操作、Markdown 导出以及 Streamlit 页面初始化。未使用真实模型凭据、外部数据库、真实网页搜索或神经网络权重。

## Windows 启动器和聊天界面

双击 TestAgentV2.exe 启动，本地服务准备好后自动打开默认浏览器。重复运行会唤起已有启动器。可以在控制窗口停止或重新启动，关闭控制窗口会等待正在执行的请求结束。服务仅监听本机的动态端口，重启后请使用新打开的页面。当前浏览器中的主题和用户选择按网页地址保存，端口变化后可能需要重新选择。会话原文保存在原来的 SQLite 数据库中。

启动器依赖同目录的 .venv、desktop.py、frontend 和其余项目文件，移动时请保留整个项目。启动失败时可运行 start_web.bat 查看诊断。重编译使用 launcher/build.ps1。TestAgentV2.exe --check 使用无模型模式自动启动本地服务、请求页面并退出，不打开浏览器。

Enter 发送，Shift+Enter 换行。左侧可搜索对话标题、上传共享资料、查看数据表和下载导出文件。单个上传文件上限为 20 MB。点击输入框内的联网按钮限时授权 15 分钟。模型配置也可在 .env 中维护，更改后请重启服务。旧版 Streamlit 页面仍可使用以下命令启动。

    .\.venv\Scripts\python.exe -m streamlit run web_ui.py --server.address 127.0.0.1

preview 中的截图均来自模拟对话和独立临时数据目录。

## 版本管理与 Obsidian

首个本地基线为 `v2.0.0`。日常提交使用 Git 短哈希识别，正式版本使用带说明的标签。现有 EXE 与启动器源码一起纳入版本管理。首次克隆后需自行建立虚拟环境、安装锁定依赖、配置本机 .env 并准备模型，参见上方启动说明。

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

## 许可证

Copyright (c) 2026 sasaku-s。项目源码采用 [MIT License](LICENSE)，允许使用、修改及再分发。分发时请保留版权声明和许可文本。第三方依赖及另行下载的模型遵循各自的许可条款。
