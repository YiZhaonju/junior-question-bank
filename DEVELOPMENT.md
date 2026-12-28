# 开发说明书（给接手的模型 / 开发者）

> 这份文档回答一个问题：**在不懂这个项目的前提下，怎样安全地改代码、加功能、跑测试。**
> 它讲的是**长期不变的规则与做法**；当前进度、待办、已知问题的快照在 `docs/HANDOFF.md`。
> 最后更新：2026-11-24 · 对应版本 `APP_VERSION = "1.4.3"` · 基线 `695 passed`

> ⚠️ **开工前第一步（强制）**：每次开始新任务、修改代码、增加功能、修复问题之前，
> **必须先读取并遵守项目根目录的 [`PROJECT_RULES.md`](PROJECT_RULES.md)**——那是长期、全局、
> 强制规则总纲（5 条规则 +「人工审核后才能入库」全项目永久业务红线）。
> 本文档只讲工程约定；与总纲冲突时以总纲为准。任务与规则冲突时不得自行绕过，先找兼容实现。

---

## 目录

1. [五分钟上手](#一五分钟上手)
2. [项目是什么、做到哪了](#二项目是什么做到哪了)
3. [技术栈与运行环境](#三技术栈与运行环境)
4. [目录结构与各层职责](#四目录结构与各层职责)
5. [分层规则（最重要）](#五分层规则最重要)
6. [数据模型与三条硬契约](#六数据模型与三条硬契约)
7. [数据库迁移规范](#七数据库迁移规范)
8. [界面开发规范](#八界面开发规范)
9. [Streamlit 的五个坑](#九streamlit-的五个坑)
10. [测试规范](#十测试规范)
11. [常见任务配方](#十一常见任务配方)
12. [环境坑与排错](#十二环境坑与排错)
13. [调试方法论](#十三调试方法论)
14. [不能破坏的约定（清单）](#十四不能破坏的约定清单)
15. [当前状态与技术债](#十五当前状态与技术债)

---

## 一、五分钟上手

```bash
cd "<项目根目录>/question_bank"

# 跑测试（必须用 .venv 里的 python，系统 PATH 里的没装 pytest）
.venv/Scripts/python.exe -m pytest -q          # 应为 683 passed

# 启动界面
.venv/Scripts/python.exe -m streamlit run app/main.py --server.showEmailPrompt false

# 数据自检
.venv/Scripts/python.exe backup_cli.py --check
```

四个必须先读的文件（**顺序即优先级**）：

| 文件 | 作用 |
|---|---|
| `PROJECT_RULES.md` | **长期、全局、强制规则总纲（最高优先级）**。每次开工前必读：5 条规则 +「人工审核后才能入库」永久业务红线；业务 / 安全冲突一律以它为准 |
| `../outputs/PROJECT_SPEC_PHASE1.md` | **需求唯一来源**。功能需求与它冲突时以它为准，但不得借此绕过上面的红线 |
| `docs/HANDOFF.md` | 当前版本进度、已知问题、接手第一步 |
| `CHANGELOG.md` | 每个版本改了什么、为什么、踩了什么坑。最近一节即当前状态 |

辅助：`docs/DATABASE.md`（表结构）、`README.md`（面向用户的使用说明）。
后续新增的长期规则也必须更新到 `PROJECT_RULES.md`，不能只留在聊天记录或某一处模块注释里。

---

## 二、项目是什么、做到哪了

**本地运行的初中数学 / 物理题库与组卷工具。** 单机、不联网、不登录，数据全在本机。

核心链路：把试卷 PDF 导入 → 洗掉水印 → 把每道题切成图片 → 配答案 → 建题入库 →
按条件组卷 → 出学生版 / 答案版 PDF。

| 版本 | 范围 | 状态 |
|---|---|---|
| V1.0 | 框架、数据库、字典、备份恢复 | 完成 |
| V1.1 / 1.1.1 / 1.1.2 / 1.1.3 | 导入、页面整理、框选、切分、水印、答案采集、题目浏览 | 完成 |
| V1.2 | 题目编辑、多解法、答案版本对比、查重、批量操作 | 完成 |
| V1.3 | 条件组卷、学生版/答案版 PDF、试卷快照 | 完成 |
| V1.4 | 收尾：回归补强、文档统一、测试债清理 | 完成 |
| V1.4.1 / 1.4.2 / 1.4.3 | 实测修复、局域网访问、Win7 浏览器兼容补丁 | 完成 |

**第一阶段功能已闭环。** 下一阶段做什么，先看规格文档，不要自行发挥（见 §14 第 1 条）。

> 2026-11-07 按用户拍板的设计补齐「搜题 / 防重」四个入口（建题前预检、
> 独立搜题页、导入整页弱提示、全库重复体检），见 `CHANGELOG.md` 补记 8。
> 本轮无新增迁移，沿用 V1.4.3 收口，未单独发版。

> 2026-11-08 按用户「在现有基础上尽量少做改动」的要求补齐整卷自动切题：
> `whole_paper_service` 在单页 `layout_service.analyze()` 之上做全卷题号编排，
> 跨页题与答案区按题号对齐，界面在「页面整理」加一个折叠面板，见补记 9。
> 本轮同样无新增迁移、未单独发版。
>
> 2026-11-08 续：按用户三条实测反馈补齐 V1.6 后续优化——题号序列重启判为
> 答案区、逐题裁图浏览与边界编辑、37 条逐页提示归并为折叠分类，见补记 10。
> 本轮同样无新增迁移、未单独发版。

---

## 三、技术栈与运行环境

| 项目 | 值 |
|---|---|
| 语言 | Python 3.11+（实测 3.13.12） |
| 界面 | Streamlit（多页 `st.navigation`） |
| 数据库 | SQLite（WAL 模式，单文件） |
| PDF 读 | PyMuPDF（`pymupdf`） |
| PDF 写 | ReportLab（中文用内置 `STSong-Light`） |
| 图片 | Pillow |
| 校验 | Pydantic v2（仅配置与少量模型） |
| 测试 | pytest + `streamlit.testing.v1.AppTest` |

依赖在 `requirements.txt` / `requirements-dev.txt`。**不要引入新依赖**，除非确实无法用现有库完成，
并且要在 CHANGELOG 里说明理由。

---

## 四、目录结构与各层职责

```
question_bank/
├── app/
│   ├── main.py                入口：set_page_config → bootstrap → st.navigation
│   ├── navigation.py          页面注册（PAGES 字典）与跨页跳转函数
│   ├── config/
│   │   ├── defaults.py        常量、字典默认值、APP_VERSION
│   │   ├── paths.py           所有路径。业务代码禁止硬编码路径
│   │   └── settings.py        config.json 读写与校验
│   ├── database/
│   │   ├── connection.py      连接、事务、查询快捷函数
│   │   ├── migrate.py         迁移器
│   │   ├── migrations/        001_*.sql ~ 007_*.sql（下一个是 008_*.sql）
│   │   ├── seed.py            初始数据（学科/年级/题型/知识点树）
│   │   └── __init__.py        init_database()
│   ├── models/                Pydantic 模型（少量）
│   ├── repositories/          唯一写 SQL 的一层
│   ├── services/              业务规则，返回 ServiceResult（含整卷编排 whole_paper_service、PDF 合并 pdf_merge_service）
│   ├── modules/               界面，一页一目录，暴露 render()；含 question_search/ 搜题页
│   ├── components/            Streamlit 自定义组件（框选）
│   ├── utils/                 ids（发号）、images（dHash）、textsim、logging_setup
│   └── future/                远期模块说明（不实现）
├── data/                      业务数据（不进版本库）
├── docs/                      DATABASE.md / HANDOFF.md / DESIGN_PHASE1.md
├── tests/                     45 个 py 文件（42 个 test_*.py），683 项
├── logs/app.log               运行日志（2MB 滚动 × 5）
├── start.bat / stop.bat / backup.bat
├── browser_patch.py           老浏览器兼容补丁（补 toSorted / URL.canParse）
└── backup_cli.py              命令行备份工具
```

**数据目录布局**（`app/config/paths.py` 定义，数据库只存**相对 `data/` 的 POSIX 路径**）：

```
data/
├── database/questionbank.db
├── sources/{pdf,images,text}/
├── pages/           页面渲染图与缩略图
├── questions/assets/ 题目裁剪图
├── answers/assets/   答案图片
├── papers/           生成的试卷 PDF
├── backups/          备份 zip
└── temp/             临时文件
```

整体搬目录或换电脑，只要 `data/` 跟着走，路径全部有效。这是**不要改**的设计。

---

## 五、分层规则（最重要）

### 5.1 依赖方向

```
modules（界面） ──→ services（业务规则） ──→ repositories（SQL） ──→ connection
        └──────────────────────────────────→ repositories（只读查询可直接用）
```

- **界面层不得写 SQL**，一行都不行。
- **仓储层不得写业务判断**（上限、必填、状态机都放 service）。
- **服务层不得 `import streamlit`**。服务层要能在纯 pytest 里跑。
- 跨页跳转用 `app/navigation.py` 的 `goto_*` 函数，不要在页面里硬编码 url_path。

### 5.2 服务层返回契约

所有对外服务函数返回 `ServiceResult`（`app/services/result.py`）：

```python
from app.services.result import ok, fail

def add_thing(name: str) -> ServiceResult:
    name = (name or "").strip()
    if not name:
        return fail("名称不能为空")          # 失败：说明「用户该怎么改」
    thing_id = thing_repo.create(name)
    return ok("已添加", {"thing_id": thing_id})
```

- 它是 `dict` 子类，所以 `result["ok"]` 和 `result.ok` 都能用。
- 界面统一用 `common.show_result()` 或 `common.flash()` 显示。
- **失败信息要写给用户看**：说清原因和怎么办，不要 `fail("error")`。
- 数量上限、字符串长度这类阈值定义在服务层顶部常量（如 `MAX_SOLUTIONS = 8`），不要散落在界面里。

### 5.3 事务契约

```python
from app.database.connection import transaction

with transaction() as conn:      # 显式 BEGIN IMMEDIATE，异常自动 ROLLBACK
    conn.execute(...)
```

- **连接是 `isolation_level=None`**，Python 不会隐式提交。以为「改了就会存」是错的。
- 嵌套调用会复用外层事务，不会重复 BEGIN，所以服务层可以放心调用仓储层。
- 只读查询用 `query_all` / `query_one` / `query_value`，不必开事务。

### 5.4 仓储层写法模板

```python
"""xxx 表读写。"""
from __future__ import annotations

from app.database.connection import query_one, transaction
from app.repositories.base import row_to_dict, rows_to_dicts
from app.utils.ids import SEQ_XXX, next_id, now_text

XXX_FIELDS = {"name", "note"}          # 白名单，防止上层塞任意字段进 SQL

def create_xxx(**fields) -> str:
    data = {k: v for k, v in fields.items() if k in XXX_FIELDS}
    with transaction() as conn:
        xxx_id = next_id(conn, SEQ_XXX)
        ts = now_text()
        columns = ["xxx_id", *data.keys(), "created_at", "updated_at"]
        conn.execute(
            f"INSERT INTO xxx({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
            [xxx_id, *data.values(), ts, ts],
        )
    return xxx_id

def get_xxx(xxx_id: str) -> dict | None:
    return row_to_dict(query_one("SELECT * FROM xxx WHERE xxx_id = ?", (xxx_id,)))
```

要点：
- **字段白名单**（`XXX_FIELDS`）必须写。`question_repo` 里就有这个模式，防注入也防手滑。
- 一律用参数化查询，**不要 f-string 拼值**（拼表名/列名除外，且必须是常量）。
- 行转字典用 `row_to_dict` / `rows_to_dicts`，不要手写 `dict(row)`（sqlite3.Row 的 `dict()` 不可靠）。

### 5.5 发号与时间

```python
from app.utils.ids import SEQ_QUESTION, next_id, peek_id, now_text

question_id = next_id(conn, SEQ_QUESTION)   # Q00001，必须在事务内调用
preview = peek_id(conn, SEQ_QUESTION)       # 只预览，不占号
ts = now_text()                             # "2026-11-05 11:40:46"
```

- 编号由 `sequences` 表自增，**只增不减、不复用、回滚也不回退**（宁可跳号也不重复）。
- 新增实体要加一个 `SEQ_*` 常量：`("name", "前缀", 宽度)`。
- **不要用 `MAX(id)+1` 或 `AUTOINCREMENT`** 替代它。

---

## 六、数据模型与三条硬契约

25 张业务表 + 1 张 `schema_migrations`（迁移器维护，另有 SQLite 自建的 `sqlite_sequence`）。分组：

| 组 | 表 |
|---|---|
| 字典 | `subjects` `grades` `question_types` `chapters` |
| 知识点 | `knowledge_points` |
| 资料与页面 | `sources` `source_pages` |
| 题目 | `questions` `question_assets` `question_knowledge_points` |
| 标签（迁移 005） | `tags` `question_tags` |
| 答案 | `question_answers` `answer_versions` `answer_assets` |
| 解法 | `question_solutions` `solution_steps` |
| 试卷 | `practice_papers` `practice_paper_items` |
| 系统 | `import_tasks` `system_settings` `backup_records` `audit_logs` `sequences` |
| 编辑器草稿（迁移 007） | `editor_drafts` |

完整字段见 `docs/DATABASE.md`。这里只讲**改代码时必须知道的三条契约**。

### 6.1 坐标契约（改错会整体错位）

- `question_assets` / `answer_assets` 存的是 **PDF point 坐标**，不是像素。
  所以 150dpi 预览和 300dpi 出图共用同一组坐标，任何时刻都能精确重裁。
- `width_pt` / `height_pt` 是**已应用 rotation 之后**的显示尺寸（等价 `page.rect`）。
- 但 `page.get_text("dict")` 和 `page.get_drawings()` 返回的是**未旋转坐标**，
  必须 `bbox * page.rotation_matrix` 才能对齐。
- **裁剪永远回原始 PDF 按目标 dpi 重渲染**，不要放大预览图。

### 6.2 快照契约（试卷不会被改题影响）

`practice_paper_items` 存三份 JSON：`question_snapshot` / `answer_snapshot` / `asset_snapshot`。
入卷时拍一次，之后改题库**不影响已生成的卷子**。

- 需要同步只能显式调用 `paper_service.refresh_snapshot()`，**不要加自动同步**。
- **唯一例外是答案**：先组卷后配答案是常态，快照答案为空时答案版回退读题库当前值，
  并在界面提示。**学生版严格只用快照**，不许回退。
- 快照只存文本与图片**路径引用**，不复制文件，单份试卷约 50–200KB。

### 6.3 答案与题目分离契约

- 答案**不写进 `questions.question_text`**，独立成 `question_answers`（每题最多一条，
  表上有 UNIQUE），历史版本走 `answer_versions`（只追加）。
- `answer_assets.source_page_id` 与题目图的 `source_page_id` **互不约束**。
  「答案同卷」和「答案单独一份」在库里是同一种结构，**不要为两种情况写两套逻辑**。
- 答案与题目同页时，整页出图会把 `answer_assets` 在该页登记的矩形**涂白**
  （用 PIL 白底填充渲染像素，不用 PDF redaction）。

---

## 七、数据库迁移规范

### 7.1 铁律

1. **已执行的迁移文件永不修改**。校验和变化只会告警，但真实库已经按旧内容建好了结构。
2. 新增表 / 字段**只能新增迁移文件**：当前真实库已到 v8，下一个是 `009_xxx.sql`，
   再往后 `009_xxx.sql`……**不要改动或复用已执行的 `001`–`007`**。
3. 文件内每条语句在**同一事务**内执行，失败整体回滚，不留半成品。
4. 迁移在应用启动时自动执行（`init_database()` → `apply_pending()`），不需要手动跑。

### 7.2 新增字段的标准流程

```sql
-- app/database/migrations/008_question_note2.sql
ALTER TABLE questions ADD COLUMN note2 TEXT;
CREATE INDEX IF NOT EXISTS idx_question_note2 ON questions(note2);
```

然后：

1. `app/repositories/question_repo.py`：把 `note2` 加进 `QUESTION_FIELDS` 白名单。
2. `app/services/question_service.py`：需要校验就加校验。
3. `app/modules/question_browser/editor.py`：加控件。
4. `tests/test_migration.py`：`test_schema_version` 是**动态统计文件数**的，一般不用改；
   如果新增了约束，补一条针对性的断言。
5. **不要**去改 `001_init.sql`。

> `ALTER TABLE ... ADD COLUMN` 在 SQLite 上不支持 `NOT NULL` 无默认值、不支持加外键约束。
> 需要强约束时只能「建新表 → 搬数据 → 删旧表 → 改名」，且必须在迁移里显式写事务。

### 7.3 迁移器怎么判断已执行

`schema_migrations(version, name, checksum, applied_at)`。版本号取自文件名前缀。
`current_version()` 返回最大版本号。

---

## 八、界面开发规范

### 8.1 页面骨架（照抄这个结构）

```python
"""一句话说明这个页面解决什么问题。"""
from __future__ import annotations

import streamlit as st

from app.modules.common import (
    ensure_ready, flash, footer, page_header, render_flash, show_result,
)
from app.services import xxx_service

STATE = "xxx"          # session_state 前缀，全局唯一


def _state() -> None:
    st.session_state.setdefault(f"{STATE}_current", "")


def render() -> None:
    ensure_ready()      # 幂等，可重复调用
    _state()
    page_header("页面标题", "一句话说明")
    render_flash()      # 显示上一轮 flash 的结果

    ...

    footer()            # 版本号 + 本地运行提示


# 注意：文件末尾**不要**调用 render()。st.Page(render, ...) 接收的是函数对象，
# 由 st.navigation 在需要时调用。模块级调用会导致每次导入都渲染一遍。
```

注册到导航：

```python
# app/navigation.py
from app.modules.xxx.page import render as xxx_page

PAGE_XXX = st.Page(xxx_page, title="页面名", icon="🧩", url_path="xxx")
PAGES = {..., "分组名": [..., PAGE_XXX]}
```

### 8.2 session_state 命名

统一 `<前缀>_<字段>`，前缀取页面短名（`paper`、`qb`、`editor`、`wm`）。
组件 key 也要带前缀 + 业务 id，避免两个页面撞 key：

```python
st.button("编辑", key=f"edit_{question_id}")
```

### 8.3 结果提示：`show_result` vs `flash`

- **不需要 rerun** → `show_result(result)`，立刻显示。
- **需要 rerun**（例如操作后要清空选区、切页）→ 先 `flash(result)` 再 `st.rerun()`。
  `st.rerun()` 会丢弃本轮已渲染内容，直接 `show_result` 用户什么都看不到。

### 8.4 只读缓存

字典表用 `@st.cache_data`（`common.dict_subjects()` 等）。**改了字典要 `clear_dict_cache()`**，
否则界面显示旧值。

### 8.5 界面不做业务判断

```python
# 错：界面里判断上限
if len(solutions) >= 8:
    st.warning("最多 8 种解法")

# 对：交给服务层，界面只显示结果
result = solution_service.add(question_id, title)
show_result(result)      # 服务层返回 fail("一道题最多保存 8 种解法")
```

---

## 九、Streamlit 的五个坑

这几条**都真实踩过并导致过线上问题**，写新界面前务必看完。

### 9.1 `value=` 在 key 已存在时被忽略

```python
st.number_input("页码", value=page_no, key="nav_jump")
```

只要 `session_state["nav_jump"]` 已存在，`value=` **完全不生效**。
靠「控件值 != 期望值就修正」的写法会形成死循环——V1.1.3 的「翻页按钮点了没反应」就是这个原因。

**正确做法**：打标记，在控件渲染**之前**同步。

```python
def _switch_page(number: int) -> None:
    st.session_state["editor_page_id"] = ...
    st.session_state["editor_page_dirty"] = True      # 只打标记

# 渲染输入框之前
if st.session_state.pop("editor_page_dirty", False):
    st.session_state["nav_jump"] = int(page["page_number"])
```

**同一个模式的第二个用途：删除列表项后清勾选。** 题目从列表消失后，
它对应的 `st.checkbox(key="qb_sel_<id>")` 本轮不再渲染，但 key 还留在
`session_state` 里；`_selected_ids()` 是扫前缀取值的，会把已删的题继续算作选中。
清这个 key 同样不能放在按钮分支（那时 checkbox 早已实例化），
要写 `qb_del_dirty` 标记，下一轮 `render()` **第一行**再 `pop`。
见 `app/modules/question_browser/page.py`。

### 9.2 不能改已实例化 widget 的 key

同一次脚本运行里，widget 一旦渲染过，再改它的 key 会抛
`StreamlitWidgetAlreadyInstantiatedError`（消息里带
`cannot be modified after the widget is instantiated`）。

**真实反例（V1.4.3 实测）**：组卷候选池先渲染一排
`st.checkbox(key=f"paper_pick_{qid}")`，用户点「加入试卷」后又在处理分支里
`st.session_state[f"paper_pick_{qid}"] = False` 想清掉勾选——checkbox 早已实例化，
必然报错。注意 `add_questions()` 已经先执行成功了，所以是「题加进去了但界面报错」，
用户会以为没加上。修法是只打 `paper_picks_dirty` 标记，下一轮 `_candidate_pool`
开头（任何 widget 渲染之前）再统一清，见 §9.1。

所以 9.1 的同步必须发生在**渲染之前**，不能放在点击处理里。

### 9.3 `on_change` / `on_click` 回调里改 widget 状态是合法的

回调在脚本重跑**之前**执行，那时 widget 还没实例化。批量设置 checkbox 只能这么写：

```python
def _select_all(flag: bool) -> None:
    for i in range(len(candidates)):
        st.session_state[f"wm_sel_{i}"] = flag

st.button("全选", on_click=_select_all, args=(True,))
```

同样的理由，**按钮要改 `session_state` 里的候选对象时也应走 `on_click`**：
`whole.py` 的整卷微调按钮若写成 `if st.button(...): apply_edit(plan, ...)`，
题图 / 答案图与坐标 caption 都在按钮之前渲染完了，本轮画面仍是旧值，用户得
再随便点一下才刷新，会以为微调没生效。改在回调里原地改 `plan`，回调先于
脚本重跑，重跑出来的预览天然是新值。回归见
`tests/test_whole_paper_followup.py::test_editor_edit_refreshes_preview_in_the_same_run`。

### 9.4 `st.form` 内的控件提交前不写 session_state

用户改一半切 tab 再回来，改动会**悄悄丢掉**；AppTest 里也拿不到中间值。
编辑类界面用**普通控件 + 显式保存按钮**，key 带业务 id 让 `index=` 生效：

```python
st.selectbox("题型", options, index=current_index, key=f"type_{question_id}")
```

### 9.5 改了代码但浏览器还是旧界面

Streamlit 的模块不会热重载。**改完必须停掉再启动**：

```bash
# 找到占用 8501 的进程
netstat -ano | grep ":8501"
taskkill //PID <pid> //F
```

---

## 十、测试规范

### 10.1 基本约定

- 测试**永不碰真实数据**：`tests/conftest.py` 在导入 `app.*` **之前**把 `QB_DATA_DIR`
  指向临时目录。手写验证脚本时也要自己设，或直接用默认 `data/` 但只做只读操作。
- **所有测试共享同一个临时库**，因此：
  - ❌ 不要断言「库是空的」
  - ❌ 不要断言「编号从 1 开始」
  - ✅ 跨用例的数据污染用 `source_id` / `paper_id` 限定范围
  - ✅ 断言「页面能渲染」「记录数相对变化」而不是绝对值
- 造题统一用 `tests/helpers.seed_question()`，别再各写一份。

### 10.2 服务层测试

```python
def test_add_solution_rejects_blank(db):
    from app.services import solution_service
    result = solution_service.add("Q00001", title="", description="")
    assert not result.ok
    assert "至少填一个" in result.message
```

- 第一个参数 `db` 是 fixture，作用是确保库已初始化。
- **`assert result.ok, result.message`** —— 带上 message，失败时能直接看出原因。

### 10.3 界面测试（AppTest）

```python
_ROOT = Path(__file__).resolve().parents[1]

def _run_page(module: str):
    script = (
        "import sys\n"
        f"sys.path.insert(0, r'{_ROOT}')\n"
        f"from {module} import render\n"
        "render()\n"
    )
    at = AppTest.from_string(script, default_timeout=180)
    at.run()
    return at

def test_xxx_page_renders(db):
    at = _run_page("app.modules.xxx.page")
    assert not at.exception
    assert any("保存" == b.label for b in at.button)
```

要点：
- 用 `from_string`（`from_function` 不带模块级 import，容易出怪问题）。
- 预置状态用 `st.session_state.setdefault(...)`，**不要直接赋值**，否则 rerun 会重置。
- 点击后要 `.run()`，然后**再断言一次没有 exception**。
- 想触发某个按钮：`at.button(key="xxx").click().run()`，所以按钮 key 要稳定。
- **不要为了测试改产品行为**。空试卷不出生成按钮是对的，那就让测试先加一道题。
- **给模块打桩必须用 `monkeypatch`，别写进 `preset` 字符串**。AppTest 从字符串
  exec 脚本，`import app.xxx` 拿到的是主进程 `sys.modules` 里同一个模块对象；
  在 preset 里写 `_pe._draft_form = lambda: None` 会永久改写模块属性，pytest
  不会替你恢复，之后所有用到该模块的用例都拿到桩值。症状很隐蔽：单独跑新文件
  全过，和前一个文件一起跑就集体 `KeyError: 'wp_analyze'`。正确写法是在测试函数里
  `monkeypatch.setattr(page_module, "_draft_form", lambda: None)`，teardown 自动还原。

### 10.4 跑测试

```bash
.venv/Scripts/python.exe -m pytest -q                       # 全量，约 2 分钟（慢机器可到 4 分钟）
.venv/Scripts/python.exe -m pytest tests/test_paper_service.py -q
.venv/Scripts/python.exe -m pytest -q -k "paper or navigation"
```

warning 全部来自第三方（Streamlit 图表调 pandas 的 `inplace`、Pillow 的 `Image.getdata`），
**不是本项目的问题**，不用处理。

---

## 十一、常见任务配方

### 配方 1：新增一个字段

见 §7.2。

### 配方 2：新增一张表

1. 写 `app/database/migrations/00N_xxx.sql`（`CREATE TABLE` + 索引）。
2. 写 `app/repositories/xxx_repo.py`（照 §5.4 模板，加 `SEQ_XXX`）。
3. 写 `app/services/xxx_service.py`（业务规则 + `ServiceResult`）。
4. 加 `tests/test_xxx_service.py`。
5. 更新 `docs/DATABASE.md`。

### 配方 3：新增一个页面

1. 建 `app/modules/xxx/__init__.py`（空）和 `page.py`（照 §8.1 骨架）。
2. 在 `app/navigation.py` 里 `st.Page(...)` 并放进 `PAGES` 的合适分组。
3. **`PAGES` 的顺序就是侧边栏顺序，也是业务流程顺序**。加页面时想清楚它该排在哪：
   现在的顺序是「导入 → 洗水印 → 切题 → 配答案 → 看题 → 组卷」。
4. 加冒烟测试：`_run_page("app.modules.xxx.page")` 断言无异常 + 关键按钮存在。
5. 更新 `README.md` 的流程说明。

### 配方 4：新增题型

题型是**字典表**数据，不是代码分支。要改的地方：

1. `app/config/defaults.py` 的 `DEFAULT_QUESTION_TYPES`（code、名称、所属学科或 None、是否有选项、排序）。
2. `app/services/paper_service.py` 的 `TYPE_ORDER`（决定卷面分组顺序）。
3. `app/services/paper_pdf_service.py` 里答题空间的行数映射（选择题 1 行、解答题 9 行…）。
4. 已有库要生效需要重新 seed 或写迁移插入字典行。

> 物理专属题型（作图 / 实验 / 计算）通过 `subject_id` 字段限定可见范围，不用写 `if subject ==`。

### 配方 5：改试卷 PDF 版式

都在 `app/services/paper_pdf_service.py`：

- `_styles()`：字号、行距、颜色
- `_header_footer(paper, kind)`：页眉页脚。**留空分支逐字保持老排版**；
  自定义文字替换对应默认文字，页码始终保留；`_expand_tokens()` 展开占位符，
  `_draw_fitted()` 负责超宽缩字号 / 截断。占位符清单在
  `defaults.HEADER_FOOTER_TOKENS`，界面 help 与 PDF 共用，加新 token 两边都要改
- `_image_flowable()`：题图缩放（上限是版心高的 62%，`MAX_IMAGE_HEIGHT`）
- `_group_items()`：按题型分组
- `_student_flow()` / `_answer_flow()`：两种卷的排版主流程

**中文必须用 `FONT = "STSong-Light"`**（ReportLab 内置 UnicodeCIDFont）。
不要改成读系统字体文件——换机器会变成方块。

### 配方 6：加一个服务函数

1. 判断它属于哪个 service（按**业务对象**分，不按页面分）。
2. 校验 → 调用 repo → 返回 `ServiceResult`。
3. 上限/阈值定义成模块级常量。
4. 补测试，至少覆盖「正常路径 + 一个拒绝路径」。

---

## 十二、环境坑与排错

| 现象 | 原因与做法 |
|---|---|
| `curl http://127.0.0.1:8501` 返回 502 | 沙箱设了 `HTTP_PROXY`，必须加 `--noproxy '*'` |
| 改了 `.bat` 后中文行报「xxx 不是内部或外部命令」 | bat 必须 **GBK(936) + CRLF**，且**不能加 `chcp 65001`**。cmd 按字节偏移定位下一行，中途换代码页会错位 |
| `timeout /t 2` 报 invalid time interval | `timeout` 被 GNU coreutils 覆盖，改用 `ping -n 3 127.0.0.1 >nul` |
| `wmic.exe` 不可用 | 在黑名单里 |
| 组件 `index.html` 请求 404 | 正常。组件资源要等浏览器会话注册后才挂载 |
| 中文 PDF 用 PyMuPDF `insert_text` 造样本显示成点 | 默认字体不含 CJK。这是**测试样本的局限**，不是产品缺陷 |
| `No module named pytest` | 用错了 python。必须 `.venv/Scripts/python.exe` |
| 端口 8501 被占用 | 有旧实例在跑。`netstat -ano \| grep :8501` 找 PID 后 `taskkill //PID <pid> //F` |
| Windows 上删文件报 `WinError 32` | 句柄未释放。导入流程「先按字节体检，合法才落盘」就是为了避开它 |
| 别的电脑「无法访问此网站」 | Windows 防火墙默认拦截入站。跑一次 `allow_lan.bat`（需管理员）放行 TCP 8501 |
| 局域网地址变了 | 路由器给的是动态 IP，重启后会变。重新跑 `allow_lan.bat` 打印新地址 |
| Win7 浏览器打开一片空白 | **语法坎**：前端用了 ES2022 class static block（`static{}`），**Chrome 94+ / Firefox 93+** 才支持，低版本整包解析失败。Win7 上装 Chrome 109 或 Firefox 115 ESR |
| Win7 弹 `Bad message format` / `toSorted is not a function` | **运行时坎**：Chrome 109 缺 `toSorted`(110+)、`URL.canParse`(120+)。`start.bat` 会自动跑 `browser_patch.py`；仍报错先执行 `.venv\Scripts\python.exe browser_patch.py --check` |

---

## 十三、调试方法论

### 13.1 先复现，再改代码

用户报「点了没反应」这类问题时，**不要凭猜改**。写一个 AppTest 脚本把现象钉死：

```python
# probe.py（放 data/temp/，用完删）
import sys; sys.path.insert(0, ".")
from streamlit.testing.v1 import AppTest
...
at.run()
print("当前页码：", at.session_state["editor_page_number"])   # 确认现象
```

确认「改之前是坏的」，再改，再跑同一个脚本确认「改之后是好的」。
V1.1.3 的翻页 bug 就是这么定位的——不先复现，很容易改了三处、一处都没改对。

### 13.2 用真实数据做冒烟

单元测试用的是临时库，字段可能都是测试造出来的规整数据。
改动涉及列表页 / 出卷这类「真实数据才暴露问题」的地方，跑一遍真实库：

```python
# 只读优先；需要写就先备份，跑完恢复
from app.services import paper_service
for r in paper_service.candidates({}, limit=50):
    print(r["question_id"], r["question_type"])
```

真实库**完整重置过两次**：
1. 2026-11-08 用户确认「清空前那批都是测试数据」后重置一次；
2. 2026-11-10 用户要求「清空数据库、清空不必要的备份，重新开始导入」后再次完整重置：
   先做 13.0 MB 完整备份并复制到**项目外**父目录
   （`../_BACKUP_BEFORE_RESET_20261110_101220.zip`），再把约 147 MB 历史备份 /
   隔离目录 / 旧资料**送 Windows 回收站**（可还原，不是永久删除），
   最后在事务内清空 18 张业务表、归零业务发号器、清 `backup_records`，
   重建空目录。**当时迁移仍是 v7（补记 19 起真实库已升到 v8），字典 218 行、schema 结构没动。**

重置后用户**已重新开始导入正式题库**，业务行数与下一个编号会随导入持续变化。

> **当前状态只有一处真相源：`README.md` §11.6「当前状态快照」**（带实测时间与复核命令）。
> 本文件不再写死任何行数 / 编号 —— 过去把「空库 / 下一个编号」同时写在这里、
> `docs/HANDOFF.md` §九 和 `README.md` 三处，用户一导入就互相矛盾，接手时得逐份核对。
> 动手前一律重新只读盘点，别照抄任何历史快照。

**别把重置后的库当成「可以随便写测试数据」**：要动数据先重新盘点、先备份、再找用户确认。

### 13.3 看日志

`logs/app.log`（2MB 滚动 × 5）。服务层异常、迁移、备份都会记在这里。

---

## 十四、不能破坏的约定（清单）

> **本清单是工程实现约定，服从 [`PROJECT_RULES.md`](PROJECT_RULES.md) 的业务 / 安全红线。**
> 开工前先读总纲；若某条硬约定与总纲冲突，以总纲为准并回来修订本条。
> 总纲 §七 登记的 5 项「人工审核后才能入库」冲突，已于 2026-11-13 补记 19 全部整改；
> 现状已合规。改动任何入库链路前先看硬约定 40，不得退回「一键直接写题库」。

改代码前逐条对照，任何一条都曾经导致过 bug：

1. **不擅自扩大范围**。规格 §20.2 明确禁止。历史上「自动切分」「答案采集」都是先问用户后做的。
2. **界面层不写 SQL**；**服务层不 import streamlit**。
3. **坐标**：`width_pt/height_pt` 是旋转后的显示尺寸；`get_text("dict")` 返回未旋转坐标，要乘 `rotation_matrix`。
4. **裁剪回原 PDF 重渲染**，不放大预览图。
5. **先出图落盘、再写库**；写库失败要删掉刚出的图，不留孤儿文件。
6. **查重必须在建记录之前算**（带 `exclude_id`），否则会把自己查成重复。
7. **答案不写进 `question_text`**。
8. **`answer_assets` 与题目图的 `source_page_id` 互不约束**，不要为两种来源写两套逻辑。
9. **原文件永不修改**。水印只处理副本；抹白用 PIL 填充像素，不用 redaction。
10. **每题最多一条 `question_answers`**，历史走 `answer_versions`。
11. **编号用 `sequences`**，只增不减、不复用、回滚不回退。
12. **试卷快照不自动跟随题库**；学生版严格只用快照，答案版才允许回退读题库。
13. **UNIQUE 约束下重排必须两步走**（先负数占位再落位）：
    `solution_steps(solution_id, step_number)`、`practice_paper_items(paper_id, sort_order)`。
14. **已执行的迁移文件永不修改**。
15. **`.bat` 保持 GBK + CRLF**，不加 `chcp 65001`。
16. **PDF 中文用内置 `STSong-Light`**，不读系统字体文件。
17. **卷面顺序 = 题型分组 + 组内题号升序**。`list_questions` 是 `created_at DESC`（新题在前），
    直接拿来当卷面顺序会得到倒序卷子，卷面编号和题图里的题号对不上。
18. **切分的「第一题上方内容」只并分节标题，用字号判断，不用中文关键字**。
    测试样本里的中文会被 PyMuPDF 写成「·」，靠文字匹配等于只在真实文件上生效。
19. **`server.address` 必须是 `0.0.0.0`**，否则只有本机能打开。
    配合 `allow_lan.bat` 加的防火墙规则（`remoteip=localsubnet`，只开本地子网），
    两者缺一别的电脑都连不上——这是「局域网访问」的两个必要条件。
20. **改前端框架版本后必须重跑 `browser_patch.py`**。Win7 能装的最后一个 Chrome 是 109，
    它缺 `Array.prototype.toSorted`（110+）和 `URL.canParse`（120+），
    缺了远程电脑会弹 `Bad message format`。`start.bat` 每次启动会自动重打补丁，
    但 `pip install -U streamlit` 会把 `static/index.html` 换掉，所以**升级后先手动跑一次**
    `.venv\Scripts\python.exe browser_patch.py`，再让远程刷新。
    补丁只加缺失方法（带 `typeof` 守卫），不影响新浏览器。
21. **软删除必须处处过滤**。`questions.deleted_at` 非空即「不在题库」：
    `list_questions`、`questions_on_page`、`list_source_questions_ordered`、
    `duplicate_service` 都带 `deleted_at IS NULL`。实测漏过一处
    `page_repo.questions_using_page()`，结果题目删光了资料文件仍提示
    「被 N 处题目引用」。新增任何数题 / 列题的 SQL 前，先问「要不要排除回收站」。
22. **永久删除是墓碑化，不是 `DELETE FROM questions`**。
    `practice_paper_items.question_id` 有外键且无 ON DELETE 动作，历史试卷会挡住
    物理删除；试卷快照又只存图片**路径**，删文件会让老卷子缺图。所以
    `_purge_questions()` = 只删不被试卷引用的图片 + 清空子表与题文 + 写 `purged_at`，
    保留空壳行。`purge_expired_deleted()` 挂在主入口按天节流，
    `RECYCLE_BIN_DAYS = 15`，所有列题查询都要排除 `purged_at IS NOT NULL`。
23. **自定义标签走关联表，不写进 `questions`**。
    `tags` 是全局字典（`name COLLATE NOCASE UNIQUE`，颜色取 `TAG_COLORS`），
    `question_tags` 是 `(question_id, tag_id)` 多对多，一题多标签靠这张表；
    不要加 `tag1/tag2` 列，也不要按学科拆字典。`list_questions(tag_ids, tag_mode)`
    的 `all` 用 `GROUP BY question_id HAVING COUNT(DISTINCT tag_id) = ?`。
    所有数「在用题数」的 SQL 都要同时排除 `deleted_at` / `purged_at` 非空的题
    （见硬约定 21/22）。**墓碑化不删 `questions` 行，CASCADE 不触发**，
    所以 `question_repo.purge_questions()` 必须显式 `DELETE FROM question_tags`；
    删标签只解绑、不删题。标签名是用户输入且会拼进
    `st.markdown(..., unsafe_allow_html=True)` 的彩色徽章，必须走
    `common.badge()` 的 HTML 转义，别直接 f-string 拼接。
24. **同一页面不同区块的筛选器各自独立，不要跨区块读 widget key**。
    组卷页「自动组卷」区用 `paper_auto_tags` / `paper_auto_tag_all`，
    「候选池」用 `paper_cand_tags` / `paper_cand_tag_all`，作用域要写在
    caption / help 里。曾在 `_auto_pick()` 里读 `cand_tags`，用户没滚到
    候选池时值为空、界面上又完全看不出这层关联，等于自动抽题不支持标签。
    两个 `multiselect` 也不能共用同一个 key（同 key 渲染两次会冲突）；
    真要联动就显式写状态，别靠「反正 session_state 里应该有」。
25. **自定义页眉页脚是试卷级元数据，不是题目快照**。
    `practice_papers.header_text` / `footer_text` 留空 = 逐字沿用原来的
    卷名 / 版本·日期 / 页码；非空 = 替换对应文字，但**页码永远保留**
    （自定义页脚没写 `{页码}` 时右下角自动补 `第 N 页`，规格 §13.5）。
    单行、上限 `MAX_HEADER_FOOTER_LENGTH`，`set_header_footer()` 会把换行折叠成空格；
    PDF 用 `_draw_fitted()` 缩字号，别拿长文本直接 `drawCentredString`。
    这份设置存在 `practice_papers` 上，**不进 `practice_paper_items` 快照**，
    所以改完重新导出即生效，不需要「刷新快照」。生成按钮必须先落库再出 PDF，
    否则老师改完直接点生成，印出来还是旧页眉。
26. **搜题 / 防重走全库统一引擎，结论只提示**。
    `duplicate_service.find_similar()` 是四个入口（建题前预检、独立搜题页、
    导入整页弱提示、全库重复体检）唯一的判定点，图片 dHash 与规范化题干文字
    两路取较高分，阈值一律读 `defaults.DUP_HIGH / DUP_POSSIBLE`，别写第三套数字。
    `question_repo.fingerprint_rows()` 必须同时排除 `deleted_at` / `purged_at`
    （硬约定 21/22）；老 `similar_to()` 曾被 `source_id` 卡在同一份资料内，
    跨试卷查不到重复，别再退回那个范围。题干前 12 字（`DUP_PREFIX_LEN`）
    只用于候选召回，**前缀相同不是判重结论**，必须走全文精排。本期不做 OCR：
    文字版 PDF 靠 `text_provider.region_text()` 读自带文字层（旋转页要乘
    `rotation_matrix`），扫描件靠 dHash 兜底。规格 §5.5 / §7.4：只提示，
    不得自动合并或删除；预检的「跳过」是默认不勾的 checkbox，勾选下标由
    `precheck.render_panel()` 返回。全库体检界面只显示前
    `DUP_MAX_HEALTH_PAIRS` 对，CSV 必须导出完整报告，并按
    `(-score, 题号A, 题号B)` 稳定排序，否则 set 迭代顺序会让两次结果不一致。
27. **整卷自动切题是编排层，不要改底层建题链路**。
    `whole_paper_service.analyze_source()` 只产出候选 `groups` / `answer_groups`，
    落库仍走 `question_service.create_batch(draft, groups, answer_groups=...)`；
    `RegionDraft` 自带 `page_id`，一个 group 里放多页区域就是跨页题，别为此加新表、
    新快照或新的建题服务。复用单页 `layout_service.analyze()` 时必须显式传
    `whole_paper=True`：只有它才返回 `anchor_numbers` / `anchor_points` / `leading`
    并切出第一个题号上方的残段（单页模式丢弃这段是刻意的，别顺手改掉，否则现有
    「自动切分本页」用例会挂）。答案区用「参考答案与试题解析」标题分界，只按题号
    对齐答案、**绝不建题**（答案区常把原题重印一遍）；题号倒退、整页无题号、题号
    不连续一律并到上一题并列出 warning 让人复核。题号正则要区分中文全角分隔符与
    半角小数点：`14．2002 年…` 是题号，`3.5` 不是。分析只读 PDF 文字层，不写库、
    不落盘、不自动建题；勾选「跳过」时 groups 与 answer_groups 必须一起按下标过滤，
    否则答案会挂到别的题上。本期不接 AI / OCR，只留 provider 口子。
28. **AppTest 里给模块属性打桩必须用 `monkeypatch`**。
    `AppTest.from_string()` exec 出的脚本与主进程共用 `sys.modules`，在 `preset`
    字符串里写 `_pe._draft_form = lambda: None` 是永久改写，pytest 不会还原；
    后续用例会集体拿不到按钮（表现为 `KeyError: 'wp_analyze'`），且单独跑新文件
    又是全过，极难定位。用 `monkeypatch.setattr(module, name, stub)`，teardown
    自动恢复。详见 §10.3。
29. **整卷面板的编辑与提示都走「回调 + 折叠」，不要平铺**。
    微调按钮用 `on_click=_on_edit_click` 在脚本重跑前原地改 `plan`
    （`st.session_state` 里是对象引用，原地改才跨 run 保持），本轮重跑的题图 /
    caption 就是新值；写成 `if st.button(...): apply_edit(...)` 会慢一拍。编辑区域
    不换 `plan["token"]`，否则改一次坐标就丢掉当前选题与跳过状态。提示必须走
    `whole_paper_service.group_warnings()` 归并后折叠展开，主区只留一行摘要，且
    `sum(group["count"]) == len(plan["warnings"])`，不能靠截断把明细丢掉。
    题号重启判答案区是「标题优先、序列重启兜底」的启发式，分界依据要写进
    `split_reason` 让人复核，别静默决定。

30. **整卷自动切题是「页面整理」的主工作流，单页手工整理是进阶折叠区**。
    中间栏 `col_main` 由 `page.COL_RATIOS` 给足宽度（左右栏 / 侧边导航压窄见硬约定
    31），顶部默认铺开 `whole.render_panel()`，按「① 分析整份资料 → ② 多题双列
    批量核对 / 调整 → ③ 决定保存到题库」三段排布；
    `st.expander("单页手工整理…", expanded=False)` 收起原来的
    逐页框选、待建区域、查重预检与各建题按钮。右栏只留共用的「题目属性」。
    `draft` 必须先在右栏 `_draft_form()` 拿到再渲染中栏：`st.columns` 的列容器
    **可以按任意顺序写入**，视觉左右顺序仍由 `columns()` 定义决定，不要为了
    「先左后右」把属性表单复制两份。`draft is None` 时中栏只出提示并提前 return，
    绝不能把 `None` 传给 `create_batch()`。落库按钮文案固定为
    `保存到题库（N 道）`，`key="wp_build"`；分析、拖框、勾选跳过都不写库。
    整页拖框预览跟随工具栏 `zoom`，只改 dpi、不改任何 PDF point 坐标。
31. **整卷核对是「多题双列同屏 + 单容器滚动」，不是一题一屏**。
    `whole._grid()` 用 `build_grid_rows(plan)` 把整卷摊成「一行一题」，全部题
    一次性渲染在**同一个** `st.container(height=GRID_HEIGHT_PX)` 里，每行
    `st.columns(2)` 左题图右答案图。左右各放一个独立滚动容器会导致滚动不同步、
    题号对错行，别拆成两个容器。每行就地放「跳过第 N 题」勾选和 4 个 ±10pt
    整题上下边界按钮（`QUICK_ACTIONS`）；批量粗调用 `apply_edit_ends()` 只动
    首块 y0 / 末块 y1，跨页题中间区域不动。按钮走 `on_click=_on_grid_edit_click`
    在重跑前改 plan，且不换 `plan["token"]`，勾过的跳过不会丢。跳过勾选只从网格
    每行读，不要另外再渲染一份「逐题清单 / 跳过」，否则同 key checkbox 会冲突。
    网格一次出几十张图，`_crop_cached()`（`lru_cache`，key 含文件指纹 + 页 +
    坐标 + dpi）必须保留，否则每次勾选 / 粗调都要重开整份 PDF 几十遍，实测
    4.3s/次 → 1.5s/次；文件重处理时靠 `_source_stamp()` 让缓存自动失效。
    精细调整（整页拖框 / 区域搬运）降级为可选折叠区，按钮文案用「上沿 / 下沿」
    与网格的「上边 / 下边」区分，别让两套控件重名。版面宽度集中在
    `app/modules/common.py::layout_css()`（`SIDEBAR_WIDTH_PX` /
    `CONTENT_MAX_WIDTH_PX`），三栏比例集中在 `page.COL_RATIOS`，不要散落字面量。
    > **已被取代（2026-11-10）**：主区已换成整页多框画布（硬约定 33），
    `_grid()` 只保留为兼容入口，逐题网格与 ±10pt 行内粗调按钮不再是默认界面；
    本节保留用于理解仍在的 `build_grid_rows()` / `apply_edit_ends()` 等旧函数。
32. **`PDF_QUESTION_ANSWER_EDITOR_SPEC.md` V1.1 分阶段实施，阶段 0 报告后等确认**。
    §15 明确「禁止一次性开发全部功能，每阶段完成后测试」；§2 是最高优先级：
    只改主内容区内的 PDF 编辑模块，**导航菜单 / 图标 / 层级 / 点击行为 / 展开收起
    一律不动**（本系统也没有规格 §2.1 B 写的独立顶部导航与用户信息区，别硬造）。
    2026-11-09 用户裁决：左右**同步滚动**（不按 §5.3 做独立滚动）、侧栏可只改 CSS
    宽度压到 160px 且正文占满、草稿持久化**要新增 007 迁移**、匹配关系只在候选
    计划内改配对（不建独立 Match 表）。另外按 §7.3 不把多页拼成一张图，按页独立
    画布、坐标原样按 `page_id` 存。阶段 1 已落地：`WORKBENCH_MODES` /
    `MATCH_FILTERS` / `MATCH_PANEL_EXPANDED` / `plan_status_counts()` /
    `_status_bar()` / `_toolbar()` / `_match_panel()` / `_on_locate()`，
    新增 `tests/test_editor_workbench.py`（15 项），阶段 1 基线 399 passed；
    阶段 2–5 按同一裁决连续做完（见硬约定 33 / 34），阶段 5 收口时基线 470 passed。
    > **裁决已被后续需求覆盖（2026-11-10，补记 14）**：用户 V1.2 明确要求
    「左右 PDF 独立滚动 / 独立翻页 / 独立缩放」，本条的「同步滚动」不再适用，
    改按硬约定 35；其余三项（侧栏 160px、007 迁移、候选计划内配对）与
    「不拼长图」仍然有效。

33. **主区是「一页多框」双栏画布，不是一行一题裁图**（规格阶段 2/3）。
    用户 2026-11-09 明确「我要在一个 PDF 页面上同时出现几个框，不是分成题目一区域、
    题目二区域」。`canvas.py` 把 `owner_ids(plan)`（候选计划下标，与显示题号解耦）
    经 `page_buckets()` 按页反聚合，左右各一张**整页 PDF 图**上叠出该题涉及的所有框；
    `apply_page_rects()` 一次写回一页的全部框（`mirror=True` 镜像清答案只为兼容
    旧测试保留，V1.2 界面传 `False`，删题框不再误删答案区域）。
    `CANVAS_BATCH_SIZE = 8` 是旧「按题分批」兼容常量；V1.2 起主画布按硬约定 35
    改为**左右各一个** `st.container(height=...)`、按各自页面分批，别为了「全显」
    把几十页图片和组件全铺出来；`page_buckets()` / `apply_page_rects()` 的
    一页多框反聚合仍然成立。组件协议是
    `rects / types / seq / owners / selected_owner`，配 `labels / readonly /
    highlight_owner`；`seq > 0` 才回写，首帧 / AppTest 默认空值绝不能清空候选框。
    2026-11-11 起主画布恒传 `readonly=False`（硬约定 36），检查模式已取消；
    组件级只读协议仍留给其它调用方，只读点击不递增 `seq`。
    `push_history()/undo()/redo()` 以「一次完整编辑操作」为单位，只快照
    `groups / answer_groups / items / matches`，不把撤销栈落盘。
34. **人工配对在候选计划内改，草稿只存事实字段**（规格阶段 4/5）。
    `plan["matches"][i]` 只有三种值：`None` 自动同号、`int` 人工指定答案组下标、
    `matching.MATCH_CLEARED = -1` 解除匹配；**不建独立 Match 表**。
    `matching.resolve_answer_groups(plan, kept)` 是保存链路取答案的**唯一出口**，
    不要在 `create_batch()` 之前另写一份下标过滤，否则跳过中间题时答案会错位。
    `007_editor_draft.sql` 的 `editor_drafts` 一份 `source_id` 一行、UPSERT 覆盖，
    级联到 `sources`；**草稿是编辑中间态，不是题库数据**，点「保存到题库」成功后
    必须 `draft_service.clear_plan()`。`sanitize()` 白名单排除 `_undo` / `_redo` /
    `saved_at`，否则内容指纹会因保存时间自激循环。`load_plan()` 遇坏 JSON /
    `schema_ver` 不符 / 结构不全一律返回 None，绝不把半截计划塞给界面。
    Streamlit 没有浏览器定时器，**别宣称是后台定时自动保存**：最后一次改动由
    下一次交互重跑或「保存草稿」（`force=True`）兜底写入。
35. **V1.2 左右独立、区域与题目对象分离、新框人工指定题号**（2026-11-10 补记 14）。
    `canvas.INDEPENDENT_SCROLL = True`：左右各一个 `st.container(height=...)`、
    各自 `side_state_key(signature, side, field)` 管页码 / 缩放 / 定位 key，
    改一侧绝不写另一侧。点框只调 `set_locate_pending()` 给**对侧**留一次性
    `locate` 标记，目标侧 `consume_locate_pending()` 消费即清；浏览器滚动不写
    状态，因此不会形成来回触发的同步循环。`locate_target()` 多区域优先主区域，
    没有对应对象返回 `None`，界面必须提示且**绝不跳到别的题**。
    `regions.py` 全是纯函数：`items[i]` 是题目对象、`groups[i]` /
    `answer_groups[i]` 是它的多块区域，区域带稳定 `rid`（`ensure_region_ids()`
    惰性补齐、幂等），`delete_region()` 只 pop 一块、`delete_question()` 才删整题
    且界面必须二次确认；`MIRROR_DELETE_TO_ANSWER = False`，删题框绝不误删答案区域。
    组件空白处新拖的框 `owner=None`，由 `collect_unowned_rects()` 收进
    `plan["pending_regions"]`，**必须**经 `regions.assign_pending()` 由用户明确
    「添加到已有题目」或「创建新题目（手输题号 + 冲突检查）」才落位；答案侧只能
    关联已有题目、编号继承题号，绝不按框选顺序 / 页序自动编号、不重排题号。
    `rid` / `pending_regions` / 发号器都是**编辑期元数据**：`create_batch()` 只取
    `page_id/x0/y0/x1/y1` 五个坐标字段，因此**零新表、零迁移**；但它们是编辑事实，
    必须进 `draft_service._PLAN_FIELDS` 白名单，否则刷新草稿后 rid 重复发放、
    待归属框凭空丢失。

36. **整卷画布恒可编辑、答案队列批量确认与已确认沉底**（2026-11-11 补记 15）。
    用户明确「自动整卷切题页面，不需要检查模式」：`whole.WORKBENCH_MODES` /
    `wp_workbench_mode` / `canvas.READONLY_IN_CHECK_MODE` 全部取消，
    `render_canvas()` 不再有 `mode` 参数，主画布 `readonly = False` 恒可拖框；
    `crop_selector` 的 `readonly` 协议只留给其它调用方，别在主画布传 True。
    答案整理页的批量确认唯一出口是 `answer_service.confirm_many()`（去重、
    跳过没配答案的题、逐题复用 `set_status()` 保留审核日志），勾选状态用
    `SELECT_MARKER_KEY` 在下一轮渲染前同步，别在 widget 已实例化后写同名 key。
    待配队列必须用 `answer_service.order_queue()` 稳定分区：未确认保持原试卷
    顺序在前、已确认保持原相对顺序在后（`QUEUE_COL_RATIO = 0.66` 是原 1.1 缩 40%）；
    只有 `review_status == "confirmed"` 算已确认，别把「有疑问 / 待核对」也沉底。
    这三项都**零新表、零迁移**，只改 `question_answers.review_status` 现有值。

37. **多份 PDF 合并是「纯内存编排 + 明确导入」，不绕开原导入链路**（2026-11-11 补记 16）。
    题目册与答案册是两个文件时，`whole_paper_service.analyze_source()` 只认一个
    `source_id`，必须先在「资料导入 → 合并 PDF」合成一份（**题目在前、答案在后**）。
    `pdf_merge_service.merge_pdf_bytes()` 只返回 PDF 字节与 `segments`，**不落盘、
    不写库、不改原始字节**；唯一写库出口是 `merge_and_import()` 或界面预览区
    点「导入到资料库」，两者都调 `import_service.import_pdf()`，绝不另建资料表、
    不另写页面记录、不新增迁移。用 PyMuPDF `insert_pdf()` 整页搬运，页面尺寸 /
    旋转 / 自带文字层原样保留，切题与框选的坐标契约不变；每段写一个一级书签
    指向起始页。顺序调整走 `on_click` 回调改**普通 state**（别写 `merge_upload` /
    `merge_sources` 这类 widget key），预览用 `item_signature()` 内容指纹，
    换文件 / 换顺序即失效，别拿旧 bytes 去导入。合并失败不产生临时文件、
    不产生半条资料。真实卷复核：27 页数学卷拆成 9 + 18 页再合并，
    `split_page` 仍是 10、26 题 / 26 答案全部对齐。

38. **整卷双栏画布两栏都能翻完整页数，但默认停页按侧别不同**（2026-11-11 补记 17）。
    用户反馈「答案栏看不到前几页、题目栏看不到后几页」：根因是 `page_buckets()`
    只反聚合有框的区域，题目侧只有题目区页、答案侧只有答案区页。修法一律走
    `canvas.full_page_buckets()`，用**完整 `page_map`**（`page_repo.list_pages()`）
    给每侧补齐无框页（仍是整页 PDF 图 + 可拖新框的画布），左右可选页都是 1..N；
    禁止再把 `page_buckets()` 的结果直接喂 `page_batches()` 驱动主画布。
    默认页由 `default_page_choice()` 按侧别给出：左第 1 页、右答案区首页
    （`answer_start_page()` 优先 `plan["split_page"]`，老草稿退回第一个答案区域页，
    越界 / 无答案退回第 1 页）；只在 widget key 缺失或值已不在选项里时写，
    绝不覆盖用户手选的页码或「全部页面」。V1.2 的左右独立滚动 / 翻页 / 缩放、
    点击一次性联动定位、草稿白名单全部保留；**零新表、零迁移**。真实 27 页卷复核：
    左右各 28 个下拉项、左默认 p1 / 右默认 p10、左能翻到 p27 / 右能翻到 p1
    且互不串扰；`tests/test_canvas_full_pages.py` 22 项钉死。

39. **学生版 / 教师版配套导入是独立增量包，解析纯内存、写库只有一个出口**
    （2026-11-13 补记 18）。`app/services/pair_import/` 与
    `app/modules/import_manager/pair.py` 是新增旁路，`navigation.PAGES` / 当时 10 个页面 /
    原有 5 个导入标签 / 全局 CSS / 数据模型一行未动；普通单份 PDF 绝不强制改走
    新流程（`should_use_pair_flow()` 只在「≥2 份且角色判定置信度 ≥0.6」时返回 True），
    解析失败由 `fallback_target()` 与界面「退回原有导入」回到 `import_pdf`。
    `probe/structure/roles/knowledge/matching/service` 全部纯内存、不读库、不落盘、
    不 import streamlit；**唯一写库出口**是 `adapter.import_plan()`，且必须预览确认后
    才调用，内部仍走 `import_service.import_pdf()` → `question_service.create_batch()`
    → `answer_service.save_text()`，后处理失败软删除回滚本轮题目。匹配键一律是
    「模块标题正文 `normalize_label()` + 题号」，**PDF 页码只用于溯源、绝不参与匹配**；
    精确键多候选 / 无答案 / 模糊命中一律进待检查，答案留空并标 `questionable`，
    绝不编造、绝不自动确认。动态知识点候选只展示「名称 + 来源文件 + 识别依据」，
    存进 `system_settings` 的 JSON 证据里，**不改写 `knowledge_points` 字典、
    不自动合并、不自动挂题**。重复导入靠 `pair-v1:` 计划签名拦截，不覆盖已有题目。
    **补记 18 当时零新表、零迁移，真实库仍 v7**（补记 19 起升到 v8，且该入口已改为先提交待审核，见硬约定 40）。真实样本（学生版 11 页 / 教师版 19 页）：
    6 模块 / 49 题 / 49 答案全部匹配；模块编号不一致（学生版「模块五」= 教师版
    「模块六」）靠标题正文对齐，证实不能按序号或页码配对。

40. **规则2 待审核区是自动识别结果的唯一落点，`confirm_selected()` 是唯一入库出口**
    （2026-11-13 补记 19，对应 `PROJECT_RULES.md` §七 5 项整改）。整卷自动切题的
    「提交待审核（N 道）」与配套导入的「提交待审核（N 道）」一律只调
    `review_service.submit_whole_paper()` / `submit_pair()`，把候选计划、两份原件
    PDF（BLOB）与逐题 `pending` 行写进 `008_review_queue.sql` 的三张表，
    **绝不调用 `question_service.create_batch()`**。「待审核」页是第 11 个页面，
    左原始 PDF 页图 / 右识别结果并排，题干 / 答案 / 解析 / 知识点候选 / 答案配对
    都能人工修正且只写待审核区；默认一个题都不勾，用户明确勾选 + 主动点
    「确认入库」后，`confirm_selected()` 才复用既有 `create_batch()` /
    `answer_service.save_text()` 写正式题库，失败软删除回滚本轮已建题。
    未选 / `pending` / `rejected` / `done` 一律不建题，重复确认不产生重复题。
    **绝不改 `questions.status` 语义、绝不改 `list_questions()` 默认值**：真实库里
    26 道生效题的 status 全是 `pending`，改默认值会让正式题集体消失（规则1/4）。
    单页手工框选建题链路不受影响、旧 10 个页面一个不少；008 只新增三表，
    旧表结构与历史数据一行未动。规则3 仍成立：无依据答案留空、标 `questionable`，
    答案永不自动 `confirmed`。真实库副本端到端冒烟钉死「提交不入库 / 确认才入库」。

---

## 十五、当前状态与技术债

### 15.1 状态

- 测试基线：**695 passed, 6 warnings**（约 5 分钟）
- 真实库迁移版本：**v8**（`008_review_queue.sql` 已于 2026-11-13 补跑，待审核三表已建）
- 代码规模：`app/` 约 20,800 行 Python

### 15.2 已知技术债

| 项 | 说明 | 建议 |
|---|---|---|
| 大文件 | `question_service.py`(683) / `page_editor/page.py`(651) / `answer_service.py`(468) 偏大 | 拆分时保持对外函数签名不变，先补测试再拆 |
| 自动备份调度 | `backup.keep_daily/weekly` 配置项存在但**没有定时器**，靠 `backup.bat` + 计划任务 | 要做的话优先考虑「启动时检查上次备份时间」，避免引入后台线程 |
| 组卷配比 | 条件抽题只按题型配额，不保证知识点分布 | 需要时在 `paper_service.auto_build` 里加二次分配 |
| 答案图排序 | 一题多张答案图按添加顺序，不支持拖动 | `sort_order` 字段已存在，缺界面 |
| 分栏切分 | 自动切分对左右分栏不可靠，只提示不改 | 需要投影分析，改动面较大，先和用户确认 |
| 组件测试 | 框选组件的拖拽无法自动化 | 只能人工验收；改动时格外小心坐标换算 |
| 待审核区真机手感 | 审核页的原始 PDF 并排对照、逐题勾选、修正保存、确认入库只在 AppTest 与真实库副本验证过 | Chrome 109 人工验收；批次超 120 题时逐题勾选只显示前 120 道，需要时再分批
| 扫描件题干 | 本期搜题不接 OCR，纯扫描件 / 图片导入没有题干文字，只能靠题图 dHash 反查 | 要接时只换 `text_provider.region_text()`，四个入口不用改；Win7 老机器别引入本地 OCR 运行时 |
| 配套导入未接 OCR / AI | `probe.is_text_layer_usable()` 只判文字层是否够用；不足时只提示「请改用原有导入」，不上 OCR；答案提取是纯规则 + 相似度，不做 AI 推测 | 要接时只换 `probe.read_lines()` / `structure._extract_answer()`，别改匹配与写库链路；Win7 老机器别引入本地 OCR 运行时 |
| 整卷切题依赖文字层 | 题号来自 PDF 自带文字层，纯扫描件 / 左右分栏 / 题号非行首的卷子认不出来 | 优先用「自动切分本页」逐页处理；要接 OCR 先补 `text_provider`，别改编排器 |
| 答案区分界是启发式 | 没有「参考答案与试题解析」标题时，靠「题号连续到 5 以上后又从 ≤2 重启且后续页继续递增」推断；答案区题号不重启、或正文里出现伪题号序列时仍可能判错 | `split_reason` 已写清依据，界面列为可复核项；真判错时让用户手工指定分界，别悄悄自动纠正 |
| 一页多框按页分批（V1.2 起左右独立） | 左右各按自己的页面分批、每侧一个 `st.container(height=680)`；选「全部页面」会把该侧所有页一次性铺进滚动容器 | 长卷（40+ 页）首次出整页图仍偏慢；真机 Chrome 109 的独立滚动手感未验收，调 DPI / 批次前先实测 T420 首帧耗时 |

### 15.3 交接前的自检清单

```bash
.venv/Scripts/python.exe -m pytest -q          # 应为 683 passed
grep -n "APP_VERSION" app/config/defaults.py   # 版本号已更新
.venv/Scripts/python.exe backup_cli.py --check # 完整性 ok / 外键 0 / 缺失文件 0
```

再确认：

- [ ] `CHANGELOG.md` 加了本版章节（完成内容 / 新增文件 / 修改文件 / 测试结果）
- [ ] `README.md` 的功能清单与流程已同步
- [ ] 新增表/字段已写进 `docs/DATABASE.md`
- [ ] `docs/HANDOFF.md` 的版本进度表、已知问题、基线数字已更新
- [ ] 临时脚本（`data/temp/`）已清理，`data/papers/` 没有冒烟残留
- [ ] 真实数据没被动过

---

## 附：一句话记住这个项目

> **PDF 进来切成图，图和答案进库，按条件抽出来重新排成 PDF。**
> 中间所有环节都围绕一件事：**坐标要准、文件要留、历史不能变。**
