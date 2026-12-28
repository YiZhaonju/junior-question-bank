# 初中学科题库与组卷系统（Junior Question Bank）

本地运行的初中数理化题库管理、试卷组卷导出与多学生错题巩固系统。数据全部保存在本机 SQLite 与文件系统，无需云端服务器或付费 API，支持局域网多端访问（兼容 Win7 + Chrome 109 / Firefox 115 ESR）。

> 当前版本：**V2.5.1**（SQLite Schema v15 · **不含任何真实题库数据、试卷原件、答案与学生个人隐私信息**，首次启动自动初始化空库）。
>
> **8 大核心功能页面**：
> `📥 试卷导入` → `🤖 AI拆解导入` → `✂️ 框选校对` → `📚 题库管理` → `📄 组卷导出` → `📒 错题档案` → `🎯 错题巩固` → `⚙️ 备份与设置`
>
> **快速开始（Windows）**：
> ```powershell
> git clone https://github.com/YiZhaonju/junior-question-bank.git
> cd junior-question-bank
> python -m venv .venv
> .venv\Scripts\pip.exe install -r requirements.txt
> # 然后双击 start.bat 启动（默认端口 8501）
> ```

---

## 零、一分钟总览（给接手的模型 / 开发者）

**一句话**：把试卷 PDF 导进来 → 切成一题一张图 → 配答案 → 存进 SQLite → 按条件抽题重新排成学生版 / 答案版 PDF。
数据库**只存图片的相对路径**，图片和 PDF 本体放在 `data/` 文件系统里。

| 你想知道什么 | 直接看这里 |
|---|---|
| 系统怎么跑起来 / 局域网访问 | 二、二·五 |
| **代码分成哪几层、每层有哪些文件、页面怎么注册** | **三、目录结构（完整版）** |
| **数据库有哪些表、字段、迁移、硬契约** | **五、数据库（完整版）** |
| 配置项、测试怎么跑、有哪些功能与限制 | 四、六、七、八 |
| **文档地图、关键常量、测试地图、当前真实状态、接手自检** | **十一、接手速查** |
| **长期强制规则（开工前必读，最高优先级）** | **`PROJECT_RULES.md`** |
| 分层规则 / 40 条不能破坏的约定 / 改代码配方 | `DEVELOPMENT.md` |
| 当前进度、已知问题、上一次改了什么 | `docs/HANDOFF.md` → `CHANGELOG.md` 最近一节 |
| 逐表字段与坐标约定 | `docs/DATABASE.md` |

**开工前第一步（强制）**：先读 [`PROJECT_RULES.md`](PROJECT_RULES.md)——长期、全局、强制规则总纲，
其中「**人工审核后才能入库**」是整个题库项目永久有效的业务规则。每次开始新任务、修改代码、
增加功能、修复问题之前都必须先读取并遵守；任务与规则冲突时先找兼容实现，不得自行绕过。

**接手改代码前的最小阅读顺序**：`PROJECT_RULES.md` → `docs/HANDOFF.md` → `DEVELOPMENT.md`（尤其 §14 的 40 条硬约定）
→ 本文件「三 / 五 / 十一」→ `docs/DATABASE.md`。
**动手改任何功能前先按 `DEVELOPMENT.md` §13.1「先复现，再改代码」**：先写一个失败测试或 AppTest 把现象钉死，再改，再跑同一个脚本确认。

> 想直接看当前真实库和代码状态，跳到「十一·6 当前状态快照」。那里写的是**实测值**，
> 且会随用户导入变化；任何数字都以只读 SQL / `backup_cli.py --check` 为准，别照抄快照。

---

## 一、运行环境

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 / 11（目标机：Win10 LTSC 2021） |
| Python | 3.11 或以上（已在 3.13 上验证） |
| 内存 | 4GB 以上（目标机 12GB 足够） |
| 磁盘 | 建议预留 10GB 以上存放 PDF、页面图和试卷 |

> 上表是**运行服务的主机**要求。局域网里的**客户端可以是 Windows 7**，不需要装 Python，
> 但必须换用现代浏览器（Chrome 109 或 Firefox 115 ESR），详见「二·五 局域网访问」。

依赖：Streamlit、PyMuPDF、Pillow、ReportLab、Pydantic。

---

## 二、启动方式

### 方式一：双击 `start.bat`（推荐）

首次运行会自动创建虚拟环境 `.venv` 并安装依赖（需要联网，约几分钟）。
之后每次双击直接启动，浏览器会自动打开 `http://localhost:8501`。

> **那个黑色命令行窗口就是程序本体，使用期间不要关它，最小化即可。**
> 关掉窗口 = 停止程序，浏览器会立刻显示 `Connection error`。
>
> 如果重复双击 `start.bat`，它只会帮你打开浏览器，不会报端口冲突。

### 方式二：手动启动

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt
.venv\Scripts\python.exe -m streamlit run app\main.py --server.showEmailPrompt false
```

> `--server.showEmailPrompt false` 用于跳过 Streamlit 首次运行的邮箱询问。
> 项目已内置 `.streamlit\config.toml` 做了同样的设置，手动启动时加上该参数只是双保险。

### 停止

- 关闭运行 `start.bat` 的命令行窗口；
- 或双击 `stop.bat` 结束占用 8501 端口的进程。

### 备份

- 界面内：`数据备份` 页 → 创建完整备份；
- 或双击 `backup.bat`；
- 或命令行：`python backup_cli.py`（`--list` 查看、`--check` 自检）。

---

## 二·五、局域网访问（在另一台电脑上使用）

题库系统跑在**一台电脑上**，其他电脑通过浏览器访问，不需要在每台电脑上装 Python。

### 第一步：主机放行防火墙（只需做一次）

双击 **`allow_lan.bat`**，弹出「用户账户控制」时点**是**。

它会做三件事：
1. 给 Windows 防火墙加一条入站规则，放行 TCP 8501；
2. 把放行范围限定在**本地子网**（不对公网开放）；
3. 打印本机的访问地址，例如 `http://192.168.3.10:8501`。

> 为什么必须做这一步：Windows 默认拦截所有入站连接。不运行这个脚本，
> 本机能打开、别的电脑一律「无法访问此网站」。
>
> 想撤销放行：右键 `allow_lan.bat` → 以管理员身份运行，加参数 `/remove`。

### 第二步：在另一台电脑上打开浏览器

地址栏输入 `allow_lan.bat` 打印的那个地址，例如：

```
http://192.168.3.10:8501
```

前提是主机上的 `start.bat` 正在运行（黑色窗口别关）。

### Windows 7 那台电脑请注意

**Win7 自带的 IE 打不开本系统**，必须装现代浏览器。而且**不是「随便一个 Chrome」都行**：

| 浏览器 | 语法门槛 | Win7 上能装的最后版本 |
|---|---|---|
| Chrome / Edge | **94** | Chrome 109 |
| Firefox | **93** | Firefox 115 ESR |

老浏览器有**两道坎**，症状完全不同，别搞混：

| 坎 | 触发版本 | 症状 |
|---|---|---|
| 语法 | Chrome < 94 | **整页纯白**，一个字都没有 |
| 运行时 | Chrome 109 | 弹 **Bad message format**<br>`Object.keys(...).toSorted is not a function` |

**第一道坎没法修。** 界面框架用了 ES2022 的 class static block 语法，浏览器在
**解析阶段**就整包失败，页面连外壳都渲染不出来。这类问题装什么插件都没用，
只能换浏览器。

**第二道坎能修。** Chrome 109 少了 `Array.prototype.toSorted`（110 才加入）和
`URL.canParse`（120 才加入），前端跑到这两处就抛异常。`start.bat` 每次启动会
自动执行 `browser_patch.py`，往界面框架的 `index.html` 里注入一小段兼容代码把
这两个方法补上——所以**Chrome 109 现在可以正常用**，不用再换浏览器。

> 如果远程电脑还是弹 `Bad message format`，说明补丁没生效。去主机上看
> `start.bat` 的黑色窗口有没有打印 `[提示] 老浏览器兼容补丁未生效`，
> 再手动确认一次状态：
> ```
> .venv\Scripts\python.exe browser_patch.py --check
> ```
> 显示「已打补丁」就对了，远程按 `F5` 刷新即可。

**Chrome 91 及更早版本会白屏**，必须升级。确认自己版本：地址栏输入
`chrome://version` 看第一行。

装好后用新浏览器访问。如果仍然是白屏，按 F12 打开开发者工具 → Console，
若看到 `Uncaught SyntaxError: Unexpected token '{'`，就是版本仍然太旧。

> **官方下载（Win7 可用，均已实测返回真实安装包）**
>
> Chrome 109.0.5414.120 —— Win7 能装的最后一个版本，离线完整安装包：
> ```
> 64 位  93,122,600 字节
> https://dl.google.com/release2/chrome/czao2hrvpk5wgqrkz4kks5r734_109.0.5414.120/109.0.5414.120_chrome_installer.exe
>
> 32 位  89,268,264 字节
> https://dl.google.com/release2/chrome/acihtkcueyye3ymoj2afvv7ulzxa_109.0.5414.120/109.0.5414.120_chrome_installer.exe
> ```
> 这是 `dl.google.com` 的官方分发地址，不是第三方软件站。下载完对比一下
> 文件大小，对得上就是完整的。装之前先卸掉旧的 Chrome 91，否则可能残留旧内核。
>
> Firefox 115 ESR 中文版：
> `https://ftp.mozilla.org/pub/firefox/releases/115.44.0esr/win64/zh-CN/`
> 32 位系统把路径里的 `win64` 换成 `win32`。
> 这个分支是 Mozilla 为 Win7/8/8.1 保留的，**仍在出安全更新**；
> 而 Chrome 109 早已停止更新，只建议在这台内网机器上用。
> 如果能接受换浏览器，Firefox 115 ESR 比 Chrome 109 更值得选。

### 打不开时的排查顺序

**先分清是「白屏」还是「连不上」**，这两种原因完全不同：

| 现象 | 说明 | 去哪查 |
|---|---|---|
| 浏览器提示「无法访问此网站」「连接超时」 | 网络或防火墙问题 | 看下面 1–5 |
| 页面一片纯白，地址栏正常、标签页有标题 | **浏览器版本太旧**（低于 Chrome 94） | 回到上面「Windows 7 那台电脑请注意」 |
| 弹窗 `Bad message format` / `toSorted is not a function` | 兼容补丁没生效 | 回到上面「第二道坎」，跑一次 `browser_patch.py --check` |
| 页面一直转圈、显示 `Please wait...` | 服务端在跑但连接被掐 | 看下面 3、5 |

1. 主机上 `start.bat` 的黑色窗口还开着吗？（关掉窗口就等于关掉服务）
2. 两台电脑在同一个局域网吗？手机连同一个 WiFi 试一下同一地址。
3. `allow_lan.bat` 跑过了吗？再跑一次，看到「防火墙规则已存在」就说明加过了。
4. 主机的 IP 变了吗？路由器给的是动态 IP，重启后可能变化，
   重新跑一次 `allow_lan.bat` 看新地址。
5. 主机上是否装了第三方杀毒/安全卫士？它们会接管防火墙，需要在那里也放行 8501。

> 安全提醒：这条规则只对**本地子网**开放，互联网上的机器访问不到。
> 但如果是在咖啡厅、酒店这类公共 WiFi 下，建议用完就 `/remove` 撤掉。

---

### 维护须知：`.bat` 文件必须保持 GBK 编码 + CRLF 行尾

`start.bat` / `stop.bat` / `backup.bat` / `allow_lan.bat` 都以 **GBK(936)** 保存，
且**不得**在其中加入 `chcp 65001`。原因：

- cmd 执行批处理时按字节偏移定位下一行；运行期切换代码页会让偏移错位；
- 一旦错位，含中文的行会被截断，控制台报
  `'xxx' is not recognized as an internal or external command`，或整段提示消失。

用 VS Code 等编辑器修改后，请确认右下角编码为 `GBK`、行尾为 `CRLF`。
若改成了 UTF-8，用下面命令转回：

```bat
.venv\Scripts\python.exe -c "import pathlib;p=pathlib.Path('start.bat');t=p.read_text(encoding='utf-8').replace('\r\n','\n').replace('\n','\r\n');p.write_bytes(t.encode('gbk'))"
```

---

## 三、目录结构（完整版 · 代码结构）

### 3.1 项目根目录

```text
question_bank/
├── app/                        全部产品代码（约 20,800 行 Python）
├── data/                       全部业务数据（不进版本库，可整体搬走）
├── docs/                       DATABASE.md / HANDOFF.md / DESIGN_PHASE1.md
├── tests/                      46 个 py 文件，其中 43 个 test_*.py，共 695 项
├── logs/app.log                运行日志（2MB 滚动 × 5）
├── ../outputs/PROJECT_SPEC_PHASE1.md   需求规格唯一来源（在项目根的上一级 outputs/ 里）
├── README.md                   本文件：使用说明 + 数据与结构总览
├── DEVELOPMENT.md              开发说明书：分层规则 / 40 条硬约定 / 改代码配方
├── CHANGELOG.md                每次改动的内容与原因（最近一节即当前状态）
├── docs/HANDOFF.md             唯一交接入口：当前进度 / 已知问题 / 接手第一步
├── docs/DATABASE.md            逐表字段、索引、坐标与快照约定
├── PDF_QUESTION_ANSWER_EDITOR_SPEC.md   编辑校对工作台规格 V1.1（阶段 0–5 已实施）
├── start.bat / stop.bat / backup.bat / allow_lan.bat
├── browser_patch.py            老浏览器兼容补丁（start.bat 启动时自动调用）
├── backup_cli.py               命令行备份：--list / --check / 恢复前自动备份
├── requirements.txt / requirements-dev.txt
└── config.example.json         config.json 的样例（真实 config.json 已 gitignore）
```

### 3.2 `app/` 分层（依赖方向是单向的，别倒着 import）

```text
app/
├── main.py                    入口：set_page_config → layout_css() → bootstrap()
│                              → purge_expired_deleted() → st.navigation(PAGES).run()
├── navigation.py              10 个 st.Page 注册 + PAGES 分组 + goto_editor() 跨页跳转
├── config/
│   ├── defaults.py            APP_VERSION / 字典默认值 / 全部阈值常量
│   ├── paths.py               所有路径，DATA_DIR 由 QB_DATA_DIR > config.app.data_dir > ./data 决定
│   └── settings.py            config.json 读写与校验
├── database/
│   ├── connection.py          连接（isolation_level=None / WAL / foreign_keys=ON）、transaction()、query_*()
│   ├── migrate.py             按文件名顺序执行 migrations/，用 schema_migrations 记版本与校验和
│   ├── seed.py                字典初始数据，幂等可重复调用
│   └── migrations/            001_init.sql … 008_review_queue.sql（下一个是 009_*.sql）
├── models/                    Pydantic 模型（settings.py / question.py，仅少量校验）
├── repositories/              唯一写 SQL 的一层（10 个 *_repo.py + base.py，共 12 个 py）
├── services/                  业务规则（17 个 *_service.py + answer_parser / text_provider / result，共 21 个 py；含 pdf_merge_service.py 多 PDF 合并）
├── modules/                   界面：11 个页面子目录 + common.py
│   └── page_editor/           最重要的模块：page.py / whole.py / canvas.py / regions.py / matching.py / precheck.py
├── components/                Streamlit 自定义组件 crop_selector（index.html 前端拖框）
├── utils/                     ids.py（发号）/ images.py（dHash、裁剪）/ textsim.py / logging_setup.py
└── future/                    远期模块位置说明（只有 README.md，不实现）
```

**依赖方向（改代码时最容易破坏的一条）**：

```text
modules（界面） ──→ services（业务规则） ──→ repositories（SQL） ──→ connection（SQLite）
     └──────────────────────────────────→ repositories（只读查询可直接用）
```

- **界面层不得写 SQL**，一行都不行；**服务层不得 `import streamlit`**（必须能在纯 pytest 里跑）。
- 仓储层不得写业务判断（上限、必填、状态机归服务层）；字段用 `XXX_FIELDS` 白名单防注入。
- 所有对外服务函数返回 `ServiceResult`（`app/services/result.py` 的 `ok()` / `fail()`，是 dict 子类），
  `fail()` 的信息要写给用户看，说明「该怎么改」。
- 事务用 `with transaction() as conn:`；连接是 `isolation_level=None`，**不会隐式提交**。
- 跨页跳转用 `navigation.goto_editor()`，不要在页面里硬编码 `url_path`。

### 3.3 页面注册（`app/navigation.py` 的 `PAGES`，顺序即业务流程顺序）

| 分组 | 页面 | `url_path` | 模块入口 | 职责 |
|---|---|---|---|---|
| 工作台 | 首页 | `dashboard` | `dashboard/page.py` | 规模统计、答案状态、备份提醒 |
| 题库建设 | 资料导入 | `import` | `import_manager/page.py` | PDF / 图片 / 文字导入、多份 PDF 合并，预生成页面图 |
| 题库建设 | 水印处理 | `watermark` | `watermark/page.py` | 检出并洗掉水印，产出干净副本 |
| 题库建设 | 页面整理 | `page-editor` | `page_editor/page.py` | **主工作流**：整卷自动切题、一页多框画布、保存到题库 |
| 题库建设 | 答案整理 | `answer-editor` | `answer_editor/page.py` | 逐题配答案、答案册批量导入 |
| 题库建设 | 题目浏览 | `question-browser` | `question_browser/page.py` | 查题、筛选、编辑、删除、回收站、标签管理 |
| 题库建设 | 搜题 | `search` | `question_search/page.py` | 全库搜题、按图反查、重复体检与 CSV |
| 组卷出题 | 组卷 | `paper-builder` | `paper_builder/page.py` | 条件抽题、候选池、排序、生成 PDF |
| 数据与设置 | 数据备份 | `backup` | `backup/page.py` | 创建 / 校验 / 恢复备份 |
| 数据与设置 | 系统设置 | `settings` | `settings/page.py` | 数据位置、导入与 PDF 参数、数据库状态、操作日志 |

`page_editor/` 里的分工（这是当前最复杂的一块，接手前先看这六个文件）：

| 文件 | 职责 |
|---|---|
| `page.py` | 三栏工作区（`COL_RATIOS = (0.7, 7.6, 0.9)`）：左缩略图 / 中整卷主工作区 / 右题目属性 |
| `whole.py` | 整卷工作台主控：状态栏、工具栏、匹配检查列表、识别修正、草稿保存、保存到题库 |
| `canvas.py` | 一页多框双栏画布：按页反聚合、**左右独立滚动 / 页码 / 缩放**、一次性点击联动定位、撤销重做 |
| `regions.py` | V1.2 题目对象 / 区域对象分离：稳定 `rid`、区域列表与独立改 / 删、删除整题二次确认、待归属新框人工指定题号（纯函数） |
| `matching.py` | 题目 / 答案配对修正、拆分合并、区域归属、`resolve_answer_groups()` |
| `precheck.py` | 建题前查重面板：只提示 + 勾选跳过，不自动合并删除 |

### 3.4 `data/` 布局与路径约定

```text
data/
├── database/questionbank.db    SQLite 单文件（WAL 模式）
├── sources/{pdf,images,text}/  原始资料，原文件永不修改
├── pages/{source_id}/          页面渲染图 p0001.png + 缩略图 t0001.png（导入时预生成）
├── questions/assets/           题目裁剪图
├── answers/assets/             答案图片
├── papers/                     生成的学生版 / 答案版 PDF
├── backups/                    备份 zip
└── temp/                       临时文件
```

**数据库与文件分离**：数据库只存「相对 `data/` 的 POSIX 路径」，绝不存绝对路径。
`app/config/paths.py` 的 `to_rel()` / `from_rel()` / `exists()` 是唯一转换入口；
整体移动项目目录或换电脑，只要 `data/` 跟着走，路径全部有效。`QB_DATA_DIR` 环境变量
可把整个数据目录指向别处（测试和临时冒烟脚本必须用它，见「六、测试」）。

---

## 四、配置

首次启动会在项目根目录生成 `config.json`（已加入 `.gitignore`）。常用项：

| 配置 | 说明 | 默认 |
|---|---|---|
| `app.data_dir` | 数据目录，留空=项目内 `data/` | 空 |
| `import.render_dpi` | 页面预览清晰度 | 150 |
| `import.crop_dpi` | 题目裁剪出图清晰度 | 300 |
| `pdf.font_path` | 中文字体文件，留空自动检测 | 空 |
| `backup.dir` | 备份目录，可指向 U 盘 | 空 |
| `backup.keep_daily` / `keep_weekly` | 备份保留份数 | 7 / 4 |

也可在界面「系统设置」中修改，会写回同一个文件。

> 老机器提示：`render_dpi` 调到 200 以上会明显变慢。150 预览 + 300 出图是清晰度与速度的平衡点。

---

## 五、数据库（完整版 · 数据说明）

SQLite 单文件 `data/database/questionbank.db`，WAL 模式，`PRAGMA foreign_keys=ON`。
**25 张业务表 + `schema_migrations`（迁移器维护）+ `sqlite_sequence`（SQLite 自建）= 27 张物理表**，
实测 62 个索引、32 个外键关系。逐字段解释见 `docs/DATABASE.md`，这里给出接手必须掌握的全景。

### 5.1 通用约定（写错会整片数据不可用）

| 约定 | 说明 |
|---|---|
| 时间 | `TEXT`，`YYYY-MM-DD HH:MM:SS` 本地时间，可直接字符串排序（`utils/ids.py::now_text()`） |
| 文件 | `TEXT`，**相对 `data/` 的 POSIX 路径**，禁止绝对路径 |
| 主键 | 业务编号 `TEXT`：`S0001` 资料 / `PG000001` 页 / `Q00001` 题目 / `P0001` 试卷 / `TAG00001` 标签 |
| 编号 | 由 `sequences` 表在**事务内**自增，只增不减、不复用、回滚也不回退；**不要用 `MAX(id)+1` 或 AUTOINCREMENT 替代** |
| 坐标 | `REAL`，单位 **PDF point**（1/72 英寸），原点左上，**已应用页面旋转** |
| 删除 | 业务表软删除；题目永久删除是**墓碑化**（保留空壳行），不 `DELETE FROM questions` |
| 外键 | 全部开启 `PRAGMA foreign_keys=ON` |

### 5.2 迁移链（当前真实库 v8，`app/database/migrations/`）

| 版本 | 文件 | 做了什么 |
|---|---|---|
| 1 | `001_init.sql` | 建全部基础表与字典初始数据 |
| 2 | `002_answer_asset_rect.sql` | `answer_assets` 补几何字段，答案图可按原坐标重渲染 |
| 3 | `003_asset_dhash.sql` | `question_assets.dhash`，图片查重 |
| 4 | `004_question_purged.sql` | `questions.purged_at`，支持墓碑化永久删除 |
| 5 | `005_question_tags.sql` | `tags` / `question_tags` 自定义标签多对多 |
| 6 | `006_paper_header_footer.sql` | `practice_papers.header_text` / `footer_text` |
| 7 | `007_editor_draft.sql` | `editor_drafts`，整卷编辑候选计划草稿（工作台规格阶段 5） |
| 8 | `008_review_queue.sql` | `review_batches` / `review_files` / `review_items`，待审核区（规则2，补记 19） |

**铁律**：已执行的迁移文件**永不修改**（改了校验和会告警，但真实库结构已按旧内容建好）；
新增表 / 字段只能新增 `009_*.sql`；文件内每条语句在同一事务内执行，失败整体回滚；
应用启动时 `init_database()` → `apply_pending()` 自动执行，不需要手动跑。
查看迁移状态：`系统设置 → 数据库状态`。

### 5.3 25 张业务表全清单

括号内是**实测字段数**（`PRAGMA table_info`），分组与 `DEVELOPMENT.md` §6 一致。

| 组 | 表 | 作用与关键约束 |
|---|---|---|
| 字典 | `subjects` (5) · `grades` (6) · `question_types` (7) · `chapters` (8) | 可扩展字典，业务代码只读表、不写死题型；题型按 `subject_id` 限定可见范围 |
| 知识点 | `knowledge_points` (12) | 树形：`parent_id` 自关联，同级唯一索引 `(subject_id, ifnull(parent_id,''), name)` |
| 资料与页面 | `sources` (14) · `source_pages` (11) | `file_hash` 查重；`source_pages` 唯一 `(source_id, page_number)`，导入时预生成渲染图与缩略图 |
| 题目 | `questions` (16) · `question_assets` (17) · `question_knowledge_points` (4) | 一题多图靠 `question_assets.sort_order`（跨页题基础）；`deleted_at` 回收站 / `purged_at` 墓碑 |
| 标签 | `tags` (5) · `question_tags` (3) | 全局字典 + 多对多；`tags.name` 大小写不敏感唯一；不要往 `questions` 加标签列 |
| 答案 | `question_answers` (8) · `answer_versions` (8) · `answer_assets` (14) | 每题最多一条答案（`question_id` UNIQUE），历史走 `answer_versions` 只追加 |
| 解法 | `question_solutions` (8) · `solution_steps` (7) | 一题最多 8 种解法，步骤 `UNIQUE(solution_id, step_number)`，重排要两步走 |
| 试卷 | `practice_papers` (14) · `practice_paper_items` (11) | 三份快照 JSON 存文本与图片路径；`UNIQUE(paper_id, sort_order)` |
| 系统 | `import_tasks` (13) · `system_settings` (3) · `backup_records` (8) · `audit_logs` (7) · `sequences` (2) | 迁移状态 / 每日节流 / 备份记录 / 审计 / 发号器 |
| 编辑器草稿 | `editor_drafts` (5) | `source_id` PK 外键 CASCADE，一份资料一行 UPSERT；**不是题库数据** |

另有 `schema_migrations (4)`：`version` / `name` / `checksum` / `applied_at`，由迁移器维护。

### 5.4 关系总览

```text
sources 1 ── n source_pages
source_pages 1 ── n question_assets / answer_assets   （两个 source_page_id 互不约束）
questions 1 ── n question_assets                      （一题多图，支持跨页）
questions 1 ── n question_knowledge_points ── 1 knowledge_points
questions 1 ── n question_tags ── 1 tags              （一题多标签）
questions 1 ── 1 question_answers ── n answer_versions / answer_assets
questions 1 ── n question_solutions ── n solution_steps
practice_papers 1 ── n practice_paper_items ── 1 questions
sources 1 ── 1 editor_drafts                         （级联删除，草稿不是题库数据）
```

### 5.5 三条硬契约（改错会静默毁数据）

1. **坐标契约**：`question_assets` / `answer_assets` 存 PDF point 而非像素，所以 150dpi 预览与
   300dpi 出图共用同一组坐标；`width_pt` / `height_pt` 是**旋转后**的显示尺寸（等价 `page.rect`），
   但 `page.get_text("dict")` / `get_drawings()` 返回**未旋转**坐标，必须乘 `page.rotation_matrix`。
   裁剪永远回原始 PDF 按目标 dpi **重渲染**，不要放大预览图。
2. **快照契约**：`practice_paper_items` 存 `question_snapshot` / `answer_snapshot` / `asset_snapshot`
   三份 JSON，入卷时拍一次，之后改题库不影响已生成卷子；同步只能显式 `refresh_snapshot()`，
   **不要加自动同步**。唯一例外：快照答案为空时答案版回退读题库当前值，学生版严格只用快照。
3. **答案分离契约**：答案**不写进 `questions.question_text`**，独立成 `question_answers`；
   `answer_assets.source_page_id` 与题目图的互不约束，所以「答案同卷」和「答案单独一份」
   在库里是同一种结构，**不要为两种情况写两套逻辑**；同页时整页出图会把答案区登记矩形涂白。

另外两条高频踩坑：**软删除必须处处过滤**（任何列题 / 数题 SQL 都要排除
`deleted_at IS NOT NULL` 与 `purged_at IS NOT NULL`，历史上 `questions_using_page()` 漏过一次），
以及**墓碑化不触发 CASCADE**（`question_repo.purge_questions()` 必须显式 `DELETE FROM question_tags`）。

### 5.6 不落库但必须知道的数据结构：整卷候选计划 `wp_plan`

`st.session_state["wp_plan"]` 是「页面整理」主工作区的**唯一真相**，分析、拖框、跳过、改配对
都只改这份内存 dict，**只有点「保存到题库（N 道）」才写库**。字段：

| 字段 | 含义 |
|---|---|
| `items` | 每题一条：`question_no` / `region_count` / `page_numbers` / `answer_regions` / `has_answer` 等 |
| `groups` | `list[list[dict]]`，第 i 题的题目区域，每个区域 `{page_id, x0, y0, x1, y1}`（PDF point） |
| `answer_groups` | 与 `groups` 按下标对齐的答案区域 |
| `matches` | 第 i 题的答案配对：`None` 自动同号 / `int` 人工指定答案组下标 / `-1` 解除匹配 |
| `split_page` / `split_reason` | 答案区起始页与判为答案区的依据（标题优先、题号序列重启兜底） |
| `question_pages` / `answer_pages` / `warnings` / `warning_groups` | 页数统计与按类归并的复核提示 |
| `token` / `manual_edits` | 分析结果签名（勾选 key 带它）/ 是否被人工改过（重新识别需勾选覆盖） |

**草稿只存白名单事实字段**（`draft_service._PLAN_FIELDS`）：`items` / `groups` / `answer_groups` /
`matches` / `question_pages` / `answer_pages` / `split_page` / `split_reason` / `warnings` /
`warning_groups` / `token` / `manual_edits` / `submitted_indices`（已明确确认的批次题目下标）。`_undo` / `_redo` / `saved_at` 是运行时状态，**不落盘**
（写进去会因保存时间让内容指纹自激循环）。`load_plan()` 遇坏 JSON、`schema_ver != 1`、结构不全
一律返回 `None`；点「保存到题库」成功后必须 `draft_service.clear_plan(source_id)`。
**Streamlit 没有浏览器定时器，草稿不是后台定时自动保存**：最后一次改动由下一次交互重跑
或工具栏「保存草稿」（`force=True`）兜底写入。

落库链路只有一条：`whole_paper_service.analyze_source()` 产候选 → 界面调整 →
`matching.resolve_answer_groups(plan, kept)` 按下标取答案 →
`question_service.create_batch(draft, groups, answer_groups=...)` 一次性建题。
**不要在 `create_batch()` 之前另写一份下标过滤**，否则跳过中间题时答案会错位。

---

## 六、测试

```bat
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q
```

测试使用临时数据目录（`QB_DATA_DIR`），**不会触碰真实数据**。

当前覆盖（685 项）：
- 人工审核闭环（自动识别只保存在可恢复草稿；题目逐批核对、明确确认后才写正式题库；
  独立待审核页已从导航移除，历史审核服务测试仍保留）
- 数据库迁移、初始数据、幂等性、完整性
- 发号器（不重复、不复用、回滚不回退）
- 坐标换算与真实裁剪（缩放、边界、翻转、旋转）
- 备份打包、校验、恢复、恢复前自动备份、V1.2/V1.3 新表随备份回归、迁移版本不倒退
- 配置校验与读写
- PDF 渲染（dpi 缩放、旋转页尺寸互换、区域出图）
- 导入（PDF / 图片 / 文字、查重、坏文件不留记录、批量容错、多份 PDF 合并与一键导入）
- 配套导入（角色识别、模块 / 题号动态解析、标准答案与详细解析分离、跨文件匹配、
  预览与人工改配对、动态知识点候选只提示不入库、重复导入拦截、真实样本端到端）
- 建题（整页、框选、跨页多区域、一页多题批量建题、排序、重新出图、资料删除保护）
- 版面切分（题号锚点、空白带兜底、旋转页坐标、小数不误判、水印不干扰、图片按空白行切分）
- 水印（检出、页眉不误判、原文件不变、正文完整、校验拦截）
- 答案解析（区间式、连写、换行、括号式、小数不误判、小问不当题号、超范围告警）
- 答案采集（版本、审核状态、同卷答案、跨资料答案、整页抹白、重渲染重抹、位置配对、批量填不覆盖）
- 答案版本（字符级对比、恢复生成新版本而非覆盖历史）
- 多解法（上限 8 种、步骤增删改移、推荐解法、UNIQUE 约束下重排不撞车）
- 查重（dHash 图片指纹、纯色图不误判、文本相似度、按资料范围扫描）
- 组卷（条件抽题、缺题告警、人工加题、排序、快照隔离、刷新快照、统计）
- 试卷 PDF（学生版只出题面、答案版带解析、缺图提示、答案快照为空回退题库）
- 试卷页眉页脚（默认值保持、占位符展开、页码不重复、超长缩字号、长度与换行校验、
  界面保存与直接生成时自动落库）
- 界面冒烟（十个页面无头渲染、翻页、缩略图、水印全选、题目浏览、单题删除二次确认与勾选残留清理、编辑区五 tab、组卷出卷端到端）
- 老浏览器兼容补丁（注入顺序、幂等、旧版本块替换、撤销逐字节还原、真实 index.html 不被破坏）
- 回收站（软删除后资料引用归零、恢复、墓碑化、试卷快照图片保留、到期清理与每日节流、界面二次确认）
- 自定义标签（全局字典与重名拦截、一题多标签、any/all 筛选、批量加/移除、删标签解绑、
  墓碑化清关联、题目行徽章与标签管理、组卷候选池按标签筛题、
  自动组卷按标签抽题与两处作用域隔离）
- 搜题与防重（跨试卷全库命中、排除回收站与墓碑、12 字前缀召回 + 全文精排、
  统一分级阈值、按图反查、全库体检桶召回且无 400 上限、CSV 导出完整报告、
  建题前内存预检不落盘不写库、勾选跳过后确实不建题、导入整页弱提示、导航注册）
- 整卷自动切题（题号正则不误杀「14．2002」、单页/整卷两种锚点模式、
  跨页题合并成一组、答案区不重复建题、题号缺失与倒退提示、
  分析不写库、点建题真入库且答案图对齐、勾选跳过少建一道、空字典不渲染建题入口）
- 整卷切题后续优化（题号序列重启判答案区且标题优先、分界依据可复核、
  逐页提示按类归并折叠且数量守恒、逐题裁图浏览与边界微调 / 区域移动删除、
  点一次即刷新预览、编辑后仍能一次建题、AppTest 打桩用 monkeypatch 不污染后续用例）
- 整卷主工作区（中间栏默认铺开且给足宽度、三段式「自动切 → 调框核对 → 决定保存」、
  单页手工整理退到折叠进阶区且原有按钮仍可点、题目属性两流程共用、
  整页拖框预览跟随缩放、整页拖框只替换当前页且空回传不清空候选、
  按钮明确写「保存到题库（N 道）」、分析与调整不写库、调框后的坐标才是落库坐标）
- 多题双列网格（历史实现，现已被一页多框画布取代：全部题同屏且题目 / 答案逐行对齐、
  单个固定高度滚动容器、整卷 28 题不退化成一题一屏、行内跳过与 ±10pt 整题边界粗调、
  跨页题只动首块上沿 / 末块下沿、勾选跳过在编辑后不丢、
  侧边导航与三栏比例收窄、未改动题图命中裁图缓存）
- 编辑校对工作台·布局（侧栏 160px 且导航结构不动、正文占满、状态栏常驻、
  检查 / 编辑双模式、缩放工具栏、默认收起的匹配检查列表与状态筛选、
  定位只改内存不写库、纯函数状态计数）
- 编辑校对工作台·一页多框画布（按页反聚合出同页多框、组件 owners / labels /
  readonly / highlight_owner / selected_owner 协议、只读点击不递增 seq、
  按批渲染且左右同一容器同步滚动（V1.1 口径，已被 V1.2 独立滚动取代）、
  双向定位跨栏高亮、删框镜像清答案（历史用例）、
  撤销重做以完整操作为单位、点一次即刷新）
- 编辑校对工作台·匹配修正（候选计划内改配对不建独立表、自动同号 / 人工指定 /
  解除匹配三种状态、未匹配答案真实统计、跳过中间题答案不错位、
  拆分 / 合并题后显式配对下标平移、区域搬运、保存到题库按配对取答案）
- 编辑校对工作台·草稿（007 迁移与 `editor_drafts` 一对一级联、
  白名单序列化排除撤销栈、内容指纹与 2 秒防抖、坏 JSON / 版本不符 / 结构不全拒绝恢复、
  坐标按 PDF point 原样 round-trip、人工修改保护与覆盖确认、
  落库成功后清草稿、草稿不进题库也不影响备份业务表统计）
- 编辑校对工作台·V1.2 模块改造（`tests/test_editor_v12.py` 50 项：左右独立页码 /
  缩放 / 滚动容器与一次性点击联动定位、多区域题目优先主区域且缺答案不串题、
  区域列表 / 单独选中 / 改边界 / 删除区域 vs 删除整题二次确认、
  新框 `owner=None` 待归属、题目侧「添加到已有 / 创建新题（手输题号 + 冲突检查）」、
  答案侧只关联已有题目且编号继承、题号不重排、草稿 round-trip 保留 rid /
  待归属框 / 坐标 / 配对、`create_batch()` 仍只取 5 个坐标字段、外层框架常量不变）

---

## 七、当前版本能力（第一阶段）

### 推荐使用流程

```
① 资料导入  →  导入试卷 PDF / 图片，或直接粘贴文字；
               题目册与答案册是两个 PDF 时，先在「合并 PDF」标签合成一份
               （题目在前、答案在后），再走整卷自动切题
② 水印处理  →  带水印的 PDF 先洗一遍，生成干净副本再当新资料导入；
               洗过再切题，免得切出来的题图带着水印还得重切
③ 页面整理  →  中间栏主工作区：点「分析整份资料」自动切出整卷题目与答案
               → 左右各一张整页 PDF 画布、同页叠出多个框，逐批滚动核对，
                 打开即可直接用鼠标拖动 / 缩放 / 删除框（无需切换模式）
               → 底部匹配检查列表可重新配对、解除匹配、拆分 / 合并识别错误的题
               → 候选计划自动存草稿，刷新或重进可恢复；只有点「保存到题库」才真正入库；
                 整卷不适用时展开下方「单页手工整理」逐页框选 / 批量建题；
                 答案与题目同页时用橙色「框答案」标出答案区
④ 答案整理  →  逐题配答案，或粘贴答案册按题号批量灌；
               答案单独一份时，把答案来源切到答案册即可
⑤ 题目浏览  →  确认切得对不对，看来源页码，可跳回原页或去配答案；
               也能按自定义标签筛题、勾选多题批量打标签
⑥ 组卷出题  →  按学科/年级/题型/难度/知识点/标签抽题，或从候选池手工挑；
               自动组卷区可先选「抽题标签」限定范围；
               调整顺序后，「生成 PDF」页可填自定义页眉页脚，再一键出学生版与答案版 PDF

随时可用：「搜题」页按题干或上传题图反查全库、做全库重复体检并导出 CSV；
           「页面整理」点「建题前查重」可勾选跳过疑似重复的选区。
           都只提示，不自动合并或删除。
```

### 已实现

**V1.0 基础框架**
- 项目结构、配置系统、日志
- SQLite 数据库 + 迁移机制 + 25 张业务表（含 `editor_drafts` 编辑草稿）
- 学科 / 年级 / 题型字典，数学与物理知识点树（39 章节、165 个知识点）
- 首页统计、完整备份与一键恢复（恢复前自动备份、失败回滚）、数据自检

**V1.1 资料导入与页面整理**
- **资料导入**：PDF（可批量）、JPG/PNG 图片、直接录入文字、**多份 PDF 合并**
  - 「合并 PDF」标签：本机多选 / 勾选已导入资料，↑↓ 调序 → 生成预览（分段页数 +
    下载合并文件）→ 确认后「导入到资料库」；合并本身不落盘、不写库、不改原文件
  - 合并产物走原导入链路，可直接用于整卷自动切题（题目册 + 答案册两份的典型用法）
  - **配套导入**（第 6 个标签，补记 18）：学生版 + 教师版两份 PDF 一次选中 →
    按正文特征判角色（可人工互换）→ 动态识别模块标题 / 题号 / 小问 / 答案 / 解析 →
    按「模块标题正文 + 题号」匹配答案（页码只溯源、不参与匹配）→ 预览逐行核对、
    人工指定待检查答案、查看动态知识点候选（只提示、不自动入库）→ 点「载入页面整理并逐题核对」，
    系统按题目在前、答案在后的顺序生成工作副本（原 PDF 不修改），与单 PDF 共用左题右答连续滚动画布；
    跨页框可在同题内调整，每批人工确认后入库。跳过项保留在候选草稿，其他批次完成后自动返回处理。
    普通单份 PDF 仍走「导入 PDF」，解析失败可一键「退回原有导入」；零新表、零迁移
  - 导入前按字节校验，损坏或加密文件不落盘
  - 自动生成页面预览图与缩略图，浏览时只读磁盘，老机器翻页不卡
  - 文件指纹查重，重复导入只提示、不自动处理
  - 换文件名重导同一套卷子时，按整页文字层开头给「整页相似弱提示」，仅供参考
- **页面整理**（三栏：缩略图 / 整卷主工作区 / 题目属性；侧边导航压到 160px、
  正文占满，把宽度让给中间的整页多框画布；比例集中在 `page.COL_RATIOS` 与
  `common.layout_css()`）
  - 上一页、下一页、跳转页码、旋转 90°；整卷双栏使用固定清晰度和连续滚动
  - 整页保存为题目
  - **自动切分本页**：按行首题号（`1.` `2、` `3)`）切出候选框，
    找不到题号则按横向空白带切；候选框可直接拖动微调
  - **整卷自动切题**：分析整份资料，按全卷题号把跨页的续问 / 配图并到同一道题，
    并把答案区的解析按题号挂到对应题；没有答案标题时按「题号序列重启」推断分界。
    左右各显示一张**整页 PDF 图**，同一页上同时叠着该题涉及的几个框；V1.2 起
    **左右完全独立连续滚动**：各自的滚动容器与显示范围互不干扰，默认展示整份资料，
    只在点框或点列表「定位」时把对侧**一次性**定位到同题所在页（不会持续同步滚动），
    没有对应对象会明确提示而不跳到别的题。2026-11-11 起取消检查模式，打开就能
    直接拖动框体 / 八向控制点、新增或删除框；「删除此区域」只删
    这一块，不会误删整道题、其它区域或对侧答案区域。跨页题的两个框自然落在各自
    所在的页上，不用拼长图。在空白处拖出的新框**不会自动编号**，要到「待指定归属」
    选「添加到已有题目」或手输新题号创建；答案框只能关联已有题目，编号继承题号。
    每道题可勾选「跳过」；按 7 道一批人工确认，已入库进度和未处理题号都写入草稿，防止重复建题或漏题；
    底部「匹配检查列表」按状态筛选、定位、重新配对或解除匹配，「识别修正」区可拆分 /
    合并题、把区域搬到相邻题。候选计划自动存草稿，刷新后能恢复；确实要看单题裁图时，
    才展开下方可选的「精细调整某一题」。
  - 左右两栏默认在滚动容器内连续显示整份资料的**每一页**（1..N），无框页同样画整页
    PDF 图、可直接拖新框；需要时可用显示范围下拉临时聚焦单页
    同类复核提示折叠成一行摘要，明细可展开。确认后才点「保存到题库」一次建题。
    整卷面板是中间栏默认铺开的主工作流（三段式：自动切 → 批量核对 → 决定保存），
    左右栏与侧边导航已压窄、单页手工整理收在下方折叠进阶区；
    右栏「题目属性」两种流程共用
    （只读 PDF 自带文字层，纯扫描件仍需展开「单页手工整理」逐页处理）
  - 人工框选区域生成题目：拖动移动、八向缩放、删除、撤销、清空
  - **一页多题批量建题**：每个选区各建一道题，与「多个选区合成一题」分开
  - **跨页题**：把不同页面的选区加入「待建区域」，最后一次性合成一道题
  - 一题多图，按保存顺序出卷；可追加区域到已有题目
  - 同一页重复收录时提示，但不会自动合并或删除
  - 框选组件不可用时，自动降级为手动输入坐标
  - 自动切分不含 OCR、不联网，只读页面里已有的文字坐标与图形外框
- **答案采集与关联（V1.1.2）**
  - 框选分「题目」「答案」两类，蓝 / 橙两色区分，可逐条改类型
  - **整页保存会抹掉答案区**：答案与题目同页时不会把答案存进题目图，
    重新出图也会按登记的答案区再抹一次
  - 建题时顺带存答案；批量建题按纵向位置把答案配给正上方那道题，配对关系先列出供核对
  - **答案整理页**：待配队列左栏收窄 40%（`QUEUE_COL_RATIO=0.66`），未确认的题
    在前、已确认的题自动沉到最下面并用分隔线标出；可勾选后「批量确认」（跳过没配
    答案的题并提示），配「全选未确认」/「清空选择」；逐题配文字答案 / 答案图
  - **答案可来自另一份资料**：答案单独一份 PDF 时，先把答案册导入为资料，
    再在答案整理页把「答案来源」切过去
  - **答案册批量导入**：粘贴 `1-5 BCADB` / `1.B 2.C` / `1、A`，解析后先预览再写库，默认不覆盖
  - 答案审核状态（无答案 / 待核对 / 已确认 / 有疑问）与修改版本记录
- **题目浏览（V1.1.3）**
  - 建完题的唯一查看入口：题图、题型、难度、来源资料与页码、答案状态
  - 按资料 / 题型 / 状态 / 关键词 / **自定义标签**筛选，分页浏览；
    每题显示彩色标签徽章，右上角可进「标签管理」
  - 每道题可「看大图」「回到这一页」「去配答案」
  - 每行有「删除」按钮，**须二次确认**：题目移入回收站，15 天内可恢复；
    题图文件与已生成试卷的快照不受影响
- **水印处理**
  - 检测文字水印与透明图片水印，逐条勾选，支持「全选 / 全不选」
  - 处理前后都能预览；只处理副本，原文件指纹不变
  - 处理完自动校验页数、正文保留率、图片数量，异常则丢弃副本
  - 确认后可把副本作为新资料导入

**V1.2 题目编辑与查重**
- **题目编辑区**（题目浏览页点「编辑」进入，五个 tab）
  - 属性：学科、年级、题型、难度、状态、知识点、**自定义标签（可多选）**、备注，一次保存
  - 答案：文字答案 + 审核状态 + 修改备注；**版本列表可对比任意两版**，
    按字符级高亮新增（绿）与删除（红）——答案常常只有一个字母（B→C），按行比看不出改了哪里
  - 版本「恢复」的实现是「拿旧内容再存一次」，因此会生成新版本，历史不会被抹掉
  - 解法：一题最多 8 种解法、每种最多 30 步，可增删改、上下移动、标记推荐解法
  - 图片：查看全部题图、重新出图、删除单个区域
  - 查重：显示与本题相似的题（图片指纹 + 文本相似度）
- **批量操作**：题目浏览页勾选多题，一次性改题型 / 难度 / 状态，
  或**批量加标签 / 批量移除标签**（不覆盖题目上已有的其他标签）
- **查重**
  - 图片走 dHash 感知哈希（阈值 0.90），文本走相似度（阈值 0.86）
  - **纯色图不参与比对**：空白区域、纯白底的 dHash 全为 0，否则任意两张空白图都会被判成重复
  - 老数据按需回填指纹，不阻塞列表
- **回收站**（题目浏览页右上角「回收站（N）」）
  - 删除 = 软删除（`deleted_at`），题目立即从列表和组卷候选池消失，
    但保留 **15 天**；题目移入回收站后不再算「资料被引用」，原始资料可正常删除
  - 显示删除时间与剩余天数，可单题「恢复」，也可「永久删除」或「清空回收站」，
    后两者都要二次确认
  - 到期自动清空：每次打开应用时结算一次（同一天只做一次），不需要常驻后台进程
  - **永久删除是墓碑化**：清空题文、答案、解法与题图记录，但保留题目 ID 给
    历史试卷的外键；已被试卷快照引用的图片文件会保留，老卷子照常能导出
- **自定义标签**（题目浏览页右上角「标签管理」）
  - 标签是**全局字典**，不绑定学科 / 年级，可设 6 种颜色；
    名称全局唯一且大小写不敏感，重名会被拦下
  - **一题可挂多个标签**（上限 20 个），列表里每题显示彩色徽章
  - 单题在编辑区「属性」tab 用多选框整体设置；勾选多题后可批量加 / 批量移除
  - 题目浏览与组卷候选池都能按标签筛题，可切「命中任一」/「同时包含全部」
  - 删标签只解绑、不动题目；题目进回收站或永久删除后关联自动清理，
    标签的「在用题数」也不把回收站与墓碑题算进去
  - 组卷页两处都能按标签筛：自动组卷区管一键抽题，候选池管手工挑题，
    两处筛选**各自独立**，不会互相联动

**V1.3 组卷与 PDF 输出**
- **组卷工作区**（导航：组卷出题）
  - 条件抽题：按学科 / 年级 / 题型 / 难度 / 知识点 / **标签** / 关键词筛选，可指定各题型数量；
    「自动组卷」展开框里可直接选抽题标签，支持「命中任一」/「同时包含全部」；
    题不够时明确告警而不是悄悄少出
  - 手工加题：从候选池逐题勾选加入；候选池有**独立**的标签筛选，
    只影响手工挑题，不影响上面的一键抽题
  - 已选题目：上移 / 下移 / 移除，按题型自动分组（选择 → 填空 → 判断 → 解答…）
  - 一键生成学生版与答案版 PDF；「生成 PDF」页可自定义页眉页脚
    （留空 = 系统默认；支持 {卷名} / {日期} / {版本} / {页码} 占位符，页码始终保留）
- **快照隔离**：入卷时把题目文本、答案、图片路径拍成快照存进 `practice_paper_items`，
  之后改题库不影响已生成的卷子。需要同步时可显式「刷新快照」
- **学生版**：只有题面，按题型预留答题空间（选择题 1 行、解答题 9 行）；
  页眉页脚默认带卷名、版本日期与页码，也可在「生成 PDF」页改成自定义文字
- **答案版**：题目 + 答案 + 解析，可只出答案
- 中文用 ReportLab 内置 `STSong-Light`，不依赖系统字体文件，换机器不会变方块

### 尚未实现（后续版本）
- V1.4 之后：自动备份的定时调度（当前靠 `backup.bat` + 计划任务）、错题本、统计报表

---

## 八、已知限制

1. 首次安装依赖需要联网，网络不佳时建议使用阿里云镜像（`start.bat` 已内置）。
2. 恢复数据时请勿同时进行其他操作，恢复过程会替换数据库文件。
3. 自动备份（每日/每周）的定时调度尚未内置；当前通过 `backup.bat` 手动或 Windows 计划任务触发。
4. 框选交互依赖浏览器，暂未在触摸屏上优化。
5. 水印处理只覆盖可独立识别的文字水印与透明图片水印；
   已与正文合并的水印无法可靠去除，界面会明确提示改用原始文件。
6. 页面旋转后，该页已有题目的旧选区不会自动跟着转，需要重新框选（界面会提示）。
7. 自动切分对**左右分栏**排版不可靠：横向切分会把两栏内容串在一起。
   检测到分栏时界面会提示，请改用人工框选。
8. 自动切分只认行首阿拉伯数字题号。题号写成「第1题」或完全没有题号时，
   会退回空白带切分，可能把一道题的几个小问切成多块，需人工合并。
9. 答案册批量导入依赖题号排列。答案不按题号写（例如按知识点归类）时无法自动配对，
   请改用「逐题整理」手工挂。
10. 批量建题时答案按纵向位置配对，只对「题 → 答案 → 题 → 答案」这种上下排布可靠。
    双栏排版或答案在右侧边栏时会配错，界面会先把配对关系列出来供核对。
11. 一题多张答案图目前按添加顺序展示，暂不支持拖动排序。
12. 组卷的条件抽题按题型配额抽取，**不保证知识点分布均衡**（例如不会自动做到
    「二次函数 2 题、相似三角形 1 题」）。需要精确配比时请用「候选池手工加题」。
13. 已入卷的题目默认**不跟随题库变化**——这是快照隔离的设计目的，不是 bug。
    改了题干或答案后想让旧卷子跟着变，需在「已选题目」里点「刷新快照」。
14. 试卷 PDF 里的题图用的是快照记录的图片路径。若事后删除了原始资料或图片文件，
    生成时会提示「有 N 道题的图片缺失」，而不是静默出空白页。
    回收站永久删除会主动保留被试卷引用的图片，所以走回收站不会触发这个提示。
15. 「删除」是移入**回收站**（15 天后自动永久删除），不是立刻抹掉。
    期间可在题目浏览页右上角「回收站」恢复。永久删除采用墓碑化：清空题文与
    子表数据，但保留题目 ID 与历史试卷引用的图片，已生成的卷子仍能导出。
16. 自定义标签是**全局字典**，不按学科 / 年级隔离，标签名全局唯一（大小写不敏感）。
    标签总数上限 200 个、一题最多 20 个；标签只用于筛选与标记，**不进试卷快照**，
    已生成的卷子不会带上后来的标签改动。
17. 自定义页眉页脚是**单行**文字（最多 80 字），属于试卷级设置：它不进题目快照，
    改完重新生成 PDF 就生效，不用「刷新快照」；清空即恢复系统默认。
    两处都留空时，老卷子的版式与以前完全一致。学生版与答案版共用同一份设置，
    想区分版本可在文字里插 `{版本}` 占位符。
18. 搜题 / 查重**只提示，不自动合并或删除**（规格 §5.5 / §7.4）。判定范围是
    全库，跨试卷也能查到；题干前 12 字只用来召回候选，最终按全文相似度精排，
    所以「已知…求…」开头雷同不会被直接判重。本期不做 OCR：文字版 PDF 读自带
    文字层，纯扫描件靠题图指纹反查。全库体检界面只显示前 500 对，导出的 CSV
    才是完整报告。
19. 整卷自动切题**不是 AI 识别，也不会自动建题**：它按 PDF 里已有的行首题号
    编排跨页区域，分析只出候选预览，逐题看图 / 拖框调整并核对后，
    必须自己点「保存到题库（N 道）」才写库；点「分析整份资料」、拖框、
    勾选跳过都不改数据库。入口在中间栏主工作区顶部，不用展开任何折叠面板。
    答案区的原题不会被当成新题目；题号倒退、缺号、整页无题号都会列成提示。
    纯扫描件没有文字层，用不了这个功能。没有「参考答案与试题解析」标题时，
    靠题号序列重启推断答案区，依据显示在「分界依据」一行，判错了要人工复核；
    提示折叠成几类不代表被忽略，展开能看到每一条明细。核对区是「左右各一张整页
    PDF 画布、同一页上多个框、**左右各自独立滚动 / 翻页 / 缩放**，点框才一次性
    联动定位」，既不是「查看第几题」一题一屏，也不是一题一格裁图，更不是持续
    同步滚动；打开即可拖框，不再有检查模式 / 模式切换。区域管理与「待指定归属」
    面板负责多区域独立操作和新框的题号归属。候选计划（含人工拖框与
    改过的配对）会自动存成草稿，但**草稿不是题库数据**，刷新页面恢复的是编辑现场，
    只有点「保存到题库」才写进题库。

---

## 九、数据安全

- 删除题目先进回收站（15 天后墓碑化永久删除），题图与历史试卷快照不受影响
- 恢复前强制备份，恢复失败自动回滚
- 所有关键操作写入 `audit_logs` 与 `logs/app.log`
- 不收集任何数据，不访问网络（除首次安装依赖）

---

## 十、常见问题

### 1. 启动时卡在 `Welcome to Streamlit! ... Email:`

这是 Streamlit 首次运行索要邮箱，不是程序报错。

- **临时处理**：直接按回车（留空即可），提示不会再出现。
- **已永久解决**：项目自带 `.streamlit\config.toml`，其中 `server.showEmailPrompt = false`。
  只有把该目录删掉、或把 `app\main.py` 单独拷走运行时才会复现。

注意 `browser.gatherUsageStats = false` **不能**关闭这个提示，它只关闭使用统计上报。
真正起作用的是 `server.showEmailPrompt`。

### 2. 浏览器显示 `Connection error` / `Is Streamlit still running?`

**这是最常见的情况，不是故障。** 原因是那个黑色命令行窗口被关掉了。

本系统是「本机运行的网页应用」：真正的程序跑在那个命令行窗口里，浏览器只是显示界面。
窗口一关，服务进程就退出，已经打开的网页自然连不上，于是显示这个提示。

处理办法：

1. 双击 `start.bat` 重新启动；
2. 在浏览器里按 `F5` 刷新。

使用期间**请不要关闭那个黑色窗口**，最小化即可。要停止时双击 `stop.bat`。

> `start.bat` 已做防重复启动处理：如果服务本来就在跑，再双击它只会帮你打开浏览器，不会报端口占用。

### 3. 浏览器没有自动打开

手动访问 `http://localhost:8501`。若打不开，说明端口被占用，先双击 `stop.bat` 再启动。

### 4. `start.bat` 提示依赖安装失败

多为网络问题。已内置阿里云镜像；若仍失败，检查代理设置，或按「方式二」手动执行 pip 命令查看具体报错。

### 5. 提示 `No matching distribution found`

说明所用 Python 版本过新（如 3.13）导致部分包无预编译轮子。请安装 **Python 3.11 或 3.12**。

### 6. 数据放在哪里

默认 `data\`，可通过环境变量 `QB_DATA_DIR` 或界面「系统设置 → 基础设置」改到其他磁盘。
备份包在 `data\backups\`。

---

## 十一、接手速查（给换模型 / 换会话后第一眼看的）

> 本章是**索引与状态快照**，不是规则正文。规则正文在 `DEVELOPMENT.md`，
> 逐表字段在 `docs/DATABASE.md`，当前进度与已知问题在 `docs/HANDOFF.md`。

### 11.1 文档地图（别读错文件）

| 文件 | 讲什么 | 什么时候读 |
|---|---|---|
| `docs/HANDOFF.md` | **唯一接手入口**：一句话现状、版本进度、12 条精简硬约定、已知问题清单、接手第一步 | 每次新会话**第一个**读 |
| `DEVELOPMENT.md` | 长期不变的开发规则：分层、迁移、界面规范、Streamlit 五个坑、常见任务配方、**40 条硬约定**、技术债 | 动手改代码前必读 |
| `../outputs/PROJECT_SPEC_PHASE1.md` | 需求规格唯一来源（§20.1 开发顺序 / §20.2 禁止扩大范围 / §10 答案 / §13 PDF） | 与别处冲突时以它为准 |
| `PDF_QUESTION_ANSWER_EDITOR_SPEC.md` | 编辑校对工作台规格 V1.1（阶段 0–5 已实施，阶段 6 为回归验收） | 改 `page_editor/` 时读 |
| `CHANGELOG.md` | 每个版本改了什么、为什么、踩了什么坑；**最近一节（补记 19）即当前状态** | 想了解某段代码来历时读 |
| `docs/DATABASE.md` | 逐表字段、索引、坐标 / 快照 / 答案分离、`editor_drafts` 与坐标 round-trip | 写 SQL 或加字段前读 |
| `docs/DESIGN_PHASE1.md` | 早期设计稿（历史参考） | 一般不用 |
| `README.md`（本文件） | 使用说明 + 三 / 五 / 十一章的数据与结构总览 | 用户上手、换模型接手 |

### 11.2 技术栈与运行环境

| 项 | 值 |
|---|---|
| 语言 | Python 3.11+（实测 3.13），必须用 `.venv/Scripts/python.exe`（系统 PATH 里的没装依赖） |
| 界面 | Streamlit，多页 `st.navigation`，`server.address = "0.0.0.0"` |
| 数据库 | SQLite，WAL，`foreign_keys=ON` |
| PDF 读 / 写 | PyMuPDF（`pymupdf`）/ ReportLab（中文内置 `STSong-Light`，不读系统字体） |
| 图片 / 校验 | Pillow / Pydantic v2（仅配置与少量模型） |
| 测试 | pytest + `streamlit.testing.v1.AppTest` |
| 依赖 | `requirements.txt` / `requirements-dev.txt`，**不擅自引入新依赖** |

### 11.3 关键常量速查（定义在 `app/config/defaults.py` 与各模块顶部）

| 常量 | 值 | 含义 |
|---|---|---|
| `APP_VERSION` | `1.4.3` | 版本号；这批工作台功能都收在 V1.4.3 补记 13，未单独发版 |
| `SCHEMA_VERSION` | `1` | **草稿格式**版本，与数据库迁移版本（v8）不是一回事 |
| `RECYCLE_BIN_DAYS` | `15` | 回收站保留天数，`purge_expired_deleted()` 按天节流 |
| `DUP_HIGH` / `DUP_POSSIBLE` | `0.95` / `0.90` | 查重分级阈值，四个入口共用，别写第三套数字 |
| `DUP_PREFIX_LEN` / `DUP_COARSE_PREFIX_LEN` | `12` / `6` | 题干前缀只用于**召回**，不是判重结论 |
| `DUP_MAX_HEALTH_PAIRS` / `DUP_MAX_EXPORT_PAIRS` | `500` / `20000` | 界面只显示前 500 对，CSV 必须导出完整报告 |
| `MAX_TAGS_PER_QUESTION` / `MAX_TAGS_TOTAL` | `20` / `200` | 标签上限，定义在服务层不要散落到界面 |
| `MAX_HEADER_FOOTER_LENGTH` | `80` | 页眉页脚单行上限 |
| `CANVAS_BATCH_SIZE` / `CANVAS_HEIGHT_PX` / `CANVAS_DPI` | `8` / `680` / `88` | 一页多框画布常量；V1.2 起主画布按左右各自页面分批，`8` 是旧按题分批的兼容值 |
| `DRAFT_SCHEMA_VERSION` / `SAVE_DEBOUNCE_SECONDS` | `1` / `2.0` | 草稿格式与防抖 |
| `MATCH_CLEARED` | `-1` | `plan["matches"]` 中「解除匹配」的哨兵值 |
| `EXACT_CONFIDENCE` / `FUZZY_FLOOR` | `0.95` / `0.70` | 配套答案匹配阈值（`pair_import/matching.py`）；页码不参与匹配 |
| `PAIR_SIGNATURE_PREFIX` | `pair-v1:` | 配套导入计划签名前缀，重复导入据此拦截，不覆盖已有题目 |
| `SIDEBAR_WIDTH_PX` / `CONTENT_MAX_WIDTH_PX` | `160` / `0`（占满） | `common.layout_css()`，给主区让宽度 |
| `COL_RATIOS` | `(0.7, 7.6, 0.9)` | 页面整理三栏比例 |
| `SEQ_*` | 16 个 | `app/utils/ids.py`，`("name", "前缀", 宽度)` 三元组 |

### 11.4 测试地图

```bat
.venv\Scripts\python.exe -m pytest -q                 # 全量 685 passed, 6 warnings（约 5–6 分钟）
.venv\Scripts\python.exe -m pytest tests/test_editor_canvas.py -q
.venv\Scripts\python.exe -m pytest tests/test_no_check_mode.py -q
.venv\Scripts\python.exe -m pytest tests/test_answer_batch_confirm.py -q
.venv\Scripts\python.exe -m pytest -q -k "paper or navigation"
```

40 个 `test_*.py`（外加 `conftest.py` / `helpers.py`）。按主题分组：

| 组 | 文件 |
|---|---|
| 地基 | `test_migration` `test_ids` `test_settings` `test_images` `test_textsim` `test_pdf_service` `test_crop_service` |
| 导入 / 版面 / 水印 | `test_import_service` `test_pdf_merge` `test_watermark` `test_layout_service` |
| 题目 / 答案 / 解法 | `test_question_create` `test_answer_parser` `test_answer_service` `test_solution_service` |
| 查重 / 备份 / 补丁 | `test_duplicate_service` `test_backup` `test_browser_patch` |
| 回收站 / 标签 / 组卷 | `test_recycle_bin` `test_tag_service` `test_paper_service` |
| 界面冒烟 / 搜题 | `test_app_smoke` `test_search_page` `test_search_service` |
| 整卷自动切题 | `test_whole_paper` `test_whole_paper_workspace` `test_whole_paper_followup` `test_whole_paper_grid` |
| 编辑校对工作台 | `test_component` `test_editor_workbench` `test_editor_canvas` `test_editor_matching` `test_editor_draft` `test_editor_v12` `test_no_check_mode` `test_answer_batch_confirm` |
| 配套导入 | `test_pair_import_core`（结构模拟） `test_pair_import_real`（真实样本） `test_pair_import_flow`（流程回归） |

三条纪律（历史上都踩过）：
1. **测试永不碰真实数据**：`tests/conftest.py` 在导入 `app.*` **之前**把 `QB_DATA_DIR` 指向临时目录；
   手写验证脚本也要自己设，或只做只读操作。
2. **所有测试共享同一个临时库**：不要断言「库是空的」「编号从 1 开始」，跨用例污染用
   `source_id` / `paper_id` 限定范围；造题统一用 `tests/helpers.seed_question()`。
3. **给模块属性打桩必须用 `monkeypatch`**：`AppTest.from_string()` 与主进程共用 `sys.modules`，
   在 `preset` 字符串里写 `_pe._draft_form = lambda: None` 是永久污染，pytest 不会还原
   （症状：单独跑新文件全过，和前一个文件一起跑集体 `KeyError: 'wp_analyze'`）。

6 条 warning 来自第三方（Streamlit 内置图表调 pandas 的 `inplace` 弃用），不是本项目问题。

### 11.5 40 条硬约定索引（正文见 `DEVELOPMENT.md` §14）

改代码前逐条对照，任何一条都曾导致过 bug。按主题归类：

| 条 | 主题 |
|---|---|
| 1–5 | 不擅自扩大范围、界面不写 SQL / 服务不 import streamlit、坐标、裁剪回原 PDF 重渲染、先出图落盘再写库 |
| 6–12 | 查重建记录前算、答案不进 `question_text`、两种答案来源同结构、原文件永不改、每题一条答案、编号用 `sequences`、快照不自动跟随 |
| 13–20 | UNIQUE 重排两步走、迁移文件永不改、`.bat` GBK+CRLF、PDF 中文 `STSong-Light`、卷面顺序、切分标题按字号、局域网 `0.0.0.0`、升级框架后重跑补丁 |
| 21–26 | 软删除处处过滤、永久删除墓碑化、标签走关联表、同页筛选器各自独立、页眉页脚是试卷级元数据、搜题防重走全库统一引擎 |
| 27–31 | 整卷切题是编排层不改建题链路、AppTest 打桩用 monkeypatch、编辑与提示走回调 + 折叠、整卷是主工作流单页收进折叠区、多题双列网格（**已被 33 取代**） |
| 32–34 | 规格 V1.1 分阶段实施与四项用户裁决、主区是「一页多框」双栏画布、人工配对在候选计划内改且草稿只存事实字段 |
| 35 | V1.2 左右独立滚动 / 区域对象与题目对象分离 / 新框必须人工指定题号（覆盖 32 的「同步滚动」裁决） |
| 36 | 整卷画布恒可编辑（无检查模式）、答案整理批量确认 / 全选未确认、待配队列缩 40% 且已确认沉底 |
| 37 | 多份 PDF 合并是纯内存编排 + 明确导入，产物走 `import_service.import_pdf()`，零新表零迁移 |
| 38 | 整卷双栏画布左右都能翻完整页数（无框页也是可拖框的整页画布）；默认页按侧别：左第 1 页 / 右答案区首页 |
| 39 | 学生版 / 教师版配套导入是独立增量包、解析纯内存；只有 `adapter.import_plan()` 写库；匹配绝不按页码；候选知识点不自动入库；零新表零迁移 |
| 40 | 规则2 待审核区：自动识别只「提交待审核」、008 三表持久化、唯一入库出口 `review_service.confirm_selected()`、默认一个都不勾、原件 PDF 并排对照可修正、绝不改 `questions.status` |

用户已确认的四项裁决（2026-11-09）：左右**同步滚动**、侧栏**允许压窄**到 160px、
草稿持久化**新增 007 迁移**、匹配关系**只在候选计划内改配对**（不建独立 Match 表）；
另按规格 §7.3 **不把多页拼成长图**，按页独立画布、坐标原样按 `page_id` 存。
> ⚠️ **第一项已被 2026-11-10 的 V1.2 需求覆盖**：用户改为要求左右**独立**滚动 /
翻页 / 缩放，只保留点击时的一次性跨栏定位（见硬约定 35 / 补记 14）。
其余三项裁决与「不拼长图」仍然有效；本节保留原裁决以说明来龙去脉。

### 11.6 当前状态快照（2026-11-13 补记 19 复核，**会随导入变化**）

> **本节是全项目唯一允许写「当前行数 / 下一个编号」的地方**，
> `DEVELOPMENT.md` §13.2 与 `docs/HANDOFF.md` §九 都指向这里，不再重复写数字。
> 快照只用于建立认知，**任何判断都以只读 SQL / `backup_cli.py --check` 重新核对为准**：
>
> ```bat
> .venv\Scripts\python.exe -c "import sqlite3;c=sqlite3.connect('data/database/questionbank.db');print([(t,c.execute('SELECT COUNT(*) FROM '+t).fetchone()[0]) for t in ('sources','source_pages','questions','editor_drafts','practice_papers')]);print(c.execute('PRAGMA integrity_check').fetchone())"
> ```

| 项 | 实测值 |
|---|---|
| `APP_VERSION` | `1.4.3`（未单独发版） |
| 迁移 / 表 | **v8**（`001`–`008` 全部已执行）；30 张物理表 = 28 业务 + `schema_migrations` + `sqlite_sequence`；67 索引 / 34 外键 |
| 完整性 | `PRAGMA integrity_check = ok`；外键异常 **0**；`backup_cli.py --check`：缺失文件 **0**（13:27 已按用户确认清理 `S0002`–`S0004` 三条导入失败的归档残留） |
| 字典 | **218 行**：`subjects 2` / `grades 3` / `question_types 9` / `chapters 39` / `knowledge_points 165` |
| 业务数据 | `sources 3`（`S0001` 鼓楼区八年级上期中**数学**卷 27 页、`S0005` / `S0006` 平面直角坐标系学生版 / 教师版，均为 `processed`）、`source_pages 57`；**已点过「保存到题库」**：`questions 26` / `question_assets 34` / `question_answers 26` / `answer_assets 43` / `answer_versions 29` / `tags 3` / `question_tags 78` / `audit_logs 56`；`editor_drafts 2`（清理时级联删掉残留资料的 2 条草稿）、`practice_papers 1`（`P0001 数学 练习卷 2026-11-11`，未出题）/ `backup_records 4` / `import_tasks 0` / `review_batches 0` / `review_items 0` / `review_files 0` |
| 磁盘 | `data/sources/pdf/` 3 个 PDF，与 `sources` 三条记录一一对应，无缺失；`data/pages/` 三份资料的页面图；题目 / 答案目录已有出图 |
| `sequences` | 12 行（`answer=62` `answer_asset=45` `answer_version=29` `asset=34` `backup=7` `chapter=39` `knowledge=165` `page=117` `paper=1` `question=26` `source=6` `tag=3`）；列名为 `name` / `value`，不是 `seq`；删除资料**不回退发号器**，下一个编号仍是 `S0007` |
| `system_settings` | 3 行：`recycle_last_purge`（回收站按天节流）、`backup.last_status=success`、`backup.last_success_at`（2026-11-13 补记 19 迁移前备份写入） |
| 测试基线 | `695 passed, 6 warnings` |
| 兼容补丁 | `browser_patch.py --check` → 已打补丁 |
| 服务 | 2026-11-13 补记 19 复核时 8501 未监听；改完代码需 `stop.bat` → `start.bat`（Streamlit 不热重载） |
| 项目外备份 | `../_BACKUP_BEFORE_RESET_20261110_101220.zip`（13.0 MB，第二次完整重置前）；`_BACKUP_BEFORE_DELETE_20261111_132705.zip`（24.2 MB，**删除 3 条残留资料前**的完整备份，内含这 3 条记录，可回滚）；`data/backups/questionbank_manual_20261113_094850.zip`（25 MB / 195 文件，**补记 18 开发前**备份）；`data/backups/questionbank_manual_20261113_121032.zip`（24.2 MB，**规则整改阶段 0** 备份）、`questionbank_manual_20261113_124919.zip`（24.2 MB，**008 迁移前**备份，可回滚到 v7）；约 147 MB 历史文件在 Windows 回收站可还原 |

⚠️ **数据边界**：2026-11-10 做过**第二次完整重置**，清空前那批是测试数据；用户随后导入的
`S0001` 属于**重新开始建的正式题库**。「都是测试数据」这个判断只适用于重置前，
之后要动数据必须**重新盘点 → 先备份 → 找用户确认**，不沿用旧结论。
2026-11-11 只读复核时题库已有 26 道正式题、26 条答案；补记 15 / 16 / 17 / 18 的开发全程未写真实库，
2026-11-13 为补记 18 按规格 §12 做过一次开发前备份，两份真实样本 `S0005` / `S0006` 只在**临时数据副本**上做端到端导入冒烟（49 题 / 49 答案），副本跑完即删。
2026-11-13 补记 19 规则整改：阶段 0 先做 `questionbank_manual_20261113_121032.zip` 备份，008 迁移前又做 `questionbank_manual_20261113_124919.zip`；真实库只读盘点后只补跑 008（新增 3 张表、旧表一行未改），26 道正式题 / 3 份资料一行未动；端到端冒烟在真实库**临时副本**上验证「提交不入库 / 确认才入库」，副本跑完即删。
13:27 另按用户明确确认**单独做过一次数据清理**：删除 `S0002`–`S0004` 三条导入失败的归档
残留（级联 2 条草稿），先备份、事务内删除、写审计日志，26 道正式题未受影响。
上表只是重置后刚恢复导入时的快照，行数与编号会持续增长 ——
`DEVELOPMENT.md` §13.2 与 `docs/HANDOFF.md` §九 已统一指向本节，不再各自写死数字。

### 11.7 接手自检清单

```bat
cd "<项目根目录>/question_bank"
.venv\Scripts\python.exe -m pytest -q                 # 应为 685 passed
.venv\Scripts\python.exe backup_cli.py --check        # 完整性 ok / 外键 0 / 缺失文件 0
.venv\Scripts\python.exe browser_patch.py --check     # 已打补丁
.venv\Scripts\python.exe -m compileall -q app tests   # 应无输出
grep -n "APP_VERSION" app/config/defaults.py          # 应为 1.4.3
```

再确认：

- [ ] 先读 `docs/HANDOFF.md` 与 `DEVELOPMENT.md` §14，不要凭猜改
- [ ] 用户报「点了没反应」先写 AppTest 复现，改完跑同一个脚本确认（§13.1）
- [ ] 按 §20.1 六项汇报：完成内容 / 新增与修改文件 / 跑测试 / 测试结果 / 已知问题 / 等待验收
- [ ] 新增表或字段 → 新迁移文件 + `docs/DATABASE.md` + 服务层白名单 + 针对性测试
- [ ] 文档改动按「全量预检 → 统一写盘」同步 `DEVELOPMENT.md` / `docs/HANDOFF.md` /
      `README.md` / `docs/DATABASE.md` / `CHANGELOG.md` 里的基线数字
- [ ] 临时脚本（`data/temp/`）已清理，真实数据没被动过
- [ ] 6 条 warning 是第三方弃用，不要为了「清零」去改产品代码

