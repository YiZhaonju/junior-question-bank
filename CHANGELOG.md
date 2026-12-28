# 更新日志

## V2.5.1 — 学生平时水平档位、难度硬门槛与细粒度考法精准抽题升级（2026-12-27）

- **数据库迁移 `015_student_ability_level.sql`（升至 v15）**：在 `students` 表新增 `ability_level` 字段（`'foundation'` 夯实基础 / `'standard'` 常规均衡（历史默认兼容）/ `'advanced'` 冲刺拔高 80+ / `'elite'` 压轴专攻 90+），在「📒 错题档案」与「🎯 错题巩固」的新建/修改学生弹窗均可随时调整。
- **智能匹配与排序引擎全面重构（[`student_practice_service.py`](app/services/student_practice_service.py)、[`defaults.py`](app/config/defaults.py)）**：
  - **难度硬门槛 + 按水平定向排序**：默认严格拦截低于/高于目标难度区间的题目，杜绝入门基础题混入拔高卷；中高分段（`advanced`/`elite` 或 `min_difficulty >= 3`）区间内同分优先推 D5/D4 与原卷压轴题号，不再把入门 D3 排在前面挤掉压轴题；
  - **泛大类标签降权防淹没 + 细粒度考法词穿透题干**：`一次函数 / 三角形 / 勾股定理` 等一级泛标签不再跨多个薄弱点重复叠加刷分；自动提取薄弱词与错因正文中的细粒度模型特征词（如 `分段`、`注水`、`水池`、`行程`、`相遇`、`绝对值`、`斜边中线`、`折叠`、`垂直平分线`、`动点`）精准匹配题干与子标签，并避免超纲高年级题混入；
  - **多薄弱点均衡轮询配额**：报告包含多个薄弱点时按桶轮询配额，避免整张巩固卷被单个大类标签占满。
- **「🎯 错题巩固」即时筛选微调条（[`targeted_practice/page.py`](app/modules/targeted_practice/page.py)）**：
  - 匹配结果上方新增可视化微调面板（难度区间滑块、题型多选、推荐题量、薄弱词微调、🚀 高档/压轴优先开关、🔒 严格拦截超难度题开关），改完点「🔄 按新条件重筛」1 秒更新候选池，并显示已拦截的不符难度题数。

## V2.5.0 — 独立一级页面「📒 错题档案」（单次考试结论 ＋ 滚动累计结论双轨极简版）与学生版 PDF 分题型作答留空（2026-12-16 ～ 2026-12-26）

- **学生版 PDF 分题型自动作答留空（2026-12-26 · [`paper_pdf_service.py`](app/services/paper_pdf_service.py)、[`settings/page.py`](app/modules/settings/page.py)、[`defaults.py`](app/config/defaults.py)、[`models/settings.py`](app/models/settings.py)）**：
  - 区分不同题型自动控制学生版 PDF 题后作答空白：**解答题 / 物理计算题默认留 `65 mm`、综合题 `75 mm`**，而 **物理实验题（多为填空）仅留 `10 mm`、作图题 `8 mm`、选择/填空/判断题 `4 mm`**；
  - 针对历史导入时标为 `answer` 的物理实验填空题与作图题增加智能兜底识别，避免误留大片空白；同时增加超大题图防跨页溢出保护（零 ReportLab `LayoutError`）；
  - 在 `⚙️ 备份与设置 → ⚙️ 清晰度与版面参数` 开放总开关、各题型毫米数微调与一键恢复默认。

- **「📒 错题档案」极简双轨改造（2026-12-25 · [`mistake_archive/page.py`](app/modules/mistake_archive/page.py)、[`student_practice_service.py`](app/services/student_practice_service.py)）**：
  - 彻底砍掉易误操作的复选框、3 选 1 / 2 选 1 提示词单选框与手动多选合并来源，重构为 **「🔄 滚动累计结论（唯一最新主档）」＋「📝 单次考试结论（纯流水账）」** 双轨；
  - 新增 `get_rolling_archive_state()` 自动状态机：自动识别尚未累计的最新单次考试（标为 `🆕 待加入滚动结论`），在滚动页顶部直接自动拼好**唯一 1 份提示词**（有新单考自动拼「当前滚动结论＋新单考」，首次自动拼全部单考，全部累计完自动拼「带最新总评分析下一次新卷」），粘贴保存后自动原地升级主档并将旧版收进底部折叠历史区；
  - 学生选择栏旁直接新增 **「✏️ 修改学生」** 弹窗，随时原地改姓名与年级/备注。

- **数据库迁移 `014_diagnosis_note_kind.sql`（升至 v14）**：在 `student_diagnosis_notes` 表新增 `note_kind`（`'single'` 单次考试分析 / `'continuous'` 连续分析结论）与 `source_note_ids_json`（合并来源考试溯源数组）及复合索引；原有历史记录自动兼容归入 `'single'`。
- **左侧导航栏新增独立一级页面「📒 错题档案」（[`mistake_archive/page.py`](app/modules/mistake_archive/page.py)、[`navigation.py`](app/navigation.py)）**：
  - 顶部按「① 选学生 → ② 选学科分舱（📐 数学、⚡ 物理优先排前）」严格隔离，绝不把同一学生的物理与数学混入同一个 Gemini 对话；
  - **方案 A 置顶总评**：顶部卡片一眼展示该生该学科最新 1 份「📌 阶段连续分析总评」（含合并来源标签、顽固薄弱点标签、一键去出巩固卷 / 复制全文 / 滚雪球追评新卷）；
  - **双分类清晰沉淀**：下设 `📝 单次考试分析`（逐次记录＋勾选多次一键生成发给 Win10 Gemini 的「合并连续分析提示词」并自动同步合并来源）与 `📈 连续分析结论`（保存 Gemini 多次合并总结＋来源考试关联＋滚雪球式追评/升级总评提示词）。
- **「🎯 错题巩固」聚焦出卷瘦身（[`targeted_practice/page.py`](app/modules/targeted_practice/page.py)）**：
  - 移出原有冗长档案标签，精简为 `🎯 诊断智能组卷`、`📂 已生成的巩固卷`、`👤 学生做题记录（二刷放行）` 三个出卷核心标签，并与「📒 错题档案」一键互通（任一条单次或连续分析结论点击「🎯 去出巩固卷」即可自动带入薄弱点与审题提醒跳页匹配题目）。

## V2.4.1 — 试卷多词同义词智能查找、发 Gemini 前批量文件预查重与学生×学科独立分舱追踪（2026-12-14 ～ 2026-12-16）

- **学生错题分析档案按「学生 × 学科」独立分舱（数学、物理优先排前）（[`targeted_practice/page.py`](app/modules/targeted_practice/page.py)、[`student_practice_service.py`](app/services/student_practice_service.py)、[`student_repo.py`](app/repositories/student_repo.py)、[`ai_spec_templates.py`](app/services/ai_spec_templates.py)）**：
  - 「📒 学生分析档案」与「🎯 诊断智能组卷」顶部快捷区均改为按「学生 → 学科」二级独立分舱（默认将 **📐 数学、⚡ 物理** 固定排在最前，其他学科有记录自动出现，未标学科遗留记录单独列出并提供一键归入数学/物理）；
  - 生成给 Win10 Gemini 客户端的连续追踪提示词自动锁定单一学科（抬头与输出模板预填 `学科：数学` / `学科：物理`），并提醒按「学生-学科」独立开对话，绝不把同一学生的物理与数学混拼进同一个对话框；
  - 强化自由文本关键词兜底识别学科（数学/物理等），并在服务层增加跨学科防呆拦截（禁止同时勾选不同学科拼提示词或合并到同一张巩固卷）；学生下拉栏直观展示各科记录数（如 `档案：数学2 / 物理1`）。
- **多词乱序＋年级/学年/学校简称同义词搜卷（[`exam_lookup_service.py`](app/services/exam_lookup_service.py)、[`source_repo.py`](app/repositories/source_repo.py)）**：
  - 支持空格多词乱序与跨写法同义词搜索（例如搜 `25-26 鼓楼 初二上 数学` 自动命中 `2025-2026学年江苏省南京市鼓楼区八年级（上）期末数学试卷`；搜 `东外 12月` 自动命中 `东山外国语学校…（12月份）`；搜 `树人` 自动命中 `南京师大附中树人学校`）；
  - 检索范围同时覆盖**已正式入库试卷**（直接显示 `已入库 X 题` 与 `含答案 Y 题 / 缺答案`，一键跳转看题）与**待审核区尚未入库试卷**（一键定位待审批次）。
- **发给 Gemini 前批量框选文件一键预查重（[`ai_import/page.py`](app/modules/ai_import/page.py)）**：
  - 在 `🤖 AI拆解导入` 页顶部新增折叠面板 **「🔎 查重与试卷查找」**，支持将准备发给 Gemini 的 1～20 份 PDF/图片一次性拖入本地秒级比对（零入库副作用）；
  - 结合 **SHA-256 文件哈希 + PDF 首页卷头文字嗅探 + 学年/区县vs具体学校/年级学期/考试类型/学科五维防误报引擎**，精准分类为 `🟢 全新未导入`、`🔴 已导入过`、`🟠 疑似已导入（同卷异名）`、`🟡 已在待审核队列`，并自动生成过滤掉重复卷后的全新试卷清单。
- **待审核区与 PDF 导入前自动撞库预警（[`ai_import/page.py`](app/modules/ai_import/page.py)、[`import_manager/page.py`](app/modules/import_manager/page.py)）**：
  - AI 拆解包（单卷或多卷合包）进入待审核区，以及 `📥 试卷导入` 选中 PDF 时，若与库中已有试卷同名、同文件或高度相似，自动在对应试卷旁弹出醒目 `⚠️ 撞库提醒` 并列出库中对应试卷编号、题数与答案数；同时修复全站提示词与历史结论复制框自动换行（`wrap_lines=True`）。
- **彻底修复大题量（如 6 卷 170+ 题）全选入库漏尾部题与提速（[`ai_import/page.py`](app/modules/ai_import/page.py)、[`ai_split_service.py`](app/services/ai_split_service.py)）**：
  - 根因定位：170+ 题（350+ 张 300 DPI 大图）单屏全量流式渲染耗时数秒，点击「全选待审」后若在页面尚未流式渲染到末尾时点击「确认入库」，浏览器中尚未被新帧更新的尾部旧复选框会回传 `False` 触发 `on_change` 把尾部勾选冲掉（如 `AB00020` 前 137 题入库、末尾 40 题被冲回未选）；
  - 三重根治：① 批量勾选时递增复选框版本号 `ai_sel_ver_<bid>`，彻底屏蔽旧 DOM 残存回调；② 超过 30 题自动启用 **每页 30 题流畅分页预览**（「全选待审」与「确认入库」仍跨全部页一次性全量生效）；③ `commit_selected_items` 合并为单层 SQLite 原子写事务，百题入库耗时从约 10 秒缩短至 1 秒内。

## V2.4.0 — 多学生独立历次 Gemini 分析档案、跨周连续追踪提示词与历史结论调用组卷（2026-12-10）

- **数据库迁移 `013_student_diagnosis_notes.sql`（升至 v13）**：新增 `student_diagnosis_notes` 表（`SDN` 序列），按 `student_id` 严格隔离保存每位学生历次 Gemini 分析结论与针对性建议（含分析主题、学科、记录日期、自动提取/可编辑薄弱知识点 JSON、结论建议全文及可选关联巩固卷 `paper_id`），并纳入清空重置序列保护。
- **多学生独立保存与时间线回看（[`student_repo.py`](app/repositories/student_repo.py)、[`student_practice_service.py`](app/services/student_practice_service.py)、[`targeted_practice/page.py`](app/modules/targeted_practice/page.py)）**：
  - 在 `🎯 错题巩固` 页新增第 2 个标签页 **「📒 学生分析档案（连续追踪）」**，同时在「🎯 诊断智能组卷」页提供一键 **「💾 保存分析结论到学生档案」** 按钮与出卷自动关联存档（相同文本自动去重补绑 `paper_id`）；
  - 不同学生的分析结论与建议完全独立保存（学生下拉栏直观显示该生 `分析档案 N 条`），支持补录上周/历史日期、按学科筛选、一键复制单条原文、在线编辑与删除。
- **一键组装「结合前期问题＋本周新卷连续诊断」提示词发给 Gemini（[`ai_spec_templates.py`](app/services/ai_spec_templates.py)）**：
  - 勾选该生前期 1 条或多条分析记录（默认自动选最近 3 次），系统按时间先后自动拼装该生的历史薄弱点与结论，生成可直接一键复制发给 Win10 Gemini 客户端的《连续追踪对比分析提示词》（要求 Gemini 对比前期哪些旧问题已好转、哪些顽固问题仍在重犯、本次新暴露什么问题，并输出标准可存档与可组卷报告），亦可切换仅复制纯文本历史汇总。
- **单条或多条历史结论一键调用组卷 & CLI 支持（[`targeted_paper_cli.py`](targeted_paper_cli.py)）**：
  - 支持单条记录「🎯 调用抽题」或勾选多条周测/月考记录「🎯 合并历史结论去抽题组卷」，自动合并薄弱知识点与审题提醒并避开该生已做旧题；
  - `targeted_paper_cli.py` 新增 `note-add` 子命令，并在 `catalog --student` 中返回该生 `queried_student_diagnosis_notes`。

## V2.3.0 — 多份试卷合并打包一键分卷导入 ＋ 组卷导出每题来源简称小字（2026-12-07）

- **数据库迁移 `012_source_short_name_and_multi_batch.sql`（升至 v12）**：`sources` 新增 `short_name`（试卷概括来源简称，如 `2025鼓楼期中`）；`practice_papers` 新增 `show_question_source`（导出 PDF 是否印出每题来源简称小字，默认开启）；`ai_import_batches` 新增 `exams_json`（持久化保存多卷合包内的各卷元数据与已入库关联 ID）。
- **多份试卷合包拆解与自动分卷入库**（[`ai_split_service.py`](app/services/ai_split_service.py)、[`ai_import/page.py`](app/modules/ai_import/page.py)、[`ai_spec_templates.py`](app/services/ai_spec_templates.py)）：
  - 支持一次将多份试卷发给 Gemini 压缩成**一个 `批量题目包.zip` ＋ 一个 `批量答案包.zip`（或合并 `answers.md`）**（兼容按子文件夹分卷、单文件多段 `=== 试卷信息 ===`、纯截图按子文件夹分卷三种打包形式）；
  - 子目录图片作用域隔离（各卷子目录内均可使用 `images/q_001.png`、题号均从 `第 1 题` 起算，绝不串图或串答案）；
  - 严格遵守 `PROJECT_RULES.md` 规则 2：合包解析后全部进入持久待审核区（默认 0 预勾选），顶部清晰列出已识别出的每份独立原试卷（支持逐卷核改完整名称、来源简称与学科，并支持按卷筛选预览），点击全选确认后**自动按原试卷拆分为多份独立的 `sources` 记录正式入库**；「方式二：给已有试卷补导答案」同步新增跨卷按名称自动匹配模式；
  - **浏览题目包自动带出同目录同名答案包**：选中题目包后，基于文件字节 SHA-256 严格定位原目录并自动匹配同目录下的同名答案包（如 `*_答案包.zip`、`*_answers.md`、`批量答案包.zip`），无需二次浏览选择；若同目录无同名答案包则答案栏自动保持空白。
- **组卷导出每题来源简称小字**（[`source_label.py`](app/utils/source_label.py)、[`paper_pdf_service.py`](app/services/paper_pdf_service.py)、[`paper_builder/page.py`](app/modules/paper_builder/page.py)）：
  - 智能提炼完整试卷名为 `2025鼓楼期中`、`2025玄武期末`、`2025联合体期末`、`2025秦淮钟英期末` 等简短概括文字（并为存量试卷自动回填，同时在试卷导入、AI拆解导入、题库管理三处均支持随时自定义修改）；
  - 导出学生版与答案解析版 PDF 时，默认在每道题 `【第 N 题】` 右侧以 8pt 浅灰小字印出 `（2025鼓楼期中）`，零额外纵向行高开销，组卷页亦提供一键显隐开关。

## V2.2.0 — 多学生错题诊断巩固组卷、做题记录防重与卷首审题提醒框（2026-12-05）

- **数据库迁移 `011_student_practice.sql`（升至 v11）**：新增极简学生档案表 `students`（姓名＋年级/备注）与多学生做题历史表 `student_question_history`（按学生自动记录已出卷题目避重，支持单题 `allow_repractice` 二刷放行，同卷重复导出 PDF 幂等不虚增次数）；`practice_papers` 新增 `student_id`、`intro_note`、`show_intro_note`、`diagnosis_raw`。
- **独立导航入口「🎯 错题巩固」**（`app/modules/targeted_practice/page.py`）：内置 Win10 Gemini 桌面客户端《错题诊断提示词》一键复制；支持粘贴《错题诊断报告》自动识别学生、学科、薄弱知识点、卷首审题提醒，并从题库按匹配度与认知梯度（由浅入深）智能挑题、自动避开该生已做旧题；提供「已生成的巩固卷」与「学生做题记录（二刷放行）」双管理页。
- **学生巩固卷顶部「薄弱点与审题提醒框」**（`paper_pdf_service.py`）：导出学生版 PDF 时支持可选开关在标题下方印出暖色边框提示卡片（仅含审题方法避坑提示，不泄答案），并在生成 PDF 时自动将卷内题目记入绑定学生的做题档案。
- **本地 AI 助手直连工具与技能沉淀**：新增 `targeted_paper_cli.py`（`catalog` / `search` / `build`）与 `.agents/skills/student-mistake-paper/SKILL.md`，支持将 Win10 Gemini 客户端生成的《错题诊断报告》直接发给本地助手查库、查看 300 DPI 原题截图精选对症题并一键生成双份高清 PDF。同时加固导入页与题库页复选框非 widget 集合存储，彻底消除中断重跑漏勾选题问题。全量回归：**161 passed**。

## V2.1.0 — 客户端 Gemini 离线拆解导入与公式/辅助线 300 DPI 渲染（2026-12-02）

- **离线零 API Key 拆解协议与规则模板**：新增 [`docs/GEMINI.md`](docs/GEMINI.md)、[`docs/GEMINI_SPLIT_SPEC.md`](docs/GEMINI_SPLIT_SPEC.md) 与 `app/services/ai_spec_templates.py`，采用 `=== 第 N 题 === ... === 结束 ===` 分块格式替代易因 LaTeX 反斜杠转义崩溃的 JSON；支持在客户端手动上传 PDF/图片拆解题目与生成答案解析后下载导入本系统。
- **独立页面「🤖 AI拆解导入」**：侧边栏新增入口（位于 `📥 试卷导入` 下方），内置 `GEMINI.md` / `AGENTS.md` 规则文件一键下载与两段提示词一键复制；支持 **① 导入新试卷（`.zip` 截图包或坐标 `.md`＋原卷自动裁 300 DPI 题图，可同时或分开导答案）** 与 **② 给已有试卷单独导入答案解析（按原卷题号自动配对）**。
- **方案 A 离线公式与 SVG 虚线辅助线渲染引擎（`math_svg_renderer.py`）**：零外网依赖、零新增 pip 包，基于 PyMuPDF `insert_htmlbox` 将 LaTeX 公式（分式、根式、上下标、方程组、数理符号）渲染为 300 DPI PNG 卡片存入 `answer_assets`，并内置 SVG `stroke-dasharray` 几何展开器解决 MuPDF 虚线变实线问题，使红色虚线几何辅助线、物理法线/光路图在浏览器、Win7 Chrome 109 局域网及答案版 PDF 中 100% 高清一致且无重复题干或裸 LaTeX 泄漏。
- **人工审核门禁与来源标注（迁移 `010_ai_import_batches.sql`，升至 v10）**：新增持久待审核表 `ai_import_batches`（纳入备份/恢复/重置范围）与 `question_answers.raw_markdown` 源码列；默认 0 预勾选，鲜明区分「🤖 AI生成解析」与「📄 原卷提取答案」，支持待审核区及题库单题编辑页在线改源码实时重绘，仅人工明确勾选确认后才正式入库。全量回归：**155 passed**。

## V2.0.0 — 全流程极简化推翻重构版（2026-11-25）

根据实际使用反馈与新确认业务逻辑，推翻原有繁琐冗余页面，聚焦「三情况 PDF 导入 → 全屏鼠标键盘框选校对 → 题库批量打标 → 双模式紧凑组卷导出」核心闭环（无本地 OCR / AI，适配老机器与局域网 Win7 Chrome 109）：

- **规则修订与数据重置**：按用户明确指令修订 `PROJECT_RULES.md` 规则 1（允许推翻并彻底删除不合理页面与历史冗余功能，保留规则 2「人工核对并明确确认后入库」与规则 3「不编造答案」红线）；先创建完整备份后，新增 `009_v2_streamline.sql`（升至 **v9**）并重置旧测试数据。
- **侧边栏 10 页浓缩为 5 页**：彻底删除 `首页`、`水印处理`、`答案整理`（取消答案二次确认关卡）、`搜题/查重` 及原导入页的 `导入图片 / 录入文字 / 合并 PDF / 旧配套表格预览`；保留 **📥 试卷导入 → ✂️ 框选校对 → 📚 题库管理 → 📄 组卷导出 → ⚙️ 备份与设置**。
- **三情况 PDF 导入与高精度几何识别**：支持 ① 仅题目单卷、② 题答同卷（支持同页中部「参考答案」标题上下分界与题号重启分界）、③ 题答双文件分册（支持一键角色互换）；导入时仅自动标记题目来源 PDF 文件名，直达框选校对页。优化窄边距页眉页脚过滤与「一、选择题 / 二、填空题」分节标题自动剥离。
- **全宽双栏纯前端鼠标+键盘框选工作台（`workbench_canvas`）**：彻底删除原页面整理右侧属性表单及 5 大块冗余面板，100% 宽度留给双栏连续滚动 PDF 画布；浏览器本地零重跑延迟完成空白拖拽新建框（自动顺延 `+1`）、`Del` 删单侧框（本侧顺延 `-1`）、`Shift+Del` 删整题（双侧顺延 `-1`）、`M` 并入上一题、双击题号改号顺延、`Ctrl+Z/Y` 撤销重做，核对无误后一键「确认入库」。
- **题库管理（方案 B + 批量效率工具）**：保留来源文件名、原卷题号、学科/题型/难度（入库默认「未设置」）与自由标签；删除多解法、答案版本字符级对比、165 预设知识点树；支持按原卷题号范围（如 `1-10`）快捷勾选、批量打标签（含随手输入新标签名自动创建）、批量设题型、按卷批量补文字答案与单屏清爽编辑。
- **手动组卷与紧凑版 PDF 导出**：保留纯手动选题组卷，支持切换 **练习模式（不限题型 1..N 连续顺排）** 与 **标准试卷模式（按题型自动分大题）**；学生版紧凑排版（去掉多行空白答题带），答案解析版紧跟印出「原题完整题图 + 文字答案与解析图」，且按原始 PDF 物理字号比例（`72 / render_dpi`）渲染，小窄框不再拉伸变形。

## 补记 21 — 页面整理批次恢复、跨批防误删、配套文字留存与交互优化（2026-11-24）

- **页面整理批次恢复与切换**：修复恢复草稿后批次停在第 1 批且无切换控件导致剩余题目卡死的问题；自动定位首个未提交题所在批次，新增「当前批次 / 上一批 / 下一批」与「每批题数（7 / 15 / 30 / 全部题目）」控件。
- **同页跨批框保护**：`canvas.apply_page_rects()` 增加 `scope_owners` 作用域限定，分批渲染时编辑本批框选绝不误删同页未展示的其它批次题目框。
- **答案画布按实际配对显示**：`canvas.page_buckets(..., kind="answer")` 改为走 `matching.match_target()`，人工重配或解除匹配后右侧画布与标签保持一致。
- **配套导入文字留存与工作副本去重**：配套导入转页面整理后完整保留识别出的题干、标准答案、详细解析、模块溯源备注与 `source_labels`，跨会话按原件内容指纹复用同一合成工作副本。
- **连续滚动容器定位与减少重跑**：在「全部页面」模式下触发定位保持连续滚动，组件内精确滚动当前侧容器到目标框；纯单击框体仅更新跨栏定位选中项而不递增 `seq`，拖动微调带防抖并在移出画布时立即同步刷写。
- **图片答案状态与 PDF 标注**：挂上答案截图后状态自动由 `none` 升为 `pending`（绝不自动置 `confirmed`）；答案版 PDF 对仅有答案图的题印「答案：（见下方答案图）」而非「未录入」。
- **真实库维护与回归**：先创建完整手动备份，再清理不可达孤儿批次 `RB000001` 与已过期草稿（`S0001` / `S0005` / `S0006`），并为 `S0007` 草稿及已确认入库的前 14 题补齐配套文字元数据。全量回归：**695 passed, 6 warnings**。

## 补记 20 — 页面整理统一人工核对流程（2026-11-19）

- 单 PDF 与学生版 / 教师版双 PDF 现在进入同一个页面整理工作台；双 PDF 在系统内合成工作副本，原件不改。
- 左题右答默认连续滚动整份资料；移除页面整理的缩放滑块和缩放预设，简化页范围控件。
- 按题目顺序每 7 题组成一批；用户明确确认后才入库并显示下一批。跳过或缺少题框的题在完成后续批次后自动回访。
- 草稿增加已确认题目下标，重启后恢复批次进度，避免重复建题；完成后清除草稿。
- 独立「待审核」导航入口已移除，人工核对集中在页面整理；审核表和服务保留，未删除历史数据。
- 全量回归：**685 passed, 6 warnings**（第三方 pandas 弃用提示）。

## V1.4.3 — 修复 Win7 / Chrome 109 远程报错（2026-11-05）

> 现象：本机打开一切正常，Win7 那台电脑连上后弹窗
> `Bad message format` / `Object.keys(...).toSorted is not a function`。

### 根因
前端 bundle（`streamlit/static/static/js/utils.4-V1Nt9d.js`）深拷贝消息对象时用了
`Object.keys(e).toSorted()`。`Array.prototype.toSorted` 是 **Chrome 110** 才加入的方法，
而 Win7 能装的最后一个 Chrome 是 **109**——版本卡死，这段必然抛异常，
于是每条消息都处理失败，界面弹出 `Bad message format`。

这跟之前的白屏是两个不同的坎：

| 坎 | 触发版本 | 症状 |
|---|---|---|
| 语法（`static{}`） | Chrome < 94 | 整页纯白，解析阶段就失败 |
| 运行时（`toSorted`） | Chrome 109 | 能加载，但每条消息都报错 |

### 新增
- **`browser_patch.py`**：往界面框架的 `index.html` 的 `<head>` 里注入一小段兼容代码，
  补上 Chrome 109 缺的两个方法
  - `Array.prototype.toSorted`（110+）
  - `URL.canParse`（120+，前端 `sanitizeUrl` 渲染 http(s) 链接时会调）
  - 两者都带 `typeof` 守卫，新浏览器走原生实现，不受影响
  - `--check` 查状态、`--revert` 撤销（撤销后与原文**逐字节一致**）、`--quiet` 供启动脚本调用
- `tests/test_browser_patch.py`（10 项）：注入位置、幂等、旧版本块替换、撤销还原、
  缺 `<head>` 报错、真实 `index.html` 不被破坏

### 变更
- `start.bat` 启动前自动执行 `browser_patch.py --quiet`，失败只提示不阻断启动
- `README.md`「Windows 7 那台电脑请注意」改写为**两道坎**对照表，补 Chrome 109 官方直链
  （64/32 位均已实测返回真实安装包）、排查表新增 `Bad message format` 一行
- `DEVELOPMENT.md` 新增硬约定 20：升级前端框架后必须重跑 `browser_patch.py`

### 变更（续）
- `docs/HANDOFF.md`、`docs/DATABASE.md` 同步版本进度、基线与迁移文件列表
- `allow_lan.bat` 提示补充「Chrome 109 需要兼容补丁」
- `APP_VERSION` → `1.4.3`

### 补记：2026-11-06 文档与界面文案纠错
换模型后按 `DEVELOPMENT.md` 复核，修正以下**文案/文档**问题。无功能改动，版本号不变：

- `app/modules/settings/page.py` 的「版本进度」表仍把 V1.1 / V1.2 / V1.3 标成「待开发」，
  实际早已完成；补上 V1.4 一行。
- `app/modules/dashboard/page.py` 空状态提示仍写「组卷功能在 V1.3 提供」，改为引导去对应页面。
- `README.md`：版本号停在 V1.4.2、测试数 248、业务表 18 张、迁移示例写死 `002_`。
- `DEVELOPMENT.md` / `docs/HANDOFF.md`：测试文件数口径、耗时 2/4 分钟不一致、真实库试卷数、
  接手第一步版本号写成 1.4.0、「见硬约定 20」在本文件里并不存在。
- `docs/DATABASE.md` 漏列 `003_asset_dhash.sql`，知识点/章节数与 seed 不符。
- `browser_patch.py` 文件头与成功提示仍写「补一个方法 / 补上 toSorted」，实际补两个。
- `start.bat` 注释只提 `toSorted`。
- `app/database/migrate.py` 命名示例写死 `002_`，改为 `00N_xxx.sql`（下一个 004）。
- `CHANGELOG.md` V1.0 章节的表数/知识点数是估算笔误，加勘误注（历史正文保留）。
- DEVELOPMENT 环境坑表补 `Bad message format` 一行，统一「两道坎」排查口径。

复核数据：`258 tests collected`、23 个 py 文件（20 个 `test_*.py`）、22 张业务表
+ `schema_migrations`、真实库 5 资料 / 8 题 / 8 题图 / 0 答案 / **1 份试卷**、
迁移 v3、`app/` 约 11,500 行。

### 为什么补丁只补两个方法
把整个 bundle 和 CSS 扫了一遍，Chrome 109 缺的确实只有这两个：
`Promise.withResolvers` 框架自带兜底；`Object.hasOwn`(93)、`structuredClone`(98)、
`findLast`(97) 都在支持范围；`toWellFormed` 有 `typeof` 守卫；
`.union()` / `.intersection()` 是 zrender / cytoscape 自己的集合方法，不是 Set 新 API；
`:has()`、`@container`、`color-mix()`、`oklch()`、`light-dark()`、`popover` 一个都没用。
补多了反而可能与原生实现语义有偏差，所以保持最小。

### 验证
```
node --check 注入的内联脚本            -> 语法合法
模拟删除原生方法后 eval 补丁：
  [3,1,2].toSorted()                   -> [1,2,3]
  Object.keys({b,a}).toSorted()        -> ["a","b"]
  URL.canParse("https://a.com/x")      -> true
  URL.canParse("/p")                   -> false   （与原生一致）
HTTP 取首页 -> 补丁位置 660 < module 脚本位置 1866（先于 bundle 执行）
pytest -q                              -> 258 passed
```

### 补记 2：2026-11-06 组卷候选池「加入试卷」报错（功能修复）

> 现象：候选池勾选题目 → 点「把选中的 N 道题加入试卷」→ 弹
> `StreamlitWidgetAlreadyInstantiatedError: st.session_state['paper_pick_Q00008']
> cannot be modified after the widget with that key is instantiated`。
> **题目其实已经入卷**——`add_questions()` 先执行成功，是后面清勾选时抛异常，
> 界面卡在错误页，用户会误以为没加上。

**根因**：`_candidate_pool()` 先渲染 `st.checkbox(key=f"paper_pick_{qid}")`，
却在同一轮的按钮处理分支里写同一个 key。这正是 `DEVELOPMENT.md` §9.2 记过的坑
（规则写了，实现没照做），不是新问题，是实现漏了。

**修法**（沿用 §9.1 的「打标记 → 下一轮渲染前同步」，与 V1.1.3 翻页修复同一套）：
- 按钮分支只写 `paper_picks_dirty = tuple(picked)`，不再碰 widget key；
- `_candidate_pool()` 开头、任何 widget 实例化之前 `pop` 标记并统一清勾选。

**验证**（AppTest 真实点击，改前复现、改后用同一脚本确认）：
- 改前：点加入必抛上述异常，题已入卷 = True
- 改后：无异常、题已入卷、勾选回到 `False`、按钮回到禁用、脏标记已消费
- 再勾再加一次仍无异常
- 新增 `test_paper_builder_add_from_pool_clears_checks`（1 项），基线 **258 → 259**

**版本说明**：第一阶段仍在等待整体验收，这类实测修补与前面的文案纠错一样
随 V1.4.3 一起收口，`APP_VERSION` 保持 `1.4.3`，不单独发版。

### 补记 3：2026-11-06 题目浏览补齐「删除」按钮（功能补齐）

> 现象：题目浏览页每行只有「编辑」，没有删除入口；
> 但 `question_service.delete_question()` 在 V1.2 就已实现，只是界面没接线。

**先核对删除边界，确认可以安全接线**：
- `delete_question()` → `question_repo.soft_delete_question()`，只
  `UPDATE questions SET deleted_at`，**不是物理删除**；
- `list_questions()` / `count_questions()` 恒带 `q.deleted_at IS NULL`，
  所以删完列表和组卷候选池一起看不到；
- 题图文件不删，`practice_paper_items` 的三份快照不受影响（卷子照常能导出）；
- 外键 `ON DELETE CASCADE` 那几张表根本不会被触发，不存在孤儿数据风险。

**实现**（`app/modules/question_browser/page.py`）：
- 每行「编辑」旁加「删除」，两段式：点删除只置 `qb_del_confirm` 并 rerun，
  行下方出现警告条 +「确认删除」/「取消」，确认才调 service；
- 筛选条件变化时清掉待确认状态，避免确认条挂到一道已不在当前页的题上；
- **沿用 §9.1 的脏标记模式**：删除成功后只写 `qb_del_dirty`，
  下一轮 `render()` 开头（任何 checkbox 实例化之前）再清 `qb_sel_*` 勾选残留。
  若直接在确认按钮分支里清，就会重演补记 2 的
  `StreamlitWidgetAlreadyInstantiatedError`；而且残留会让 `_selected_ids()`
  误以为题还选着，批量面板会带着一道已删的题；
- 顺手修掉滞后的文件头注释（原写「不做……删除……属于 V1.2」，V1.2 早已交付）
  与页面顶部说明文案。

**验证**：新增 `test_question_browser_delete_question_with_confirmation`（1 项），
AppTest 走完「删除按钮存在 → 确认前不删 → 取消不删 → 勾选后确认删除 →
软删除生效 → 列表不再显示 → 勾选残留与脏标记均已清理 → 无异常」；
全量基线 **259 → 260**。

**版本说明**：同补记 1、2，随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版。

### 补记 4：2026-11-06 回收站 + 资料删除保护纠错（功能补齐）

> 现象 1：题目浏览里删光了题，删导入资料仍提示
> 「该资料已被 5 处题目引用，不能删除文件。可改为归档。」
> 现象 2：删除的题目应进回收站，10 或 15 天后自动清空（本次选 **15 天**）。

**现象 1 根因**：`page_repo.questions_using_page()` 只
`COUNT(DISTINCT question_id) FROM question_assets`，没关联 `questions.deleted_at`。
软删除只写 `deleted_at`、asset 行还在，于是回收站里的题仍被算成引用。
改为 JOIN `questions` 加 `q.deleted_at IS NULL`；先写服务层回归测试复现
（报错与用户描述逐字一致），改完再跑通过。顺带扫了全项目同类 SQL：
`questions_on_page`、`list_source_questions_ordered`、`duplicate_service`
都已过滤，只有这一处漏。

**回收站设计里两个不能踩的约束**（先查清才动手）：
- `practice_paper_items.question_id` 有外键**且无 ON DELETE 动作** →
  `DELETE FROM questions` 会被历史试卷挡住。所以「永久删除」= 墓碑化：
  新增迁移 `004_question_purged.sql` 加 `purged_at`，清空题文与所有子表数据，
  只留一行空壳 ID；所有列题查询排除 `purged_at IS NOT NULL`。
- 试卷快照只存图片**路径**、PDF 导出时回磁盘读文件 →
  `question_repo.paper_asset_paths_in_use()` 先从所有 `asset_snapshot` /
  `answer_snapshot` 收集在用的路径，永久删除时**跳过这些文件**，老卷子才不会缺图。

**实现**：
- 服务层 `list_recycle_bin` / `restore_question` / `purge_question` /
  `clear_recycle_bin` / `purge_expired_deleted`；常量 `RECYCLE_BIN_DAYS = 15`。
- 自动清理挂 `app/main.py` 的 `bootstrap()` 之后：Streamlit 没有后台线程，
  「自动」= 有人打开应用时结算一次，用 `system_settings.recycle_last_purge` 按天节流；
  异常吞掉只记日志，不拖垮启动。
- 界面新增 `app/modules/question_browser/recycle.py`，由题目浏览页右上角
  「回收站（N）」切入（沿用列表/编辑同为页面内视图的约定，不新增导航项）；
  恢复、永久删除、清空都带二次确认。
- 删除确认文案、README 常见误解第 15 条（原写「题目不支持物理删除」）同步纠正。

**验证**：新增 **9 项**测试（7 项服务层 + 2 项界面），含「入过卷的题永久删除后
试卷条目仍在、引用图片仍在」这条快照约束；全量基线 **260 → 269**。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版。

### 补记 5：2026-11-06 自定义标签（功能补齐）

> 需求：「再加一个自定义标签功能，一题应该可以支持几个标签。」
> 先按 `DEVELOPMENT.md` 核对：V1.2 所谓「批量改标签」实际是
> `question_service.batch_update()` 改题型 / 难度 / 状态等固定字段，
> **并没有自定义标签体系**；规格里的「允许设置题目标签」「批量修改标签」确实还没落地。

**设计（先定数据模型，再动界面）**
- `tags` 是**全局字典**（`name COLLATE NOCASE UNIQUE`，六种颜色），
  `question_tags` 是 `(question_id, tag_id)` 多对多，一题天然支持多标签；
  不往 `questions` 加 `tag1/tag2` 列，也不按学科隔离字典。
- `question_repo.list_questions()` 加 `tag_ids` / `tag_mode`：`any` 命中任一标签，
  `all` 用 `GROUP BY question_id HAVING COUNT(DISTINCT tag_id) = ?` 要求同时含全部；
  `count_questions()` 复用同口径。`paper_service.candidates()` 直接透传 filters，
  所以组卷候选池的标签筛选几乎是零改动复用的。
- **墓碑化的连带坑**：题目永久删除不删 `questions` 行，`ON DELETE CASCADE` 不触发，
  所以 `question_repo.purge_questions()` 显式补了 `DELETE FROM question_tags`；
  标签的「在用题数」也同时排除 `deleted_at` / `purged_at` 非空的题（硬约定 21/22）。
- 标签名是用户输入、会拼进 `st.markdown(..., unsafe_allow_html=True)` 的彩色徽章，
  `common.badge()` 补了 `_html_escape()`，避免 `<` / `&` / 引号破坏 HTML。
- 界面继续走 §9.1 的 dirty marker：批量加 / 移除标签后只写 `qb_tag_batch_dirty`，
  下一轮 `render()` 开头再清 `qb_tag_batch_pick`；新建标签同理用 `qb_tag_new_dirty`。
  单题编辑的 `st.multiselect` 用当前标签组合的 SHA1 签名拼进 key
  （`b_tags_{question_id}_{signature}`），避免列表页批量改动后编辑区拿着旧
  `default=` 覆盖回去——`multiselect` 的 `default` 在 key 已存在时同样会被忽略。

**新增 / 修改文件**
- 新增 `app/database/migrations/005_question_tags.sql`、`app/repositories/tag_repo.py`、
  `app/services/tag_service.py`、`app/modules/question_browser/tags.py`、
  `tests/test_tag_service.py`
- 修改 `app/config/defaults.py`（`TAG_COLORS` 与三个上限常量）、`app/utils/ids.py`
  （`SEQ_TAG`）、`app/repositories/question_repo.py`（标签筛选 + 墓碑清关联）、
  `app/modules/common.py`（badge 转义）、`app/modules/question_browser/page.py`
  （徽章、按标签筛选、批量加 / 移除、标签管理入口）、`editor.py`（多标签保存）、
  `app/modules/paper_builder/page.py`（候选池按标签筛）、
  `tests/test_app_smoke.py`、`tests/test_migration.py`

**验证**
- 临时库迁移 001–005 全通过，`schema_version: 5`；标签重名拦截、一题多标签、
  any/all 筛选、在用题数统计逐项冒烟通过
- AppTest：题目浏览徽章与「标签管理」入口、按标签筛选、批量加 / 移除、
  新建删除标签二次确认、编辑区多标签保存、组卷候选池按标签筛选全部通过
- 新增 **17 项**测试（`tests/test_tag_service.py` 11 项 + 界面 / 组卷 6 项）；
  全量 **269 → 286 passed, 220 warnings in 104.98s**
- 真实库按启动路径 `init_database()` 补跑 `005_question_tags.sql`（3 条语句），
  `schema_version: 5`，`tags` / `question_tags` / `idx_question_tags_tag` 齐全，
  `integrity_check: ok`、外键检查 0 异常

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版。

### 补记 6：2026-11-06 组卷出题按标签筛选抽题（功能补齐）

> 需求：「组卷出题时，要能通过标签进行筛选出题。」
> 补记 5 只在**候选池**放了标签多选，自动组卷区没有任何入口，只靠一句
> caption 暗示「若下方候选池选了标签，自动抽题也会……」，且 `_auto_pick()`
> 隐式读 `st.session_state['paper_cand_tags']`。用户没去过候选池时值为空，
> 自动抽题完全不按标签筛；即使选过，两处作用域也说不清。

**修法**（先写 AppTest 复现：`at.multiselect(key='paper_auto_tags')` → `KeyError`）：
- 展开框标题改为「自动组卷：设题型数量，可按标签限定抽题范围」，
  框内、form **外**新增 `paper_auto_tags` 多选 + `paper_auto_tag_all` 开关。
  放 form 外是因为 form 内控件提交前不写 session_state（§9.4），
  而 `submitted` 分支要读这一轮的最新选择。
- `filters` 改用 `auto_*` 这一组 key 组装 `tag_ids` / `tag_mode` 交给
  `paper_service.auto_build()`（服务层本来就透传，无需改）。
- 用 `valid = {t['tag_id'] for t in tag_rows}` 过滤残留值：标签被删后
  session_state 里的旧 id 不会把抽题范围卡成 0 道。
- 候选池保留自己的 `cand_*`，两处作用域在 caption / help 里写清楚；
  不再互相隐式读取。

**验证**：新增 3 项 AppTest 回归（自动组卷区控件存在 + 按单标签抽题生效、
`all` 模式必须同时含全部标签、候选池的孤立标签不再污染自动抽题）；
全量 **286 → 289 passed, 220 warnings in 110.05s**。
顺手修正旧测试 `test_paper_builder_candidate_pool_filters_by_tag` 的 docstring
（原写「自动抽题沿用同一份标签选择」，已不成立）。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版。

---

### 补记 7：2026-11-06 组成试卷时可自定义页眉页脚（功能补齐）

> 需求：「组成试卷时要可以加入自定义的页眉页脚。」
> 原先 `_header_footer(paper_name, kind)` 把卷名、版本·日期、「第 N 页」
> 全部写死在 `paper_pdf_service.py`；`practice_papers` 没有可存字段，
> 组卷页也没有任何入口，老师只能拿到固定版式。

**做法**（先写 3 项复现测试：`KeyError: 'header_text'`、
`AttributeError: set_header_footer`、界面无输入框，全失败后才动手）：
- 迁移 `006_paper_header_footer.sql`：给 `practice_papers` 加
  `header_text` / `footer_text`（`NOT NULL DEFAULT ''`）。留空就是老卷子的版式；
  旧备份恢复时 `apply_pending()` 会自动补这两列。
- `paper_service.set_header_footer()` 校验长度（上限 80 字）、把换行折叠成空格，
  避免 canvas 画进版心；`paper_repo.PAPER_FIELDS` 加白名单。
- `_header_footer(paper, kind)`：留空分支**逐字保持原排版**；自定义文字替换
  对应默认文字，`_expand_tokens()` 展开 `{卷名}` / `{日期}` / `{版本}` / `{页码}`，
  占位符清单与界面 help 共用 `defaults.HEADER_FOOTER_TOKENS`。
  **页码始终保留**：自定义页脚没写 `{页码}` 时右下角补「第 N 页」（规格 §13.5）。
  `_draw_fitted()` 对超宽文字先缩字号、再截断加省略号，防止画出纸张边界。
- 组卷页「生成 PDF」tab 新增「自定义页眉页脚」展开框；点「生成学生版 / 答案版」
  会**先落库再出 PDF**（`_generate_pdf()` 调 `_apply_header_footer()`），
  老师改完直接点生成也不会印出旧页眉。空卷也能先把设置填好。

**设计边界**：这两列是试卷级元数据，**不进 `practice_paper_items` 快照**——
快照只保证题目内容不被改题影响；页眉页脚属于「这次要怎么印」，
改完重新导出就该生效，不需要「刷新快照」。自定义文字为单行、上限 80 字；
自定义后默认的卷名 / 版本日期不再印在页眉，但卷头副标题仍带日期、页码每页都有。

**验证**：新增 11 项测试（服务 / PDF 8 项、界面 2 项、迁移 1 项），覆盖
默认值不变、自定义文字进 PDF、占位符展开、页码不重复、超长缩字号、
超长拒绝、换行折叠、token 与界面说明一致、生成按钮自动保存、迁移列存在；
全量 **289 → 300 passed, 225 warnings in 124.50s**。真实库按启动路径
`init_database()` 补跑 006（2 条语句），`schema_version: 6`，
`integrity_check: ok`、外键检查 0 异常。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版。

---

### 补记 8：2026-11-07 搜题与防重四个入口（功能补齐）

> 需求：不同试卷上可能出现同一道题，希望导入前能搜到、建题时能提示，
> 避免重复导入 / 重复建题。先做了设计讨论，用户拍板三项：**本期不接 OCR**、
> **四个入口一次做完**、**题干前缀取 12 字**；处理力度选「提示＋勾选跳过」，
> 并额外要求支持「上传图片反查」。

**设计结论**：文字版 PDF 不需要 OCR——`source_pages.text_content` 与 PDF 自带
文字层已经能提供题干；只有纯扫描件 / 图片导入才真的没文字，这一路靠
`question_assets.dhash` 兜底。Win7 / Chrome 109 刚补完兼容补丁，不宜再加本地
OCR 运行时。因此把 `text_provider` 做成可替换接口，本期只读文字层。

**统一判定引擎**（`app/services/duplicate_service.py`）
- `find_similar(dhash, text, exclude_question_id, source_id, index, limit)`：
  图片指纹与规范化题干文字两路取较高分，**全库范围**，不再被 `source_id`
  卡死（老 `similar_to()` 跨试卷查不到重复，正是本次要解决的问题）。
- `question_repo.fingerprint_rows()` 同时排除 `deleted_at` / `purged_at`（硬约定 21/22）。
- 12 字规范化前缀只做候选召回，结论由 `textsim.text_similarity()` 全文精排；
  「已知…求…」开头雷同不会误判。统一阈值 `DUP_HIGH = 0.95` /
  `DUP_POSSIBLE = 0.90`，`DEFAULT_CONFIG["dedup"]` 同步，不再有第三套数字。
- `scan_library()` 用 8 段 dHash 分桶 + 6/12 字文字桶召回候选，只精排候选，
  没有旧 `scan()` 的 400 题上限；`pairs_to_csv()` 导出成对报告（utf-8-sig）。

**四个入口**
1. 建题前预检：`question_service.precheck_regions()` 在 96 DPI 内存出图算指纹，
   **不落盘、不写库**；`create_question()` / `create_batch()` 在写库前复用正式题图
   指纹，把 `duplicate_hits` 放进 `ServiceResult.data`（硬约定 6）。
   `app/modules/page_editor/precheck.py` 渲染结果，每个候选给默认不勾的
   「跳过」checkbox；key 里带选区组合的 SHA1 签名，选区一变就是新 widget，
   避开 `StreamlitWidgetAlreadyInstantiatedError`（§9.1 / §9.2）。
2. 独立搜题页：`app/modules/question_search/page.py`，按题干文字 / 上传图片反查，
   结果带分级、分数、来源资料与页码、题图缩略图和「打开原题」；注册为
   `navigation.PAGE_SEARCH`（`url_path = "search"`），题库建设分组第 6 项。
3. 导入时整页弱提示：`duplicate_service.page_hints()` 比整页文字层前 12 字，
   最多 3 条；`import_service.import_pdf()` 把结果放进 `data["page_hints"]`，
   导入界面用 expander 列出明细。**只提示，不阻断、不跳过**。整页文字含页眉校名，
   误报本来就偏高，所以它不能当主防线。
4. 全库重复体检：搜题页「开始全库重复体检」→ `scan_library()`，展示扫描题数 /
   候选对 / 疑似对，并可导出 CSV。

**顺带修掉的一个真实缺陷**（全量测试才暴露）：题库里有一堆 1.0 分同图题对时，
`scan_library()` 只保留前 500 对，且 `pairs.sort(key=-score)` 依赖 `set` 迭代顺序，
两次体检看到的 500 对可能不同；CSV 也只有这 500 对，`total` 名不副实。
现改为按 `(-score, 题号A, 题号B)` 稳定排序，界面截断只影响展示，
`data["csv_text"]` 导出完整报告（绝对上限 `DUP_MAX_EXPORT_PAIRS = 20000`）。
另把 `images.dhash()` 的 `getdata()` 换成等价的 `tobytes()`（'L' 模式下
逐像素亮度完全相同，已单独验证），清掉新功能算几千次指纹带来的几百条
Pillow 弃用警告，全量 warning 从 559 条回落到 6 条。

**验证**：按 §13.1「先复现再改」先写失败用例（初跑 25 failed），再逐个实现。
新增 30 项测试（`tests/test_search_service.py` 19 项、
`tests/test_search_page.py` 11 项），另同步 `tests/test_app_smoke.py` 的导航断言
（页面总数 9 → 10）。全量 **300 → 330 passed, 6 warnings in 118.14s**
（连跑三次一致；warning 全部来自 Streamlit 内置图表调 pandas 的 `inplace` 弃用，第三方）；
`py_compile OK`；`browser_patch.py --check` 已打补丁。真实库核对：
迁移 [1..6]、`integrity_check: ok`、外键 0 异常；本轮**没有新增迁移**，
无需补跑。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版；
需重启 `start.bat` 后新页面才会出现在侧栏。


---

### 补记 9：2026-11-08 整卷自动切题 + 答案区自动对齐（V1.6）

> 需求：用户拿真实的《鼓楼区2024-2025学年八年级上学期期中数学试卷.pdf》来问
> 「跨页的题太多，一题题手动选效率太低」，要求设计提速方案，允许适当用 AI，
> 但**在现有基础上尽量少做改动**。讨论阶段只出设计不动代码，用户拍板三项：
> **答案区自动对齐要做**、**本期不接 AI / OCR（只留接口）**、
> **入口放在「页面整理」页**。

**实测与结论**：27 页 = 题目区 p1–9 + 答案解析区 p10–27，26 道题，至少 8 道跨页
`[5, 12, 16, 18, 21, 23, 25, 26]`；有完整文字层，根本不需要 OCR；答案区会把原题
重印一遍再附【分析】【解答】，所以**绝不能把答案区当题目再建一遍**。底层能力其实
都齐了：`RegionDraft(page_id, ...)` 自带页面、
`create_batch(draft, groups, answer_groups=...)` 一个 group 可含多页区域，
`MAX_BATCH = 60` 也够 26 道。缺的只是「整卷级编排」——`layout_service.analyze()`
只看一页，`_find_anchors()` 每页把 `last` 重置为 0，第一个题号上方的跨页续问一律
丢弃。因此不加新表、不改建题服务，只在它之上加一层编排器。

**改动**
- `app/services/layout_service.py`
  - `QUESTION_NO_RE` 区分中文全角分隔符与半角小数点：旧写法的 `(?!\d)` 会把
    `14．2002 年8 月…` 误杀，导致真实卷子题目区 p3 与答案区 p15 都漏题 14；新写法
    中文 `．、）` 后允许跟数字，半角 `.` / `)` 后仍排除紧跟数字（小数不误判）。
  - `analyze(source, page_row, whole_paper=False)`：整卷模式下一页只有 1 个题号也
    按题号切，并把第一个题号上方、排除分节标题的非空残段单独切出来（`leading`），
    返回 `anchor_numbers` / `anchor_points` / `leading`。旧调用方不传参，行为不变。
- `app/services/whole_paper_service.py`（新）：`analyze_source(source_id)` 用
  「参考答案与试题解析」等标题定位分界 → 逐页 `analyze(..., whole_paper=True)` →
  页首残段接上一题、题号 N 到下一题号归题 N、整页无题号全部挂上一题 → 输出
  `groups` / `answer_groups` / `items` / `warnings`。统一裁掉页眉页脚
  （`TOP_RATIO = 0.08` / `BOTTOM_RATIO = 0.075`）。题号倒退、缺号一律提示人工复核，
  不丢内容、不自动合并、不自动删除。全程不写库、不落盘。
- `app/modules/page_editor/whole.py`（新）：折叠面板「整卷自动切题」，
  `分析整份资料` → 逐题预览（跨几页 / 几个区域 / 答案块数）→ 勾选「跳过」→
  `按预览建题（N 道）`。勾选框 key 带分析结果 SHA1 签名（同 `precheck.py` 的做法），
  结果一变就是新 widget，不需要写已实例化 widget 的 `session_state`。
  缩略图只读导入时已生成的文件，不额外出图。
- `app/modules/page_editor/page.py`：在题目属性表单下接一行
  `whole.render_panel(source, draft)`；顺手把 `if draft is None` 提到整卷面板之前——
  字典表为空时原本会把 `None` 传给 `create_batch()`，在 `QuestionDraft(**None)`
  抛 `TypeError` 崩掉整页。

**验证**：按 §13.1 先写失败用例（初跑 `8 failed, 1 passed`）复现正则误杀、
`anchor_numbers` 缺失、编排器不存在、界面无入口。新增 `tests/test_whole_paper.py`
13 项（含点分析出预览且不写库、点建题真入库且答案图对齐、勾选跳过少建一道、
空字典不渲染建题入口）。真实鼓楼卷临时库冒烟：分界 p10、题目区 9 页识别 26 题、
答案区 18 页对齐 26 题答案、跨页题 `[5,12,16,18,21,23,25,26]`、题号 1–26 完整
（含被旧正则误杀的 14）。全量 **330 → 343 passed, 6 warnings in 132.78s**；
`py_compile OK`；`browser_patch.py --check` 已打补丁；真实库迁移仍 `[1..6]`、
`integrity_check: ok`、外键 0 异常，**本轮无新增迁移**。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版；重启
`start.bat` 后「页面整理」页才会出现新面板。

---

### 补记 10：2026-11-08 整卷自动切题后续三项优化（V1.6 续）

> 需求：用户拿重新导入的《鼓楼区2024-2025学年八年级上学期期中物理试题》
> （41 页）实测后提三条：①「在连续的题号后突然又重新开始重复的题号，可以作为
> 答案处理」；②「整券自动切题，切出来的题目要方便浏览和编辑调整」；
> ③「自动切题出来的提示太多，拖长了页面，影响了版面整洁度」。

**先复现**：`analyze_source("S0001")` 返回「题目区 41 页识别出 28 道题；另有 37 条
提示需要复核」，`split_page: None`。逐页 `anchor_numbers` 显示 p1–13 是 1→28，
p15 起又从 `[1,2]` 重新递增到 p40 `[28]`，p14 / p41 无题号。这份卷子把原题与
【答案】【解析】合印，第二轮题号就是答案区，但全卷没有「参考答案与试题解析」
标题——旧 `_find_split_page()` 只认标题，于是 41 页全被当题目区，题号倒退被
并到上一题并刷出 37 条 warning。按 §13.1 先写 `tests/test_whole_paper_followup.py`
13 项失败用例，初跑 `12 failed, 1 passed`。

**改动**
- `app/services/whole_paper_service.py`
  - 新增 `RESTART_MIN_PRIOR = 5` / `RESTART_FIRST_MAX = 2` / `RESTART_LOOKAHEAD = 2`
    与纯函数 `_find_restart_page(anchors)`：题号连续到 5 以上后，某页首题号回到 ≤2
    且后续页继续递增，判为答案区起点。`_find_split_page(pages, analyses)` 改为
    **标题优先、题号重启兜底**，返回 `(split_page, split_reason)`；依据写进
    `data["split_reason"]`，界面显示「分界依据」一行供人工复核。
  - 新增 `group_warnings()` 与 `_WARNING_RULES`：按「整页没有题号」「题号倒退」
    「版面分析失败」等归并，保留 `details` 明细，`analyze_source()` 多返回
    `warning_groups`；message 由「37 条提示」改为「1 类提示」。
  - 逐页 `layout_service.analyze(..., whole_paper=True)` 结果缓存复用，避免
    分界探测与区域收集两遍出图。
- `app/modules/page_editor/whole.py`
  - 逐题浏览器：`st.selectbox("查看第几题")` 一题一屏，题图 / 答案图两列；
    `_group_image()` 调 `crop_service.render_crop()` 内存出图、`_stitch()` 把跨页
    多块区域纵向拼成长图，不落盘、不写库。预览 DPI 72，一次只渲染当前题。
  - `apply_edit()` 纯函数微调：`top_up` / `top_down` / `bottom_up` / `bottom_down`
    按 10pt 改边界并 clamp 到页面高度与最小 10pt 区域；`remove` / `to_prev` /
    `to_next` 删除或把区域挪给相邻题，`_resync_items()` 重算展示字段。
  - 编辑按钮走 `on_click=_on_edit_click`：回调在脚本重跑前原地改 `plan`，
    本轮重跑出的题图与坐标 caption 就是新值，不必再点一下才刷新。
    `plan["token"]` 只在「重新分析」时换，编辑区域不换，避免改一次坐标就丢掉
    当前选题与跳过状态。
  - `_warning_panel()` 把归并提示收进折叠 expander，主区只留一行摘要；
    逐题清单也折叠，版面不再被 28 行控件 + 37 条提示撑长。
- `tests/test_whole_paper.py`：把空字典用例里的模块打桩从 `preset` 字符串改为
  `monkeypatch.setattr(...)`（见下方「踩坑」）。

**踩坑（值得单独记）**：AppTest 从字符串 exec 脚本，`import app.modules.page_editor.page`
拿到的是主进程 `sys.modules` 里同一个模块对象。原先在 `preset` 里写
`_pe._draft_form = lambda: None` 是**永久改写模块属性**，pytest 不会还原：本文件
跑完后，后续所有用例都拿到 `draft=None`，`page.py` 在 `draft is None` 时提前
return，整卷面板不渲染，出现 `KeyError: 'wp_analyze'`。症状很有迷惑性——
单独跑 `tests/test_whole_paper_followup.py` 的界面用例 `4 passed`，与
`tests/test_whole_paper.py` 一起跑就 `4 failed`。改用 `monkeypatch` 后
`26 passed`。这条已写进 `DEVELOPMENT.md` §10.3 与硬约定 28。

**验证**：`tests/test_whole_paper_followup.py` 14 项（含真实题号重启样本、标题优先、
伪题号不误判、提示归并数量守恒、边界 clamp、区域跨题移动、逐题浏览器有题图与
编辑控件、提示折叠不平铺、点微调即时刷新、编辑后仍能一次建题）；
`tests/test_whole_paper.py` 13 项；两个文件合跑 `27 passed`。
真实 S0001 物理卷复核：分界 p15（「题目区题号连续到 28 后，第 15 页又从 1 重新
开始」）、题目区 14 页 / 答案区 27 页、28 题题号 1–28 完整、28 题全有答案、
13 道跨页题、8 条 warning 归并成 1 类且数量守恒；message 从
「41 页 / 37 条提示」变为「题目区 14 页识别出 28 道题；答案区 27 页，对齐 28 道题
的答案；另有 1 类提示需要复核」。
全量 **343 → 357 passed, 6 warnings in 172.12s**；`py_compile OK`；真实库迁移仍
`[1..6]`、**本轮无新增迁移 / 无表结构变化**。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`，不单独发版；重启
`start.bat` 后新的逐题浏览器与折叠提示才生效。



### 补记 11：2026-11-08 整卷自动切题升为主工作流（V1.6 续 2）

> 需求原文：「自动整页切题应该作为主要功能放在中间比较大比较方便操作的位置，
> 先自动整卷切题和答案，然后手动调整框选大小和题目是否正确，并决定是否保存到题库。」

**先复现**：按 §13.1 写 `tests/test_whole_paper_workspace.py` 11 项失败用例，
初跑 `4 failed, 7 passed`——整卷仍藏在右栏 `st.expander("整卷自动切题…",
expanded=False)`、没有「自动整卷切题」主标题、落库按钮写的是「按预览建题」、
没有「单页手工整理」进阶折叠区。真实 S0001（41 页物理卷）确认服务层结论不变：
分界 p15、28 题、28 题全有答案、8 条提示归并成 1 类。

**改动**
- `app/modules/page_editor/page.py`
  - 三栏比例 `[1.8, 3.0, 2.0]` → `[1.4, 4.8, 2.0]`，中间栏约占 59%；
    右栏收敛成共用的「题目属性」，左栏仍是缩略图导航。
  - 新增 `_single_page_flow(source, page, current_id, draft, zoom)`：把原来散在
    中栏（预览 / 框选 / 待建区域）和右栏（查重预检 / 五种建题按钮 / 追加补图）
    的整套单页能力收进一个默认折叠的「单页手工整理（进阶）」expander，
    按钮 label / key 一个没改，历史 AppTest 冒烟用例全部照常命中。
  - `render()` 先在右栏拿 `draft`（`st.columns` 列容器可按任意顺序写入），
    `draft is None` 时中栏只出提示并提前 return；再在加宽的中栏渲染
    `whole.render_panel(source, draft, zoom=zoom)` 默认铺开。
- `app/modules/page_editor/whole.py`
  - 去掉最外层折叠面板，改三段式主工作区：`### 自动整卷切题` +
    ① 分析整份资料 / ② 逐题核对与调整 / ③ 决定保存到题库。
  - 落库按钮改 `保存到题库（N 道）`（`key="wp_build"` 不变），并在按钮下写明
    「只有点这个按钮才会写进题库」；`groups` 与 `answer_groups` 仍一起按
    `kept` 下标过滤，跳过中间某题不会让答案挂错。
  - `render_panel(source, draft, zoom=1.0)` / `_question_browser(..., zoom)` /
    `_rect_editor(..., zoom)`：整页拖框预览 dpi 跟随工具栏缩放滑块，
    只影响清晰度，不改 PDF point 坐标。
  - 已有 `apply_rects()` 写回拖框结果：只替换当前页的区域、跨页另一半与答案组
    原样保留；组件首帧 / AppTest 的 `{"rects": [], "seq": 0}` 一律拒绝，
    不会把候选框清空、题目凭空消失。
- `tests/test_whole_paper.py`：`_build_buttons()` 定位器改为按「保存到题库」找按钮。
- `tests/test_whole_paper_workspace.py`（12 项）：主位布局、进阶折叠区、
  拖框入口、空回传防护、`apply_rects` 只改当前页 / 可增删区域 / 支持答案区、
  保存按钮文案、分析不写库、跳过不保存、调框后落库的是新坐标。

**验证**：三组整卷用例 `38 passed`，界面冒烟 `44 passed`；全量
**357 → 369 passed, 6 warnings**；真实 S0001 AppTest 首帧 2.7s、点分析 1.4s、
无异常、28 个逐题跳过勾选、按钮显示「保存到题库（28 道）」；
`py_compile OK`、`browser_patch.py --check` 已打补丁；真实库迁移仍 `[1..6]`、
`integrity_check: ok`、外键异常 0 处。**本轮无新增迁移 / 无表结构变化。**

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`；重启 `start.bat` 后
中间栏主工作区生效。

### 补记 12：2026-11-08 多题双列批量核对与版面收窄（V1.6 续 3）

> 需求原文：「页面调整现有左右两边的内容，包括导航栏，可以缩小一点。目的是一次性
> 调整的题目可以多一些，左边是题目123456之类，可以滚动浏览，以此类推，右边是答案
> 123456之类，可以滚动浏览，以此类推，两边对齐，同时出现。自动切分完题目，
> 然后一题一题再去确认太慢，尽可能多的一次性手工调整自动切分的结果比较好。」

**先复现**：按 §13.1 新建 `tests/test_whole_paper_grid.py` 11 项失败用例，
初跑 `9 failed, 2 passed`——分析完仍要「查看第几题」一题一屏、没有双列表头、
没有 `build_grid_rows()` / `apply_edit_ends()`、没有行内粗调按钮、没有
`layout_css()` 与 `page.COL_RATIOS`。

**改动**
- `app/modules/common.py`：新增 `SIDEBAR_WIDTH_PX = 190`、
  `CONTENT_MAX_WIDTH_PX = 2200` 与 `layout_css()`；侧边导航、列内边距、
  正文上限集中到一处，不再在 `app/main.py` 里写死 CSS 字面量。
- `app/main.py`：内联 `<style>` 改为 `st.markdown(layout_css(), …)`。
- `app/modules/page_editor/page.py`：新增 `COL_RATIOS = (1.0, 6.4, 1.4)`
  （中栏比左右两栏之和还宽），`st.columns(list(COL_RATIOS))` 使用；
  缩略图宽度 110 → 84 px，避免左栏吃掉中间宽度。
- `app/modules/page_editor/whole.py`：
  - 新增 `GRID_HEIGHT_PX` / `GRID_MAX_ROWS` / `GRID_DPI` / `QUICK_ACTIONS`；
    新增纯函数 `build_grid_rows(plan)`（一行一题、题目 / 答案同下标）与
    `apply_edit_ends(plan, index, action, …)`（只动首块 y0 / 末块 y1，
    跨页题中间区域不变，复用 `apply_edit()` 的 clamp）。
  - 新增 `_grid(source, plan, signature, page_map, zoom)`：**一个**
    `st.container(height=620)` 里逐行 `st.columns(2)` 左题图右答案图，
    滚动一次两侧同步、题号不错行；每行就地「跳过第 N 题」勾选 +
    4 个 ±10pt 粗调按钮，`on_click=_on_grid_edit_click` 在重跑前改 plan，
    不换 token，勾过的跳过不丢。跳过集合由网格返回给第 ③ 步，取消原来
    另渲染一份「逐题清单 / 跳过」的同 key 冲突隐患。
  - `_question_browser()` 降级为可选折叠区「精细调整某一题」，按钮文案改
    「上沿 / 下沿」，与网格的「上边 / 下边」区分。
  - `_group_image(..., dpi=…)` 走新的 `_crop_cached()`（`lru_cache(512)`，
    key 含 `_source_stamp()` 文件指纹 + 页 + 坐标 + dpi）。真实 41 页 /
    28 题资料实测：单次点击重跑 **4.3s → 1.5s**，未改动题图不再重开 PDF。
- `tests/test_whole_paper_grid.py`（15 项）：多题同屏、双列表头、纯函数对齐、
  行内粗调即时生效、跳过仍控制保存、批量调整互不干扰、勾选不丢、
  缓存命中、侧边导航与三栏比例收窄。
- `tests/test_whole_paper_followup.py`：4 项界面回归的按钮定位器由
  「下边界」改为「下沿」，与新网格文案分离，断言意图不变。

**验证**：整卷四组 `50 passed` → 补测后网格 `15 passed`；全量
**369 → 384 passed, 6 warnings in 166.63s**；真实 S0001（41 页物理卷）
AppTest：首帧 2.84s、点分析 + 出网格 5.36s、重跑 1.49s、单次粗调 1.56s，
`exceptions: []`；表头「题目（28 道）/ 答案（28 道）」、28 个跳过勾选、
112 个行内粗调按钮、82 张图、按钮「保存到题库（28 道）」。
真实库迁移仍 `[1..6]`、`integrity_check: ok`、外键异常 0 处。
**本轮无新增迁移 / 无表结构变化。**

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`；重启 `start.bat`
后新版面与多题双列工作区生效。

---

### 补记 13：2026-11-09 ~ 11-10 PDF 题目与答案双栏编辑校对工作台（规格 V1.1 阶段 0–5）

> 来源：用户提供的 `PDF_QUESTION_ANSWER_EDITOR_SPEC.md` V1.1，明确要求「先读规格、确认后再开发」。
> 阶段 0 只做只读代码审查、出报告后等用户裁决；阶段 1→5 连续做完，每阶段先写失败测试
> 再实现、跑测试，最后统一回归一次。

**阶段 0（只读审查，2026-11-09）**：核对 `app/main.py` / `navigation.py` / `common.py` /
`page_editor/page.py` / `whole.py` / `crop_selector/index.html` / `whole_paper_service.py` /
`question_service.py` / `crop_service.py` / 迁移 001–006 / `docs/DATABASE.md`；只读真实库
（当时 26 张表、迁移 `[1..6]`、`integrity_check: ok`、外键 0 异常）。
发现规格与本系统 6 处冲突，用户裁决：**同步滚动**（不按 §5.3 做独立滚动）、
**允许压窄侧栏**、**草稿持久化新增 007 迁移**、**匹配关系只在候选计划内改配对**
（不建独立 Match 表）；另按 §7.3 不把多页拼成长图，改为按页独立画布、坐标原样按 `page_id` 存。

**阶段 1：状态栏 / 工具栏 / 匹配列表（15 项测试）**
- `app/modules/common.py`：`SIDEBAR_WIDTH_PX = 160`、`CONTENT_MAX_WIDTH_PX = 0`（正文占满）；
  只改 CSS 宽度，导航菜单 / 图标 / 层级 / 点击行为 / 展开收起一律不动（§2 最高优先级）。
- `app/modules/page_editor/page.py`：`COL_RATIOS = (0.7, 7.6, 0.9)`，缩略图 84 → 64 px。
- `whole.py`：新增 `WORKBENCH_MODES` / `MATCH_FILTERS` / `FOCUS_KEY` / `ZOOM_PRESETS` /
  `plan_status_counts()` / `_status_bar()` / `_toolbar()` / `_match_panel()` / `_on_locate()`。
- 全量 `384 → 399 passed`。

**阶段 2/3：一页多框双栏画布（26 项测试）**
- 用户明确「我要在一个 PDF 页面上同时出现几个框，不是分成题目一区域、题目二区域」，
  否掉了「一行一题裁图 + ±10pt 边界按钮」的旧网格。
- 新增 `app/modules/page_editor/canvas.py`：`CANVAS_BATCH_SIZE = 8`（一批 6–8 题，
  同时只跑 2 个组件）、`CANVAS_HEIGHT_PX = 680`、`CANVAS_DPI = 88`；
  `owner_ids()` 用候选计划下标作内部 ID（与显示题号解耦）、`page_buckets()` 按页反聚合、
  `apply_page_rects()` 批量写回一页全部框且删题框时镜像清答案同 owner、
  `locate()` 双向定位、`push_history()/undo()/redo()` 以完整编辑操作为单位。
- `app/components/__init__.py` 组件协议扩为 `rects / types / seq / owners / selected_owner`；
  `crop_selector/index.html` 加 `owners` / `labels` / `readonly` / `highlight_owner` /
  `selected_owner`，只读点击不递增 `seq`，删除 / 清空 / 撤销同步 owners 与标签。
- `whole.py::_grid()` 改为委托 `canvas.render_canvas()`，保留函数名作兼容入口；
  `QUICK_ACTIONS` 与 ±10pt 行内按钮从默认界面移除。
- 全量 `399 → 425 passed`。

**阶段 4：人工配对与识别修正（22 项测试）**
- 新增 `app/modules/page_editor/matching.py`：`plan["matches"][i]` 用 `None`（自动同号）/
  `int`（人工指定答案组下标）/ `MATCH_CLEARED = -1`（解除匹配）表达配对，**不建独立表**。
- `unmatched_answers()` 给「未匹配答案」筛选真实数据；`resolve_answer_groups(plan, kept)`
  是保存链路取答案的**唯一出口**，跳过中间题时答案不错位。
- `split_question()` / `merge_questions()` / `move_region()` 处理识别错误与区域归属，
  拆分 / 合并后显式配对下标自动平移。
- `whole.py` 接 `_match_panel()` 重新匹配下拉 / 解除匹配、`_correction_panel()` 拆分合并，
  `plan_status_counts()` 计入未匹配答案。

**阶段 5：草稿自动保存与恢复（23 项测试 + 迁移 007）**
- 新增 `app/database/migrations/007_editor_draft.sql`：`editor_drafts`（`source_id` PK
  FK→`sources` ON DELETE CASCADE / `plan_json` / `schema_ver` / `revision` / `updated_at`），
  一份资料一行 UPSERT，**草稿是编辑中间态不是题库数据**。
- 新增 `app/repositories/editor_draft_repo.py`、`app/services/draft_service.py`：
  `sanitize()` 白名单排除 `_undo` / `_redo` / `saved_at`，`fingerprint()` 内容指纹、
  `SAVE_DEBOUNCE_SECONDS = 2.0`、`force=True` 给「保存草稿」按钮；
  `load_plan()` 对坏 JSON / 版本不符 / 结构不全一律返回 None。坐标按 PDF point 用标准
  float 存，不做像素换算或取整。
- `whole.py::render_panel()` 首帧恢复草稿、状态栏显示自动保存状态；
  `plan["manual_edits"]` 保护人工修改，重新识别必须先勾「覆盖人工修改并重新识别」；
  点「保存到题库」成功后 `draft_service.clear_plan()` 清草稿。
- **不冒充后台定时**：Streamlit 没有浏览器定时器，最后一次改动由下一次交互重跑或
  「保存草稿」按钮兜底写入，界面如实说明。
- 全量 `425 → 470 passed`。

**新增文件**：`app/modules/page_editor/canvas.py`、`matching.py`、
`app/repositories/editor_draft_repo.py`、`app/services/draft_service.py`、
`app/database/migrations/007_editor_draft.sql`、`tests/test_editor_workbench.py`(15)、
`tests/test_editor_canvas.py`(26)、`tests/test_editor_matching.py`(22)、
`tests/test_editor_draft.py`(23)。

**修改文件**：`app/modules/common.py`、`app/modules/page_editor/page.py`、
`app/modules/page_editor/whole.py`、`app/components/__init__.py`、
`app/components/crop_selector/index.html`、`tests/test_whole_paper_grid.py`、
`tests/test_whole_paper_followup.py` 等。

**验证**：全量连续两次 `470 passed, 6 warnings`（250.24s / 244.16s）；
`compileall -q app tests` OK；`browser_patch.py --check` 已打补丁；
`backup_cli.py --check` 完整性 ok / 外键 0 处 / 缺失文件 0 个。
真实库只读盘点后执行 `apply_pending()` 补跑 007，迁移 `[1..6] → [1..7]`、
`editor_drafts` 已建、完整性 ok、外键 0 异常。
真实 S0001（41 页物理卷）在**临时数据副本**里跑 AppTest：首帧 4.41s、
点分析 3.57s、题目区 14 页 / 答案区 27 页 / 共 28 题 / 分界 p15、
按钮「保存到题库（28 道）」、画布 26 张整页图 / 28 个跳过勾选 / 115 个按钮、
草稿表 1 行（13,139 字节）、题库 `questions` 仍为 0、人工解除配对后内容指纹变化，
全程无异常；副本跑完即删，真实数据未动。

**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`；重启 `start.bat` 后新工作台生效。
规格阶段 6 的浏览器真机拖拽 / 双色框 / 跨栏高亮仍需用户在 Chrome 109 上人工确认，
自动化测试覆盖不到（组件测试的历史技术债）。

---

### 补记 15：2026-11-11 整卷切题取消检查模式 + 答案整理批量确认

> 来源：用户 2026-11-10 三条反馈：
> ①「自动整卷切题页面，不需要检查模式」；
> ②「答案整理页面中，增加批量确认功能」；
> ③「待配队列列宽太大，要缩小40%，已经确认的，要放到队列的最下面，
>    省的一题题的翻下去查找」。
> 按 §13.1「先复现再改」一次做完，未逐条停下等验收。

**功能一 · 取消检查模式**：规格 V1.1 §6.4 曾要求默认只读防误拖，但用户明确
「自动框选出来的结果需要手动审核修改，应该通过鼠标调整框选」——一进页面
只读、先切一次模式才能拖动正是效率瓶颈。本次彻底删除模式切换：
`whole.WORKBENCH_MODES` / `wp_workbench_mode` / `canvas.READONLY_IN_CHECK_MODE`
全部移除，`_toolbar()` 少一个 radio、`render_canvas()` 去掉 `mode` 参数，
主画布恒传 `readonly=False`，分析完直接可拖 / 缩 / 增 / 删框。
`crop_selector` 的 `readonly` 协议保留给其它调用方，只读点击仍不递增 `seq`；
界面与组件里的「检查模式 / 编辑模式」文案一并清成中性「只读档」。
`app/main.py` / `navigation.py` / `common.py` / `page_editor/page.py` 仍未动。

**功能二 · 答案整理批量确认**：新增 `answer_service.confirm_many(question_ids, items)`，
去重、跳过不存在的题 / **尚未配答案的题** / 本来已确认的题，跳过原因写进
`data["skipped"]` 并如实提示；逐题复用 `set_status()` 保留审核日志，任一失败立即返回。
界面在「逐题整理」页加「全选未确认」「清空选择」「批量确认选中（N 道）」，
勾选通过 `SELECT_MARKER_KEY` 在下一轮渲染前同步，避免 widget 已实例化后写 key。

**功能三 · 队列列宽与已确认沉底**：`QUEUE_COL_RATIO = 0.66`（原 `1.1` × 0.6，
正好缩 40%），右栏 `EDIT_COL_RATIO = 3.0` 不变；`order_queue(items)` 稳定分区——
未确认的题保持原试卷顺序在前、已确认的题保持原相对顺序在后，界面在分界处
显示「—— 以下为已确认 ——」，已确认的题不再给勾选框。只有
`review_status == "confirmed"` 算已确认，「有疑问 / 待核对 / 无答案」仍留在前面。

**数据结构与迁移**：零新表、零迁移。批量确认只更新现有
`question_answers.review_status`（`REVIEW_STATUSES` 里的合法值），队列排序是
内存里的稳定分区，不改任何表结构；真实库仍 v7。

**新增 / 修改文件**：
- 新增 `tests/test_no_check_mode.py`（7 项）、`tests/test_answer_batch_confirm.py`（16 项）。
- 修改 `app/modules/page_editor/whole.py`（工具栏 / 画布调用 / 文案）、
  `app/modules/page_editor/canvas.py`（签名与恒可编辑）、
  `app/components/crop_selector/index.html`、`app/components/__init__.py`（只读档文案）、
  `app/services/answer_service.py`（`order_queue()` / `confirm_many()`）、
  `app/modules/answer_editor/page.py`（队列 / 批量条 / 列宽）、
  `tests/test_editor_workbench.py` / `tests/test_editor_canvas.py`（4 处旧「检查模式」
  断言改成新口径，保留覆盖而不是删测试）。

**验证**：全量 `515 → 538 passed, 6 warnings`；针对性
`test_no_check_mode + test_answer_batch_confirm + test_editor_workbench +
test_editor_canvas` → `64 passed in 61.65s`；`compileall -q app tests` OK；
`browser_patch.py --check` 已打补丁；`backup_cli.py --check` 完整性 ok /
外键 0 / 缺失文件 0。真实库只读复核：27 张表、迁移 `[1..7]`、
`integrity_check: ok`、外键 0 异常、`sources 1 / source_pages 27 / questions 26 /
question_answers 26 / editor_drafts 0`。真实 `S0001`（26 题）在**临时数据副本**
跑 AppTest：26 题中 22 道已确认，队列分界位置 4、分区正确、未确认保持原试卷顺序；
批量确认 / 全选 / 清空 / 沉底分隔齐全；页面整理页无「模式」单选、分析入口在；
两页 0 异常，副本跑完即删，真实库全程只读。

**已知问题**：浏览器里拖框、八向缩放与独立滚动手感仍需 Chrome 109 真机人工验收，
自动化测试覆盖不到（沿用已知问题 #13）。`APP_VERSION` 保持 `1.4.3`，未单独发版。

---

### 补记 16：2026-11-11 资料导入页新增 PDF 合并

> 来源：用户问「如果同一份试卷的答案和题目是两个文件，该如何导入？」，
> 核对后确认系统原生支持两份独立资料，但**路径 B（先合并成一个 PDF 再整卷
> 自动切题）需要外部工具**；用户随后明确「在资料导入页面，增加一个 pdf 合并
> 功能，可以将导入的 PDF 文件合并为一个文件」。按 §13.1 先写失败测试复现缺口
> （`tests/test_pdf_merge.py` 初跑 `29 failed, 1 passed`），再实现，一次做完。

**为什么需要它**：`whole_paper_service.analyze_source(source_id)` 只分析一份资料，
题目册与答案册分成两个文件时，必须先合成一份，才能靠「参考答案与试题解析」
标题或题号序列重启分界（题目在前、答案在后）。

**功能**（资料导入页新增第 5 个标签「合并 PDF」）
- 两个来源可混用：本机多选上传 PDF，或勾选**已导入的 PDF 资料**；
  已选资料在前、本机上传在后，默认顺序可用 ↑ / ↓ 调整。
- 「生成合并文件」只出预览：分段表（来源 / 页数 / 起止页）、总页数、
  下载合并后的 PDF；确认无误再点「导入到资料库」，成功后自动设为
  「页面整理」的当前资料。
- 合并结果给每份来源写一个一级书签，指向它在合并卷里的起始页，
  人工翻页核对时可直接跳转。
- 顺序 / 文件一变，旧预览立即作废，不会拿旧 bytes 去导入。

**服务层**（新增 `app/services/pdf_merge_service.py`，零新表、零迁移）
- `merge_pdf_bytes()`：纯内存，PyMuPDF `insert_pdf()` 整页搬运，
  页面尺寸 / 旋转 / 自带文字层原样保留；返回 `pdf_bytes` / `filename` /
  `page_count` / `segments`。不落盘、不写库、**不改原始字节**。
- `collect_source_items()` / `describe_items()` / `item_signature()` /
  `move_item()`：读资料库文件、只读体检、内容指纹、顺序调整纯函数。
- `merge_and_import()`：本模块唯一写库出口，合并成功后调用
  `import_service.import_pdf()`，**不绕开原来的导入链路**。
- 挡住空文件 / 非 .pdf / 损坏 / 加密 / 无页 / 超 800 页 / 超 300 MB，
  合并后重新打开校验页数；失败不留临时文件、不留半条资料。

**修改文件**：`app/modules/import_manager/page.py`（新增合并标签与
`_render_merge_tab()` / `_on_merge_move()`）、`tests/test_app_smoke.py`
（导入页 tab 数 4 → 5）、新增 `tests/test_pdf_merge.py`（30 项）。

**验证**：全量 `538 → 568 passed, 6 warnings in 245.49s`；针对性
`test_pdf_merge + test_app_smoke` → `74 passed in 42.65s`；
`compileall -q app tests OK`、`browser_patch.py --check` 已打补丁、
`backup_cli.py --check` 完整性 ok / 外键 0 / 缺失文件 0。
真实卷端到端（临时 `QB_DATA_DIR`，只读真实 PDF）：把 27 页鼓楼数学卷拆成
「题目册 9 页 + 答案册 18 页」→ 合并 27 页、书签在 p1 / p10 → 导入 27 页 →
`analyze_source()` 仍判 `split_page=10`（按「参考答案与试题解析」标题），
识别 26 道题 / 对齐 26 道答案 / 7 条提示归并 2 类；副本跑完即删，真实库未动。

**已知问题**：合并页的上传、↑ / ↓ 调序、下载与导入手感只在 AppTest 里验证，
仍需 Chrome 109 真机人工确认（沿用已知问题 #13 / #14）。
`APP_VERSION` 保持 `1.4.3`，未单独发版。

---

### 补记 17：2026-11-11 整卷双栏画布补齐完整页数 + 差异化默认页

> 来源：用户导入合并后的 PDF 并自动切题后反馈「答案页的浏览框里看不到完整的页
> （前几页看不到），题目页里看不到完整的页（后几页看不到），要求左右两栏里都能
> 看到完整的 pdf 页数，但是左边题目栏默认看到的页面是从头开始，右边答案栏默认
> 看到的页面是从答案开始的页面」。按 §13.1 先写失败测试复现缺口
> （`tests/test_canvas_full_pages.py` 初跑 `21 failed, 1 passed`），再实现。

**根因**：`canvas.page_buckets()` 只把「有框的区域」反聚合成页桶，主画布又直接拿它
生成 `page_batches()`。题目侧因此只有题目区那几页（看不到答案区的后几页），
答案侧只有答案区那几页（看不到题目区的前几页）。`page_map` 本身是
`page_repo.list_pages()` 返回的**完整页表**，只是没被用来做页骨架。

**改动**（只动 `app/modules/page_editor/canvas.py`，零新表、零迁移）
- 新增 `full_page_buckets(buckets, page_map)`：以完整页表为骨架，每页生成一个画布
  桶；有框页原样保留 `rects` / `owners` / `labels`，无框页给空数组 —— 仍是整页
  PDF 图 + 可拖新框的画布，不是空白占位。页表之外的孤儿桶保留在末尾，按
  (页码, page_id) 升序且每页恰好一项。
- 新增 `answer_start_page(plan, page_map)`：优先读候选计划已有的 `split_page`，
  老草稿没有该字段时退回第一个答案区域所在页；越界 / 无答案返回 None。
- 新增 `default_page_choice(side, pages, start_page_number)`：左栏取第 1 页、
  右栏取答案区首页；只在 widget key 缺失或值已不在选项里时写，用户手选的页码
  与「全部页面」不会被覆盖。
- `render_canvas()` 两栏改用补齐后的页桶；`_side_controls()` 增加 `default_choice`。
  定位联动现在也能跳到「这一侧原本没有框」的页。默认从「全部页面」改为具体页，
  每侧只渲染 1 个框选组件（原 27 页卷是 27 个），首屏明显变轻。

**验证**：新增 `tests/test_canvas_full_pages.py` 22 项（纯函数 14 + AppTest 8）；
针对性 9 文件 `169 passed in 108.29s`；全量 `568 → 590 passed, 6 warnings in 311.06s`；
`compileall -q app tests OK`、`browser_patch.py --check` 已打补丁。
真实 `S0001`（鼓楼区 27 页数学卷）**临时数据副本** AppTest：左右下拉各 28 项
（全部页面 + 27 页），左默认「第 1 页（5 个框）」/ 右默认「第 10 页（3 个框）」，
左翻到第 27 页、右翻到第 1 页都能出整页画布且互不串扰，`exceptions` 空，副本跑完即删。

**已知问题**：双栏默认页、无框页拖新框、「全部页面」滚动手感只在 AppTest / 临时
副本里验证过，仍需 Chrome 109 真机人工确认（沿用已知问题 #13 / #14 / #15）。
另：本轮只读复核发现的「缺失文件 3 个」**已于 13:27 按用户确认闭环**：`S0002`–
`S0004` 是导入失败后归档的残留（`status='archived'`、无页面记录、无题目引用、
原始 PDF 已不在磁盘）。流程为「只读盘点 → 手动备份 `questionbank_manual_20261111_132705.zip`
（196 条目、内含数据库 `integrity_check: ok`、含这 3 条记录）→ 项目根目录异地副本 →
事务内 `DELETE FROM sources` + 级联 2 条 `editor_drafts` → 写审计日志」。删除后
`backup_cli.py --check` 缺失文件 **0**、`integrity_check: ok`、外键 0 异常，
`sources 3 / questions 26` 不变；临时副本 AppTest 三个页面 0 异常、资料列表不再出现这三条。
发号器 `source=6` 不回退，下一个编号仍是 `S0007`。`APP_VERSION` 保持 `1.4.3`，未单独发版。

---

### 补记 18：2026-11-13 学生版 / 教师版配套 PDF 智能识别与导入

> 来源：用户 2026-11-13 给出的《学生版与教师版 PDF 智能识别及配套导入功能开发说明》，
> 并指定用已导入的两份真实 PDF 测试。按 §13.1 先写失败测试复现缺口：
> `tests/test_pair_import_core.py` + `tests/test_pair_import_real.py` 初跑
> `41 failed, 2 passed, 11 errors`，确认整套包、界面标签与适配层都不存在。
> 开发前按规格 §12 先做备份 `questionbank_manual_20261113_094850.zip`（195 文件 / 25 MB）。

**目标与边界**：识别「学生版（题目）+ 教师版（标准答案 / 详细解析）」两份配套 PDF，
按通用结构规则切题、按「模块标题正文 + 题号」匹配答案，预览确认后导入现有题库。
最高优先级是保护现有系统：`navigation.PAGES` / 10 个页面 / 原有 5 个导入标签 /
三栏布局 / 全局 CSS / 25 张业务表 / v7 迁移**一行未动**；普通单份 PDF 仍走
`import_service.import_pdf()`，新解析失败可一键退回。零新表、零迁移。

**新增文件**
- 解析包 `app/services/pair_import/`：`probe.py`（PyMuPDF 原生文字层 + 动态版面参数）、
  `structure.py`（`【模块N】` 标题、题号 / 小问 / 跨页区域、标准答案与详细解析分离）、
  `roles.py`（答案标记密度为主证据、文件名为辅，`ambiguous` 允许人工互换）、
  `knowledge.py`（动态候选知识点：名称 / 来源文件 / 识别依据 / 相似建议）、
  `matching.py`（精确键 + 同题号相似度兜底，输出置信度与待检查原因）、
  `service.py`（`analyze_pair()` 纯内存编排、计划签名、JSON round-trip）、
  `adapter.py`（**唯一写库出口** `import_plan()`）。
- 界面 `app/modules/import_manager/pair.py`（第 6 个标签「配套导入」：文件角色与依据、
  结构 / 匹配预览表、待检查人工指定答案、知识点候选、确认导入、退回原有导入）。
- 测试 `tests/test_pair_import_core.py`（32 项，全部为**结构模拟**，文件头明确标注
  不冒充真实 PDF）、`tests/test_pair_import_real.py`（22 项，真实样本 / 界面 / 适配 /
  原功能隔离，样本缺失时 skip）、`tests/test_pair_import_flow.py`（8 项流程级回归，
  含真实样本界面预览 49 行且不写库）。

**修改文件**：`app/modules/import_manager/page.py`（注册第 6 个 tab、页头说明）、
`tests/test_app_smoke.py` 与 `tests/test_pdf_merge.py`（导入页 tab 数 5 → 6）。

**关键决策**
- 匹配**绝不按页码**：真实样本里学生版「【模块五】平面直角坐标系与翻折」在教师版
  写成「【模块六】…」，序号不一致但标题正文相同。`normalize_label()` 去掉序号差异，
  `match_pairs()` 用 `(module_key, number)` 精确命中，模糊兜底只在同题号内比较
  标题 / 正文相似度；多候选 / 无依据一律 `review_required`，答案留空标 `questionable`。
- 答案与解析分段写回 `question_answers`（`【标准答案】` / `【详细解析】`），
  审核状态 `pending` / `questionable`，**不自动确认、不编造答案、不接 AI 推测**。
- 动态知识点候选只展示 + 存 `system_settings` 的 JSON 证据，**不改 `knowledge_points`
  字典、不自动合并、不自动挂题**；`question_knowledge_points` 仍为 0。
- 重复导入靠 `pair-v1:` 计划签名拦住，不覆盖已有题目；`import_plan()` 先校验页数 /
  区域坐标，再走 `import_service.import_pdf()` → `create_batch()` → `save_text()`，
  后处理失败软删除回滚本轮题目。原始 PDF、页码、point 坐标全部保留。
- 文字层不足只提示改走原有导入，**本期不接 OCR**（沿用规格「优先轻量本地处理」）。

**真实样本实测**（两份 PDF 均在 `data/sources/pdf/`，库里是 `S0005` / `S0006`）：
学生版 11 页、教师版 19 页，都有完整原生文字层，题号锚点 x≈56.6 / size≈10.6；
两份各识别 **6 模块 / 49 题 / 49 答案**，题数分布 `[2, 2, 4, 9, 15, 17]`，
模块标题正文全部对齐，角色判定 `student_index=0 / teacher_index=1 / confidence=0.986`。
**临时数据副本**端到端导入冒烟：计划 49 题 / 49 答案 / 6 模块 / 全部匹配 →
导入成功 49 题、49 条答案解析，`SMOKE OK`，副本跑完即删，真实库未动。

**验证**：全量 `590 → 652 passed, 6 warnings in 337.99s`，文档同步后收尾复跑
`652 passed, 6 warnings in 341.60s`（新增 62 项）；
`compileall -q app tests OK`；`browser_patch.py --check` 已打补丁；
`backup_cli.py --check` 完整性 ok / 外键 0 / 缺失文件 0；真实库只读复核迁移
`[1..7]`、`integrity_check: ok`、外键 0 异常，`sources 3 / questions 26` 一行未动。

**已知问题**：「配套导入」的多选上传、角色互换、预览表与确认导入只在 AppTest /
临时副本验证过，仍需 Chrome 109 真机人工确认（沿用已知问题 #13 起的真机验收项）；
本期未接 OCR / AI 推测，纯扫描件只能退回原有导入流程。
**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`；需 `stop.bat` 后重启
`start.bat`（Streamlit 不热重载）才能看到第 6 个标签。

---

### 补记 19：2026-11-13 规则2「人工审核后才能入库」整改（待审核区）

> 来源：`PROJECT_RULES.md` §七 登记的 5 项与长期规则的冲突。按规则1 / 4 / 5：
> 重读总纲 → 只读盘点 → 先备份 → 写失败测试复现 → 分阶段实现 → 每阶段跑测试 →
> 全量回归 → 真实库副本端到端复核；**没有**停下逐阶段等验收（用户已有「不逐版验收」指令）。

**需求边界**：自动识别结果只能进待审核区；每道题必须人工查看原始 PDF、编辑并明确
确认才能入库；未审核 / 未确认绝对不能入库；待审核数据必须持久保存；批量确认必须由
用户明确选择具体题目并主动确认。同时保护原有功能：**不动 `questions.status` 语义、
不改 `list_questions()` 默认值、不改导航外层结构、不改全局样式**。

**关键取舍**：早期设想「让自动识别停留 `pending`、正式入口默认只认 `normal`」不可行——
真实库 26 道生效题的 `status` **全部是 `pending`**（建题服务默认写 pending），改默认值
会让正式题在题目浏览 / 组卷 / 抽题里集体消失，直接违反规则1 / 规则4。最终采用
**独立待审核区**：`questions` 表与所有正式查询一行不改，历史题原样保留。

**交付**：
- 阶段 0：重读规则、只读盘点真实库（v7 / 26 题 / 3 资料）、按规格 §12 备份
  `questionbank_manual_20261113_121032.zip`。
- 阶段 1：`tests/test_review_queue.py`（20 项）+ `tests/test_review_flow.py`（11 项）
  共 31 项失败测试复现 5 项缺口。
- 阶段 2：`app/database/migrations/008_review_queue.sql` 新增
  `review_batches` / `review_files` / `review_items` 三表（原件 PDF 以 BLOB 存库内）、
  `app/repositories/review_repo.py`、`app/utils/ids.py` 增发号器。
- 阶段 3：`app/services/review_service.py`（提交 / 修正 / 驳回 / 丢弃 / 原始页图 /
  **`confirm_selected()` 唯一入库出口**，失败软删除回滚本轮已建题）、
  `app/modules/question_review/page.py` 第 11 个「待审核」页（左原始 PDF 页图 /
  右识别结果并排、题干 / 答案 / 解析 / 知识点候选 / 答案配对可修正、默认一个都不勾）、
  `app/navigation.py` 注册；两条自动识别链路 `page_editor/whole.py` 与
  `import_manager/pair.py` 把「保存到题库 / 确认配套导入」改为「提交待审核（N 道）」，
  **不再直接调 `create_batch()`**。
- 阶段 4：全量回归首次 `680 passed / 3 failed`，3 项失败都是钉死旧基线的保护断言
  （10 个页面 / 迁移只到 v7 / 零新表）；按新事实修订为「旧 10 页一个不少 +
  只多待审核 1 页」「`[1..8]` + 只允许 3 张 `review_*` 表」，保护力度不降反升，
  针对性 `113 passed` 后复跑全量 `683 passed, 6 warnings`。

**验证**：`compileall -q app tests OK`；`browser_patch.py --check` 已打补丁；
`backup_cli.py --check` 完整性 ok / 外键 0 / 缺失文件 0；008 迁移前另做
`questionbank_manual_20261113_124919.zip` 备份，真实库补跑 008 后
30 张物理表 / 67 索引 / 34 外键、`integrity_check: ok`、外键 0 异常，
26 道正式题 / 3 份资料一行未动。真实库**临时副本**端到端冒烟：提交待审核后
`questions` 不变、逐题 `pending`、审核页显示原始 PDF 页图与可修正字段、
未勾选 / 未确认 / 已驳回 / 重复确认均不入库，明确确认后只入库 1 道且人工修正生效，
5 个关键页面 0 异常，历史 26 题完好，`SMOKE OK`，副本跑完即删。

**已知问题**：待审核页的原始 PDF 并排对照、逐题勾选、修正保存、确认入库只在
AppTest 与临时副本验证过，仍需 Chrome 109 真机人工确认（沿用已知问题 #13 起的验收项）；
单批超 120 题时逐题勾选只显示前 120 道，其余需分批。
**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`；需 `stop.bat` → `start.bat`
才能看到第 11 个页面。

---

### 补记 14：2026-11-10 PDF 题目与答案编辑模块 V1.2 改造

> 来源：用户 2026-11-10 直接给出的《PDF 题目与答案编辑模块修改要求（V1.2）》，
> 明确「**直接完成开发，不需要等待用户人工确认**」「不得只提交分析报告」。
> 按 §八 自主执行：阶段一复核 → 阶段二实施方案 → 阶段三三个功能连续落地 → 阶段四整体测试，
> 全程没有逐阶段停下等验收（遵循用户「不逐版验收」的长期指令）。

**需求与裁决**：V1.2 覆盖了规格 V1.1 阶段 0 用户裁决里的「左右同步滚动」，
改为**左右完全独立**滚动 / 翻页 / 缩放 / 页码 / 定位状态，只保留点击时的一次性跨栏定位；
其余三项裁决（侧栏 160px、007 草稿迁移、候选计划内改配对）与「不拼长图」不变。
§2 最高优先级「保留现有应用整体框架」逐条落实：`navigation.PAGES` / 10 个页面 /
`COL_RATIOS` / `SIDEBAR_WIDTH_PX` / `layout_css()` 一行未改。

**功能一 · 左右独立 + 点击联动**（`canvas.py`）
- `INDEPENDENT_SCROLL = True`；新增 `side_state_key()` / `get_side_field()` /
  `set_side_field()`，每侧每类状态一个带侧别 token 的 key（`wp_side_{sig}_{q|a}_{field}`）。
- `page_batches()` / `batch_for_page()` 把某一侧的页桶摊成「一页一批」的页码表；
  `_side_controls()` 给左右各一套「上一页 / 下一页 / 页码下拉 / 缩放滑块」，
  `render_canvas()` 用**两个** `st.container(height=680)` 分别包住左右画布。
- `set_locate_pending()` 只给对侧留一次性 `locate` 标记，`consume_locate_pending()`
  消费即清；浏览器滚动不写 Streamlit 状态，因此不会形成来回触发的同步循环。
  `locate_target()` 按 `matching.match_target()` 查配对，多区域优先主区域
  （可传 `preferred_page_id` 定位关联区域），找不到返回 `None` → 界面明确提示，不跳别题。

**功能二 · 题目对象 / 区域对象分离**（新增 `app/modules/page_editor/regions.py`，全纯函数）
- `items[i]` 是题目对象（唯一显示题号），`groups[i]` / `answer_groups[i]` 是它的多块区域；
  区域新增稳定 `rid`，`ensure_region_ids()` 惰性补齐且幂等，坐标 / 页码一字节不动。
- `region_rows()` 列出题号 / 类型 / 页码 / 区域标识 / 选中态；`select_region()` /
  `update_region()` / `delete_region()` / `add_region()` 都只作用于选中的那一块；
  `delete_question()` 才同步移除 items / groups / answer_groups / matches，界面必须二次确认。
- `MIRROR_DELETE_TO_ANSWER = False`：`apply_page_rects(mirror=True)` 的镜像清答案
  只为兼容旧测试保留，界面不再使用；`display_order()` 只按题号排**显示**下标，不重排数据。

**功能三 / 四 · 新框人工指定题号、答案框继承题号**
- `crop_selector/index.html` 空白处起新框时 `owners.push(null)`；
  `collect_unowned_rects()` 收进 `plan["pending_regions"]`，绝不写回 groups、
  绝不创建题目对象、绝不自动编号。
- `regions.assign_pending()` 是唯一落位出口：题目侧「添加到已有题目」或
  「创建新题目」（手输题号 + `number_exists()` 冲突检查）；答案侧**只能**关联已有题目，
  编号继承 `items[target]["question_no"]`，不创建新题、不要求再填答案编号、不动已有配对。
- `whole.py` 新增 `_region_panel()` 与 `_pending_panel()`，分别挂在画布之后；
  `create_question()` 补齐 items / groups / answer_groups / matches 四条等长数组。

**数据结构 / 迁移**：`rid` / `region_seq` / `pending_seq` / `pending_regions` 都是
`wp_plan` 内的编辑期元数据，`create_batch()` 只取 5 个坐标字段，**零新表、零迁移**，
真实库仍是 v7；但它们属于编辑事实，已加进 `draft_service._PLAN_FIELDS` 白名单，
`load_plan()` 恢复时补 rid，保证保存 → 刷新后区域关系 / 坐标 / 配对 / 待归属框不丢。

**新增文件**：`app/modules/page_editor/regions.py`、`tests/test_editor_v12.py`（50 项）。
**修改文件**：`app/modules/page_editor/canvas.py`、`whole.py`、
`app/components/crop_selector/index.html`、`app/services/draft_service.py`、
`tests/test_editor_draft.py`、`tests/test_app_smoke.py`（定位器兼容）。

**验证**：全量 `470 → 515 passed, 6 warnings in 229.90s`；
针对性 `tests/test_app_smoke.py + test_editor_v12.py + test_editor_draft.py +
test_editor_canvas.py` → `138 passed in 67.14s`；`compileall -q app tests` OK；
`browser_patch.py --check` 已打补丁；`backup_cli.py --check` 完整性 ok / 外键 0 / 缺失文件 0。
真实 `S0001`（鼓楼区八年级数学卷 27 页）在**临时数据副本**上 AppTest 复核：
首帧 7.40s、点分析 0.76s、26 题 / 题目区 9 页 + 答案区 18 页 / 分界 p10 /
75 个区域全部带 `rid`、「保存到题库（26 道）」、26 张整页图 / 26 个跳过勾选 /
左右各一套独立页码与缩放控件；点「题目下一页」答案侧不动，点「答案下一页」题目侧不动；
「定位第 1 题」回显「已自动定位到答案第 1 题（第 10 页），另一侧保持原状态」；
全程 0 异常，副本跑完即删，**真实库未动**（事后只读复核迁移仍 `[1..7]`、
`integrity_check: ok`、外键 0 异常、`questions 0`）。

**已知问题**：组件拖拽 / 双色框 / 独立滚动手感 / 跨栏高亮仍需 Chrome 109 真机人工验收，
自动化测试覆盖不到（沿用组件测试的历史技术债）。
**版本说明**：随 V1.4.3 收口，`APP_VERSION` 保持 `1.4.3`；需 `stop.bat` 后重启 `start.bat`
（Streamlit 不热重载）。

---

## V1.4.2 — 支持局域网访问（2026-11-05）

> 需求：在局域网内另一台 Windows 7 电脑上也能使用本系统。

### 新增
- **`allow_lan.bat`（一键放行防火墙）**
  - 双击运行，自动请求管理员权限（UAC 点「是」即可），不需要手敲命令
  - 添加入站规则：TCP 8501，`remoteip=localsubnet`——只对本地子网开放，不对公网开放
  - 幂等：规则已存在时只提示不重复添加；支持 `allow_lan.bat /remove` 撤销
  - 打印本机局域网地址，省得用户自己去 `ipconfig` 里找
  - 顺带提示 Win7 客户端的浏览器要求
- **`.streamlit/config.toml` 显式声明 `address = "0.0.0.0"`**
  - Streamlit 当前默认就绑所有网卡，但默认值不是契约，写死才不会因为升级而变化
  - 只绑 localhost 是「别的电脑打不开」最常见的原因

### 变更
- `start.bat` 启动横幅增加局域网访问提示（先跑 `allow_lan.bat`，再用本机 IP 访问）
- `README.md` 新增「二·五 局域网访问」整节：两步操作、Win7 浏览器要求、
  打不开时的五步排查、公共 WiFi 下的安全提醒

### 为什么必须做这两件事
Windows 防火墙默认拦截所有入站连接。实测本机已经监听 `0.0.0.0:8501`，
用局域网 IP 在本机 `curl` 也返回 200，但**从别的电脑连会直接被拦掉**——
放行规则缺失时，「本机能开、别人打不开」是必然结果，不是偶发问题。

已确认现存的防火墙规则只放行了 `C:\program files\workbuddyai\...\python.exe`，
项目的 `.venv\Scripts\python.exe` 不在其中，所以必须新增端口规则。

### Win7 客户端注意事项
- **IE 打不开**（本系统是 React 单页应用，IE 不支持）。必须装 Chrome 109 或
  Firefox 115 ESR——这是 Win7 上能装的最后版本。
- 若打开后一片空白，基本是浏览器太旧，换新版再试。
- 以上已写进 README 与 `allow_lan.bat` 的提示文字。

### 验证
```
netstat: 0.0.0.0:8501 LISTENING
curl http://192.168.3.10:8501/_stcore/health  ->  200
netsh 添加规则语法校验：仅报「需要提升权限」，无语法错误
```
> 从另一台机器实际访问需要用户在 Win7 上验证，本机无法模拟。

### 补充：Chrome 91 白屏的定位（实测反馈）

用户在 Win7 上用 Chrome 91 打开，页面**一片纯白**。查了前端 bundle 后定位到根因：

- `static/js/index.*.js` 里有 7 处 **class static initialization block**（`static{...}`），
  这是 ES2022 语法，**Chrome 94 才支持**。
- Chrome 91 解析到它直接抛 `SyntaxError`，**整个模块加载失败**，页面什么都不渲染。
- 语法级不兼容**无法 polyfill**，装插件、清缓存、换网络都没用。

顺带把其他可疑 API 都核了一遍，结论是只有这一条卡版本：

| 特性 | 出现次数 | Chrome 要求 | 影响 |
|---|---|---|---|
| `static{...}` | 7 | 94 | **硬性门槛，低于即白屏** |
| `structuredClone` | 2 | 98 | 已用 `typeof` 守卫 + JSON 兜底，不影响 |
| `Object.hasOwn` | 1 | 93 | 只在组件消息回调里，不在启动路径 |
| `Promise.withResolvers` | 7 | 119 | 已内置 polyfill，不影响 |
| `toSorted` / `groupBy` / `fromAsync` 等 | 0 | — | 未使用 |
| CSS `:has()` / `@container` | 0 | — | 未使用 |

**结论**：最低 Chrome/Edge 94、Firefox 93；Win7 上装 Chrome 109 或 Firefox 115 ESR 即可。
IE 与 Chrome 91 及更早版本无解。

**文档更新**：README 的 Win7 章节改为「最低版本 + 最后可用版本」双列表，
并新增「白屏 vs 连不上」的分流排查表（白屏是浏览器版本问题，连不上才是网络/防火墙）；
`allow_lan.bat` 的提示文字同步更新。


---

## V1.4.1 — 实测发现的问题修复（2026-11-05）

> 起因：用户说「开始测试一下」。做法是造一份带水印的 2 页试卷（4 道选择题 + 答案页），
> 在独立数据目录里跑完整链路：导入 → 洗水印 → 自动切分 → 建题 → 配答案 → 加解法 →
> 组卷 → 出学生版/答案版 → **把 PDF 渲染成 PNG 逐页肉眼检查**。
> 结果：流程全通，但版式上有 5 处问题，其中 2 处是明确的 bug。

### 修复
- **组卷后题目顺序是倒序（严重）**
  - 现象：批量建了 4 道题，组卷出来卷面编号 1、2、3、4，题图里却是 4、3、2、1，完全对不上。
  - 根因：`question_repo.list_questions` 按 `created_at DESC, question_id DESC` 排序（新题在前），
    `_append_with_snapshot` 只按题型排序、组内保持原顺序，于是把「新题在前」直接带进了卷面。
  - 修法：组内按 `question_id` 升序。题号是流水号，升序即录入顺序。
    人工选题传进来的顺序也会被归一化——卷面顺序必须是可预期的，需要调整用上移/下移。
- **自动切分把试卷大标题和考生信息切进第一题**
  - 现象：第一题的题图里带着「Grade 8 Math Unit Test」和「Name: ____ Score: ____」。
  - 根因：第一个题号上方的所有内容都并进第一题（只排除 4% 的页眉带）。
    这条规则本来是为了保住「一、选择题」这类分节标题，但大标题也一并被卷了进去。
  - 修法：按**字号**判断。分节标题与正文同级（0.95–1.25 倍），大标题明显更大，
    考生信息明显更小，两类都不再并进第一题。中文关键字不作判据——测试样本里的中文
    会被 PyMuPDF 写成「·」，靠文字匹配等于只在真实文件上才生效。
    正文基准只统计第一题**以下**的块，避免标题把中位数拉偏。
- **学生版印了难度标注**
  - 现象：每道题号后面跟着「（综合应用）」。
  - 规格 §13.2 列的学生版内容是题目编号 / 文字 / 图片 / 答题空间，没有难度；
    而且难度是备课用的元数据，印在考卷上等于把标签贴给学生看。
- **卷头印的是内部编码**
  - 现象：副标题写「math g8 共 4 题」，直接印了 `subject_id` / `grade_id`。
  - 改为查字典表取中文名：「数学 · 八年级 · 2026-11-05 · 共 4 题」。
- **缺日期**
  - 规格 §13.2 与 §13.5 都要求日期。现在卷头副标题带日期，
    且**每页页眉右侧**也带（`学生版（不含答案） · 2026-11-05`），散页打印后也能认出来。

### 变更
- `paper_pdf_service`：新增 `_paper_meta()`；`_student_flow` 不再印难度；
  `_header_footer` 增加日期；移除已无用的 `DIFFICULTY_TEXT`。
- `layout_service`：`ContentBox` 增加 `size` 字段；新增 `_body_size()`；
  新增常量 `SECTION_SIZE_LOW/HIGH`；重写第一题上方内容的合并规则。

### 新增测试（5 项）
```
test_layout_service.py::test_paper_title_not_merged_into_first_question
test_paper_service.py::test_paper_order_is_ascending_within_type
test_paper_service.py::test_student_pdf_shows_subject_grade_and_date
test_paper_service.py::test_student_pdf_has_no_difficulty_label
test_paper_service.py::test_pdf_header_carries_date
```

### 实测结论（未改动，仅记录）
- 答案版本对比按字符 diff 正确（`C` 保留 + 新增段标绿）。
- 「答案：B」在 PDF 里看着字距偏大，实测宽度 35.6pt = 4 个字符的自然宽度，
  是全角字形的视觉错觉，不是排版问题。
- 界面交互实测（AppTest 真实点击）：编辑区五个 tab、改答案保存、表单内新增解法、
  建卷 → 抽题 → 出卷 → 出现下载按钮，全部通过。
- `st.form` 内控件必须**同一次运行内**设值并提交，分两次 run 会丢输入（测试写法问题，非产品问题）。

### 测试结果
```
248 passed, 220 warnings in 132.37s
```

---

## V1.4.0 — 收尾与全量回归（2026-11-05）

> 起因：用户表示「不逐版验收了，一次性把 1.2、1.3、1.4 全做完」。
> 规格只定义到 V1.3，因此 V1.4 按「收尾」处理：补齐回归缺口、统一文档、验证备份恢复、
> 清理测试债。**不新增功能。**

### 新增
- **备份恢复端到端回归（覆盖 V1.2 / V1.3 新表）**
  - `test_restore_recovers_v12_v13_tables`：建题 → 加解法 → 加步骤 → 组卷 → 备份 →
    删掉这四张表的全部数据 → 恢复 → 断言记录数与卷面快照都回来了
  - `test_restore_keeps_schema_version`：恢复后迁移版本不能倒退，
    否则下次启动会对已存在的列重复 `ALTER`
  - 为什么值得单独测：备份是整库拷贝，理论上新表都在，但恢复流程里有一段
    「关连接 → 覆盖文件 → 重开连接」，出问题不会报错，只会**静默丢数据**

### 修复
- **`test_ids_increase_without_reuse` 断言写死了 P0001 起始**
  - 整个测试会话共用一个临时库，组卷冒烟先发掉了 P0001/P0002，断言必然失败。
  - 改为验证「格式稳定 + 连续递增」，与库的初始状态解耦。
- **`test_paper_builder_editor_has_three_tabs` 拿空试卷断言生成按钮**
  - 空卷的「输出」页只给一句提示、不出生成按钮（空卷本就不该能导出 PDF）。
  - 改为先加一道题再断言；产品行为不变，是测试的前提错了。
- **首页底部进度文案停留在「V1.3 随后交付」**
  - V1.3 早已完成，文案却没跟着改，用户会在首页看到过期信息。
  - 改为「四个版本全部已完成」，并说明下一步方向。

### 变更
- **`_seed_question` 收敛到 `tests/helpers.py`**
  - 备份、组卷、编辑区几个测试都要造题，原来只存在于 `test_app_smoke.py`，
    复制三份迟早会分叉。现在统一为 `helpers.seed_question()`，
    `test_app_smoke.py` 保留同名薄封装，调用点不用改。

### 文档
- **`DEVELOPMENT.md`（新增，项目根）：面向接手模型 / 开发者的开发说明书**
  - 因为后续可能换模型继续开发，把「怎么安全改这个项目」单独写成一份长期文档：
    分层规则、ServiceResult 与事务契约、数据模型三条硬契约、迁移规范、
    界面骨架、Streamlit 五个坑、测试规范（含共享临时库的陷阱）、
    六个常见任务配方、环境坑、调试方法论、16 条不能破坏的约定、交接自检清单
  - 与 `docs/HANDOFF.md` 分工：DEVELOPMENT 讲**长期规则**，HANDOFF 讲**当前状态**
- `README.md`：版本号、六步流程（新增「组卷出题」）、V1.2/V1.3 能力清单、
  测试覆盖 181 → 243 项、已知限制新增 4 条（组卷配比、快照不跟随、缺图提示、无物理删除）
- `docs/DATABASE.md`：补 `question_assets.dhash` 字段与「纯色图不参与比对」的原因；
  补 `practice_paper_items` 快照的**唯一例外**（答案可回退读题库）
- `docs/HANDOFF.md`：整篇按 V1.4 现状重写（版本进度表、基线 243 passed、已知问题、接手第一步）
- `app/config/defaults.py`：版本号 1.1.3 → 1.4.0

### 修改文件
- `tests/helpers.py`：新增 `seed_question()`
- `tests/test_backup.py`：新增 2 项
- `tests/test_ids.py`：改断言方式
- `tests/test_app_smoke.py`：组卷三块断言先加题；`_seed_question` 改为转发
- `docs/DATABASE.md`、`README.md`、`docs/HANDOFF.md`、`CHANGELOG.md`

### 测试结果
```
243 passed, 214 warnings in 130.84s
```
> warning 全部来自第三方：Streamlit 内置图表调 pandas 的 `inplace` 弃用、
> Pillow 的 `Image.getdata` 弃用。不是本项目代码的问题。

---

## V1.3.0 — 组卷与 PDF 输出（2026-11-05）

> 规格 §13：条件组卷、人工选题、学生版/答案版 PDF、历史试卷快照。

### 新增
- **组卷工作区**（导航新增「组卷出题」分组）
  - **条件抽题**：学科 / 年级 / 题型 / 难度 / 知识点 / 关键词，可指定各题型数量
  - 题不够时明确告警并说明缺多少，不静默少出
  - **候选池**：筛选后列出最多 24 题，逐题勾选加入
  - **已选题目**：上移 / 下移 / 移除，按题型自动分组（选择 → 填空 → 判断 → 解答 → 综合）
  - **生成 PDF**：学生版 / 答案版两个按钮，生成后直接给下载按钮
- **试卷快照隔离**
  - 入卷时把题目文本、答案、图片路径拍成快照存进 `practice_paper_items`
  - 之后改题库不影响已生成的卷子——「发出去的卷子不会变」是这套设计的全部意义
  - 需要同步时显式「刷新快照」，默认不自动跟随
- **学生版 PDF**
  - 只印题面，不带答案；按题型预留答题空间（选择/判断 1 行、解答/综合/计算 9 行、其余 6 行）
  - 题图按版心等比缩放，最高不超过版心高度的 62%
  - 页眉带卷名、页脚带页码
- **答案版 PDF**
  - 题目 + 答案 + 解析；答案模式为 `answer_only` 时只出答案
- **中文字体用 ReportLab 内置 `STSong-Light`**
  - 不读系统字体文件，换机器、换 Windows 版本都不会变成方块

### 关键取舍
- **答案快照为空时回退读题库**
  - 常见流程是「先组卷、后配答案」，拍快照那一刻答案往往还是空的，
    严格只用快照会让答案版永远是空的。
  - 答案属于**配套解析**，不属于卷面内容，所以允许回退，并在界面提示
    「其中 N 道题的答案取自题库当前值」。
  - **学生版不受影响**：题面严格只用快照，否则就失去快照的意义了。
- **缺图不静默**
  - 快照里存的是图片路径。原文件被删时，统计实际渲染出的图数 `drawn`，
    为 0 就提示「有 N 道题的图片缺失」。
  - 最初只在「快照里没有图」时提示，漏掉了「快照有路径、文件已删」的情况。

### 新增文件
```
app/repositories/paper_repo.py        试卷与卷面条目（含快照读写）
app/services/paper_service.py         抽题、加题、排序、刷新快照、统计
app/services/paper_pdf_service.py     学生版 / 答案版 PDF
app/modules/paper_builder/page.py     组卷工作区界面
tests/test_paper_service.py           17 项
```

### 修改文件
- `app/navigation.py`：注册「组卷出题」分组
- `tests/test_app_smoke.py`：新增 3 项组卷页冒烟

### 测试结果
```
test_paper_service.py    17 passed
全量                     241 passed
```

---

## V1.2.0 — 题目编辑、多解法与查重（2026-11-05）

> 规格 §11 / §12：题目编辑、知识点关联、难度、搜索筛选、重复提示、多解法、答案版本对比。

### 新增
- **题目编辑区**（题目浏览页点「编辑」进入，五个 tab）
  - **属性**：学科 / 年级 / 题型 / 难度 / 状态 / 主知识点 / 备注
  - **答案**：文字答案、审核状态、修改备注
  - **解法**：一题最多 8 种解法、每种最多 30 步；增删改、上下移动、标记推荐
  - **图片**：查看全部题图、重新出图、删除单个区域
  - **查重**：显示与本题相似的题
- **答案版本对比**
  - 任意两版逐字符比对，新增绿底、删除红底
  - 答案常常只有一个字母（`B` → `C`），按行 diff 会整段替换，看不出改了哪里
  - **版本「恢复」是「拿旧内容再存一次」**，会生成新版本，历史不会被抹掉——
    比直接改数据库安全
- **批量操作**：题目浏览页勾选多题，一次改题型 / 难度 / 状态（上限 500 题）
- **图片查重（dHash 感知哈希）**
  - 64 位指纹存进 `question_assets.dhash`（迁移 003），阈值 0.90
  - 文本相似度阈值 0.86
  - 老数据按需回填，不阻塞列表

### 关键取舍
- **纯色图不参与图片比对**
  - dHash 比的是相邻像素的明暗关系。纯白底、空白区域全图一样亮，每个 bit 都是 0，
    任意两张空白图都会得到同一个指纹，从而被判成「重复题」。
  - 加 `min_contrast=12` 门槛，低于阈值直接返回 `None`，不写库也不比对。
- **编辑区不用 `st.form`**
  - form 内的控件在提交前不写回 session_state，用户改了一半切 tab 再回来，改动会悄悄丢掉。
  - 改成普通控件（key 带 `question_id`）+ 显式「保存修改」按钮，
    切 tab 不丢改动，代价是要多点一次保存。
- **`UNIQUE(solution_id, step_number)` 下的重排**
  - 直接交换第 1 步和第 2 步会在中途撞唯一约束。
  - 两步走：先全部挪到负数占位，再落到 1..N。

### 新增文件
```
app/repositories/solution_repo.py         多解法与步骤
app/services/solution_service.py          解法规则（上限、必填、推荐）
app/services/duplicate_service.py         双线索查重
app/modules/question_browser/editor.py    五 tab 编辑区
app/database/migrations/003_asset_dhash.sql
tests/test_solution_service.py            17 项
tests/test_duplicate_service.py           13 项
```

### 修改文件
- `app/services/answer_service.py`：新增 `compare()` / `restore()`，`save_text()` 加 `change_note`
- `app/services/question_service.py`：新增 `set_question_status()` / `batch_update()`；出图时写 dhash
- `app/utils/images.py`：`dhash()` 加 `min_contrast` 门槛
- `app/modules/question_browser/page.py`：编辑路由 + 批量面板
- `tests/test_migration.py`：迁移版本断言改为动态统计文件数

### 测试结果
```
test_solution_service.py    17 passed
test_duplicate_service.py   13 passed
全量                       221 passed
```

---

## V1.1.3 — 验收问题修复（2026-11-05）

> 起因：V1.1.2 验收时用户报三个问题——翻页按钮和缩略图点了没反应、
> 提示保存成功却找不到题目；另提两条改进——水印处理应排在切题之前、水印列表要能全选。
> 本版只修这些问题，不扩大范围（题目编辑、知识点、组卷仍留 V1.2 / V1.3）。

### 修复
- **翻页按钮与缩略图点击无效（严重）**
  - 现象：点「上一页」「下一页」或左侧缩略图，页码纹丝不动；只有手动输入页码能跳。
  - 根因：页码输入框 `number_input(value=当前页, key="nav_jump")` 在 key 已存在时
    会**忽略 value 参数**（Streamlit 的行为）。于是翻到第 2 页后的下一轮，
    输入框仍返回 1，旧逻辑判定「1 != 2」又把页面跳回第 1 页——每次翻页都被自己拽回来。
  - 修法：翻页只改 `editor_page_id` 并打 `editor_page_dirty` 标记，在输入框渲染**之前**
    把它的值同步过来；输入框本身改用 `on_change` 回调处理跳转，删掉「比较后跳转」的旧逻辑。
  - 为什么不能直接改 `nav_jump`：缩略图在输入框之后渲染，此时 widget 已实例化，
    再改它的 key 会抛 `StreamlitAPIException`，所以必须靠标记延迟到下一轮同步。

### 新增
- **题目浏览页**（导航：题库建设 → 题目浏览）
  - 建完题之后终于有地方看了：题图、题号、题型、难度、状态、来源资料与页码、答案状态
  - 按资料 / 题型 / 状态 / 关键词筛选，每页 12 题
  - 每题可展开看全部题图，并「回到这一页」继续切题、「去配答案」跳转答案整理
  - **只读**。改题型、改难度、知识点、删除都留给 V1.2
  - 新增 `question_repo.asset_map()`：列表页一次查完所有题图，不逐题查库

### 变更
- **导航顺序改为流程顺序**：资料导入 → 水印处理 → 页面整理 → 答案整理 → 题目浏览
  - 水印没洗就切题，切出来的题图带着水印，后面还得重切一遍
- **缩略图栏改为「左图右码」**
  - 页码按钮原先和缩略图左右分栏，按钮内容区只有 35px，「第 12 页」被 CSS 省略成「第…」，
    反而看不出是第几页
  - 现在缩略图固定 110px、按钮只显示页码数字（悬停有「跳到第 N 页」提示），
    一屏仍能看 3 页；缩略图列宽从 1.1 提到 1.8，图片比原来清楚
  - 试过 `width="stretch"`，在嵌套容器里不生效，所以走短标签
- **水印列表加「全选 / 全不选」**
  - 通过 `on_click` 回调批量设置 `wm_sel_*`：回调在脚本重跑前执行，
    此时 checkbox 尚未实例化，改 key 才合法
  - 重新检测时清空旧的勾选状态，避免数量变化后勾选错位到别的候选上
  - 去掉原来「系统不会自动全选」的说明

### 新增文件
```
app/modules/question_browser/__init__.py
app/modules/question_browser/page.py    题目浏览（只读）
```

### 修改文件
- `app/modules/page_editor/page.py`：`_switch_page` / `_on_jump`，翻页改标记同步
- `app/modules/watermark/page.py`：全选 / 全不选，检测后清勾选
- `app/navigation.py`：注册题目浏览页，调整分组顺序
- `app/repositories/question_repo.py`：新增 `asset_map()`
- `app/config/defaults.py`：版本号 1.1.2 → 1.1.3
- `tests/test_app_smoke.py`：新增 7 项（翻页 3、导航顺序 1、题目浏览 2、水印全选 1）

### 测试结果
```
188 passed, 6 warnings in 67.20s
```

| 新增测试 | 覆盖内容 |
|---|---|
| `test_editor_next_page_button_switches_page` | 点下一页真的到第 2 页，且输入框跟着变 |
| `test_editor_thumbnail_click_switches_page` | 点缩略图到第 3 页，不被拽回 |
| `test_editor_page_jump_input_switches_page` | 手动输入页码仍可跳（防回归） |
| `test_navigation_follows_working_order` | 水印排在页面整理之前 |
| `test_question_browser_lists_created_questions` | 建完的题出现在列表，带来源页码 |
| `test_question_browser_filters_by_source` | 按资料筛选，别的资料不出现 |
| `test_watermark_select_all_checks_every_candidate` | 全选 / 全不选生效，按钮数字同步 |

### 已知问题
1. **题目浏览只读** —— 改题型/难度/知识点、删除、合并题目都还没做，V1.2 处理。
2. **列表按创建时间倒序** —— 还没有按来源页顺序浏览的视图，切完一整套卷子后
   想按页码顺序核对，暂时只能靠筛选资料 + 翻页。
3. **水印全选不区分置信度** —— 候选里有低分项，全选后建议先看预览再处理。

---

## V1.1.2 — 答案采集与关联（2026-11-04）

> 起因：用户提问「有些试卷答案和题目在一起，有些答案单独一份，这两种情况怎么处理」。
> 用户确认按「先做采集与关联」的范围开发。
> 多解法编辑、答案审核流转、答案版本对比界面仍留给 V1.2。

### 核心结论
两种情况在**数据层是同一种东西**：答案图片 = 「某份资料的某一页 + 一个矩形」，
`answer_assets.source_page_id` 与题目所在页**互不约束**。
所以代码只有一套，区别仅是用户在界面上把哪份资料当作答案来源。

### 新增
- **题目框 / 答案框双类型**（页面整理）
  - 框选组件内置「框题目」「框答案」切换，两种框用蓝/橙两色区分
  - 选区列表可逐条「改为答案 / 改为题目」，不必重画
  - 组件不可用时的「手动输入坐标」同样可选类型
- **整页保存排除答案区**
  - 答案与题目同页时，把答案框标出来后整页出图会**把答案区涂白**
  - 这修掉一个真实风险：此前「整页保存为题目」会把答案一起存进题目图，
    将来生成学生版 PDF 会把答案印给学生
  - 重新出图（`regenerate_asset`）会按库里登记的答案区**再抹一次**，
    不会因为重渲染把答案放回去
- **建题时顺带存答案**
  - 「用本页选区建一道题」：题目框出题图，答案框逐张挂成答案图
  - 「每个选区各建一道题」：答案框按**纵向位置**配给正上方最近的题目，
    配对关系在界面上先列出来，配错可以拖框调整
  - 批量建题时题目图与答案图**在同一个事务里**写库，失败整体回滚、删干净已出的图
- **答案整理工作区**（新页面，导航：题库建设 → 答案整理）
  - 逐题整理：左侧待配队列（按试卷顺序），右侧题目预览 + 文字答案 + 答案图
  - 答案来源可切换为**另一份资料**（答案单独一份 PDF 的场景）
  - 答案册批量导入：粘贴 `1-5 BCADB` / `1.B 2.C` / `1、A` 等写法，
    解析后先出预览表（题号 / 题目编号 / 原答案 / 新答案 / 是否写入），确认后才写库
  - 总览：题目总数、已配答案、缺答案、已确认，逐题状态表
- **答案审核状态**：无答案 / 待核对 / 已确认 / 有疑问
- **答案版本**：内容变化才写新版本，历史可查（`answer_versions`）
- **数据库迁移 002**：给 `answer_assets` 补齐 `x0/y0/x1/y1/page_width_pt/page_height_pt/rotation/render_dpi`

### 新增文件
```
app/database/migrations/002_answer_asset_rect.sql   answer_assets 几何字段
app/repositories/answer_repo.py                    答案 / 版本 / 答案图读写
app/services/answer_service.py                     采集、关联、批量填、位置配对
app/services/answer_parser.py                      答案册文本解析（纯正则）
app/modules/answer_editor/page.py                  答案整理工作区
app/modules/answer_editor/__init__.py
tests/test_answer_parser.py                        解析（20 项）
tests/test_answer_service.py                       采集与关联（24 项）
```

### 修改文件
- `app/components/crop_selector/index.html`：选区带类型、双色渲染、模式切换、类型随撤销回退
- `app/components/__init__.py`：`crop_selector()` 增加 `rect_types` 入参与 `types` 出参
- `app/services/crop_service.py`：`save_crop` / `save_fullpage` 支持指定输出目录与 `exclude_rects`
- `app/services/question_service.py`：`create_from_fullpage` 支持排除答案区；`create_batch` 支持 `answer_groups`；重渲染整页题时自动重新抹白
- `app/modules/page_editor/page.py`：选区按类型拆分、答案框接入建题、配对预览
- `app/navigation.py`：注册「答案整理」页
- `app/repositories/question_repo.py`：新增 `list_source_questions_ordered()`
- `app/repositories/source_repo.py`：资料列表加 `source_id DESC` 兜底排序（同一秒导入顺序不稳）
- `app/utils/ids.py`：新增 `SEQ_ANSWER_ASSET`
- `tests/test_migration.py`、`tests/test_component.py`、`tests/test_app_smoke.py`：随结构变化更新
- `app/config/defaults.py`：版本号 1.1.1 → 1.1.2

### 设计决策
- **答案不写进 `questions.question_text`**（规格 10.1）。答案独立成表，
  题目文字只放题干，这样学生版与答案版能分别生成。
- **答案图与题目图分目录存**（`answers/assets/` vs `questions/assets/`），
  但走同一个 `save_crop`，不复制粘贴两套出图逻辑。
- **抹白用 PIL 白底填充，不用 PDF redaction**。redaction 需要动原文档对象，
  而我们只对渲染出的像素做事——原文件永远不动，符合规格「原文件不可修改」。
- **答案册解析先预览后写入**。正则必然有误判（小问被当题号、解答题跨行），
  所以解析结果一律列表展示，用户点「确认写入」才落库，且默认**不覆盖**已有答案。
- **括号编号只在整段没有「1.」写法时才当题号**。否则「(1)(2)」会把一道大题
  拆成好几道——这个坑在开发中用真实写法验证过。
- **批量建题的空组会连带过滤答案组**，否则下标错位会把答案挂到别的题上（有测试）。

### 测试结果（V1.1.2）
```
181 passed, 6 warnings in 64.08s
```

| 新增测试 | 覆盖内容 |
|---|---|
| `test_answer_parser.py`（20 项） | 区间式/连写/换行/括号式、多行解答、区间与逐条混排、小数不误判、点号后有空格仍是合法答案、小问不当题号、括号式在无点号时生效、区间长度不符告警、空文本、重复题号保留首次、超大数字忽略、超长答案截断 |
| `test_answer_service.py`（24 项） | 文字答案建版本、内容不变不建版本、改答案留历史、审核状态、同卷答案图、跨资料答案图、坐标非法中文提示、删除答案图连带删文件、整页抹白（像素级验证）、重渲染重新抹白、队列按试卷顺序、队列状态统计、批量填按序映射、默认不覆盖、强制覆盖、超范围告警、无可写入时拒绝、位置配对三种情形、批量建题带答案、空组时答案组对齐 |
| `test_app_smoke.py`（新增 3 项） | 答案页渲染出队列、无题目时提示去页面整理、批量填答案端到端 |

6 条 warning 全部来自 Streamlit 内置图表调 pandas 的 `inplace` 弃用提示（第三方），
与本项目代码无关。

### 已知问题
1. **答案框拖拽与双色切换无法自动化测试** —— 只验证了 JS 语法、协议消息、
   Python 接口与端到端数据流。**需要在浏览器里实际拖几下确认**。
2. **答案册解析依赖题号写法** —— 答案不按题号排列（例如按知识点归类）时无法自动配对，
   只能用「逐题整理」手工挂。
3. **位置配对是启发式** —— 「题 → 答案 → 题 → 答案」这种纵向排布可靠；
   双栏排版、答案在右侧边栏的版式会配错，界面会先把配对关系列出来供核对。
4. **答案图暂不支持排序调整** —— 多张答案图按添加顺序展示，顺序调整留给 V1.2。

---

## V1.1.1 — 一页多题的自动切分（2026-11-04）

> 用户确认后新增。规格 §20.2 要求不得擅自扩大范围，本功能经用户明确选择后开发，
> 且**不涉及 OCR 与 AI 识别**——只读 PDF 里已有的文字坐标与图形外框。

### 新增
- **版面自动切分**（页面整理 → 「自动切分本页」）
  - 主策略：按**行首题号**找题目起点（`1.` `2、` `3)` 等，行首且位于页面左侧 35% 内）
  - 兜底策略：找不到足够题号时，按**横向空白带**切分
  - 切出的结果直接灌进现有选区，用户可在预览图上拖动、删除、增补后再建题
  - 分节标题（`一、选择题`）自动并入第一题；页眉带（页面顶部 4%）不并入
  - 浅色文字（RGB 均 > 210，多半是水印）不参与切分，避免整页被水印糊成一块
  - 小数不会被误判为题号：`3.5 米`、`2.0 倍` 有负向断言拦截
  - 检测到左右分栏时明确提示「切分可能不准，请逐条核对」
  - 图片资料无文字可读，退化为逐行明暗扫描，只按空白带切
- **一页多题批量建题**（页面整理 → 「每个选区各建一道题」）
  - 与「用本页选区建一道题」语义相反：前者是「每个选区各成一题」，后者是「多个选区合成一题」
  - 所有题共用当前表单的题型/知识点/难度，建完提示用户逐题校对
  - 先把 N 道题的图全部出完，再用**一个事务**写库；任一失败即删掉所有已出的图

### 修复
- **建题成功后看不到任何提示**：成功分支里 `st.rerun()` 会丢弃本轮渲染，
  `st.success` 直接被冲掉。新增 `flash()` / `render_flash()`，把结果存进
  session_state 下一轮再显示。影响整页保存、框选建题、批量建题、跨页建题、旋转、追加区域六处。

### 新增文件
```
app/services/layout_service.py    版面切分（题号锚点 / 空白带）
tests/test_layout_service.py      切分（14 项）
```

### 修改文件
- `app/services/question_service.py`：新增 `create_batch()` 与 `MAX_BATCH`
- `app/modules/page_editor/page.py`：新增自动切分面板与批量建题按钮，改用 flash 提示
- `app/modules/common.py`：新增 `flash()` / `render_flash()`
- `tests/helpers.py`：新增 `make_questions_pdf()`
- `tests/test_question_create.py`：新增批量建题 8 项
- `tests/test_app_smoke.py`：新增自动切分入口与端到端 2 项
- `app/config/defaults.py`：版本号 1.1.0 → 1.1.1

### 设计决策
- **PyMuPDF 的 `get_text` / `get_drawings` / `get_image_info` 返回的是未旋转坐标**，
  而 `page.rect` 是已旋转的显示坐标。旋转 90/270 时两者正好差一个转置，
  必须乘 `page.rotation_matrix` 才能对齐。实测四个角度均验证（见测试），
  这是整个切分功能唯一容易埋雷的地方。
- 区域边界一律取「本段内容的实际外接矩形 ± 4pt」，而不是等分页面。
  等分会把两道题切在同一块里。
- 「误切」比「漏切」代价低：`MIN_QUESTION_PT` 取 18pt（单行题约 22pt），
  宁可少合并也不要把单行题并进上一题——这个阈值最初设 24pt 踩过坑。
- 自动切分只产出候选框，复用已有选区机制，不另做一套编辑界面。
  用户拖动过的框与手画的框在数据上完全等价。

### 测试结果（V1.1.1）
```
133 passed in 37.48s
```

| 新增测试 | 覆盖内容 |
|---|---|
| `test_layout_service.py` | 题号切分、区域有序且不重叠、分节标题并入首题、空白带兜底、小数不误判、单锚点退回兜底、旋转页边界、旋转页题号识别、浅色水印忽略、空页返回空、图片按空白行切分、页面不存在提示、导入后实际调用 |
| `test_question_create.py`（新增 8 项） | 每个选区各建一题、属性共享、组内多区域合成一题、首建不误报重复、空选区拒绝、超上限拒绝、非法区域中文提示、写库失败回滚不留图 |
| `test_app_smoke.py`（新增 2 项） | 自动切分入口存在、导入→切分→批量建题端到端 |

---

## V1.1 — 资料导入与页面整理（2026-11-04）

### 新增
- **资料导入**：PDF（可批量）、JPG/PNG 图片、直接录入文字三种来源
  - 导入前按字节体检，损坏/加密文件不落盘、不留孤儿文件
  - 每页预生成 150dpi 预览图与缩略图，浏览时只读磁盘
  - 文件 SHA256 查重，重复导入只提示、不自动处理
- **页面整理**（三栏工作区）
  - 左侧页面缩略图导航，右侧题目属性编辑，中间预览与框选
  - 上一页 / 下一页 / 跳转页码 / 缩放 0.6–2.0 倍 / 旋转 90°
  - 整页保存为题目
  - 人工框选任意区域生成题目，支持移动、八向缩放、删除、撤销、清空
  - **跨页题**：不同页面的区域可累积到「待建区域」，一次性合成一道题
  - 一题多图，按 `sort_order` 决定出卷时的展示顺序
  - 追加区域到已有题目（跨页补图）
  - 同一页重复收录时只提示，不自动合并或删除
- **框选组件**：纯 HTML+JS 实现 Streamlit 官方组件协议，无需 npm 构建
  - 坐标按比例换算回 PDF point，页面缩放不影响选区精度
  - 组件缺失或脚本被禁用时，自动降级为「手动输入坐标」
- **水印处理工具**
  - 检测文字水印（半透明/大字号/浅色/倾斜/跨页重复位置）与透明图片水印
  - 逐条勾选，不自动全选；处理前后均可预览
  - 只处理副本，原文件 SHA256 保持不变
  - 处理完自动校验页数、正文保留率、图片数量，异常则丢弃副本
  - 确认后可把副本作为新资料导入

### 新增文件
```
app/components/__init__.py              组件封装与降级开关
app/components/crop_selector/index.html 框选交互（组件协议）
app/models/question.py                  题目与选区校验
app/navigation.py                       页面注册与跨页跳转
app/repositories/source_repo.py         资料表
app/repositories/page_repo.py           页面表
app/repositories/question_repo.py       题目与图片区域表
app/repositories/knowledge_repo.py      知识点与章节
app/services/pdf_service.py             PDF 渲染与区域出图
app/services/crop_service.py            统一裁剪（PDF/图片）
app/services/page_service.py            预览、旋转、页面图重生成
app/services/import_service.py          三种导入
app/services/question_service.py        整页/框选/跨页建题
app/services/watermark_service.py       水印检测与处理
app/modules/import_manager/page.py      导入界面
app/modules/page_editor/page.py         页面整理界面
app/modules/watermark/page.py           水印界面
tests/helpers.py                        测试样本生成
tests/test_pdf_service.py               渲染与坐标（12 项）
tests/test_crop_service.py              裁剪几何（7 项）
tests/test_import_service.py            导入（11 项）
tests/test_question_create.py           建题与跨页（15 项）
tests/test_watermark.py                 水印（11 项）
tests/test_component.py                 组件接口（4 项）
```

### 修改文件
- `app/main.py`：页面注册改为引用 `app/navigation.py`
- `app/config/defaults.py`：版本号 1.0.0 → 1.1.0
- `tests/test_app_smoke.py`：新增 6 项 V1.1 页面冒烟测试

### 设计决策
- **裁剪不从预览图截，而是拿原始坐标回原 PDF 按目标 dpi 重新渲染**。
  预览 150dpi、出图 300dpi 共用同一套 point 坐标，公式与细线条放大后依然锐利。
- 坐标基准统一为 `page.rect`（已应用旋转的显示尺寸）。实测确认
  `get_pixmap(clip=...)` 也按该坐标系解释，因此旋转页面无需自行做坐标变换。
- 用户在界面上旋转页面后，出图时用 `page.set_rotation()` 在内存中对齐，
  只影响渲染、不写回文件。
- 图片源约定 1 像素 = 1 point，使 PDF 源与图片源共用同一套框选与裁剪逻辑。
- 建题流程「先出图落盘、再写库」，写库失败则删掉刚出的图，避免孤儿文件。
- 水印检测中「跨页同一位置重复」只给 0.5 分、阈值 0.6，
  防止页眉页脚被误判为水印（实测曾出现该误报，已修）。

### 测试结果（V1.1）
```
109 passed in 29.76s
```

| 测试文件 | 覆盖内容 |
|---|---|
| `test_pdf_service.py` | 页数、dpi 缩放、区域渲染、旋转页尺寸互换、坐标归一化、越界夹紧、小选区拒绝、坏文件报错 |
| `test_crop_service.py` | 裁剪尺寸、蓝块定位精确性、旋转页裁剪、图片源不插值、落盘路径、整页尺寸、源文件缺失报错 |
| `test_import_service.py` | PDF/图片/文字导入、首导不误判重复、重复提示、坏文件不留记录、批量容错、归档保留文件 |
| `test_question_create.py` | 整页题、框选坐标落库、首题不误报重复、跨页两区域、区域排序、重新出图、追加区域、唯一区域保护、非法草稿中文提示、知识点带出章节、软删除、资料删除保护 |
| `test_watermark.py` | 水印检出、页眉不误判、原文件 SHA256 不变、水印清除且正文完整、未选择拒绝、非 PDF 拒绝、前后预览、校验拦截、副本再导入 |
| `test_component.py` | 组件文件存在、data URL 编码、无浏览器时返回默认值、默认值不被污染 |

### 已知问题
- 框选组件的拖拽手感与浏览器端交互无法用自动化测试覆盖，
  只验证了 JS 语法、协议消息与 Python 接口层，需在浏览器中实际操作确认。
- 水印处理仅覆盖可独立识别的文字与透明图片水印；
  已与正文合并的水印无法可靠去除，检测页会明确提示改用原始文件。
- 旋转页面后，该页已有题目的旧选区不会自动跟着转，界面会提示重新框选。

---

## V1.0 — 基础框架（2026-11-04）

### 新增
- 项目目录结构：`app/{config,database,models,repositories,services,modules,utils,future}`
- 配置系统：`config.json` + 默认值合并 + 界面修改后写回
- 数据库：SQLite + 迁移器（校验和、事务、幂等）+ 18 张业务表
- 初始数据：数学/物理学科、七至九年级、9 种题型（含物理专属）、30 个章节、约 180 个知识点
- 发号器：`S0001` / `Q00001` / `K00001` / `P0001`，只增不减、不复用
- 路径管理：数据库只存相对 `data/` 的路径

> 勘误（2026-11-06）：本节数字是当时的估算笔误。`001_init.sql` 实际一次性建了
> **22 张业务表**，002 / 003 迁移只有 `ALTER TABLE`，从未新增表；初始数据是
> **39 个章节、165 个知识点**。历史正文保留不改，当前口径以 `docs/DATABASE.md`
> 与 `DEVELOPMENT.md` 为准。
- 日志：`logs/app.log` 2MB 滚动，保留 5 份；关键操作同时写 `audit_logs`
- 界面：首页统计、数据备份、系统设置（三个页面，无空壳按钮）
- 备份：数据库 + 原始资料 + 页面图 + 题目/答案图 + 试卷 + 配置，打包 zip
- 校验：备份包完整性检查、数据库完整性、外键检查、缺失文件检查
- 恢复：恢复前自动备份当前数据，解压后先校验再替换，失败自动回滚
- 命令行：`backup_cli.py`（备份 / `--list` / `--check`）
- 启动脚本：`start.bat`、`stop.bat`、`backup.bat`（首次运行自动建环境装依赖）
- 测试：迁移、发号器、坐标换算与裁剪、备份恢复、配置校验
- 文档：`README.md`、`docs/DESIGN_PHASE1.md`、`docs/DATABASE.md`

### 设计决策
- 坐标统一存 PDF point（原点左上、已应用旋转），不存像素，保证任意 dpi 可复现裁剪
- 页面渲染图在导入时预生成，浏览只读磁盘，避免老机器翻页卡顿
- 试卷条目存快照，历史试卷不随题库修改而变
- 删除一律软删除，公共题库不因任何单条操作丢失图片资源

### 测试结果（V1.0）
```
46 passed in 11.65s
```

| 测试文件 | 覆盖内容 |
|---|---|
| `test_migration.py` | 建表、schema 版本、字典与知识点种子、幂等、完整性、SQL 拆分 |
| `test_ids.py` | 编号格式、递增、不复用、回滚不回退、预览不占号 |
| `test_images.py` | 坐标缩放、dpi 无关性、越界夹紧、翻转归一、旋转页宽高互换、真实裁剪 |
| `test_backup.py` | 备份打包、包含业务文件、删除后恢复、损坏包拒绝、恢复前自动备份、环境自检 |
| `test_settings.py` | 配置校验、非法值拦截、合并保存与读回 |
| `test_textsim.py` | 题号/标点归一、同题高分、异题低分、分级 |
| `test_app_smoke.py` | 主入口无头运行、三个页面渲染、点击「创建完整备份」成功 |

### 已知问题
- 每日/每周自动备份的定时调度尚未接入，需通过 `backup.bat` 或系统计划任务触发
- 恢复过程中不可同时进行其他操作（恢复会关闭所有数据库连接）

### 修复
- **启动时卡在 Streamlit 首次运行邮箱提示**：新增 `.streamlit/config.toml`，
  设置 `server.showEmailPrompt = false`；`start.bat` 同时追加同名命令行参数兜底。
  排查过程中确认 `browser.gatherUsageStats = false` 只能关闭统计上报，
  不能抑制该提示，真正生效的开关是 `server.showEmailPrompt`。
- 保持 `headless = false`，避免为关提示而连带禁用浏览器自动打开。
- **`start.bat` 增加防重复启动保护**：若 8501 已在监听，则只打开浏览器并退出，
  不再抛「端口被占用」。启动横幅补充说明「关闭窗口 = 停止程序」，
  避免用户把浏览器侧的 `Connection error` 误判为程序故障。
- 延迟等待改用 `ping -n 3 127.0.0.1`，规避 `timeout` 命令在部分环境下
  被 GNU coreutils 同名程序覆盖导致 `invalid time interval` 的问题。
- **三个 `.bat` 改为 GBK(936) 编码并移除 `chcp 65001`**（重要）：
  原先 UTF-8 + 中途 `chcp 65001` 会让 cmd 的批处理解析器按字节偏移错位，
  表现为中文行被截断、控制台报 `'xxx' is not recognized as an internal or external command`。
  本机系统区域为 zh-CN、默认代码页 936，改用 GBK 保存后中文直接正确显示，
  且不存在运行期切换代码页的动作。**后续编辑 `.bat` 时务必保持 GBK 编码 + CRLF 行尾。**
- `stop.bat` 增加 PID 去重（IPv4/IPv6 双栈会产生两条监听记录，指向同一进程），
  并在服务未运行时给出明确提示，不再静默无输出。

---

## 后续计划

### V1.1 资料导入与页面整理
PDF/图片/文字导入、页面预览（缩放/旋转/翻页/缩略图）、整页保存为题目、
人工框选、跨页题目合并、框选坐标保存、水印处理工具。

### V1.2 题库与答案
题目编辑、知识点关联、五星难度、搜索与多条件筛选、批量改标签、
重复题提示、标准答案、多解法与步骤、答案图片、审核状态、答案版本。

### V1.3 组卷与 PDF 输出
条件筛选组卷、人工选题、混合组卷、题目排序、学生版与答案版 PDF、
历史试卷与快照、完整备份恢复验收。
