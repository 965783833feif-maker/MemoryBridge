# MemoryBridge

**让同一台电脑上的多个 AI 客户端共享项目约定、偏好和任务进度。**

在 Codex 里确定了接口的日期格式，切到 Gemini CLI 写文档时，直接问“这个项目的日期怎么写？”就能找回之前的约定。后来换了格式，还可以查到哪一天改的、由哪个客户端记录。

MemoryBridge 是一个本地运行的 MCP 服务。每个客户端通过标准输入输出（stdio）启动自己的进程，读写同一份 SQLite 数据库。你可以选择保存哪些内容，无需把整个对话历史交给另一个客户端。

**macOS / Linux** · **Python 3.11+** · **仅用标准库** · [MIT 许可](LICENSE)

[快速开始](#快速开始) · [接入客户端](#接入客户端) · [跨客户端验证](#跨客户端验证) · [隐私边界](#隐私边界) · [常见问题](#常见问题)

## 适合用来做什么

| 你想做的事 | 可以怎么用 |
| --- | --- |
| 换个客户端继续工作 | 保存项目约定，在下一个客户端按主题检索，查看来源和日期 |
| 找回之前的决定 | 查看主题时间线，按日期回查。遇到待确认的冲突，由你选择保留哪条 |
| 把任务交给另一个助手 | 记录已完成的工作、下一步和文件相对路径。接手时先读版本，避免覆盖新进度 |
| 整理读书笔记 | 把资料摘要单独存进知识库。检索时标为未核验的参考资料，与个人事实分开 |

## 快速开始

需要 Git 和 Python 3.11 或更高版本。MemoryBridge 本身无需 API 密钥，无需安装第三方包。

```bash
git clone https://github.com/965783833feif-maker/MemoryBridge.git
cd MemoryBridge
python3 --version
python3 scripts/bootstrap.py
python3 app/bridge.py status
```

首次运行会在 `~/.memorybridge/` 建立空库。看到 `"counts": {}`、`"tasks": 0` 和 `knowledge` 中的 `"total": 0`，说明初始化成功。重复执行初始化会保留已有记录。

> 想先试用？在初始化前设置 `export MEMORYBRIDGE_HOME="$(mktemp -d)"`，然后在同一终端执行命令。这个目录不会随终端关闭而自动删除。桌面客户端可能不会继承终端环境变量。

## 接入客户端

在仓库根目录运行以下命令，依次取得 Python 和服务脚本的绝对路径。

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

在第一个客户端发送下面的请求，按提示允许调用工具。

> 请用 MemoryBridge 记住一条已确认的项目约定。主题键用“项目/示例/日期格式”，分类用“项目”，内容是“接口日期统一使用 YYYY-MM-DD”。请告诉我保存结果。

看到 `active` 后，在第二个客户端开启新对话。

> 请用 MemoryBridge 查找“项目/示例/日期格式”，告诉我日期格式和记录来源。

第二个客户端应能查到 `YYYY-MM-DD`。如果想直接核对数据库，可以在仓库根目录执行以下命令。

```bash
python3 app/bridge.py search "日期格式"
python3 app/bridge.py timeline "项目/示例/日期格式"
```

如果结果是 `pending`，先查看候选内容。

```bash
python3 app/bridge.py pending
```

确认编号后执行 `python3 app/bridge.py accept 12 --apply` 或 `python3 app/bridge.py reject 12 --apply`。把 `12` 替换成实际编号。

若要清除刚才的示例，可执行 `python3 app/bridge.py forget "项目/示例/日期格式" --apply`。这会删除该主题的全部版本与别名，请先核对主题键。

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
