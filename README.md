# DocSentinel · 文档版本与行动项哨兵

**DocSentinel** 是一个面向 QwenPaw 的现代 SDK 插件：为工作区里的文档保存版本快照、生成可读的统一差异，并从会议纪要或计划文档中提取带**负责人 / 截止时间**的待办、复选框和风险标记。

- 插件 ID：`docsentinel`
- 插件版本：`1.0.0`
- 插件 SDK：`>= 1.0.0`，能力 `tools`、`storage`、`logging`
- 第三方依赖：**0**（仅使用 Python 标准库）
- 数据范围：仅当前 QwenPaw 工作区的插件存储，不访问网络、不读写任意用户文件路径

> 本仓库对应 QwenPaw Plugin & Agent Card Challenge 的参赛材料索引见 [SUBMISSION.md](SUBMISSION.md)。

## 解决什么问题

团队和个人在 QwenPaw 中反复修改会议纪要、发布计划、技术方案时，常见问题是：

1. 改完以后不知道具体改了哪几行，也无法方便地回看上一版；
2. 待办散落在 `- [ ]`、`TODO`、`待确认`、`风险` 等文本里，容易漏掉负责人和截止时间；
3. 外部 diff 工具要把内容拷来拷去，上下文和版本历史割裂。

DocSentinel 把这三件事收进同一个工作区闭环：

- **保存快照**：`v1`、`v2`……自动递增，记录时间、大小、SHA-256 与备注；
- **查看差异**：支持任意两个快照对比，也支持“已保存快照 vs 未保存草稿”；
- **扫描行动项**：提取未完成/已完成复选框、TODO/FIXME/HACK/TBD/待办/待确认/待定/下一步/风险/阻塞，附带行号、所属标题、负责人和截止时间提示。

## 在 QwenPaw 里怎么用

装好插件后，直接用自然语言提要求即可，不需要背工具参数。示例：

- “把《项目周会纪要.md》保存为快照，备注：会后更新”
- “列出《项目周会纪要.md》的所有版本”
- “对比《项目周会纪要.md》最新两版，只告诉我改了哪些行”
- “这是《项目周会纪要.md》的新草稿，先不保存，帮我跟最新快照对比一下”
- “扫描《项目周会纪要.md》里未完成的待办、负责人和截止时间”

怎么判断调用成功：

- `doc_snapshot_save` 返回 `Snapshot saved: vN` 和 SHA-256；
- `doc_snapshot_diff` 返回 `changed` / `unchanged`、`+新增 / -删除` 和相似度；
- `doc_snapshot_list` 返回文档表或倒序版本表；
- `doc_scan_actions` 返回未完成/已完成复选框、关键词事项和 owner/due 统计。

## 工具列表

| 工具 | 作用 | 关键参数 |
|---|---|---|
| `doc_snapshot_save` | 保存文档快照并返回版本号 | `document`、`content`、可选 `note` |
| `doc_snapshot_list` | 列出全部文档，或某个文档的版本历史 | 可选 `document`、`limit` |
| `doc_snapshot_diff` | 对比两个快照，或对比快照与当前草稿 | `document`、可选 `from_version`、`to_version`、`current_text`、`context_lines`、`max_chars` |
| `doc_scan_actions` | 扫描复选框、关键词、负责人与截止时间 | `document` 或 `content`、可选 `include_completed` |

版本引用支持：`latest`、`previous`、`oldest`、`v2`、`2`。  
`doc_snapshot_diff` 在不传版本参数时默认比较 `previous → latest`；传入 `current_text` 时默认比较 `latest → current draft`。

## 安装与启用

要求 QwenPaw 支持公开插件 SDK 1.x。本次提交实测环境：**QwenPaw `2.3.1.post1`（SDK `1.3.0`）**。

### 方式一：本地目录安装

```bash
git clone https://github.com/firmloop/qwenpaw-docsentinel qwenpaw-docsentinel
cd qwenpaw-docsentinel
qwenpaw plugin install .
```

安装后启动或重启 QwenPaw，在插件/工具列表中确认出现：

- `doc_snapshot_save`
- `doc_snapshot_list`
- `doc_snapshot_diff`
- `doc_scan_actions`

本插件不需要 API Key、模型配置或额外 Python 依赖，无需配置任何字段即可使用。

### 方式二：AgentScope Plugin Marketplace

发布到 AgentScope Platform 插件市场后，可直接在 [Plugin Marketplace](https://platform.agentscope.io/plugins) 搜索 **DocSentinel** 安装。

### 本地检查

```bash
python -m qwenpaw.plugins.check ./qwenpaw-docsentinel --runtime
python -m pytest -q
python examples/reproduce_cases.py
```

## 三个可复现案例

完整说明见 [examples/README.md](examples/README.md)，真实运行输出见 [examples/reproduced_output.txt](examples/reproduced_output.txt)，一键复现脚本：

```bash
python examples/reproduce_cases.py
```

| 案例 | 输入与步骤 | 预期结果 | 实测结果 |
|---|---|---|---|
| 1. 版本快照与历史查询 | 对同一份《项目周会纪要.md》先后保存会前初稿、会后更新；调用 `doc_snapshot_list` 查看文档库与版本历史 | 得到 `v1`、`v2` 两个版本；文档库显示最新 `v2`；历史按倒序显示大小、哈希和备注 | 通过：`v1` 6 行 57 字符，`v2` 8 行 130 字符，列表中 `v2` 在首行 |
| 2. 草稿差异评审 | 对已保存的 `v2` 传入一份未保存草稿（新增风险与下一步两行）；调用 `doc_snapshot_diff` | 不写入新版本；返回 `v2 → current draft` 的统一差异，`+2 / -0`、相似度 88.9% | 通过：返回 `@@ -7,2 +7,4 @@`，准确标出新增的“风险”和“下一步”两行 |
| 3. 行动项与负责人扫描 | 对 `v2` 调用 `doc_scan_actions(include_completed=true)` | 识别 1 个未完成复选框、2 个已完成复选框、2 条关键词事项，并提取负责人与截止时间 | 通过：`Open=1 / Completed=2 / Keywords=2`，负责人/截止时间 `4 / 2`，逐条带行号、章节与 owner/due |

## 行为细节与边界

### 快照与存储

- 每个工作区一个 `library.json`，由 SDK 的工作区存储管理，不同工作区天然隔离；
- 保存操作使用每工作区 `asyncio.Lock` 串行化，避免并发“读-改-写”丢版本；
- 文本统一把 `\r\n` / `\r` 归一化为 `\n`，不改变其他空格与缩进；
- 版本号按 `v1`、`v2`……递增，允许保存相同内容的连续快照（不做隐式去重）；
- 默认限制：文档名 ≤ 120 字符、单次文本 ≤ 200,000 字符、备注 ≤ 300 字符；
- 若存储文件损坏或版本不兼容，插件会拒绝覆盖并返回明确错误，避免静默丢数据。

### 差异格式

- 使用标准库 `difflib.unified_diff`，带统计：`+新增行 / -删除行`、相似度、行数变化；
- 统一差异默认最多返回 12,000 字符，可调范围 500–80,000；截断会明确标记；
- 若仅末尾换行/行结束符不同，会返回 `newline_only` 而不是伪造行级改动。

### 行动项提取规则

- 支持 Markdown 复选框：`- [ ]`、`* [x]`、`+ [X]` 等；
- 关键词：`TODO`、`FIXME`、`XXX`、`HACK`、`TBD`、`待办`、`待确认`、`待定`、`下一步`、`风险`、`阻塞`；
- 负责人提示：`@姓名`、`owner: 姓名`、`负责人: 姓名`、`责任人: 姓名`；
- 截止时间提示：`deadline: ...`、`due: ...`、`截止: ...`、`截止日期: ...`，或行内显式日期 `2027-01-05` / `2027/1/5` / `2027年1月5日` / `1月5日`；
- 负责人/截止时间只做**保守的显式标记提取**，不做自然语言猜测；同一行多个负责人只取第一个；
- 围栏代码块（```` ``` ```` / `~~~`）中的示例不会被误判为待办；
- 每条结果带行号和最近一级 Markdown 标题，默认最多列出 200 条并标记截断；
- 输出文本供人阅读，同时通过 `ToolResult.metadata` 返回结构化统计与条目，方便上游 Agent 继续处理。

## 项目结构

```text
qwenpaw-docsentinel/
├── plugin.json                 # QwenPaw SDK 清单
├── main.py                     # SDK 工具注册与处理器
├── core.py                     # 独立核心逻辑（存储、diff、扫描、格式化）
├── tests/
│   ├── test_core.py            # 核心逻辑单元测试
│   └── test_plugin.py           # PluginTestHost 真实宿主集成测试
├── examples/
│   ├── reproduce_cases.py      # 三个案例的一键复现脚本
│   └── reproduced_output.txt   # 本次实测输出
├── README.md
└── LICENSE
```

## 验证记录（2026-12-28）

- `python -m pytest -q`：**15 passed**
- `python -m qwenpaw.plugins.check ./qwenpaw-docsentinel --runtime`：`ok: true`，`load / activation / cleanup` 全部通过
- `python examples/reproduce_cases.py`：三个案例断言全部通过，输出见 `examples/reproduced_output.txt`
- 集成测试覆盖：真实 `PluginTestHost` 加载/重载/卸载、四个工具端到端调用、工作区隔离、冷重启持久化

## English Summary

**DocSentinel** is a dependency-free QwenPaw plugin (SDK 1.x) for version-aware document workflows. It saves named snapshots, produces unified diffs between versions or against an unsaved draft, and scans Markdown for checkboxes plus TODO/FIXME/risk markers with line numbers, section context, explicit owners, and deadlines. Data stays inside the current workspace's plugin storage; no network or arbitrary file access is used. See `examples/README.md` for the three reproducible cases.

## License

Apache License 2.0