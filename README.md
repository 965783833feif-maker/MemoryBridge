# MemoryBridge

**在一个 AI 里说过的偏好，换个 AI 也能用。**

比如，你每周都要告诉 AI「先写本周成果，再写下周计划」。用 MemoryBridge 把这条偏好保存在电脑上，下一次换个助手，只要让它查一下周报格式，就能接着写。

![在 Codex 里保存“先写成果，再写下周计划”，在 Gemini CLI 里提供本周进展，助手查到格式后按两段生成周报。](docs/images/weekly-report.svg)

上图是模拟对话。MemoryBridge 记住了**周报格式**。这周做了什么、下周准备做什么，仍由你在新对话里提供。

[工作原理](#工作原理) · [产品架构](#产品架构) · [快速开始](#快速开始) · [接入客户端](#接入客户端) · [跨客户端验证](#跨客户端验证) · [隐私边界](#隐私边界) · [常见问题](#常见问题)

## 还可以用来做什么

| 场景 | 你可以这样说 |
| --- | --- |
| 记住写作习惯 | “请记住，给新同事写操作说明时，每一步都配一个例子。” |
| 接着做上次的任务 | “把手册初稿的位置、已写完的章节和下一步存成任务，交给另一个助手继续。” |
| 找回之前的决定 | “上次把周报从三段改成两段是哪天？帮我查一下变更记录。” |
| 翻找读书笔记 | “从我保存的知识笔记里，找出讲如何组织会议的那篇摘要。” |

## 工作原理

可以把 MemoryBridge 理解为两个助手共用的本地笔记本。一个助手把你指定的内容写进去，另一个助手按主题查出来。

![同一台电脑上的 Codex 写入周报格式，Gemini CLI 通过 MemoryBridge 从同一份本地记忆库取回偏好。](docs/images/local-memory.svg)

- **使用条件**　两个助手都要接入 MemoryBridge，使用同一台电脑上的同一个数据目录和空间。只在网页里打开两个聊天窗口，无法直接共享记忆。
- **共享范围**　MemoryBridge 不会自动搬运整段聊天，也不会把文件从一台电脑同步到另一台。换到空的数据目录，助手就查不到刚才的格式。
- **隐私提醒**　记忆文件保存在本机。查到的内容会交给发起查询的客户端，客户端可能将其发送给模型服务。[查看隐私边界](#隐私边界)

<details>
<summary><strong>想了解技术细节？</strong></summary>

MCP 是 AI 助手调用外部工具的一种协议。每个客户端通过标准输入输出（stdio）启动自己的 MemoryBridge 进程。两个进程读写同一个 SQLite 文件，无需额外启动网络服务。

在上面的例子里，Codex 调用 `remember` 保存一条偏好，Gemini CLI 调用 `brief` 或 `search` 取回记录，再结合本周进展撰写周报。偏好和任务保存在 `memory.sqlite`，资料摘要单独保存在 `knowledge.sqlite`。

</details>

## 快速开始

**适用环境**　macOS 或 Linux，Python 3.11 或更高版本，以及支持本地 MCP（stdio）的 AI 客户端。MemoryBridge 本身无需 API 密钥，也无需安装第三方包。

**1. 下载项目**

在 GitHub 仓库页面点击绿色的 **Code** 按钮，选择 **Download ZIP**。解压后，在能看到 `README.md` 和 `app` 文件夹的目录打开终端。如果使用 Git，也可以用以下命令下载并进入项目目录。

```bash
git clone https://github.com/965783833feif-maker/MemoryBridge.git
cd MemoryBridge
```

**2. 创建本地记忆库**

在项目目录执行下面三行命令。第一行用于查看版本，如果低于 Python 3.11，请先升级 Python。

```bash
python3 --version
python3 scripts/bootstrap.py
python3 app/bridge.py status
```

首次运行会在 `~/.memorybridge/` 建立空库。看到 `"counts": {}`、`"tasks": 0` 和 `knowledge` 中的 `"total": 0`，说明初始化成功。重复执行初始化会保留已有记录。接下来需要[连接两个客户端](#接入客户端)，再试试开头的周报示例。

> 想先试用？在初始化前设置 `export MEMORYBRIDGE_HOME="$(mktemp -d)"`，然后在同一终端执行命令。这个目录不会随终端关闭而自动删除。桌面客户端可能不会继承终端环境变量。

## 接入客户端

绝对路径就是文件在电脑上的完整地址。在项目目录运行下面两行命令，依次取得 Python 和服务脚本的绝对路径。

```bash
python3 -c 'import sys; print(sys.executable)'
python3 -c 'from pathlib import Path; print(Path("app/bridge.py").resolve())'
```

将两行输出分别替换下方的 `PYTHON_PATH` 和 `BRIDGE_PATH`。把服务条目合并到现有配置，保留其他服务。配置后重启客户端，由客户端负责启动 MemoryBridge。若直接使用仓库里的模板文件，则把模板中的 `APP_PATH` 替换为仓库根目录的绝对路径。

### Codex

编辑 `~/.codex/config.toml`。也可以下载 [TOML 模板](examples/codex-mcp.toml)。

```toml
[mcp_servers.memory_bridge]
command = "PYTHON_PATH"
args = ["-B", "BRIDGE_PATH", "serve", "codex"]
startup_timeout_sec = 30
```

### Gemini CLI

编辑 `~/.gemini/settings.json`。如果已有 `mcpServers`，只在其中添加 `memory_bridge`。另见 [JSON 模板](examples/gemini-mcp.json)。

```json
{
  "mcpServers": {
    "memory_bridge": {
      "command": "PYTHON_PATH",
      "args": ["-B", "BRIDGE_PATH", "serve", "gemini"]
    }
  }
}
```

### 其他支持 stdio 的 MCP 客户端

使用相同的 Python 和脚本路径，把 `serve` 后的客户端标识换成 `editor`、`desktop` 等不同名称。标识以小写英文字母开头，最长 31 个字符，可包含小写字母、数字、下划线和短横线。`all` 用于查询全部客户端。

**共享记忆需要相同的数据目录和空间。** 客户端标识用来区分来源和任务归属，会写入本地记录。请避免使用真实姓名或邮箱。

## 跨客户端验证

用开头的周报例子试一次。下面的两段话可以直接复制，遇到工具调用提示时请核对并按需授权。

**第一步，在 Codex 记下格式**

> 请用 MemoryBridge 记住我的周报格式，先写本周成果，再写下周计划。请把这条偏好存到“偏好/示例/周报格式”，并告诉我是否已生效。

看到 `active` 表示记录已生效。如果显示 `pending`，意味着这条记录还在等你确认，处理方法见下方。

**第二步，在 Gemini CLI 新开一段对话**

> 本周上线了搜索功能，下周准备增加筛选功能。请先用 MemoryBridge 查一下我的周报格式，告诉我这条偏好来自哪个客户端，再按这个格式写周报。

**怎么判断成功？** 看它能否查到来源为 `codex` 的原始偏好。单看周报恰好分成两段，还不能证明它读到了记忆。

<details>
<summary><strong>用终端核对结果、处理待确认项或删除示例</strong></summary>

在项目目录执行以下命令，分别查看当前记录、变更历史和待确认项。

```bash
python3 app/bridge.py search "周报格式"
python3 app/bridge.py timeline "偏好/示例/周报格式"
python3 app/bridge.py pending
```

确认编号后执行 `python3 app/bridge.py accept 12 --apply` 或 `python3 app/bridge.py reject 12 --apply`。把 `12` 替换成实际编号。

若要清除刚才的示例，可执行 `python3 app/bridge.py forget "偏好/示例/周报格式" --apply`。这会删除该主题的全部版本与别名，请先核对主题键。

</details>

## 产品架构

从上往下看，先找你从哪里发起操作，再看 MemoryBridge 用哪项功能处理，最后看记录存在哪个文件里。[打开架构大图](docs/images/architecture.svg)

![MemoryBridge 产品架构。AI 客户端和本机终端调用本地功能，记忆与任务共用数据库，知识笔记单独保存，工具清单按需启用。图下方说明离线导入、使用统计与本地配置。](docs/images/architecture.svg)

拿周报举例，同一件事可以分成三类内容。

- **长期记忆**保存“先写成果，再写计划”这条长期偏好。
- **任务交接**记录“周报初稿写到哪了、文件放在哪、下一步做什么”。接手的助手仍需要有权限打开原文件。
- **知识笔记**保存你选中的写作指南摘要。助手可以参考它，不能据此认定你已经采用了指南中的建议。

橙色虚线标出可选的**工具清单**。默认关闭，不影响记忆共享。上图展示默认个人空间的功能。使用项目空间时，知识库和工具清单不可用。

<details>
<summary><strong>从架构图找到对应的代码和本地文件</strong></summary>

| 对应功能 | 代码入口 | 读取或生成的内容 |
| --- | --- | --- |
| MCP 接入与命令行管理 | [bridge.py](app/bridge.py) | 处理请求、选择工具、返回结果。各客户端分别启动本地进程 |
| 记忆、检索与任务交接 | [bridge.py](app/bridge.py)、[recall.py](app/recall.py) | `memory.sqlite` 中的主题、历史版本、别名和任务快照 |
| 知识笔记与离线导入 | [knowledge.py](app/knowledge.py)、[chatgpt_import.py](app/chatgpt_import.py) | 选中的摘句存入 `knowledge.sqlite`，不写入个人事实 |
| 本地配置与工具清单 | [settings.py](app/settings.py)、[tool_registry.py](app/tool_registry.py) | 读取 `rules.json`，查询清单时可生成 `tool-registry.json` |
| 使用统计 | [activity.py](app/activity.py)、[bridge.py](app/bridge.py) | 从 `audit-events.jsonl` 汇总调用次数，执行 `report` 时生成 `report.json` |

</details>

## 工具速查

默认的 `personal` 空间提供 10 个工具。完整的客户端使用约定见 [RULES.md](app/RULES.md)。

| MCP 工具 | 用途 |
| --- | --- |
| `remember` | 保存单项事实，标注用户明示或工具验证等证据 |
| `brief`、`search` | 先取精简索引，再按需取详细记录。只查事实时传 `kind=fact` |
| `timeline`、`as_of`、`review` | 查看主题版本、回查指定日期、浏览近期主题 |
| `task` | 按版本读写任务快照，原客户端用 `handoff` 交接执行中的任务 |
| `knowledge_save`、`knowledge_search` | 保存和检索独立知识笔记。保存需要明确确认 |
| `status` | 查看记录量、待确认项和按客户端汇总的调用次数 |
| `registry`（可选） | 静态检查本地指定的 MCP 配置和技能清单，默认关闭 |

## 隐私边界

- **哪些数据离开电脑？** MemoryBridge 本身不启动网络监听，不做云端同步。工具结果会返回给调用它的客户端，客户端可能将这些内容发送给模型服务。请只接入可信客户端。
- **谁能看到记忆？** 同一数据目录和空间内的客户端能读取共享内容。SQLite 文件未加密。项目空间只做逻辑分区，不能作为不同用户之间的访问控制。
- **会自动保存所有聊天吗？** 服务只处理收到的工具调用或主动导入的文件。默认规则要求用户明确提出保存，自动记录依赖用户授权和客户端遵守规则。关键词过滤可能有遗漏，请勿保存凭证、身份信息或机密。
- **哪些文件需要保密？** 数据目录中的 `memory.sqlite`、`knowledge.sqlite`、`rules.json`、日志、清单、导出和备份都应留在本地。提交问题时请用虚构样例复现。

## 可选设置

<details>
<summary><strong>更换数据目录或按项目分开</strong></summary>

在初始化和每个客户端的 MCP 进程中，将 `MEMORYBRIDGE_HOME` 设为同一个绝对路径。首次初始化请选择仓库外的独立空目录，已有目录须归当前用户所有，权限为 `700`。程序会核对已有数据库的格式及完整性，拒绝使用不兼容的数据库。

在启动参数末尾添加 `"--scope", "project-demo"`，即可使用单独的项目空间。项目空间不提供知识库和工具清单。需要分开存放数据库时，请使用不同数据目录。`private` 空间仅限本地命令行。

</details>

<details>
<summary><strong>自定义检索词与隐私词</strong></summary>

参考 [本地规则示例](examples/rules.example.json)，在数据目录创建或编辑 `rules.json`。真实规则请只填写在本地副本中。

- `topics` 将主题键映射到常用问法，`tools` 给工具增加别名。二者只影响检索。
- `sensitive_terms` 是追加的拦截词列表，例如 `["示例内部代号"]`。每项最多 100 个字符，按文字匹配，忽略大小写、空白、连字符和下划线。

下一次 MCP 请求或命令行调用即生效。匹配的普通记忆、项目记忆、任务和知识笔记会被阻止写入，已有匹配内容会在相应查询中隐藏。移除规则后内容可能重新可见。规则不会删除历史数据、导出或备份，也不覆盖命令行的 `private` 空间和工具清单。

</details>

<details>
<summary><strong>从 ChatGPT 导出文件中选择知识摘句</strong></summary>

运行 `python3 app/chatgpt_import.py --interactive`，在本地选择导出的 ZIP 或 JSON 文件。逐条检查标题和 AI 回答摘句，选择编号后再确认。导入的摘句只进入知识库。再次运行同一命令并输入 `u`，可按批次撤销。

</details>

<details>
<summary><strong>启用本机工具清单</strong></summary>

给 MCP 进程设置 `MEMORYBRIDGE_REGISTRY=1` 并重启。将下面的 `registry` 字段合并到本地 `rules.json`。请把示例路径换成你授权检查的路径。未配置路径时清单为空。

```json
{
  "registry": {
    "editor": {
      "configs": ["~/example-editor/settings.json"],
      "skills": ["~/example-editor/skills"]
    }
  }
}
```

`configs` 接受含 `mcpServers` 或 `mcp_servers` 的 JSON、TOML 文件。`skills` 指向技能子目录的上级目录。还可配置 `plugins`、`plugin_caches` 和 `tool_caches`。路径使用绝对路径或以 `~/` 开头。

清单检查不启动第三方程序。名称、版本、状态等会写入本地 `tool-registry.json`，并可返回给客户端。查询含版本号的记忆时也可能比对已配置的技能版本。实际可用工具以当前客户端授权为准。

</details>

## 常见问题

| 现象 | 先检查什么 |
| --- | --- |
| 客户端找不到服务 | 检查 Python 版本、两个绝对路径和配置语法，确认已运行初始化命令并重启客户端 |
| 一个客户端保存了，另一个查不到 | 检查两端的数据目录和 `--scope`，再用 `pending` 查看待确认项，核对本地隐私词 |
| 手动运行 `serve` 后一直没有输出 | stdio 服务正在等待客户端输入。日常检查请用 `python3 app/bridge.py status` |
| 想看最近一周的调用情况 | 运行 `python3 app/bridge.py status --days 7`。运行 `python3 app/bridge.py report` 可在数据目录生成 `report.json` |

## 测试与贡献

```bash
python3 -B -m unittest discover -s tests -v
```

测试使用临时用户目录和虚构数据，通过 MCP 标准输入输出验证配置示例、跨进程读写、任务交接、隐私过滤和目录隔离。测试不改动已安装的客户端配置。

欢迎提交 Issue 或 Pull Request。报告问题时请附操作系统、Python 版本、客户端名称、最小复现步骤和脱敏后的输出。修改行为时请补充对应测试，并在提交前用 `git diff --cached` 检查文件内容。

## 许可证

本项目采用 [MIT License](LICENSE)。
