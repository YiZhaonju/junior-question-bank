# 数据库结构说明（V2.0.0）

数据库：SQLite 单文件 `data/database/questionbank.db`
迁移：`app/database/migrations/*.sql`（当前 `001_init.sql` 至 `009_v2_streamline.sql` 共 9 个迁移文件），由 `app/database/migrate.py` 按文件名顺序执行并记录校验和。真实库 2026-11-25 已升至 **v9**。

> **V2 精简补充（`009_v2_streamline.sql`）**：
> - `subjects` 与 `question_types` 预置 `'unset'`（`未设置`）项，使导入入库时无需填写属性表单；
> - `questions` 新增 `source_question_no INTEGER`（原卷题号）与 `difficulty_set INTEGER NOT NULL DEFAULT 0`（0=未设难度，1=已设 1~5 星难度）；
> - `sources` 新增 `import_mode TEXT NOT NULL DEFAULT 'single_qa'`（`single_q` / `single_qa` / `pair_qa` / `answer_companion`）与 `answer_source_id TEXT`（双文件模式下关联的答案卷 ID）；
> - `practice_papers` 新增 `paper_mode TEXT NOT NULL DEFAULT 'practice'`（`practice` 练习顺排 / `exam` 标准按题型分大题）；
> - `editor_drafts` 升级为 `schema_ver = 2`，保存前端双栏工作台的 `boxes`（`id, side, page_id, page_number, x0, y0, x1, y1, qno`）。

## 通用约定

| 约定 | 说明 |
|---|---|
| 时间 | `TEXT`，格式 `YYYY-MM-DD HH:MM:SS`，本地时间，可直接字符串排序 |
| 文件 | `TEXT`，存**相对 `data/` 的 POSIX 路径**，禁止绝对路径 |
| 主键 | 业务编号 `TEXT`：`S0001` 资料 / `Q00001` 题目 / `K00001` 知识点 / `P0001` 试卷 / `T00001` 标签 |
| 坐标 | `REAL`，单位 PDF point（1/72 英寸），原点左上，已应用页面旋转 |
| 删除 | 业务表用 `status` 或 `deleted_at` 软删除，不做物理删除；题目永久删除是墓碑化（保留空壳行） |
| 外键 | 全部开启 `PRAGMA foreign_keys=ON` |

编号由 `sequences` 表在事务内自增，**只增不减、不复用**。事务回滚时编号不回退（宁可跳号，绝不重号）。

---

## 一、字典表

### subjects
`subject_id` PK · `name` UNIQUE · `sort_order` · `enabled` · `created_at`

### grades
`grade_id` PK · `name` UNIQUE · `level` · `sort_order` · `enabled` · `created_at`

### question_types
`type_code` PK · `name` · `subject_id` FK(可空=通用) · `has_options` · `sort_order` · `enabled` · `created_at`
唯一索引 `(ifnull(subject_id,''), name)`。

> 题型为可扩展字典：通用题型（选择/填空/判断/解答/综合/其他）+ 物理专属（作图/实验/计算）。
> 业务代码只读表，不写死题型。

### chapters
`chapter_id` PK · `subject_id` FK · `grade_id` FK · `semester` · `name` · `sort_order` · `created_at` · `updated_at`
索引 `(subject_id, grade_id, semester)`。章节与知识点分开管理，便于将来对接不同教材版本。

---

## 二、知识点

### knowledge_points
`knowledge_point_id` PK · `subject_id` FK · `grade_id` FK · `chapter_id` FK(可空) ·
`parent_id` FK 自关联 · `name` · `sort_order` · `importance`(1–5) · `notes` ·
`status`(enabled/disabled) · `created_at` · `updated_at`

唯一索引 `(subject_id, ifnull(parent_id,''), name)` —— 同级不允许重名。

树形结构：学科 → 年级 → 主题 → 知识点（可继续向下扩展）。
初始数据按人教版常见编排生成，39 个章节、165 个知识点，可在界面自由增删改。

---

## 三、资料与页面

### sources
`source_id` PK · `name` · `file_type`(pdf/jpg/jpeg/png/text) · `original_path` · `processed_path` ·
`file_hash` · `file_size` · `page_count` · `text_content` · `status` · `error_message` ·
`notes` · `import_time` · `updated_at`

`file_hash` 用于重复导入检测（同一文件不重复占空间）。

### source_pages
`page_id` PK · `source_id` FK CASCADE · `page_number` · `width_pt` · `height_pt` ·
`rotation`(0/90/180/270) · `render_path` · `thumb_path` · `render_dpi` · `text_content` · `created_at`

唯一索引 `(source_id, page_number)`。

> 页面渲染图与缩略图在**导入时**预生成，浏览时只读磁盘。
> 这是老机器上翻页不卡的关键：绝不在翻页时现场渲染。

`width_pt` / `height_pt` 是**已应用 `rotation` 之后**的显示尺寸（等价于 PyMuPDF 的 `page.rect`）。
用户在界面上旋转页面时，`rotation` 与这两个字段同步更新，`question_assets` 里
新产生的坐标也基于新的显示方向。旧的选区不会自动跟着转，需要重新框选。

图片源同样建一条 `source_pages` 记录，约定 **1 像素 = 1 point**，
这样 PDF 源与图片源共用同一套框选与裁剪逻辑，不需要分支判断。

---

## 四、题目

### questions
`question_id` PK · `subject_id` FK · `grade_id` FK · `semester` · `chapter_id` FK ·
`question_type` FK → question_types · `question_text` · `primary_knowledge_point_id` FK ·
`difficulty`(1–5) · `status`(normal/pending/archived) · `source_id` FK · `notes` ·
`created_at` · `updated_at` · `deleted_at` · `purged_at`

索引：`(subject_id, grade_id, difficulty, status)`、`status`、`primary_knowledge_point_id`、`source_id`、`(purged_at, deleted_at)`。

`deleted_at` 非空 = 在回收站；`purged_at` 非空 = 已永久删除（墓碑）。
**不能直接 DELETE 题目行**：`practice_paper_items.question_id` 有外键且无
ON DELETE 动作，历史试卷会挡住。永久删除是清空题文与子表数据、写 `purged_at`，
保留空壳 ID；所有查询都要排除 `purged_at IS NOT NULL`（迁移 004 补列）。

`primary_knowledge_point_id` 是冗余字段，只为列表展示和筛选更快；权威数据在关联表里。

### question_assets
`asset_id` PK · `question_id` FK CASCADE · `source_page_id` FK SET NULL ·
`asset_path` · `asset_type`(crop/fullpage/image) ·
`x0` `y0` `x1` `y1` · `page_width_pt` · `page_height_pt` · `rotation` ·
`render_dpi` · `sort_order` · `notes` · `dhash` · `created_at`

**一题可关联多个图片区域**，`sort_order` 决定试卷中的展示顺序 —— 这是跨页题的基础。

坐标存 PDF point 而非像素，因此 150dpi 预览、300dpi 出图共用同一组坐标；
配合 `rotation` 与 `page_width_pt/height_pt`，任何时刻都能精确重裁。

`dhash`（迁移 003 补）是 64 位感知哈希的十六进制串，用于图片查重。
**纯色或对比度极低的图存 `NULL`**：dHash 比的是相邻像素的明暗关系，全图一样亮时
每个 bit 都是 0，任何两张空白图都会得到同一个指纹，从而被误判成重复题。
老数据的 `dhash` 为空，查重时会按需回填（`duplicate_service.backfill_hashes`）。

V1.5 搜题 / 防重复用 `question_assets.dhash` 与 `source_pages.text_content`，
**没有新增表或字段**（迁移仍停在 006）。`question_repo.fingerprint_rows()`
每道「在用的」题取排序最前的一张主图指纹，必须同时过滤 `deleted_at` 与
`purged_at`；`page_repo.all_page_texts()` 只取有文字层的页面供导入时弱提示比对。

### question_knowledge_points
`question_id` FK CASCADE · `knowledge_point_id` FK · `is_primary` · `created_at`
PK `(question_id, knowledge_point_id)`；部分唯一索引保证每题**最多一个**主要知识点。

### tags（全局标签字典，迁移 005）
`tag_id` PK · `name` UNIQUE(COLLATE NOCASE) · `color` · `created_at` · `updated_at`

标签**不绑定学科 / 年级 / 某道题**，是全局字典；名称大小写不敏感唯一。
颜色取值由 `app/config/defaults.py` 的 `TAG_COLORS` 限定
（blue/green/orange/red/purple/gray）；常量 `MAX_TAG_NAME_LENGTH=24`、
`MAX_TAGS_PER_QUESTION=20`、`MAX_TAGS_TOTAL=200`。编号走 `SEQ_TAG`。

### question_tags（题目—标签多对多，迁移 005）
`question_id` FK CASCADE · `tag_id` FK CASCADE · `created_at`
PK `(question_id, tag_id)`；索引 `idx_question_tags_tag(tag_id, question_id)`。

一题多标签、一标签多题都靠这张表，**不要往 `questions` 加标签列**。
`tag_repo.list_tags()` 的 `question_count` 只数
`q.deleted_at IS NULL AND q.purged_at IS NULL` 的题（回收站与墓碑不算）。
按标签筛题在 `question_repo.list_questions(tag_ids, tag_mode)`：
`any` 命中任一；`all` 用 `GROUP BY question_id HAVING COUNT(DISTINCT tag_id) = ?`。

> **墓碑化的坑**：题目永久删除是清空内容、保留 `questions` 行（见上文），
> `ON DELETE CASCADE` 不会触发。因此 `question_repo.purge_questions()` 必须显式
> `DELETE FROM question_tags`，否则标签的「在用题数」会多算已清除的题。

---

## 五、答案

### question_answers（每题 1:1）
`answer_id` PK · `question_id` FK UNIQUE CASCADE · `answer_text` · `source_description` ·
`review_status`(none/pending/confirmed/questionable) · `current_version` · `created_at` · `updated_at`

只有 `confirmed` 的答案会进入答案版 PDF。

### answer_versions
`version_id` PK · `answer_id` FK CASCADE · `version_number` · `answer_snapshot`(JSON) ·
`review_status` · `source_description` · `change_note` · `created_at`
唯一索引 `(answer_id, version_number)`。只追加不覆盖，改答案可追溯。

### answer_assets（答案图片）
`asset_id` PK · `answer_id` FK CASCADE · `asset_path` · `source_page_id` FK SET NULL ·
`x0` · `y0` · `x1` · `y1` · `page_width_pt` · `page_height_pt` · `rotation` · `render_dpi` ·
`sort_order` · `created_at`

几何字段由迁移 002 补齐，语义与 `question_assets` 完全一致，因此答案图和题目图
走同一条出图路径，任何时候都能按原始坐标换 dpi 重新渲染。
002 之前产生的老数据这些列为 `NULL`，`regenerate` 会明确拒绝而不是出错图。

**关键约定**：`answer_assets.source_page_id` 指向**任意资料**的任意页，
与题目图片的 `source_page_id` **互不约束**。所以「答案和题目在同一份 PDF」
与「答案单独一份 PDF」在库里是同一种结构，只是指针指的地方不同——
这也是不需要为两种情况各写一套逻辑的原因。

**与题目图的分工**：`question_assets` 是学生版要印的题面；`answer_assets` 是
答案版才印的内容。答案与题目同页时，整页出图会把 `answer_assets` 在该页登记的
矩形涂白，保证学生版不会印出答案。

### question_solutions（多解法）
`solution_id` PK · `question_id` FK CASCADE · `title` · `description` · `is_recommended` · `sort_order` · `created_at` · `updated_at`

### solution_steps
`step_id` PK · `solution_id` FK CASCADE · `step_number` · `step_text` · `formula_text` · `asset_path` · `created_at`
唯一索引 `(solution_id, step_number)`。

> 第一阶段**不含评分要点、评分标准**（规格明确要求）。上一版设计中的 `scoring_rubric` 已删除。

---

## 六、试卷

### practice_papers
`paper_id` PK · `name` · `subject_id` FK · `grade_id` FK · `selection_conditions`(JSON) ·
`answer_mode`(answer_only/with_analysis) · `student_pdf_path` · `answer_pdf_path` ·
`status`(draft/generated/archived) · `notes` ·
`header_text` / `footer_text`（迁移 006，自定义页眉页脚，默认空串） ·
`created_at` · `updated_at`

`header_text` / `footer_text` 是**试卷级元数据**，不属于题目快照：留空 = PDF
沿用系统默认（卷名 / 版本·日期 / 页码）；填了就替换对应文字，页码始终保留。
单行最多 80 字，支持 `{卷名}` `{日期}` `{版本}` `{页码}` 占位符。
改完重新生成 PDF 即生效，不用「刷新快照」。

### practice_paper_items
`item_id` PK · `paper_id` FK CASCADE · `question_id` FK · `sort_order` · `group_label` ·
`question_snapshot`(JSON) · `answer_snapshot`(JSON) · `asset_snapshot`(JSON) ·
`answer_status_snapshot` · `full_score` · `created_at`

唯一索引 `(paper_id, sort_order)`。

**快照是历史试卷不被改题影响的唯一可靠手段。** 快照只存文本与图片路径引用，
不复制图片文件，因此单份试卷约 50–200KB。

**唯一例外是答案**：常见流程是「先组卷、后配答案」，拍快照那一刻答案往往还是空的。
答案属于配套解析、不属于卷面内容，所以答案版生成时若快照答案为空，会回退读题库当前值，
并在界面提示「其中 N 道题的答案取自题库当前值」。学生版严格只用快照，不受此回退影响。

`refresh_snapshot()` 只在用户明确要求时执行——默认情况下已入卷的题目**不跟随题库变化**，
这是刻意的设计，不是 bug。

---

## 七、任务与系统

### import_tasks
`task_id` PK · `source_id` FK CASCADE · `task_type` · `status` · `current_page` ·
`total_pages` · `progress` · `error_message` · `retry_count` · `created_at` · `started_at` · `finished_at` · `updated_at`

### system_settings
`key` PK · `value` · `updated_at`

### backup_records
`backup_id` PK · `kind`(manual/daily/weekly/pre_restore) · `file_path` · `size_bytes` ·
`status`(success/failed/verified) · `error_message` · `schema_version` · `created_at`

### audit_logs
`log_id` PK AUTOINCREMENT · `action` · `target_type` · `target_id` · `detail` · `actor` · `created_at`

### sequences
`name` PK · `value`

### schema_migrations（迁移器维护）
`version` PK · `name` · `checksum` · `applied_at`

---

## 八、关系总览

```
sources 1 ── n source_pages
source_pages 1 ── n question_assets
questions 1 ── n question_assets          （一题多图，支持跨页）
questions 1 ── n question_knowledge_points ── 1 knowledge_points
questions 1 ── n question_tags ── 1 tags               （一题多标签，一标签多题）
questions 1 ── 1 question_answers
question_answers 1 ── n answer_versions
question_answers 1 ── n answer_assets
questions 1 ── n question_solutions ── n solution_steps
practice_papers 1 ── n practice_paper_items ── 1 questions
sources 1 ── 1 editor_drafts                （编辑草稿，级联删除，不是题库数据）
```

## 九、V1.6 整卷自动切题当时没有新增表

> 本节记录的是 V1.6 当时的状态。工作台规格阶段 5 后来新增了 `editor_drafts`（见 §十），
> 因此文中「当时迁移版本仍是 v6」都是**历史**结论，当前版本为 **v8**（补记 19）。

`whole_paper_service.analyze_source()` 只读 `sources` / `source_pages.text_content`
算候选区域，不落任何中间表；确认后复用的仍是 `questions` / `question_assets`
与 `question_answers` / `answer_assets`（`create_batch(..., answer_groups=...)`）。
因此当时迁移版本仍是 **v6**，无需补跑。跨页题靠一个 group 里放多个不同 `page_id`
的 `RegionDraft` 实现，数据模型没有变化。

后续的题号重启分界、提示归并、逐题裁图浏览与边界编辑同样只改编排器与界面
（`group_warnings()` / `apply_edit()` / `render_crop()` 内存出图），没有新增表、
字段或中间结果表，当时迁移版本仍为 **v6**。

再把整卷自动切题提升为「页面整理」中间栏主工作区、增加整页拖框调整与
「保存到题库」决策按钮时，改的同样只有界面层（`whole.py` / `page.py`）：
候选计划全程放在 `st.session_state["wp_plan"]` 内存里，调框只改内存坐标，
点保存才复用 `create_batch()` 落库。没有候选计划表、没有草稿表、没有新字段，
当时迁移版本仍是 **v6**。

再把核对区改成「全部题 / 答案双列同屏、单容器滚动、逐行批量粗调」并压窄左右栏
与侧边导航时，改的仍然只有界面层（`whole.py` / `page.py` / `common.py` /
`main.py`）：`build_grid_rows()` 只是把已有的 `groups` / `answer_groups` /
`items` 摊成视图行，`_crop_cached()` 是进程内 `lru_cache`（不落盘、不写库），
候选计划依旧只在 session_state。没有新增表、字段、索引或中间结果表，
当时迁移版本仍是 **v6**。

## 十、编辑器草稿表（迁移 007，工作台规格 V1.1 §11）

### editor_drafts
`source_id` PK · FK → `sources(source_id) ON DELETE CASCADE` · `plan_json` TEXT NOT NULL ·
`schema_ver` INTEGER NOT NULL DEFAULT 1 · `revision` INTEGER NOT NULL DEFAULT 1 ·
`updated_at` TEXT NOT NULL

一份资料只保留一行，`INSERT ... ON CONFLICT(source_id) DO UPDATE` 覆盖，
`revision` 只是给人看的「改过多少次」，**不用于并发控制**。资料被删时级联清掉。

| 约定 | 说明 |
|---|---|
| 定位 | 草稿是**编辑中间态**，不是题库数据；不写 `questions` / `question_assets`，不参与备份业务表统计 |
| 内容 | `plan_json` 只存 `items` / `groups` / `answer_groups` / `matches` / 分界依据 / `warnings` / `warning_groups` / `token` / `manual_edits` / `submitted_indices`（已人工确认的批次题目）/ `region_seq` / `pending_seq` / `pending_regions`（`draft_service._PLAN_FIELDS` 白名单） |
| 不落盘 | `_undo` / `_redo` / `saved_at` 是运行时状态，写进去会让草稿膨胀、内容指纹因保存时间自激循环 |
| 坐标 | 区域坐标仍是 **PDF point**（§10.5），JSON 用标准 float 存，Python `repr` round-trip 逐位相等；不做像素换算或取整 |
| 校验 | `schema_ver != 1`、坏 JSON、`items` / `groups` / `answer_groups` 不是 list 或长度不齐，一律拒绝恢复（`load_plan()` 返回 None） |
| 写入 | 内容指纹去重 + `SAVE_DEBOUNCE_SECONDS = 2.0` 防抖；工具栏「保存草稿」用 `force=True` 绕过 |
| 清除 | 点「保存到题库」成功后 `draft_service.clear_plan(source_id)`，避免重进看到过期计划或重复建题 |

**V1.2（补记 14）没有新增表、没有新迁移**：区域的稳定标识 `rid`、发号器
`region_seq` / `pending_seq`、`submitted_indices` 和「待指定归属」的 `pending_regions` 都只是
`wp_plan` 候选计划里的编辑期元数据，写进 `plan_json` 即可；
`question_service.create_batch()` 只取 `page_id/x0/y0/x1/y1` 五个坐标字段构造
`RegionDraft`，`rid` 不会进任何业务表。`load_plan()` 恢复时调
`regions.ensure_region_ids()` 给老草稿（V1.1 时代没有 rid）惰性补齐，
幂等且坐标 / 页码一个字节不动。

**补记 15（2026-11-11）同样零新表、零迁移**：整卷切题取消检查模式只改界面常量，
答案整理批量确认唯一写库动作是 `answer_service.confirm_many()` 逐题调
`answer_repo.set_review_status()`，更新现有 `question_answers.review_status`
为 `REVIEW_STATUSES` 里的合法值；`answer_service.order_queue()` 是内存里的稳定
分区（未确认在前 / 已确认在后），不建排序列、不改表结构。真实库仍 v7（补记 18 当时）。

**补记 16（2026-11-11）同样零新表、零迁移**：资料导入页的 PDF 合并是纯内存
编排，`pdf_merge_service.merge_pdf_bytes()` 用 PyMuPDF `insert_pdf()` 把整页搬进
新文档，产物只存在内存 / `st.session_state["merge_preview"]` 里；
只有用户明确点「导入到资料库」（或调 `merge_and_import()`）才走原来的
`import_service.import_pdf()`，往现有的 `sources` / `source_pages` 各写一批记录。
合并顺序、内容指纹、每段的起止页与书签都**不进数据库**；真实库仍 v7（补记 18 当时）。

**补记 17（2026-11-11）同样零新表、零迁移**：整卷双栏画布的「完整页数 +
差异化默认页」只改内存里的页桶组装与 `st.session_state` 的默认下拉项。
`canvas.full_page_buckets()` 以 `page_repo.list_pages()` 返回的完整 `source_pages`
页表为骨架补齐无框页，`answer_start_page()` 读候选计划已有的 `split_page` /
`answer_groups`，都不查新表、不写库；草稿白名单 `_PLAN_FIELDS` 无需新增字段。
真实库仍 v7（补记 18 当时）。

**补记 18（2026-11-13）零新表、零迁移，当时真实库仍 v7**：配套导入新增的
`app/services/pair_import/` 是纯内存解析包，候选计划只存在 `st.session_state`
与 JSON 里，不建任何表。唯一写库出口 `adapter.import_plan()` 复用既有链路：
`import_service.import_pdf()` 往 `sources` / `source_pages` 写两份原件，
`question_service.create_batch()` 写 `questions` / `question_assets` /
`answer_assets`（区域坐标仍是 PDF point），`update_question()` 写回题干与
溯源 `notes`，`answer_service.save_text()` 写 `question_answers` 与
`answer_versions`（审核状态 `pending` / `questionable`，**不自动确认**）。
新增的只是 `system_settings` 里两个 JSON 配置键
（`pair_import.signatures` 计划签名、`pair_import.knowledge_candidates` 候选
知识点证据），走现有 `set_json_setting()`，不改表结构；候选知识点**不写**
`knowledge_points`、不写 `question_knowledge_points`、不自动合并。
重复导入靠 `pair-v1:` 签名拦截，不覆盖已有题目；后处理失败软删除回滚本轮题目。

**坐标 JSON round-trip 回归**：`tests/test_editor_draft.py` 钉死
`123.4567890123` 这类高精度 point 值写进 `plan_json` 再读回来逐位相等，
防止有人「顺手」把坐标四舍五入成整数像素。

## 十一、补记 19（2026-11-13）：待审核区三表（迁移 008）

`PROJECT_RULES.md` 规则2 要求「自动识别结果只进待审核区、每道题人工逐题确认后才入库」，
且待审核数据必须持久保存。`008_review_queue.sql` **只新增 3 张表，不改任何既有表结构、
不批量改历史数据 status**：

| 表 | 主键 / 约束 | 用途 |
|---|---|---|
| `review_batches` | `batch_id` PK；`kind IN ('pair','whole_paper')` | 一份候选计划一行：`plan_json` / `draft_json` / `source_ids_json` / `meta_json`、来源资料、确认进度 |
| `review_files` | (`batch_id`,`file_index`) PK，级联删除 | 两份原始 PDF 以 **BLOB 存在库内**，审核时可直接渲染原始页图；关闭程序 / 重启 / 备份恢复都不丢 |
| `review_items` | (`batch_id`,`item_index`) PK，级联删除 | 一题一行：`state IN ('pending','confirmed','rejected','done')`、`question_id`、人工修正 `edited_json` |

写入路径：自动识别 → `review_service.submit_pair()` / `submit_whole_paper()` → 只写这三表，
**绝不写 `questions`**。唯一入库出口 `review_service.confirm_selected()` 在用户明确勾选
并主动确认后，才复用既有 `question_service.create_batch()` / `answer_service.save_text()`；
失败时用 `soft_delete_question()` 回滚本轮已建题，不留半截数据。`questions.status` 的语义与
`question_repo.list_questions()` 的默认值**完全没改**：真实库 26 道生效题 `status` 全是
`pending`，改默认值会让正式题在题目浏览 / 组卷里集体消失（规则1 / 规则4）。

三表都随 `backup_service` 整库备份；批次删除级联清掉文件与逐题状态，不动任何资料 / 题目。
索引：`idx_review_items_state(batch_id, state)`、`idx_review_batches_created(created_at DESC)`。
真实库 2026-11-13 补跑 008 后：30 张物理表 / 67 索引 / 34 个外键子句，
`integrity_check: ok`、外键异常 0，旧表与业务数据一行未动。

## 十二、第一阶段不建的表

`students` / `student_answers` / `mistakes` / `mastery_records` / `review_tasks` / `ai_task_logs`
属于远期规划（`review_tasks` 是**学生错题复习任务**，与补记 19 的 `review_batches`
人工审核批次不是一回事，勿混用）。数据模型已保证：未来只需新增这些表并通过 `question_id` 关联公共题库，
**不需要复制整套题目**。
