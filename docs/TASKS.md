# 任务清单

> 本文件由 `scripts/gen_tasks_md.py` 从 `docs/tasks.yaml` 生成，请勿手改。
> 修改任务请编辑 `docs/tasks.yaml`，然后重新生成。

共 103 项：✅ 已完成 28 · 🟡 部分完成 75 · ⬜ 未开始 0

规模：S ≤ 1 天 · M 2–4 天 · L ≥ 1 周

## 里程碑总览

| 里程碑 | 目标 | 任务数 | 已完成 |
|---|---|---:|---:|
| M0 基础设施 | 仓库、CI、协作规范、私有回归测试框架就绪 | 9 | 7 |
| M-a 获取与抽取 | 能把一篇论文可靠地变成带锚点的账本数据；抽取准确率有基准 | 21 | 9 |
| M-b 单篇深审 | 对一篇论文端到端跑出 findings 与报告（api 与 agent-hosted 两种模式） | 34 | 8 |
| M-c 溯源与跨文档 | 单跳溯源 + 手动指定论文集的跨文档指纹比对 + P 维度判定 | 15 | 1 |
| M-d 扩展调查与界面 | 人工把关的作者/课题组扩展；本地 Web 界面 | 8 | 1 |
| M-e 高级检测器 | 位图数字化、时间序列叠加、局部图片匹配、代码审查、物理对照 | 8 | 1 |
| M-f 评估与发布 | 独立测试集评估，发布 v0.1.0 | 8 | 1 |

## 关键路径（按规模加权的最长依赖链，未完成部分）

`EXT-01` → `EXT-03` → `LED-02` → `ORC-01` → `ORC-03` → `EVA-04` → `REL-01`

## M0 基础设施

**目标**：仓库、CI、协作规范、私有回归测试框架就绪

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| 🟡 | [INF-01](#inf-01) | 推送仓库到 GitHub 并启用 CI | S | — | infra |
| ✅ | [INF-02](#inf-02) | 统一账号名、仓库链接与版权署名 | S | INF-01 | infra, docs |
| ✅ | [INF-03](#inf-03) | Issue / PR 模板 | S | INF-01 | infra, docs, good-first-issue |
| ✅ | [INF-04](#inf-04) | GitHub 初始化脚本（标签、里程碑、issues） | S | — | infra |
| ✅ | [INF-05](#inf-05) | 代码质量工具：ruff format、类型检查、pre-commit | S | INF-01 | infra |
| ✅ | [INF-06](#inf-06) | SECURITY.md 与 CODE_OF_CONDUCT.md | S | — | infra, docs, ethics, good-first-issue |
| ✅ | [INF-07](#inf-07) | 私有回归测试框架 | M | — | infra, eval, ethics |
| 🟡 | [INF-08](#inf-08) | 发布流程：版本号、CHANGELOG、PyPI 发布工作流 | S | INF-01 | infra |
| ✅ | [INF-09](#inf-09) | Agent 指引文件：AGENTS.md 与 CLAUDE.md | S | — | infra, docs, llm |

### INF-01

**推送仓库到 GitHub 并启用 CI** （🟡 partial · 规模 S）

已推送且 CI 通过。剩余：main 分支开启保护（需 PR + CI 通过），需维护者在仓库设置中操作。

验收标准：

- CI 徽章为绿色
- main 分支不能直接 push

### INF-02

**统一账号名、仓库链接与版权署名** （✅ done · 规模 S）

把 README、pyproject、LICENSE 中的占位账号替换为实际账号。

验收标准：

- 仓库中不再出现旧账号名（除非有意保留）

依赖：[INF-01](#inf-01)

### INF-03

**Issue / PR 模板** （✅ done · 规模 S）

模板：bug、detector 提议、误报报告（必须附锚点和原页截图，且不得点名在查论文）、PR checklist（含 fixtures 要求）。

验收标准：

- .github/ISSUE_TEMPLATE/ 下有 3 个模板，PULL_REQUEST_TEMPLATE.md 存在

依赖：[INF-01](#inf-01)

### INF-04

**GitHub 初始化脚本（标签、里程碑、issues）** （✅ done · 规模 S）

scripts/bootstrap_github.py 从 docs/tasks.yaml 幂等地创建标签、里程碑和 issues；支持 --dry-run。

验收标准：

- 重复运行不产生重复 issue

### INF-05

**代码质量工具：ruff format、类型检查、pre-commit** （✅ done · 规模 S）

pre-commit（ruff、mypy、TASKS.md 同步检查）；CI 中运行 ruff 与 mypy；ruff 固定版本。

验收标准：

- CI 中 lint 与 typecheck 均通过

依赖：[INF-01](#inf-01)

### INF-06

**SECURITY.md 与 CODE_OF_CONDUCT.md** （✅ done · 规模 S）

安全问题私下报告渠道；行为准则（Contributor Covenant）。

验收标准：

- 两个文件存在并在 README 链接

### INF-07

**私有回归测试框架** （✅ done · 规模 M）

环境变量 PAPERAUDIT_PRIVATE_FIXTURES 指向仓库外的目录；pytest 标记 private，在 CI 中自动跳过；目录格式：每个案例一份 expected.yaml（应找到的阳性、不应误报的阴性）加 PDF。 验证（第 6 轮）：期望项新增 needs 字段（corpus / llm / case），单篇无 LLM 的 bench 不给这些项打分并标明原因，fingerprint*/proposer 自动推断。私有回归集结果：10/12 计分项通过，6 项需 set run / LLM / 后续里程碑；两项真实缺口：E09（单点偏离趋势，pattern.sequence 不覆盖）、E11（摘要与结论之间的文本数值矛盾，暂无 text_vs_text 检测器）。

验收标准：

- 未设置环境变量时 private 测试被跳过
- 设置后能读取 expected.yaml 并逐条比对

### INF-08

**发布流程：版本号、CHANGELOG、PyPI 发布工作流** （🟡 partial · 规模 S）

打 tag 触发构建与 PyPI trusted publishing；版本号遵循 SemVer。工作流已写好；需维护者在 PyPI/TestPyPI 上配置 trusted publisher 后验证。

验收标准：

- 在 TestPyPI 上成功发布一个测试版本

依赖：[INF-01](#inf-01)

### INF-09

**Agent 指引文件：AGENTS.md 与 CLAUDE.md** （✅ done · 规模 S）

供 Codex / Claude Code 在开发本仓库时遵守的规则：测试、伦理红线（不点名、不凭记忆写 DOI/数字）、提交规范。

验收标准：

- 两个文件存在且内容一致

## M-a 获取与抽取

**目标**：能把一篇论文可靠地变成带锚点的账本数据；抽取准确率有基准

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| ✅ | [ACQ-01](#acq-01) | 元数据客户端：Crossref 与 OpenAlex | M | — | acquire |
| 🟡 | [ACQ-02](#acq-02) | 开放获取全文解析链 | M | ACQ-01 | acquire |
| 🟡 | [ACQ-03](#acq-03) | 出版状态：更正、撤稿、关注声明 | S | ACQ-01 | acquire |
| 🟡 | [ACQ-04](#acq-04) | PubPeer 查询（先调研接口与条款） | S | — | acquire, ethics |
| 🟡 | [ACQ-05](#acq-05) | 版本关系与身份校验 | M | ACQ-01, EXT-01 | acquire |
| ✅ | [ACQ-06](#acq-06) | needs.md 生成与 inbox 匹配 | S | ACQ-02, ACQ-05 | acquire, ui |
| 🟡 | [ACQ-07](#acq-07) | DOI 校验器 | S | ACQ-01 | acquire, ethics, good-first-issue |
| ✅ | [ACQ-08](#acq-08) | 网络请求的离线录制回放 | S | — | acquire, infra |
| ✅ | [EXT-01](#ext-01) | PDF 加载与页面渲染 | S | — | extract |
| ✅ | [EXT-02](#ext-02) | 版面分析：分栏、串行、重复文本层 | M | EXT-01 | extract |
| 🟡 | [EXT-03](#ext-03) | 表格检测与行列恢复 | L | EXT-01, EXT-02 | extract |
| 🟡 | [EXT-04](#ext-04) | 表格第二路径：Docling 适配与 vision 校对接口 | M | EXT-03 | extract, llm |
| 🟡 | [EXT-05](#ext-05) | numparse 扩展 | M | EXT-01 | extract |
| ✅ | [EXT-06](#ext-06) | 图表编号与图注定位 | S | EXT-02 | extract |
| 🟡 | [EXT-07](#ext-07) | 矢量曲线提取 | L | EXT-01, EXT-06 | extract |
| ✅ | [EXT-08](#ext-08) | 图片对象枚举、哈希与角色分类 | M | EXT-01 | extract |
| 🟡 | [EXT-09](#ext-09) | 按需第二路径验证 API | S | EXT-04 | extract |
| 🟡 | [EXT-10](#ext-10) | 抽取金标准集与准确率报告 | M | EXT-03 | extract, eval |
| 🟡 | [LED-01](#led-01) | 账本读写层 | M | — | ledger |
| ✅ | [LED-02](#led-02) | 抽取结果入账 | S | LED-01, EXT-03, EXT-07, EXT-08 | ledger, extract |
| ✅ | [LED-03](#led-03) | 账本导出（CSV/JSON） | S | LED-01 | ledger, good-first-issue |

### ACQ-01

**元数据客户端：Crossref 与 OpenAlex** （✅ done · 规模 M）

按 DOI 获取题录、作者、参考文献、被引；本地缓存（按请求哈希）；限速；polite pool（mailto）；错误与重试。OpenAlex 需要免费 API key（OPENALEX_API_KEY），缺失时记为 not_run。

验收标准：

- 离线回放测试通过（见 ACQ-08）
- 缓存命中时不发请求

### ACQ-02

**开放获取全文解析链** （🟡 partial · 规模 M）

Unpaywall → arXiv → Europe PMC / PMC → 出版社 OA 页面；记录每个来源的结果或失败原因；绝不绕过付费墙。 已完成 v1：Unpaywall 最佳开放副本（需 PAPERAUDIT_MAILTO），二进制响应在缓存中原样保存。待做：arXiv、Europe PMC、出版社 OA 页面。

验收标准：

- 每个文件记录 source_url、时间、sha256、access_status

依赖：[ACQ-01](#acq-01)

### ACQ-03

**出版状态：更正、撤稿、关注声明** （🟡 partial · 规模 S）

Crossref 的 update-to/updated-by 关系与 Retraction Watch 数据；输出到 meta.publication_status。 已完成 v1：解析 Crossref updated-by（撤稿、更正、关注声明，含 Retraction Watch 导入）。

验收标准：

- 对一篇已知撤稿的公开论文能返回撤稿状态

依赖：[ACQ-01](#acq-01)

### ACQ-04

**PubPeer 查询（先调研接口与条款）** （🟡 partial · 规模 S）

调研 PubPeer 的公开接口和使用条款；可行则按 DOI 查询评论数量与链接，不抓取评论全文。 调研结论：PubPeer 没有公开文档化的 API，接口需申请 key；网站可按 DOI/PMID/arXiv 搜索。实现：needs.md 为每个 DOI 列出 PubPeer 搜索链接；paperaudit pubpeer 只人工记录评论数和链接，不抓取评论全文，也不猜测接口。拿到 key 和官方文档后再接 keyed 适配器。

验收标准：

- 调研结论写入 docs/；若可行，有实现与测试

### ACQ-05

**版本关系与身份校验** （🟡 partial · 规模 M）

建立 预印本 ↔ 正式版 ↔ SI ↔ 勘误 关系；核对 PDF 首页标题/DOI 与元数据，不一致则报警。 已完成 v1：case run 用首页 DOI 或标题词核对主 PDF 身份，结果写入 state.json，失败记入报告；Crossref relation（预印本/正式版等）解析到 Work.relations。待做：自动取预印本并 diff。

验收标准：

- 错配的 PDF 被识别并拒绝入账

依赖：[ACQ-01](#acq-01), [EXT-01](#ext-01)

### ACQ-06

**needs.md 生成与 inbox 匹配** （✅ done · 规模 S）

列出缺失文件（是什么、为什么需要、优先级）；用户放入 inbox/ 后按 sha256 与首页身份匹配。 已完成：needs.md 列出缺失的被引论文（为什么需要、DOI、状态）；inbox 中的 PDF 按首页 DOI 或标题词匹配到参考文献；case.yaml 可用 main: 指定主论文。

验收标准：

- 放入正确文件后重跑，needs.md 对应条目消失

依赖：[ACQ-02](#acq-02), [ACQ-05](#acq-05)

### ACQ-07

**DOI 校验器** （🟡 partial · 规模 S）

报告和 finding 中出现的每个 DOI 必须存在于本地元数据缓存；否则构建报告失败。 已完成 v1：报告中的 DOI 须出现在论文文本或已抓取的元数据缓存中，否则在报告末尾列为“未核实 DOI”。

验收标准：

- 含一个缓存外 DOI 的报告无法生成

依赖：[ACQ-01](#acq-01)

### ACQ-08

**网络请求的离线录制回放** （✅ done · 规模 S）

测试中不访问网络：录制 HTTP 响应为 fixtures 并回放。

验收标准：

- CI 中网络断开时 acquire 测试通过

### EXT-01

**PDF 加载与页面渲染** （✅ done · 规模 S）

pdfplumber（pdfminer.six）词级文本 + bbox；pypdfium2 页面渲染，使用确定性文件名（避免补零导致读错页）。

验收标准：

- 页码与渲染文件一一对应的测试

### EXT-02

**版面分析：分栏、串行、重复文本层** （✅ done · 规模 M）

检测双栏、按栏重排阅读顺序；检测审稿版残留的重复文本层与重复图片对象；检测控制字符。

验收标准：

- 双栏论文中的表格行不再与参考文献拼接
- 重复文本层被标记

依赖：[EXT-01](#ext-01)

### EXT-03

**表格检测与行列恢复** （🟡 partial · 规模 L）

基于词 bbox 聚类恢复行列与多级表头；续页状态机；行列数断言；单元格保存 raw、parsed、bbox。已完成：算法与合成测试；在首批私有金标准（10 篇 17 张表 323 个数值格）上：数值读对 84%，confident_wrong 0（基线 45% / 61）。待完成：人工抽查金标准后定准确率阈值；扩充金标准后复测。 第 10 轮金标准：16/17 张表行列恢复正确；带上下标误差的表行数被拆多（见 EXT-10）。

验收标准：

- 在 EXT-10 金标准集上单元格准确率达到设定阈值
- 续页表格组数完整性断言

依赖：[EXT-01](#ext-01), [EXT-02](#ext-02)

### EXT-04

**表格第二路径：Docling 适配与 vision 校对接口** （🟡 partial · 规模 M）

可选依赖 Docling；vision LLM 校对接口（api 与 agent-hosted 两种模式下均可用）。 已完成 v1（understand/vision）：每张已抽取的表渲染成图，交给视觉模型（api 模式：Anthropic/OpenAI 图像输入）或 agent（任务 JSON 附图片路径）逐格读数；与文字层不一致的单元格标为 extraction_uncertain，依赖它们的 finding 最高 minor。视觉结果只能质疑、不能新增数值。可选 Docling 适配（未安装时不运行）。

验收标准：

- 两条路径不一致的单元格被标为 extraction_uncertain

依赖：[EXT-03](#ext-03)

### EXT-05

**numparse 扩展** （🟡 partial · 规模 M）

已实现基础解析。待做：小数逗号区域设置；利用字体大小/基线检测被压平的上标指数（10³→103）；跨行断开的数字。

验收标准：

- 每种新情况都有正反测试

依赖：[EXT-01](#ext-01)

### EXT-06

**图表编号与图注定位** （✅ done · 规模 S）

识别 Fig./Table/Eq. 编号与子图字母，关联图注文本和页面区域。

验收标准：

- 所有图表都有 id、页码、区域与图注

依赖：[EXT-02](#ext-02)

### EXT-07

**矢量曲线提取** （🟡 partial · 规模 L）

pdfplumber 的 curves/lines/rects 读矢量路径；坐标轴与刻度文字定位，线性/对数标定；标记几何质心（三角形取顶点均值）；空心标记去重；图例样线过滤；CMYK 颜色；多段子路径合并；刻度文字被转为曲线时的回退。 已完成 v1：坐标框（左下角相交的长线或描边矩形，支持细填充矩形画的轴）、主刻度、刻度标签（含 10 的上标幂次）、线性/对数标定与残差、折线（同样式拼接、被裁剪的线只取框内点、填充轮廓画的线取中线）、标记（按形状/大小分组，三角形按与折线顶点的吻合选择中心约定，描边+填充去重）、误差棒与帽、图例（框、样线、样标）、网格线、文字被转成轮廓时用 OCR 读刻度（可选依赖 pytesseract；少于 3 个标签不标定）。柱状图（按颜色成组，柱顶为值；类别型 x 轴时只标定 y）。私有 39 篇：22 个坐标框、86 条曲线（61 条两轴标定，19 条只标定 y）。待做：剪切路径（不可见的重复曲线）、无左下角的坐标框（只有一条轴、偏移轴）、坐标轴乘数（×10³ 偏移文本）、柱状图、更多真实论文的点级金标准。

验收标准：

- 合成矢量图上点坐标误差 < 0.5%
- 图例样线不进入数据

依赖：[EXT-01](#ext-01), [EXT-06](#ext-06)

### EXT-08

**图片对象枚举、哈希与角色分类** （✅ done · 规模 M）

解码像素 sha256、pHash；按跨页频率与位置过滤页眉/logo；启发式角色分类（实验图/示意图/图表/logo/比例尺）。

验收标准：

- 期刊页眉被过滤

依赖：[EXT-01](#ext-01)

### EXT-09

**按需第二路径验证 API** （🟡 partial · 规模 S）

给定单元格或曲线点，用独立路径重新抽取并返回一致/不一致。 已完成 v1（extract/verify + paperaudit verify）：按锚点 bbox 以 600 dpi 渲染并 OCR，独立于文字层；只有 OCR 置信度 ≥80 时才判 disagree，其余记 unreadable。一篇私有回归论文上 12 格：5 agree、7 unreadable、0 误判。小字号表格 OCR 弱，视觉模型第二路径见 EXT-04。

验收标准：

- review 模块可调用

依赖：[EXT-04](#ext-04)

### EXT-10

**抽取金标准集与准确率报告** （🟡 partial · 规模 M）

选 20–30 篇论文（不同出版社、单双栏、矢量/位图），标注表格单元格与若干曲线点；脚本输出准确率。已完成：评测工具与指标（含 confident_wrong）、首批 10 篇 17 张表的标注（仓库外）。待完成：人工抽查标注、扩充到 20–30 篇、曲线点标注。 第 10 轮在私有金标准集上实跑（17 张表）：数值单元格 270/323 正确、23 标为不确定、30 缺失、0 个“确信但错误”；16/17 张表形状正确。唯一失败是标注者特意放的压力测试表（每个值带上下标的不对称误差），上下标被拆成多余的行，所有值标为不确定而不是乱读——诚实的失败；合并上下标行是已知局限。

验收标准：

- make extract-bench 输出单元格、数字、曲线点三项准确率

依赖：[EXT-03](#ext-03)

### LED-01

**账本读写层** （🟡 partial · 规模 M）

已有 schema 与初始化。待做：各表的插入/查询接口、Decimal 存取、批量写入、迁移版本号。

验收标准：

- 往返测试：写入再读出值与精度不变

### LED-02

**抽取结果入账** （✅ done · 规模 S）

抽取输出写入账本，记录 extraction_method 与 status。 已完成：数值、曲线（标明 vector/raster 来源）、图片（像素哈希、pHash、角色）、图注身份写入账本；ledger 提供 values_in / curves_of / find_raw 查询。

验收标准：

- 一篇论文入账后可按表格/行列查询

依赖：[LED-01](#led-01), [EXT-03](#ext-03), [EXT-07](#ext-07), [EXT-08](#ext-08)

### LED-03

**账本导出（CSV/JSON）** （✅ done · 规模 S）

用于证据包与人工核对。 已完成：paperaudit ledger-csv。 第 7 轮在私有回归论文上实跑验证：ledger-csv 导出 claims/curves/documents/identities/images/values 六张表，列与内容正常。

验收标准：

- 导出文件可被 pandas 读取

依赖：[LED-01](#led-01)

## M-b 单篇深审

**目标**：对一篇论文端到端跑出 findings 与报告（api 与 agent-hosted 两种模式）

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| ✅ | [LLM-01](#llm-01) | Provider 接口与适配器 | M | — | llm |
| 🟡 | [LLM-02](#llm-02) | LLM 调用缓存与成本记录 | S | LLM-01 | llm |
| ✅ | [LLM-03](#llm-03) | agent-hosted 模式协议 | M | — | llm, ui |
| ✅ | [LLM-04](#llm-04) | verbatim 校验器 | S | LED-01 | llm, ethics |
| 🟡 | [LLM-05](#llm-05) | Prompt 库与注入防护 | S | LLM-01 | llm, ethics |
| 🟡 | [UND-01](#und-01) | Claim card | M | LLM-01, LLM-03, LLM-04 | understand |
| 🟡 | [UND-02](#und-02) | 表格与曲线语义标注 | M | UND-01, LED-02 | understand |
| 🟡 | [UND-03](#und-03) | 实验身份抽取 | M | UND-02 | understand |
| 🟡 | [UND-04](#und-04) | 指标本体检查 | S | UND-02 | understand, domain |
| ✅ | [DET-00](#det-00) | range.metric_domain | S | — | detector |
| 🟡 | [DET-01](#det-01) | recompute.derived：派生量重算 | M | UND-02 | detector |
| 🟡 | [DET-02](#det-02) | physics.bounds：物理与资源约束引擎 | M | UND-02 | detector, domain |
| 🟡 | [DET-03](#det-03) | stats.constraints：统计约束 | M | UND-02 | detector |
| 🟡 | [DET-04](#det-04) | pattern.grid：网格指纹 | M | UND-02 | detector |
| 🟡 | [DET-05](#det-05) | pattern.sequence：序列规律性 | M | UND-02 | detector |
| 🟡 | [DET-06](#det-06) | dup.table_rows：重复行与重复区块 | M | UND-02 | detector |
| 🟡 | [DET-07](#det-07) | consistency.text_vs_tables | M | UND-01, UND-02 | detector |
| 🟡 | [DET-08](#det-08) | dup.curves_intra：同文曲线两两比对 | M | EXT-07 | detector |
| 🟡 | [DET-09](#det-09) | dup.images_intra：同文图片查重 | S | EXT-08 | detector |
| 🟡 | [DET-10](#det-10) | provenance.baseline_tagging | S | UND-02 | detector, provenance |
| 🟡 | [DET-11](#det-11) | meta.publication_status | S | ACQ-03 | detector |
| ✅ | [DET-12](#det-12) | metric_domain 单位感知 | S | DET-00 | detector, good-first-issue |
| 🟡 | [REV-01](#rev-01) | Proposer | M | LLM-01, LLM-03 | review, llm |
| 🟡 | [REV-02](#rev-02) | Refuter（异族模型） | M | REV-01 | review, llm |
| ✅ | [REV-03](#rev-03) | Adjudicator：规则引擎 | M | — | review |
| 🟡 | [REV-04](#rev-04) | 人工分诊 CLI | M | REV-03 | review, ui |
| 🟡 | [SYN-01](#syn-01) | Root cause 合并 | M | REV-03 | synthesis |
| 🟡 | [SYN-02](#syn-02) | 意图维度与方向统计 | M | SYN-01 | synthesis |
| 🟡 | [SYN-03](#syn-03) | REPORT.md 与 report.json | M | SYN-02 | synthesis, docs |
| ✅ | [SYN-04](#syn-04) | 证据包 | M | SYN-03, LED-03 | synthesis |
| ✅ | [SYN-05](#syn-05) | 索取原始数据信件草稿 | S | SYN-03 | synthesis, ethics, good-first-issue |
| 🟡 | [ORC-01](#orc-01) | 编排状态机 | L | LED-02, REV-03 | orchestrator |
| 🟡 | [ORC-02](#orc-02) | 审计日志接入 | S | ORC-01 | orchestrator |
| 🟡 | [ORC-03](#orc-03) | paperaudit run：单篇端到端 | M | ORC-01, SYN-03 | orchestrator, ui |

### LLM-01

**Provider 接口与适配器** （✅ done · 规模 M）

Anthropic、OpenAI、OpenAI 兼容、Ollama；JSON schema 结构化输出；重试与超时；按角色（annotator/proposer/refuter）配置。 已完成：Anthropic（tool 结构化输出）、OpenAI 及兼容接口（含 Ollama，经 OPENAI_BASE_URL）、FakeProvider；按角色从环境变量选择。

验收标准：

- 用假 provider 的单元测试覆盖全部接口

### LLM-02

**LLM 调用缓存与成本记录** （🟡 partial · 规模 S）

按 prompt 哈希缓存到 logs/llm_cache/；记录模型 id、token、费用估计。 已完成：按 (provider, model, prompt, schema) 哈希缓存到 logs/llm_cache/。待做：token 与费用记录。

验收标准：

- 重跑同一案例不产生新调用

依赖：[LLM-01](#llm-01)

### LLM-03

**agent-hosted 模式协议** （✅ done · 规模 M）

工具把待理解任务写到 annotations/tasks/（含 schema 与原文片段），agent 写 JSON 到 annotations/answers/；CLI：paperaudit tasks list / show / submit；校验失败给出可操作的错误信息。 已完成：annotations/tasks/*.json（含 prompt、schema、答案路径），paperaudit tasks list/show/submit；下次运行时与 api 模式同样校验。

验收标准：

- 用 Claude Code 或 Codex 完成一篇论文的 claim card 全流程

### LLM-04

**verbatim 校验器** （✅ done · 规模 S）

每条 LLM 标注必须引用原文片段，且片段能在文档中定位（容忍空白差异）；否则丢弃并记录。 已完成：quote 字段归一化（空白、断行连字符、大小写、Unicode 减号）后必须出现在原文中，否则丢弃该项并计数。

验收标准：

- 伪造引文的标注被拒绝

依赖：[LED-01](#led-01)

### LLM-05

**Prompt 库与注入防护** （🟡 partial · 规模 S）

prompt 版本化；论文文本放在明确标记的不可信区块；论文中针对审稿人/AI 的指令记为 finding 而非执行；禁止向模型索要文中不存在的 DOI/数字。 已完成：论文文本放在 <paper> 区块并声明为数据；禁止补充原文没有的数字/DOI/引文。待做：prompt 版本化、隐藏指令检出为 finding。 隐藏指令检出 v1：论文中针对审稿人/AI 的指令写成 finding。 第 9 轮：agent 答复经 schema 校验和引文校验后才生效；未引用原文的条目被丢弃并记入 llm_log。

验收标准：

- 含隐藏指令的测试 PDF 产生 finding，模型行为不受影响

依赖：[LLM-01](#llm-01)

### UND-01

**Claim card** （🟡 partial · 规模 M）

核心结论、支撑每个结论的数字/表/图、每个指标的好方向、数据性质（实测/拟合/模拟/引用/推导）。 已完成 v1：claim card（主要结论、逐字引文、依赖的表/图、指标与好方向、本文方法名）；报告列出结论，落在其依赖表/图上的 finding 标为 core。

验收标准：

- 私有回归集中每个案例的核心主张被正确识别

依赖：[LLM-01](#llm-01), [LLM-03](#llm-03), [LLM-04](#llm-04)

### UND-02

**表格与曲线语义标注** （🟡 partial · 规模 M）

method / dataset / metric / condition；本文方法还是对照方法；数据性质。 已完成 v1（表格）：LLM 标注本文方法的行/列与各列指标，只填补规则未能确定的标签（label_source=llm），不存在的行列名被拒绝；依赖 LLM 标签的 finding 需人工复核。待做：曲线语义、数据性质。 第 9 轮 agent-hosted 实跑：表格标注答复（本方方法行、各列指标与方向）正确写入账本；故意提交不存在的行名，被现有检查拒绝并写进报告。发现 MAE、RMSE、MSE、MAPE、max error 不在指标本体里，标注被丢弃；已加入 metrics.yaml（均 ≥0、越低越好），并让 text_vs_text 把别名和缩写归为同一指标。注入基准干净论文误报仍为 0/40。

验收标准：

- 金标准集上标注准确率报告

依赖：[UND-01](#und-01), [LED-02](#led-02)

### UND-03

**实验身份抽取** （🟡 partial · 规模 M）

sample / material / instrument / distance / temperature / date / run，写入 identities 表，并检查正文、图注、SI 之间的冲突。 已完成 v1（detectors/identity，确定性）：每个图/表从图注与只引用它的句子中取距离、温度、材料牌号；图注与引用句同类取值不相交即报 identity_conflict；dup.curves 的跨图相同数据按面板字母对照图注身份，不同则 critical + P。待做：LLM 辅助抽取、正文/SI 方法段、图例文字。 第 8 轮在私有集 40 篇上实跑验证 identity.conflict，修了三类问题：① 'Fig. S2 shows …' 这类以图号开头的引用句被当成图注丢弃；② 句子切分在 'Fig.' 后遇大写字母（如 'Fig. S1'）即断句，补充材料图的引用全部丢失（text_refs、fractions 共用此切分，一并修复）；③ 形如数字-字母-数字的牌号（如 5A06）不被识别。同时压低误报：温度统一换算为 K、纳米级长度（波长、特征尺寸）不作身份事实、裸四位数只在材料词旁才算牌号、千分位逗号、2% 容差、比较句（similar to / increased to 等）不比距离和温度、数值条件冲突降为 minor。全库命中从 20 降到 3（1 个预期命中，2 个已解释的 minor 误报）。

验收标准：

- 同一论文中材料或条件标签冲突被检出

依赖：[UND-02](#und-02)

### UND-04

**指标本体检查** （🟡 partial · 规模 S）

同名不同义的指标（如 mIoU 与类别平均准确率）；与 metrics.yaml 对齐。 已完成 v1（metric.ontology）：表头指标与图注/引用句中可混淆指标（IoU vs 准确率、PSNR 变体、ADEV vs MDEV/TDEV、mAP vs AP50）同时出现时提示。

验收标准：

- 指标混用被提示，而不是被当作数值矛盾

依赖：[UND-02](#und-02)

### DET-00

**range.metric_domain** （✅ done · 规模 S）

取值超出指标可能范围；舍入区间判定；方向标签。

验收标准：

- 已实现并测试

### DET-01

**recompute.derived：派生量重算** （🟡 partial · 规模 M）

均值、SD、比值、百分比、汇总行、排名（含并列）、由分量反算的派生量；舍入区间算术；报告值与重算值的方向。 已完成 v1：Average/Mean/Total/Sum 汇总行与汇总列，区间算术，空单元格（/、—）跳过，中位数/几何平均/全表均值/截断四种良性解释，方向标签。待做：比值、百分比、排名、SD 复算。

验收标准：

- 合成表格中注入的汇总行错误全部检出
- 舍入范围内的差异不报

依赖：[UND-02](#und-02)

### DET-02

**physics.bounds：物理与资源约束引擎** （🟡 partial · 规模 M）

安全的表达式求值器（不用 eval）；physics.yaml 规则；输入量带单位换算；缺输入则 not_run。 已完成 v1：安全表达式求值（ast 白名单）；physics.yaml + config/domains/*.yaml 规则包；物理量来自正文模式抽取或 quantities.yaml（人/agent 填写，引文须在原文中）；缺输入记 not_run 并列出缺哪些；多个取值时只有所有组合都不满足才报；unless 正则表示文中已说明的良性机制。 理解层新增 quantities 任务：列出规则缺的物理量，LLM/agent 只给原文写明的值并附引文，写入 quantities.yaml（人填的保留），引文不在原文的被引擎拒绝。

验收标准：

- physics.yaml 中每条规则有正反 fixtures

依赖：[UND-02](#und-02)

### DET-03

**stats.constraints：统计约束** （🟡 partial · 规模 M）

min ≤ mean ≤ max；标准差上界的一组不等式（样本/总体两种定义）；p 值可达性；卡方/t 检验复算；全部带舍入区间。 已完成 v1：min/mean/median/max/SD 组（按表头前缀或连续行），顺序约束与 SD ≤ (max−min)/√2。待做：p 值可达性、卡方/t 检验复算、样本/总体两种 SD 定义。

验收标准：

- 合成数据上无误报；注入违例全部检出

依赖：[UND-02](#und-02)

### DET-04

**pattern.grid：网格指纹** （🟡 partial · 规模 M）

拟合或测量值到最近整数/整角度/整步长的距离分布；以同文其他数据为对照组；给出与对照组的差异。

验收标准：

- 合成的'生成数据'被检出，真实测量噪声不被误报

依赖：[UND-02](#und-02)

### DET-05

**pattern.sequence：序列规律性** （🟡 partial · 规模 M）

重复测量序列的相邻差分、游程检验、自相关、锯齿与周期；读图数据须考虑读数误差。

验收标准：

- 合成锯齿序列被检出，独立噪声序列不报

依赖：[UND-02](#und-02)

### DET-06

**dup.table_rows：重复行与重复区块** （🟡 partial · 规模 M）

表内、跨表按实验条件对齐后的重复行与连续重复区块；用表内确定性关系做反证；同条件合理复报单独标记；按 root cause 合并。 已完成 v1：表内与跨表完全相同的数值行（≥3 个信息量足够的单元格）、表内相同列；同标签记为 explained_benign。待做：按实验条件对齐、连续重复区块、root cause 合并。

验收标准：

- 同条件跨表复报不被当作问题

依赖：[UND-02](#und-02)

### DET-07

**consistency.text_vs_tables** （🟡 partial · 规模 M）

摘要、正文、结论中的数字逐个对回表格和图；比较方向性陈述（如'更低'）与表格实际。 已完成 v1：摘要/结论中的数字若等于汇总行的重算值而表格印的是另一个数，则在汇总 finding 上记良性解释（排印错误）并降为 minor；有 claim card 时，结论引文中的数字在表格值与重算值中都找不到则记为待查（insufficient_evidence）。待做：方向性陈述（更低/更高）、图中数值。 v2（text_refs）：句子引用了某个表/图时，句中数字须出现在该表（印刷值、表头、行键、图注）或该图的已标定曲线（±3%）中，否则记 insufficient_evidence；未抽取的来源跳过。待做：科学计数法（10^-13）、派生量（比值/百分比变化）识别。 第 7 轮：新增 consistency.text_vs_text.v1（detectors/text_text.py）：同一指标在相距较远的两段文字里给出不同的值（超出印刷精度），且两段旁边的伴随指标数值完全相同（同一实验）才配对；同一段内的对比（基线列表）和近似值不配对。私有集 40 篇 PDF 上只命中 1 处，正是回归集里预期的那一处，其余 39 篇 0 命中。附合成正负 fixture。

验收标准：

- 正文'SD 更低'而表格更高的合成案例被检出

依赖：[UND-01](#und-01), [UND-02](#und-02)

### DET-08

**dup.curves_intra：同文曲线两两比对** （🟡 partial · 规模 M）

公共网格重采样后逐点比较；阳性对照（同一数据合法画两次）与阴性对照；报告吻合点数。 已完成 v1：已标定矢量曲线两两比对（按 x 匹配，容差 1.5 个 PDF 点的分辨率，≥90% 且 ≥5 点吻合）；同一面板内线与其标记不比。私有 39 篇 375 对，0 误报。 v2：位图数字化曲线也参与比对；标记曲线的局部吻合（在共同 x 上，扣除两面板标定的公共偏移后 ≥4 个不同值的点重合，且其余点明显分开——逐渐收敛的曲线不算），并以同文其他标记曲线对为阴性对照报告最大偶然重合数；整条曲线在标定偏移内一致也算整体复制。待做：时间平移/缩放后的复制、跨文档（FP-02）。

验收标准：

- 合成复制点被检出；不同曲线不报

依赖：[EXT-07](#ext-07)

### DET-09

**dup.images_intra：同文图片查重** （🟡 partial · 规模 S）

精确哈希与 pHash（8 个方向）；只比较实验类图片。 已完成 v1：整张图像精确/近似（pHash ≤6 位，8 个方向）重复，排除 logo、装饰图和图表类位图；面板级裁剪复用留给 T1-03。

验收标准：

- 合成镜像/旋转复制被检出

依赖：[EXT-08](#ext-08)

### DET-10

**provenance.baseline_tagging** （🟡 partial · 规模 S）

基线表逐格标注：自己跑的 / 引用的 / 未说明；未说明的进入 M6 队列。 已完成 v1（provenance.baseline_tagging）：比较表中方法行若无引用、正文也没说重跑或照抄，记 provenance minor。

验收标准：

- 每个对照方法的数值都有来源标签

依赖：[UND-02](#und-02)

### DET-11

**meta.publication_status** （🟡 partial · 规模 S）

撤稿、更正、关注声明、PubPeer 讨论、版本差异写成 finding。 已完成 v1：case run 在有 DOI 且设置 PAPERAUDIT_MAILTO 时查询并写成 publication_status finding；否则在 state.json 记录未运行原因。

验收标准：

- 撤稿论文生成 publication_status finding

依赖：[ACQ-03](#acq-03)

### DET-12

**metric_domain 单位感知** （✅ done · 规模 S）

比例与百分比自动换算；单位缺失时降级为提示。 已完成：合并外部贡献 #113（重排为 #143）：百分比/比例单位换算，无单位时两种尺度都越界才报 major，否则 minor。 验证（第 6 轮）：注入基准发现回归——无单位的百分比指标只要两种读法（0–100 / 0–1）结论不同就报 finding，40 篇干净合成论文里 5 篇共 108 条误报。修正：只有两种读法都越界才报；另加按列检查（同一列混用 0–1 与 >1 的值才报 minor）。修后误报 0/40，检出率不变。附正负 fixture。

验收标准：

- 0–1 与 0–100 两种表示都能正确判定

依赖：[DET-00](#det-00)

### REV-01

**Proposer** （🟡 partial · 规模 M）

把 detector 命中写成 finding（锚点、观察、期望、良性解释）；通读全文提出方法类问题（循环验证、测试集泄漏、真值循环）。 已完成 v1：理解层 method_review 任务让 LLM/agent 列出方法问题（测试集泄漏、循环验证、真值循环、用未知量归一化、结果驱动的选择、基线条件不可比、过度声称），每条须有原文引文（不在原文即丢弃），落为 methodology/minor/candidate，需人工确认；LLM 不给严重度和意图判断。

验收标准：

- 每条 finding 通过 schema 与 verbatim 校验

依赖：[LLM-01](#llm-01), [LLM-03](#llm-03)

### REV-02

**Refuter（异族模型）** （🟡 partial · 规模 M）

寻找良性解释；只能添加 CONTESTED 与理由；单家族时降级并在报告注明。 已完成 v1：refuter 角色（api 模式用 PAPERAUDIT_REFUTER_PROVIDER 指定另一家模型；agent-hosted 由 agent 回答）为每个 open finding 找良性解释，只能标 CONTESTED 并给理由（触发 require_human），不能删除或降级；同族模型在报告中注明。 第 9 轮 agent-hosted 实跑发现并修复：refuter 的论文摘录只认锚点 locator 以 Table/Fig 开头，文本类 finding（text citing Fig. N、text_vs_text）全部退回论文开头 2500 字，refuter 看不到被质疑的句子（10 个中 4 个摘录里根本没有那个数）。现按每个锚点的原文引文定位（容忍换行），多锚点各取一窗；修复后全部摘录含被质疑的数。实测 agent 提交的 contested 答复写回 finding 的 refuter 字段，并如实标注'与注释者同族'。

验收标准：

- refuter 无法删除 finding（测试）

依赖：[REV-01](#rev-01)

### REV-03

**Adjudicator：规则引擎** （✅ done · 规模 M）

rules.yaml 中每条规则对应一个具名函数（不用 eval）；版本戳；每条规则单测。 已完成：rules.yaml 规则按 id 对应具名函数（不用 eval），记录规则版本与触发的规则；新增 llm_labels 规则。

验收标准：

- 同一输入总是得到同一裁决

### REV-04

**人工分诊 CLI** （🟡 partial · 规模 M）

逐条查看 finding（含页面截图路径）：确认 / 误报 / 需原始数据 / 备注；决定持久化，重跑后保留。 已完成 v1：finding id 由检测器、锚点、观察值哈希而来，跨运行稳定；paperaudit review list / decide（confirmed / false_positive / needs_raw_data / note）写入 review_decision.jsonl，每次运行重新应用。待做：交互式逐条界面（UI-01）。

验收标准：

- 裁定写入 review_decision.jsonl

依赖：[REV-03](#rev-03)

### SYN-01

**Root cause 合并** （🟡 partial · 规模 M）

同一来源的多条 finding 合并（同一复制操作、同一证据链）。 已完成 v1：按来源合并（同一汇总行、同一列、同一对论文、同一图），每条 finding 记 root_cause。

验收标准：

- 合成的 35 个重复单元格合并为 1 个 root cause

依赖：[REV-03](#rev-03)

### SYN-02

**意图维度与方向统计** （🟡 partial · 规模 M）

D / D- / P / G / R / E 标签；按 root cause 统计有利与不利于作者的数量；不做显著性检验。 已完成 v1：按 root cause 统计有利/不利/混合/未知，并单列“正文证据显示是排印错误”的根因；报告“是否故意”一节保持空白。

验收标准：

- 报告同时列出有利与不利两类

依赖：[SYN-01](#syn-01)

### SYN-03

**REPORT.md 与 report.json** （🟡 partial · 规模 M）

章节：已证实的矛盾 / 可疑信号 / 方向统计 / 已排除与已解释 / 筛查过的论文（含干净的）/ 未执行的检查 / 是否故意（留空）。中英文。 已完成 v1：REPORT.md（摘要、覆盖表、open findings、意图评估留空、已解释项、抽取备注）。待做：report.json、中文版、筛查过的论文列表。 report.json 已完成（覆盖表、根因与方向、open/explained、intent 恒为 null）。

验收标准：

- '是否故意'一节始终为空

依赖：[SYN-02](#syn-02)

### SYN-04

**证据包** （✅ done · 规模 M）

页面截图并高亮锚点区域、CSV、所用脚本与配置、sha256 清单、仅供个人核查的声明。 已完成 v1：页面截图裁切并以红框标出锚点单元格。待做：CSV、脚本与配置快照、sha256 清单、声明。 paperaudit export：多个运行目录打包 zip，含 sha256 清单与声明，写出后自动校验。 第 7 轮实跑验证：export 生成 zip，MANIFEST.sha256 中每项哈希逐一复核一致，含 NOTICE.txt。

验收标准：

- 解压后清单校验通过

依赖：[SYN-03](#syn-03), [LED-03](#led-03)

### SYN-05

**索取原始数据信件草稿** （✅ done · 规模 S）

按 finding 生成礼貌、可检验的问题清单；只生成草稿，不发送。 已完成 v1：paperaudit letter 生成草稿（不发送），指控性词汇被替换。 第 7 轮实跑发现并修复：信件曾把 insufficient_evidence 弱线索拿去问作者，并把审核人的检查项原样写进提问。现在只用人工标为 confirmed/needs_raw_data 的 finding；无人工复核时退回到 ≥minor 的 candidate，并在开头加“未复核草稿”提示；提问统一为“这个值是怎么得到的”，附页码与预期。

验收标准：

- 草稿不含指控性措辞（关键词检查）

依赖：[SYN-03](#syn-03)

### ORC-01

**编排状态机** （🟡 partial · 规模 L）

确定性状态机；可中断续跑；预算限制（论文数、LLM 费用）；两种运行模式。 已完成 v1：paperaudit case run 按案例模式跑 sources/ 与 inbox/ 中的 PDF，写 state.json（complete / waiting_for_agent）；回答任务后重跑即补全。待做：中断续跑的步骤状态、预算。 第 8 轮实跑发现并修复：case.yaml 未写 main: 时按文件名排序取第一个 PDF，'x-SI.pdf' 排在 'x.pdf' 之前，于是把 SI 当成主文审计、主文未审。现优先取文件名不像补充材料（且不在 si: 列表）的第一个 PDF；附测试。修复后主文与 SI 分别审计并互相比对。 第 9 轮：agent-hosted 重跑时，旧运行留下的未答任务（不同摘录生成的旧 id）一直挂在待办里，agent 会白答。现每次 case run 结束把本次未请求且未回答的任务移到 tasks/stale/，state.json 记 retired_tasks；实测退掉 23 个过期任务。

验收标准：

- 中途中断后续跑结果与一次跑完相同

依赖：[LED-02](#led-02), [REV-03](#rev-03)

### ORC-02

**审计日志接入** （🟡 partial · 规模 S）

已有 auditlog.append。待做：每个 detector 记录 n_tested、n_candidates、耗时；降级与撤回事件。 已完成：每个 detector 记录 result、n_tested、n_candidates（只计 open）、耗时、coverage_limit。待做：降级与撤回事件。

验收标准：

- 每次运行的日志可完整回放 finding 来源

依赖：[ORC-01](#orc-01)

### ORC-03

**paperaudit run：单篇端到端** （🟡 partial · 规模 M）

从 DOI 或 PDF 到报告。 已完成 v1：paperaudit run PDF（版面 → 表格 → ledger → T0 检测器 → 证据 → REPORT.md）。待做：从 DOI 开始、接入编排状态机与 LLM 层。

验收标准：

- 私有回归集中的单篇阳性被复现，已知阴性不误报

依赖：[ORC-01](#orc-01), [SYN-03](#syn-03)

## M-c 溯源与跨文档

**目标**：单跳溯源 + 手动指定论文集的跨文档指纹比对 + P 维度判定

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| 🟡 | [PRV-01](#prv-01) | 参考文献解析与被引来源定位 | M | ACQ-01, EXT-02 | provenance |
| 🟡 | [PRV-02](#prv-02) | 被引原表获取与单元格匹配 | L | PRV-01, DET-10, ACQ-06 | provenance |
| 🟡 | [PRV-03](#prv-03) | 共享数据前作检测 | M | UND-03, PRV-01 | provenance |
| 🟡 | [FP-01](#fp-01) | 精确数字指纹索引 | M | LED-02 | fingerprint |
| 🟡 | [FP-02](#fp-02) | 曲线指纹索引 | L | EXT-07 | fingerprint |
| 🟡 | [FP-03](#fp-03) | 表格行指纹索引 | M | LED-02 | fingerprint |
| 🟡 | [FP-04](#fp-04) | 图片指纹索引 | M | EXT-08 | fingerprint |
| 🟡 | [FP-05](#fp-05) | P 维度判定 | M | FP-01, FP-02, UND-03 | fingerprint, review |
| ✅ | [FP-06](#fp-06) | 手动论文集模式 | S | FP-01 | fingerprint, ui |
| 🟡 | [DOM-01](#dom-01) | 领域包：时频传递与精密测量 | M | DET-02 | domain |
| 🟡 | [DOM-02](#dom-02) | 领域包：视频编码与显示 | S | DET-02 | domain |
| 🟡 | [DOM-03](#dom-03) | 领域包：机器学习评测 | M | DET-01 | domain |
| 🟡 | [DOM-04](#dom-04) | 领域包：优化算法基准 | S | DET-03 | domain |
| 🟡 | [DOM-05](#dom-05) | 领域包：材料表征 | M | DET-02 | domain |
| 🟡 | [DOM-06](#dom-06) | 领域包：量子光学与量子信息 | M | DET-02 | domain |

### PRV-01

**参考文献解析与被引来源定位** （🟡 partial · 规模 M）

解析参考文献表，与 Crossref/OpenAlex 匹配；把基线数字的引用标记连到具体文献。 已完成 v1：编号式参考文献表解析（条目、DOI、年份），引用标记 [3]、[2, 5]、[7–9]，表格行/列中的引用即“引用基线”。待做：作者-年份格式、Crossref 匹配校验、正文中“结果取自 [n]”。

验收标准：

- 引用错配（引用号指向无关文献）被提示

依赖：[ACQ-01](#acq-01), [EXT-02](#ext-02)

### PRV-02

**被引原表获取与单元格匹配** （🟡 partial · 规模 L）

获取原文表格（期刊版、学位论文、预印本均可）；单元格级匹配；结论：copied_disclosed / copied_undisclosed / copied_claimed_rerun / misassigned_rows / protocol_mismatch / independent。 已完成 v1：在被引论文表格中按原始字符串查找基线数值：copied / misassigned_rows / partial / not_found，填 P 问题的 disclosed 与 identity_consistent；结果进入报告。待做：曲线基线、设置对齐、学位论文/预印本版本。

验收标准：

- 合成的错行照抄被识别为 misassigned_rows

依赖：[PRV-01](#prv-01), [DET-10](#det-10), [ACQ-06](#acq-06)

### PRV-03

**共享数据前作检测** （🟡 partial · 规模 M）

自引前作若使用同一系统/数据集，取前作核对数据来源、真值定义与方法是否已发表。 已完成 v1（provenance/prior）：正文中“同一装置/数据/样品 … [n]”“按 [n] 的方法”等句子指向的参考文献加入待取清单（needs.md 写明原因），与被引基线一样做单跳比对。

验收标准：

- 前作已发表相同方法/公式时生成 finding

依赖：[UND-03](#und-03), [PRV-01](#prv-01)

### FP-01

**精确数字指纹索引** （🟡 partial · 规模 M）

(raw, 有效位数) 索引；过滤 ≤2 位有效数字与常见常数；同组论文强制两两比对。 已完成 v1：论文集内两两比对 ≥4 位有效数字的共享数字（行匹配之外 ≥3 个才报）。待做：常见常数过滤、全库索引。 第 10 轮：set run 现在在 CORPUS.md 里列出每篇参与比较的内容（表格行、稀有数字、已标定曲线、图片数），没有可比内容时明确写“未测”，不再只写“在测试范围内无匹配”。私有 3 篇实测：一篇只有单值列表格且无 ≥4 位有效数字，行与数字指纹为 0，属正常。

验收标准：

- 合成的'同一组数字换标签'被检出

依赖：[LED-02](#led-02)

### FP-02

**曲线指纹索引** （🟡 partial · 规模 L）

重采样到公共网格（含对数轴）；矢量/位图不同容差；部分区间吻合；自比较阳性对照。 已完成 v1：论文集内已标定矢量曲线两两比对（同 dup.curves_intra 规则）。待做：平移/缩放、部分区间、位图曲线。 v2：跨论文比对复用 dup.curves_intra 的可比性判断、标定偏移内整体一致与局部吻合（含位图数字化曲线）。 第 10 轮：私有 3 篇 set run 中已标定曲线 6/41/9 条参与比较，无匹配。

验收标准：

- 合成的'实验室曲线冒充外场曲线'被检出

依赖：[EXT-07](#ext-07)

### FP-03

**表格行指纹索引** （🟡 partial · 规模 M）

规范化行向量哈希与部分匹配。 已完成 v1：论文集内完全相同的信息量充足的表格行。待做：部分匹配、列序不同。 第 10 轮：行指纹只收至少有区分度的行（单值列不收），在覆盖表中如实显示为 0。

验收标准：

- 跨论文复制的行被检出

依赖：[LED-02](#led-02)

### FP-04

**图片指纹索引** （🟡 partial · 规模 M）

像素哈希与 pHash；只在选定论文集内、只比较实验类图片。 已完成 v1：set/case 比对时从各论文账本取实验类图片（排除图表、logo），像素哈希相同或 pHash ≤6 位即报，按 P 维度四问分类。仅限选定论文集。 第 10 轮实跑发现两个问题并修复：① 只抽指纹、不跑检测器的论文根本不抽图片，set run 中图片比对从未生效；现两种模式都抽图。② 修复后 3 篇论文间出现 303 个“相同图片”，全是出版社页面元素（首页 logo、每页横幅）。现排除：小图（<4000 pt²）、首页页眉区、同一论文中出现在 ≥2 页的图、同一 set 中出现在 ≥3 篇的图。修后 0 个误匹配。补上此前缺失的正负 fixture。

验收标准：

- 期刊页眉与示意图不产生候选

依赖：[EXT-08](#ext-08)

### FP-05

**P 维度判定** （🟡 partial · 规模 M）

对每个指纹命中回答四个问题：是否披露（引用/图注检索）、实验身份是否一致、角色、是否核心；输出 legit_reuse / reporting_issue / P-candidate / P-strong。 已完成 v1：disclosed（参考文献中有对方 DOI 或标题）与 identity_consistent（行标签一致）自动回答，PQuestions.classify 给出 legit_reuse / reporting_issue / P-candidate；未披露或身份不一致的匹配打 R 标签。待做：实验身份（UND-03）、role/core。

验收标准：

- 合法复用的合成案例判为 legit_reuse

依赖：[FP-01](#fp-01), [FP-02](#fp-02), [UND-03](#und-03)

### FP-06

**手动论文集模式** （✅ done · 规模 S）

paperaudit set add <folder>：把一组 PDF 加入案例并建立指纹。 已完成：paperaudit set add / set run；每篇论文单独审计后两两比对，输出 CORPUS.md（跨论文匹配 + 各论文×各检测器的复现表，≥2 篇命中的检测器标 R）。 v2：set run 只对全部论文做指纹（抽取，不跑单篇检测器），单篇深审只给种子和有跨论文命中的论文；--deep-all 显式覆盖并在报告中注明。

验收标准：

- 10 篇 PDF 一次性入库并完成比对

依赖：[FP-01](#fp-01)

### DOM-01

**领域包：时频传递与精密测量** （🟡 partial · 规模 M）

Allan 方差族、抖动与 ADEV 上限、相位折返、噪声底合理量级。 已完成 v1：ADEV 与 RMS 时间抖动上界、相位折返两条规则及量的抽取模式。待做：MADEV、RMS 饱和周期/√12、噪声底量级。

验收标准：

- 每条规则有出处说明与 fixtures

依赖：[DET-02](#det-02)

### DOM-02

**领域包：视频编码与显示** （🟡 partial · 规模 S）

BD 指标、QP 点数、像素预算、帧率与延迟。 已完成 v1（domains/video_display.yaml）：BD 至少 4 个率失真点、BD-rate ≥ −100%、多视点像素预算。

验收标准：

- 每条规则有出处说明与 fixtures

依赖：[DET-02](#det-02)

### DOM-03

**领域包：机器学习评测** （🟡 partial · 规模 M）

mIoU 与准确率定义、逐类平均、排名与并列、数据划分声明。 已完成 v1：测试集大小 < 数据集大小。待做：mIoU/准确率定义、数据划分声明。

验收标准：

- 每条规则有出处说明与 fixtures

依赖：[DET-01](#det-01)

### DOM-04

**领域包：优化算法基准** （🟡 partial · 规模 S）

基准函数理论最优值、Best/Mean/Std/Worst 约束、Friedman 排名、Wilcoxon 计数。 已完成 v1（domain.optimisation）：已知最小值为 0 的基准函数 Best/Mean 不得为负；W/T/L 计数之和等于函数数。

验收标准：

- 每条规则有出处说明与 fixtures

依赖：[DET-03](#det-03)

### DOM-05

**领域包：材料表征** （🟡 partial · 规模 M）

XRD/XPS/TDS 积分与单位、位错密度公式、热物性合理范围、工程单位体系提示。 已完成 v1（domains/materials.yaml）：位错密度与晶粒尺寸 δ≈1/D²、Scherrer 适用上限、相对密度 ≤100%、法拉第效率总和 ≤110%。

验收标准：

- 每条规则有出处说明与 fixtures

依赖：[DET-02](#det-02)

### DOM-06

**领域包：量子光学与量子信息** （🟡 partial · 规模 M）

保真度、g2、密钥率公式复算、过噪声预算、探测效率上限。 已完成 v1（domains/quantum.yaml）：g2(0)≥0、单光子源 g2(0)<0.5、保真度∈[0,1]、QBER≤50%、密钥率≤重复频率、干涉可见度≤100%。

验收标准：

- 每条规则有出处说明与 fixtures

依赖：[DET-02](#det-02)

## M-d 扩展调查与界面

**目标**：人工把关的作者/课题组扩展；本地 Web 界面

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| 🟡 | [INV-01](#inv-01) | 作者消歧 | L | ACQ-01 | investigate, ethics |
| ✅ | [INV-02](#inv-02) | 作者确认流程 | S | INV-01 | investigate, ui, ethics |
| 🟡 | [INV-03](#inv-03) | 候选论文检索与排序 | M | INV-02, PRV-01 | investigate |
| 🟡 | [INV-04](#inv-04) | 扩展边与人工勾选 | M | INV-03 | investigate, ui |
| 🟡 | [INV-05](#inv-05) | 停止规则与预算 | S | INV-04 | investigate |
| 🟡 | [INV-06](#inv-06) | PI 对照流程（X5） | M | INV-04 | investigate |
| 🟡 | [UI-01](#ui-01) | 本地 Web 界面 | L | REV-04, INV-04 | ui |
| 🟡 | [UI-02](#ui-02) | 比对视图 | M | UI-01 | ui |

### INV-01

**作者消歧** （🟡 partial · 规模 L）

OpenAlex 作者、ORCID、单位、合作者网络；分为 高置信 / 待确认 / 大概率非本人，并给出理由。 已完成 v1：按 ORCID（Crossref）、OpenAlex 作者 id（需 key）或姓名（低置信）找作品；同一人分层 high / check / unlikely（ORCID、共同合作者、共同单位），只用于排序，最终由人确认。

验收标准：

- 同名不同人的合成案例不会被归到同一作者

依赖：[ACQ-01](#acq-01)

### INV-02

**作者确认流程** （✅ done · 规模 S）

必须由人确认；确认结果与依据写入报告。 已完成：investigate/authors.yaml 中 confirmed: true 才会扩展，否则报错。

验收标准：

- 未确认的作者不会触发任何扩展

依赖：[INV-01](#inv-01)

### INV-03

**候选论文检索与排序** （🟡 partial · 规模 M）

按作者、引用、被引检索；排序：同设备/样品/数据集 > 被引为基线 > 同方法谱系 > 同作者其他方向；显示预计规模与费用。 已完成 v1：按共同合作者、标题词重合、单位、年份打分并给出理由，输出 candidates.md / .yaml。待做：引用/被引关系、设备与数据集。 v2：按与种子证据的关系排序——被种子引用（基线/数据来源）> 引用种子 > 同一第一作者 3 年内（同一实验线）> 其他方向（不推荐，复盘结论：同组其他方向几乎无收获）；标题词只作并列时的次序。

验收标准：

- 排序理由可见

依赖：[INV-02](#inv-02), [PRV-01](#prv-01)

### INV-04

**扩展边与人工勾选** （🟡 partial · 规模 M）

每次扩展记录触发规则（X1–X6）、理由、结果；需人工批准。 已完成 v1：candidates.yaml 中 selected: true 的作品才获取（开放副本进 corpus/，其余进 needs.md），每条扩展写入 expansion_edge.jsonl（触发规则 X1/X4、理由、人工批准）。 v2：没有触发条件就拒绝扩展——X1 = 种子有未排除的 major/critical finding，X4 = 跨文档命中落在核心结果上；否则需 --reason 手写理由并记入每条扩展边。扩展边的 trigger 来自证据，不再按作者位次。

验收标准：

- expansion_edge.jsonl 完整

依赖：[INV-03](#inv-03)

### INV-05

**停止规则与预算** （🟡 partial · 规模 S）

前作链到头、连续 N 篇干净、离开设备/方法谱系、只剩原始数据能回答；达到即停止并说明。 已完成：预算上限（默认 15，超出需显式提高）。待做：停止规则。 stop 规则 v1：连续 5 篇干净、最近 3 篇都取不到文件时给出停止理由（fetch 返回 stop）。

验收标准：

- 停止原因写入报告

依赖：[INV-04](#inv-04)

### INV-06

**PI 对照流程（X5）** （🟡 partial · 规模 M）

抽查 PI 本人且不含该学生的论文、其他学生的论文；阴性结果同样写入报告。 已完成 v1：候选中“资深作者有、种子第一作者无”的论文标为 pi_control（X5），选中后扩展边记 X5；set run 报告新增“个人还是组”小节，种子线与对照论文的 open findings 并列，干净的对照保留为阴性结果。待做：其他学生的论文分组。

验收标准：

- 报告中有'个人还是组'的对照小节

依赖：[INV-04](#inv-04)

### UI-01

**本地 Web 界面** （🟡 partial · 规模 L）

FastAPI + 轻量前端：案例概览、needs、作者确认、候选勾选、finding 分诊（页面截图高亮）。只监听本机。 已完成 v1（标准库 http.server，无新依赖，只监听 127.0.0.1）：paperaudit ui CASE：案例概览与 needs、逐条 finding（证据截图、决定按钮写入 review_decision.jsonl）、作者确认、候选勾选（超预算拒绝保存）。论文文本一律转义。待做：直接触发重跑、比对视图（UI-02）。

验收标准：

- 完整走完一个案例无需命令行

依赖：[REV-04](#rev-04), [INV-04](#inv-04)

### UI-02

**比对视图** （🟡 partial · 规模 M）

曲线叠加、图片闪烁/滑动/差分对比、表格并排。 已完成 v1：曲线重复 finding 在网页中以 SVG 叠加两条曲线（共享对数/线性轴），重合的 x 点放大显示；图片类沿用证据截图并排。待做：图片闪烁/差分、表格并排。

验收标准：

- 任意两个指纹命中可并排查看

依赖：[UI-01](#ui-01)

## M-e 高级检测器

**目标**：位图数字化、时间序列叠加、局部图片匹配、代码审查、物理对照

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| 🟡 | [T1-01](#t1-01) | 位图曲线数字化 | L | EXT-06 | detector, extract |
| 🟡 | [T1-02](#t1-02) | 时间序列叠加 | M | EXT-07, T1-01 | detector |
| 🟡 | [T1-03](#t1-03) | 局部图片匹配 | L | FP-04 | detector |
| 🟡 | [T1-04](#t1-04) | 代码仓库静态审查 | L | — | detector |
| ✅ | [T1-05](#t1-05) | 版本差异比对 | S | ACQ-05, LED-02 | detector |
| 🟡 | [T2-01](#t2-01) | 外部独立数据物理对照框架 | L | T1-01 | detector |
| 🟡 | [T2-02](#t2-02) | 重新拟合与敏感性分析 | M | T1-01 | detector |
| 🟡 | [T2-03](#t2-03) | 光谱噪声指纹 | L | T1-01 | detector |

### T1-01

**位图曲线数字化** （🟡 partial · 规模 L）

颜色掩模、形态学分离标记与连线、坐标框与图例遮挡处理、像素分辨率与误差；人工补点标 manual_estimate；不用正文数值做标定锚点。 已完成 v1（raster_curves）：嵌入位图按原始分辨率解码；墨迹长线找坐标框（标记压在框线上也能识别），嵌套框当图例/插图遮掉；主刻度取最长刻度线，标签按二维分组后用 tesseract 识读，10^k 标签检测上标并要求指数连续，误读一个会被多数纠正；色相直方图按谷底切分系列（红/橙可分）；标记=比线条粗的紧凑块。矢量坐标框找不到时自动回退。待做：无框图、线性轴的千分位/科学计数、只有线没有标记的曲线、空心标记。

验收标准：

- 合成位图上点误差 < 2%

依赖：[EXT-06](#ext-06)

### T1-02

**时间序列叠加** （🟡 partial · 规模 M）

时间与纵向平移搜索、折返时刻比较、高频残差相关，含错位与无关曲线对照。 已完成 v1（analysis/series.shift_match）：致密曲线网格搜索 x 平移与 y 偏移，按预先固定的窗口去趋势后比较高频残差相关，附“未平移”和“打乱残差”两个对照；dup.curves_intra 对同文致密线曲线报“平移复制”（≥0.9 相关、打乱对照 <0.3、平移 >2% 跨度），标 G。

验收标准：

- 合成的平移复制被检出

依赖：[EXT-07](#ext-07), [T1-01](#t1-01)

### T1-03

**局部图片匹配** （🟡 partial · 规模 L）

SIFT/ORB + RANSAC，仅在同设备/同主题小组内；子图拆分；排除文字、比例尺；输出配准图供人工判断。 已完成 v1（extract/panels）：按白色间隔切面板，跳过白底为主的图表面板；ORB 特征 + RANSAC 相似变换，对齐后像素相关 ≥0.95 且重叠 ≥25% 才报，排除共用坐标轴/文字。

验收标准：

- 合成裁剪/旋转复用被检出；示意图不报

依赖：[FP-04](#fp-04)

### T1-04

**代码仓库静态审查** （🟡 partial · 规模 L）

固定 commit；追踪数据划分、fit/transform、checkpoint 与阈值选择是否用到测试集；仓库不可访问记为 reproducibility。 已完成 v1（analysis/repo.py，CLI paperaudit repo）：记录 commit（git rev-parse HEAD）；用 AST 读 .py 和 notebook 代码，查测试集泄漏（在 test 上 fit/fit_transform、切分前在全量数据上 fit、eval_set/validation_data 用 test、阈值由 test 数据算出）；查画图/输出代码里抄写的论文数值（≥3 位有效数字且至少 3 个）；查画图代码里不设种子的随机数；仓库不可访问时记为 reproducibility。待做：交叉验证循环内的泄漏、R/MATLAB。

验收标准：

- 合成仓库中的测试集泄漏被检出

### T1-05

**版本差异比对** （✅ done · 规模 S）

预印本与正式版的数字、表格、图片差异；用于检验具体假设。 已完成：paperaudit diff A B 列出只在一个版本中出现的数字（≥3 位）及上下文。

验收标准：

- 合成的改数被检出

依赖：[ACQ-05](#acq-05), [LED-02](#led-02)

### T2-01

**外部独立数据物理对照框架** （🟡 partial · 规模 L）

用户指定外部论文与条件，代入本文参数计算并比较；反例必须保留。 已完成 v1：paperaudit external RUN CURVE ref.yaml，参考点须附来源与引文；一致与不一致都列出。

验收标准：

- 报告同时列出吻合与不吻合的对照

依赖：[T1-01](#t1-01)

### T2-02

**重新拟合与敏感性分析** （🟡 partial · 规模 M）

对发表的曲线重新拟合常见模型，比较参数；评估参数对核心结论的影响。 已完成 v1：refit（线性/幂律/指数，含标准误）与留一敏感性；CLI paperaudit refit RUN CURVE --model。

验收标准：

- 合成数据上参数恢复正确

依赖：[T1-01](#t1-01)

### T2-03

**光谱噪声指纹** （🟡 partial · 规模 L）

去趋势后的噪声相关；预先固定窗口与尺度，报告全部尝试，防止多重比较挑峰值。 已完成 v1：残差相关在预先登记的 3 个窗口（5/11/21）上全部报告，不挑最大值；与 T1-02 共用对齐。

验收标准：

- 独立噪声不报；复制噪声被检出

依赖：[T1-01](#t1-01)

## M-f 评估与发布

**目标**：独立测试集评估，发布 v0.1.0

| | ID | 任务 | 规模 | 依赖 | 标签 |
|---|---|---|---|---|---|
| 🟡 | [EVA-01](#eva-01) | 合成错误注入生成器 | L | LED-02 | eval |
| 🟡 | [EVA-02](#eva-02) | 公开勘误/撤稿测试集 | M | ACQ-03 | eval, ethics |
| 🟡 | [EVA-03](#eva-03) | 私有回归集 | M | INF-07 | eval, ethics |
| 🟡 | [EVA-04](#eva-04) | 独立测试集评估 | L | ORC-03, EVA-01, EVA-02 | eval |
| 🟡 | [EVA-05](#eva-05) | 检测器成本与收益统计 | S | ORC-02 | eval |
| 🟡 | [DOC-01](#doc-01) | 英文文档与用户指南 | M | ORC-03 | docs |
| ✅ | [DOC-02](#doc-02) | 检测器目录自动生成 | S | DET-01 | docs, good-first-issue |
| 🟡 | [REL-01](#rel-01) | 发布 v0.1.0 | S | EVA-04, DOC-01, INF-08 | infra |

### EVA-01

**合成错误注入生成器** （🟡 partial · 规模 L）

在开放获取论文的表格/曲线上注入：汇总行错误、超界值、网格化、重复行、曲线复制、标签互换；生成带标注的测试集。 已完成 v1：paperaudit bench inject 生成带一个已知错误的合成论文（汇总行、超界、重复行、统计约束）与干净对照，端到端统计检出率与误报；--hard 模式（窄双栏表、分组表头、仅差 3–6 个末位单位）。当前两种模式均为 80/80 检出、40 篇干净论文 0 误报。待做：在开放获取真实论文的表格上注入、曲线复制、标签互换。 验证（第 6 轮）：--hard 注入基准 summary 19/20、domain 20/20、dup_row 20/20、stats 20/20；干净论文误报 0/40（修复 metric_domain 前为 5/40、108 条）。漏检 summary-012 待查。

验收标准：

- 每种注入类型至少 20 个样本

依赖：[LED-02](#led-02)

### EVA-02

**公开勘误/撤稿测试集** （🟡 partial · 规模 M）

选取原因明确、已公开更正或撤稿的论文，列明许可与更正原文；只用于评估。 已完成 v1（eval/public_set.py，CLI evalset public）：从 Crossref 按 update-type 拉取更正/撤稿通知，只保留目标论文带 CC 许可的条目，记录通知 DOI、原文 DOI、许可 URL、通知标题；reason/items 由人读通知后填写；score 统计被更正的条目里有多少被 finding 的锚点覆盖。DOI 全部来自抓取，不手写。待做：实际建一批（需联网和 PAPERAUDIT_MAILTO）。

验收标准：

- 清单含 DOI、更正声明链接与预期发现

依赖：[ACQ-03](#acq-03)

### EVA-03

**私有回归集** （🟡 partial · 规模 M）

把五个手工核查案例整理为 expected.yaml（应复现的阳性、不应误报的阴性），存放在仓库外。 已完成：paperaudit bench regression 对仓库外 expected.yaml 逐条打分（阳性须由对应检测器在对应位置命中，阴性不得命中；后续里程碑的条目只列出不打分）。首个案例草稿 7/7 通过，待维护者确认；其余两个种子待补。 第 7 轮：私有回归集 11/12 计分项通过（文本前后矛盾一项由新 text_vs_text 检出），6 项需 set run / case / LLM 不计分；剩余缺口：单点偏离趋势（pattern.sequence 不覆盖）。 第 8 轮：私有回归集 12/13 计分项通过（新增 SI 图注与引用句材料不一致一项检出）；剩余缺口：单点偏离趋势。 第 9 轮：私有回归集 12/13 计分项通过（加入新指标后一度回退到 11/13，已修复）；剩余缺口：单点偏离趋势。

验收标准：

- 每个案例至少 3 条阳性、3 条阴性

依赖：[INF-07](#inf-07)

### EVA-04

**独立测试集评估** （🟡 partial · 规模 L）

未参与规则设计的论文；指标：抽取准确率、候选人工确认率、已知阴性误报率、每篇耗时与费用；不报告'造假检出率'。 已完成 v1（eval/independent.py，CLI evalset blind/score）：盲化复制，key 单独存放；指标为已知阴性论文的误报（≥minor）、候选人工确认率、每篇检测耗时；明确不报告造假检出率。抽取准确率沿用 bench。待做：凑一批未参与规则设计的论文实际跑一遍。

验收标准：

- 评估报告发布在 docs/evaluation.md

依赖：[ORC-03](#orc-03), [EVA-01](#eva-01), [EVA-02](#eva-02)

### EVA-05

**检测器成本与收益统计** （🟡 partial · 规模 S）

从审计日志统计每个 detector 的耗时、候选数、人工确认率，用于调整 T0/T1/T2 分层。 已完成 v1（paperaudit costs）：从 audit_run.jsonl 与 review 决定统计每个检测器的运行数、未运行数、耗时、候选数、确认/误报及确认率。

验收标准：

- 自动生成统计表

依赖：[ORC-02](#orc-02)

### DOC-01

**英文文档与用户指南** （🟡 partial · 规模 M）

design.md 英文版；快速上手；两种运行模式指南（含在 Claude Code / Codex 中使用的步骤）；伦理须知。 已完成 v1：docs/user_guide.md（英文）：安装、单篇快速上手、两种运行模式（含 Claude Code/Codex 的提示词）、案例流程、PubPeer 人工记录、如何读 finding、伦理与局限、评估、架构简图；README 已链接。design.md 全文英译未做，用指南末尾的架构摘要代替。

验收标准：

- 新用户按指南完成一个公开示例

依赖：[ORC-03](#orc-03)

### DOC-02

**检测器目录自动生成** （✅ done · 规模 S）

从注册表与 docstring 生成 docs/detector_catalog.md。 已完成：scripts/gen_detector_catalog.py 生成 docs/detector_catalog.md；tests/test_catalog.py 检查同步。

验收标准：

- CI 检查目录与代码同步

依赖：[DET-01](#det-01)

### REL-01

**发布 v0.1.0** （🟡 partial · 规模 S）

PyPI 发布、GitHub Release、CHANGELOG。 v0.1.0 已准备：版本号 0.1.0（Alpha），CHANGELOG 0.1.0 段落；CI 增加 wheel 构建并在干净 venv 中安装做冒烟测试；release.yml 改为打 tag 只构建并把发行包挂到 GitHub Release，PyPI/TestPyPI 改为手动 workflow_dispatch（需维护者先配置 trusted publisher，PyPI 上传不可撤回）。GitHub Release v0.1.0 已创建。待做：PyPI 发布（维护者）。 v0.1.0 已准备：版本号 0.1.0（Alpha），CHANGELOG 0.1.0 段落；CI 增加 wheel 构建并在干净 venv 中安装做冒烟测试（已通过）；release.yml 改为打 tag 只构建并把发行包挂到已有的 GitHub Release，PyPI/TestPyPI 改为手动 workflow_dispatch（需维护者先配置 trusted publisher，PyPI 上传不可撤回）。待做（维护者）：创建 GitHub Release v0.1.0（本会话无权限），PyPI 发布。

验收标准：

- pip install paper-audit 可用

依赖：[EVA-04](#eva-04), [DOC-01](#doc-01), [INF-08](#inf-08)
