# 第一阶段设计方案（V1.0 — V1.3）

> 依据：`PROJECT_SPEC_PHASE1.md`（Phase 1 / V1.0）
> 本文档是开发前的设计确认稿。**未经确认不进入编码。**

---

## 一、需求理解：这一版和上一版的根本区别

上一版是「题库 + 学生 + 错题 + AI 识别 + 批改」的全景系统；这一版把第一阶段彻底收敛成一个**单人使用的题库与组卷工具**。

| 项目 | 上一版规格 | 本版规格（Phase 1） |
|---|---|---|
| 学生管理 | 核心模块 | **不做**（只预留 question_id 关联） |
| AI 识别 / OCR | 核心模块 | **不做**，且明确禁止擅自增加 |
| 试卷批改 | 核心模块 | **不做** |
| 错题 / 掌握度 | 核心模块 | **不做** |
| 题目来源 | 自动拆题 | **人工框选**（核心交互） |
| 核心闭环 | 导入→识别→批改→分析 | 导入→页面整理→题库→答案→组卷→双版 PDF |
| 答案 | 含评分标准 | **不含评分要点**，改为「多解法 + 步骤 + 答案图片」 |

**结论：数据模型几乎不兼容，需要重建。** 旧项目 `QuestionBank/` 中的基础设施（迁移器、配置、路径管理、日志、备份打包）可以复用思路与部分代码，但表结构必须按本版重做。

第一阶段真正的难点不在表结构，而在**「PDF 页面整理界面」**：整页保存 + 鼠标框选 + 跨页合并 + 坐标稳定。这一个界面决定了产品能不能用。

---

## 二、技术可行性评估（针对 ThinkPad T420）

| 环节 | 方案 | T420 实测预期 | 结论 |
|---|---|---|---|
| PDF 读取 | PyMuPDF | 打开 100 页 PDF < 1s | 可行 |
| 页面渲染 | PyMuPDF `get_pixmap(dpi=150)` | 单页约 0.4–0.8s | 可行，必须缓存 |
| 缩略图 | 60dpi 渲染 + 缩放 | 单页约 0.1s | 可行，导入时预生成 |
| 裁剪 | Pillow 按坐标裁 | < 50ms | 可行 |
| 中文 PDF 输出 | ReportLab + `simhei.ttf` | 单页 < 0.3s | 可行 |
| 框选交互 | 自研单文件 JS 组件 | 浏览器端，无服务端开销 | **需先验证** |
| 数据库 | SQLite | 万级题目无压力 | 可行 |

**性能红线**：绝不把整本 PDF 一次性渲染进内存。只渲染「当前页 + 相邻 1 页」，其余走磁盘缓存。

---

## 三、模块与数据关系

```
sources（原始资料：PDF/图片/文字）
  └─ source_pages（页面：宽高/旋转/渲染图）
        └─ question_assets（题目的图片区域：坐标/裁剪图/顺序）  ← 一题可关联多个区域（跨页题）

questions（题目）
  ├─ question_knowledge_points（多对多，is_primary 唯一）
  ├─ question_answers（标准答案，1:1）
  │     ├─ answer_versions（版本历史）
  │     └─ answer_assets（答案图片）
  └─ question_solutions（多解法）
        └─ solution_steps（解法步骤）

practice_papers（试卷）
  └─ practice_paper_items（题目 + 内容快照 + 答案快照 + 顺序）
```

关键约束：
- **一页可生成多题**，**一题可跨多页**，两者同时成立。
- 整页保存与框选题可以指向同一页，系统只提示可能重复，**不自动合并**。
- 试卷条目存**快照**，历史试卷不随题库修改而变。

---

## 四、项目目录

```
question_bank/
├── app/
│   ├── main.py                      # Streamlit 入口 + 导航
│   ├── config/
│   │   ├── defaults.py              # 字典种子、难度、状态常量
│   │   ├── paths.py                 # 全部路径集中管理
│   │   └── settings.py              # config.json 读写
│   ├── database/
│   │   ├── connection.py            # 连接/事务/WAL
│   │   ├── migrate.py               # 迁移器
│   │   ├── seed.py                  # 学科/年级/题型/知识点种子
│   │   └── migrations/001_init.sql
│   ├── models/                      # Pydantic 输入模型
│   │   ├── question.py
│   │   ├── answer.py
│   │   └── paper.py
│   ├── repositories/                # 只此一层写 SQL
│   │   ├── source_repo.py
│   │   ├── question_repo.py
│   │   ├── knowledge_repo.py
│   │   ├── answer_repo.py
│   │   ├── paper_repo.py
│   │   └── system_repo.py
│   ├── services/                    # 业务规则
│   │   ├── import_service.py        # 导入、拆页、缩略图
│   │   ├── page_service.py          # 渲染、坐标换算、裁剪
│   │   ├── question_service.py
│   │   ├── knowledge_service.py
│   │   ├── answer_service.py
│   │   ├── paper_service.py         # 筛选选题、排序、快照
│   │   ├── pdf_service.py           # 学生版/答案版
│   │   ├── backup_service.py        # 备份/恢复/校验
│   │   └── watermark_service.py     # V1.1 水印处理
│   ├── components/
│   │   └── cropper/                 # 单文件 JS 框选组件
│   │       ├── index.html
│   │       └── __init__.py
│   ├── modules/                     # 页面（只管界面，不含业务）
│   │   ├── dashboard/
│   │   ├── import_manager/
│   │   ├── page_editor/
│   │   ├── question_bank/
│   │   ├── knowledge_points/
│   │   ├── answer_manager/
│   │   ├── paper_generator/
│   │   ├── paper_manager/
│   │   ├── backup/
│   │   └── settings/
│   ├── utils/
│   │   ├── ids.py                   # 发号器
│   │   ├── logging_setup.py
│   │   ├── textsim.py               # 重复检测
│   │   └── images.py
│   └── future/                      # 只放占位说明，不写空壳页面
├── data/
│   ├── database/questionbank.db
│   ├── sources/pdf/  sources/images/  sources/text/
│   ├── pages/{source_id}/           # 页面渲染图 + 缩略图
│   ├── questions/assets/            # 题目裁剪图
│   ├── answers/assets/
│   ├── papers/                      # 生成的 PDF
│   ├── backups/
│   └── temp/
├── logs/
├── tests/
├── docs/
├── start.bat / stop.bat / backup.bat
├── requirements.txt
├── config.example.json
├── README.md
└── CHANGELOG.md
```

`app/future/` 只写一个 README 说明未来模块位置，**不生成空壳页面和死按钮**（规格 §2.2 明确要求）。

---

## 五、数据库设计

### 5.1 字典表

**subjects** — `subject_id`(TEXT PK) / `name` / `sort_order` / `enabled`
**grades** — `grade_id`(TEXT PK) / `name` / `level` / `sort_order`
**question_types** — `type_code`(TEXT PK) / `name` / `subject_id`(可空=通用) / `sort_order` / `enabled`

> 题型不写死：数学 6 类、物理 7 类，通过字典表配置，业务代码只读表。

### 5.2 来源与页面

**sources**
`source_id`(PK) / `name` / `file_type`(pdf|jpg|png|text) / `original_path` / `processed_path` /
`file_hash` / `page_count` / `import_time` / `status`(imported|processed|archived) / `notes` / `text_content`

- `file_hash` 建唯一索引：同一文件重复导入直接提示，不重复占空间。
- `text_content` 仅文字录入时使用。

**source_pages**
`page_id`(PK) / `source_id`(FK) / `page_number` / `width_pt` / `height_pt` / `rotation` /
`render_path`(150dpi) / `thumb_path`(60dpi) / `text_content`(可提取文字) / `created_at`
唯一索引 `(source_id, page_number)`。

> 页面渲染图在导入时生成，不在浏览时生成 —— 这是 T420 上「翻页不卡」的关键。

### 5.3 题目

**questions**
`question_id`(PK, Q00001) / `subject_id`(FK) / `grade_id` / `semester` / `chapter_id`(可空) /
`question_type`(FK 字典) / `question_text` / `primary_knowledge_point_id`(冗余，便于列表展示) /
`difficulty`(1-5) / `status`(normal|pending|archived) / `source_id`(FK) / `notes` /
`created_at` / `updated_at` / `deleted_at`

索引：`(subject_id, grade_id, difficulty)`、`(status)`、`(primary_knowledge_point_id)`。

**question_assets**（题目图片区域，一题多张）
`asset_id`(PK) / `question_id`(FK) / `source_page_id`(FK，可空=本地图片) /
`asset_path` / `asset_type`(crop|fullpage|image) /
`x0` / `y0` / `x1` / `y1`（PDF point，原点左上，已应用旋转）/
`page_width_pt` / `page_height_pt` / `rotation` / `render_dpi` /
`sort_order` / `created_at`

> 坐标存**PDF 原生坐标系（point）**，不存像素。这样 150dpi 预览、300dpi 出图都能用同一组坐标重裁，且旋转页面后仍可复现。

**question_knowledge_points**
`question_id` / `knowledge_point_id` / `is_primary`(0/1) / `created_at`
PK `(question_id, knowledge_point_id)`；部分唯一索引保证每题最多一个 primary。

**knowledge_points**
`knowledge_point_id`(PK, K00001) / `subject_id` / `grade_id` / `chapter_id`(可空) /
`parent_id`(自关联) / `name` / `sort_order` / `importance`(1-5) / `notes` / `status`(enabled|disabled)

唯一索引 `(subject_id, ifnull(parent_id,''), name)`。

**chapters**（章节，与知识点分离）
`chapter_id`(PK) / `subject_id` / `grade_id` / `semester` / `name` / `sort_order`

### 5.4 答案

**question_answers**（1:1）
`answer_id`(PK) / `question_id`(FK UNIQUE) / `answer_text` / `source_description` /
`review_status`(none|pending|confirmed|questionable) / `current_version` /
`created_at` / `updated_at`

**answer_versions**
`version_id`(PK) / `answer_id`(FK) / `version_number` / `answer_snapshot`(JSON 全文) /
`review_status` / `source_description` / `change_note` / `created_at`
唯一索引 `(answer_id, version_number)`。

**answer_assets**
`asset_id`(PK) / `answer_id`(FK) / `asset_path` / `source_page_id` / `sort_order`

**question_solutions**（多解法）
`solution_id`(PK) / `question_id`(FK) / `title` / `description` / `is_recommended` / `sort_order`

**solution_steps**
`step_id`(PK) / `solution_id`(FK) / `step_number` / `step_text` / `formula_text` / `asset_path`

> 规格明确：**不要评分要点、不要评分标准**。上一版设计的 `scoring_rubric` 字段全部删除。

### 5.5 试卷

**practice_papers**
`paper_id`(PK, P0001) / `name` / `subject_id` / `grade_id` / `selection_conditions`(JSON) /
`created_at` / `student_pdf_path` / `answer_pdf_path` / `answer_mode`(answer_only|with_analysis) /
`status`(draft|generated|archived) / `notes`

**practice_paper_items**
`item_id`(PK) / `paper_id`(FK) / `question_id`(FK) / `sort_order` / `group_label` /
`question_snapshot`(JSON) / `answer_snapshot`(JSON) / `asset_snapshot`(JSON) /
`answer_status_snapshot` / `full_score`(可空)

唯一索引 `(paper_id, sort_order)`。

> 快照是「历史试卷不被改题影响」的唯一可靠手段。快照只存文本与图片路径，不复制图片文件。

### 5.6 系统

**import_tasks** — `task_id` / `source_id` / `task_type`(import_pdf|render_pages|thumbnails|export_pdf) / `status` / `progress` / `current_page` / `total_pages` / `error_message` / `created_at` / `updated_at`
**system_settings** — `key` / `value` / `updated_at`
**backup_records** — `backup_id` / `kind` / `file_path` / `size_bytes` / `status` / `error_message` / `schema_version` / `created_at`
**audit_logs** — `log_id` / `action` / `target_type` / `target_id` / `detail` / `created_at`
**sequences** — `name` / `value`（发号器，编号永不复用）
**schema_migrations** — 迁移器自带

第一阶段**不建** `students` / `student_answers` / `mistakes` / `mastery_records` / `ai_task_logs`（规格 §16.2）。

---

## 六、核心界面：页面整理

三栏布局：

```
┌──────────┬────────────────────────────┬──────────────┐
│ 缩略图   │      页面预览（可缩放）      │  题目属性     │
│ 竖排列表  │  ┌──────────────────────┐  │ 学科/年级     │
│ 点击跳页  │  │  当前页渲染图 + 选框   │  │ 题型/难度     │
│ 页码标记  │  └──────────────────────┘  │ 知识点        │
│          │  工具栏：缩放 旋转 整页保存 │ 题目文字      │
│          │        框选 撤销 加入题目   │ 已选区域列表  │
└──────────┴────────────────────────────┴──────────────┘
```

**框选方案（已定，含降级）**
- 主方案：`app/components/cropper/` 单文件 JS 组件，用 Streamlit 组件协议（`postMessage`）回传选区。无需 npm 构建，无需 Node。
- 降级方案：组件不可用时，自动切换为「四坐标滑杆 + 实时裁剪预览」，功能等价，只是操作不如拖拽顺手。
- 坐标换算：组件内以显示像素绘制，回传时按 `显示尺寸 / 页面 point 尺寸` 归一化为 point，**避免缩放导致坐标错乱**（规格 §14.4 明确要求）。

**跨页题**
右侧「已选区域」列表累积选区，每项标注 `第 N 页`，可上下调整顺序、删除。保存时全部写入 `question_assets`，`sort_order` 决定 PDF 中的展示顺序。

---

## 七、V1.0 开发任务（本次要做的事）

| # | 任务 | 产出 | 验收方式 |
|---|---|---|---|
| 1 | 项目目录 + requirements + 启动脚本 | 目录骨架、`start.bat` | 双击能启动 |
| 2 | 配置系统 | `config.example.json`、`settings.py` | 改配置生效 |
| 3 | SQLite + 迁移器 + 初始 schema | `001_init.sql`、`migrate.py` | 空库一键建成 18 张表 |
| 4 | 字典种子 | 学科、年级、题型、知识点起始树 | 界面下拉有值 |
| 5 | 数据模型 | Pydantic 校验 | 非法输入被拦 |
| 6 | 主界面 + 导航 | 10 个导航项（未实现项标注阶段） | 能点通 |
| 7 | 日志系统 | `logs/app.log` 滚动 | 关键操作有记录 |
| 8 | 文件存储管理 | 路径统一、唯一命名、相对路径入库 | 换目录不失效 |
| 9 | 基础备份 | 完整 zip（库+文件+配置） | 生成可校验的备份包 |
| 10 | **恢复** | 恢复前先备份、恢复后完整性检查 | 备份→删→恢复→数据完好 |
| 11 | 测试 | `tests/` + 一键自检脚本 | 全部通过 |
| 12 | 文档 | README、数据库说明、CHANGELOG | 可照做 |

**V1.0 不做**：PDF 导入、框选、组卷、PDF 输出（属于 V1.1–V1.3）。

> 注：规格 §18 要求 V1.0 就能「正常备份和恢复测试数据」，所以恢复功能放在 V1.0，而不是最后。

---

## 八、技术风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| **Streamlit 无原生画布，框选难做** | 核心交互不可用 | 单文件 JS 组件（免构建）；V1.1 第一件事就是技术验证；失败自动降级为坐标输入 |
| ReportLab 对 `.ttc` 字体集合支持不佳 | 中文乱码/报错 | 统一用 `simhei.ttf`（单文件），启动时校验字体存在，缺失则回退 `msyh.ttc`+子字体索引 |
| 老 CPU 渲染慢 | 翻页卡顿 | 导入时预渲染 + 缩略图；浏览只读磁盘缓存；不做整本预渲染 |
| 旋转页坐标错乱 | 裁剪错位 | 坐标存 PDF point 且记录 rotation，换算集中在 `page_service` 一处，单元测试覆盖 0/90/180/270 |
| 快照使数据库膨胀 | 长期变慢 | 快照只存文本与路径引用，不复制图片；单份试卷约 50–200KB |
| 一次导入几十份 PDF 阻塞界面 | 界面假死 | `import_tasks` + 后台线程；进度可查、可重试 |
| 用户误删原始 PDF | 题目图片虽在，无法再裁 | 原始文件只读保存，删除入口需二次确认；备份包含 sources |
| 范围蔓延（想加 AI/学生） | 交付延期 | 严格遵守 §2.2，`app/future/` 只留说明文档 |

---

## 九、版本路线

- **V1.0 基础框架**（本次）：目录、配置、数据库、迁移、导航、日志、文件管理、备份恢复、测试。
- **V1.1 导入与页面整理**：PDF/图片/文字导入、页面预览、整页保存、框选、跨页题、水印工具。
- **V1.2 题库与答案**：题目编辑、知识点、难度、搜索筛选、批量改标签、重复提示、标准答案、多解法、答案图片、审核状态、版本。
- **V1.3 组卷与输出**：条件筛选组卷、人工选题、混合、排序、学生版/答案版 PDF、历史试卷与快照、完整备份恢复测试。

每个版本完成后：说明完成内容 → 列出文件 → 跑测试 → 报结果 → 列已知问题 → 等你验收 → 再进下一版。
