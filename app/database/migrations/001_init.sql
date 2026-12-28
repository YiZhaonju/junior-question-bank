-- ============================================================
-- 001_init.sql  第一阶段初始结构（V1.0）
--
-- 约定
--   1. 时间统一 TEXT，格式 'YYYY-MM-DD HH:MM:SS'，本地时间，可直接排序比较
--   2. 文件统一存「相对 data/ 的 POSIX 路径」，禁止存绝对路径
--   3. 主键统一业务编号（TEXT），如 Q00001 / K00001 / P0001
--   4. 坐标统一存 PDF 原生坐标系（point，72dpi），原点左上，已应用页面旋转
--   5. 已发布的迁移脚本不得修改，后续变更必须新增 002_xxx.sql
--   6. 第一阶段不建 students / mistakes / ai_logs 等表（见 docs/DESIGN_PHASE1.md）
-- ============================================================

-- ------------------------------------------------------------
-- 一、字典表
-- ------------------------------------------------------------
CREATE TABLE subjects (
    subject_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

CREATE TABLE grades (
    grade_id    TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    level       INTEGER NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

-- 题型字典：数学 6 类、物理 7 类，通过 subject_id 区分；为空表示通用
CREATE TABLE question_types (
    type_code   TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    subject_id  TEXT REFERENCES subjects(subject_id),
    has_options INTEGER NOT NULL DEFAULT 0,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

CREATE UNIQUE INDEX ux_qtype_name ON question_types(ifnull(subject_id, ''), name);

-- 章节：与知识点分开，便于将来对接不同教材版本
CREATE TABLE chapters (
    chapter_id  TEXT PRIMARY KEY,
    subject_id  TEXT NOT NULL REFERENCES subjects(subject_id),
    grade_id    TEXT REFERENCES grades(grade_id),
    semester    TEXT NOT NULL DEFAULT '',
    name        TEXT NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE INDEX idx_chapters ON chapters(subject_id, grade_id, semester);

-- ------------------------------------------------------------
-- 二、知识点树
-- ------------------------------------------------------------
CREATE TABLE knowledge_points (
    knowledge_point_id TEXT PRIMARY KEY,
    subject_id  TEXT NOT NULL REFERENCES subjects(subject_id),
    grade_id    TEXT REFERENCES grades(grade_id),
    chapter_id  TEXT REFERENCES chapters(chapter_id),
    parent_id   TEXT REFERENCES knowledge_points(knowledge_point_id),
    name        TEXT NOT NULL,
    sort_order  INTEGER NOT NULL DEFAULT 0,
    importance  INTEGER NOT NULL DEFAULT 3 CHECK (importance BETWEEN 1 AND 5),
    notes       TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'enabled' CHECK (status IN ('enabled', 'disabled')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE UNIQUE INDEX ux_kp_name ON knowledge_points(subject_id, ifnull(parent_id, ''), name);
CREATE INDEX idx_kp_subject ON knowledge_points(subject_id, grade_id);
CREATE INDEX idx_kp_parent ON knowledge_points(parent_id);

-- ------------------------------------------------------------
-- 三、原始资料与页面
-- ------------------------------------------------------------
CREATE TABLE sources (
    source_id       TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    file_type       TEXT NOT NULL CHECK (file_type IN ('pdf', 'jpg', 'jpeg', 'png', 'text')),
    original_path   TEXT,
    processed_path  TEXT,
    file_hash       TEXT,
    file_size       INTEGER,
    page_count      INTEGER NOT NULL DEFAULT 0,
    text_content    TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'imported'
                    CHECK (status IN ('imported', 'processing', 'processed', 'failed', 'archived')),
    error_message   TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '',
    import_time     TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX idx_sources_status ON sources(status, import_time);
CREATE INDEX idx_sources_hash ON sources(file_hash);

-- 页面：渲染图与缩略图在导入时预生成，浏览时只读磁盘
CREATE TABLE source_pages (
    page_id      TEXT PRIMARY KEY,
    source_id    TEXT NOT NULL REFERENCES sources(source_id) ON DELETE CASCADE,
    page_number  INTEGER NOT NULL,
    width_pt     REAL NOT NULL DEFAULT 0,
    height_pt    REAL NOT NULL DEFAULT 0,
    rotation     INTEGER NOT NULL DEFAULT 0 CHECK (rotation IN (0, 90, 180, 270)),
    render_path  TEXT,
    thumb_path   TEXT,
    render_dpi   INTEGER NOT NULL DEFAULT 150,
    text_content TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    UNIQUE (source_id, page_number)
);

CREATE INDEX idx_pages_source ON source_pages(source_id, page_number);

-- ------------------------------------------------------------
-- 四、题目
-- ------------------------------------------------------------
CREATE TABLE questions (
    question_id     TEXT PRIMARY KEY,
    subject_id      TEXT NOT NULL REFERENCES subjects(subject_id),
    grade_id        TEXT REFERENCES grades(grade_id),
    semester        TEXT NOT NULL DEFAULT '',
    chapter_id      TEXT REFERENCES chapters(chapter_id),
    question_type   TEXT NOT NULL REFERENCES question_types(type_code),
    question_text   TEXT NOT NULL DEFAULT '',
    primary_knowledge_point_id TEXT REFERENCES knowledge_points(knowledge_point_id),
    difficulty      INTEGER NOT NULL DEFAULT 3 CHECK (difficulty BETWEEN 1 AND 5),
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('normal', 'pending', 'archived')),
    source_id       TEXT REFERENCES sources(source_id),
    notes           TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    deleted_at      TEXT
);

CREATE INDEX idx_q_filter ON questions(subject_id, grade_id, difficulty, status);
CREATE INDEX idx_q_status ON questions(status);
CREATE INDEX idx_q_kp ON questions(primary_knowledge_point_id);
CREATE INDEX idx_q_source ON questions(source_id);

-- 题目图片区域：一题可多张，支持跨页题
-- 坐标存 PDF point（未缩放），配合 rotation 可精确复现裁剪
CREATE TABLE question_assets (
    asset_id       TEXT PRIMARY KEY,
    question_id    TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    source_page_id TEXT REFERENCES source_pages(page_id) ON DELETE SET NULL,
    asset_path     TEXT NOT NULL,
    asset_type     TEXT NOT NULL DEFAULT 'crop'
                   CHECK (asset_type IN ('crop', 'fullpage', 'image')),
    x0             REAL,
    y0             REAL,
    x1             REAL,
    y1             REAL,
    page_width_pt  REAL,
    page_height_pt REAL,
    rotation       INTEGER NOT NULL DEFAULT 0,
    render_dpi     INTEGER NOT NULL DEFAULT 300,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    notes          TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL
);

CREATE INDEX idx_qa_question ON question_assets(question_id, sort_order);
CREATE INDEX idx_qa_page ON question_assets(source_page_id);

-- 题目与知识点：多对多，必须且只能有一个主要知识点
CREATE TABLE question_knowledge_points (
    question_id        TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    knowledge_point_id TEXT NOT NULL REFERENCES knowledge_points(knowledge_point_id),
    is_primary         INTEGER NOT NULL DEFAULT 0,
    created_at         TEXT NOT NULL,
    PRIMARY KEY (question_id, knowledge_point_id)
);

CREATE UNIQUE INDEX ux_qkp_primary ON question_knowledge_points(question_id)
    WHERE is_primary = 1;
CREATE INDEX idx_qkp_kp ON question_knowledge_points(knowledge_point_id);

-- ------------------------------------------------------------
-- 五、答案
-- ------------------------------------------------------------
CREATE TABLE question_answers (
    answer_id          TEXT PRIMARY KEY,
    question_id        TEXT NOT NULL UNIQUE REFERENCES questions(question_id) ON DELETE CASCADE,
    answer_text        TEXT NOT NULL DEFAULT '',
    source_description TEXT NOT NULL DEFAULT '',
    review_status      TEXT NOT NULL DEFAULT 'none'
                       CHECK (review_status IN ('none', 'pending', 'confirmed', 'questionable')),
    current_version    INTEGER NOT NULL DEFAULT 0,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);

CREATE INDEX idx_answers_status ON question_answers(review_status);

-- 答案历史版本：只追加，不覆盖
CREATE TABLE answer_versions (
    version_id         TEXT PRIMARY KEY,
    answer_id          TEXT NOT NULL REFERENCES question_answers(answer_id) ON DELETE CASCADE,
    version_number     INTEGER NOT NULL,
    answer_snapshot    TEXT NOT NULL DEFAULT '{}',
    review_status      TEXT NOT NULL DEFAULT 'pending',
    source_description TEXT NOT NULL DEFAULT '',
    change_note        TEXT NOT NULL DEFAULT '',
    created_at         TEXT NOT NULL,
    UNIQUE (answer_id, version_number)
);

CREATE TABLE answer_assets (
    asset_id       TEXT PRIMARY KEY,
    answer_id      TEXT NOT NULL REFERENCES question_answers(answer_id) ON DELETE CASCADE,
    asset_path     TEXT NOT NULL,
    source_page_id TEXT REFERENCES source_pages(page_id) ON DELETE SET NULL,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL
);

CREATE INDEX idx_aa_answer ON answer_assets(answer_id, sort_order);

-- 多解法
CREATE TABLE question_solutions (
    solution_id    TEXT PRIMARY KEY,
    question_id    TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    title          TEXT NOT NULL DEFAULT '',
    description    TEXT NOT NULL DEFAULT '',
    is_recommended INTEGER NOT NULL DEFAULT 0,
    sort_order     INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE INDEX idx_solutions ON question_solutions(question_id, sort_order);

-- 解法步骤
CREATE TABLE solution_steps (
    step_id      TEXT PRIMARY KEY,
    solution_id  TEXT NOT NULL REFERENCES question_solutions(solution_id) ON DELETE CASCADE,
    step_number  INTEGER NOT NULL,
    step_text    TEXT NOT NULL DEFAULT '',
    formula_text TEXT NOT NULL DEFAULT '',
    asset_path   TEXT,
    created_at   TEXT NOT NULL,
    UNIQUE (solution_id, step_number)
);

-- ------------------------------------------------------------
-- 六、试卷
-- ------------------------------------------------------------
CREATE TABLE practice_papers (
    paper_id            TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    subject_id          TEXT REFERENCES subjects(subject_id),
    grade_id            TEXT REFERENCES grades(grade_id),
    selection_conditions TEXT NOT NULL DEFAULT '{}',
    answer_mode         TEXT NOT NULL DEFAULT 'with_analysis'
                        CHECK (answer_mode IN ('answer_only', 'with_analysis')),
    student_pdf_path    TEXT,
    answer_pdf_path     TEXT,
    status              TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'generated', 'archived')),
    notes               TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX idx_papers ON practice_papers(subject_id, grade_id, created_at);

-- 试卷条目：存快照，历史试卷不随题库修改而变
CREATE TABLE practice_paper_items (
    item_id               TEXT PRIMARY KEY,
    paper_id              TEXT NOT NULL REFERENCES practice_papers(paper_id) ON DELETE CASCADE,
    question_id           TEXT NOT NULL REFERENCES questions(question_id),
    sort_order            INTEGER NOT NULL,
    group_label           TEXT NOT NULL DEFAULT '',
    question_snapshot     TEXT NOT NULL DEFAULT '{}',
    answer_snapshot       TEXT NOT NULL DEFAULT '{}',
    asset_snapshot        TEXT NOT NULL DEFAULT '[]',
    answer_status_snapshot TEXT NOT NULL DEFAULT 'none',
    full_score            REAL,
    created_at            TEXT NOT NULL,
    UNIQUE (paper_id, sort_order)
);

CREATE INDEX idx_paper_items ON practice_paper_items(paper_id, sort_order);
CREATE INDEX idx_paper_items_q ON practice_paper_items(question_id);

-- ------------------------------------------------------------
-- 七、任务与系统
-- ------------------------------------------------------------
CREATE TABLE import_tasks (
    task_id       TEXT PRIMARY KEY,
    source_id     TEXT REFERENCES sources(source_id) ON DELETE CASCADE,
    task_type     TEXT NOT NULL
                  CHECK (task_type IN ('import_pdf', 'import_image', 'render_pages',
                                       'thumbnails', 'export_pdf', 'backup')),
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending', 'running', 'paused', 'done', 'failed', 'cancelled')),
    current_page  INTEGER NOT NULL DEFAULT 0,
    total_pages   INTEGER NOT NULL DEFAULT 0,
    progress      REAL NOT NULL DEFAULT 0,
    error_message TEXT NOT NULL DEFAULT '',
    retry_count   INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT,
    updated_at    TEXT NOT NULL
);

CREATE INDEX idx_tasks ON import_tasks(status, created_at);

CREATE TABLE system_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);

CREATE TABLE backup_records (
    backup_id      TEXT PRIMARY KEY,
    kind           TEXT NOT NULL DEFAULT 'manual'
                   CHECK (kind IN ('manual', 'daily', 'weekly', 'pre_restore')),
    file_path      TEXT NOT NULL,
    size_bytes     INTEGER,
    status         TEXT NOT NULL DEFAULT 'success'
                   CHECK (status IN ('success', 'failed', 'verified')),
    error_message  TEXT NOT NULL DEFAULT '',
    schema_version INTEGER,
    created_at     TEXT NOT NULL
);

CREATE INDEX idx_backup ON backup_records(kind, created_at);

CREATE TABLE audit_logs (
    log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    action      TEXT NOT NULL,
    target_type TEXT NOT NULL DEFAULT '',
    target_id   TEXT NOT NULL DEFAULT '',
    detail      TEXT NOT NULL DEFAULT '',
    actor       TEXT NOT NULL DEFAULT 'local',
    created_at  TEXT NOT NULL
);

CREATE INDEX idx_audit ON audit_logs(created_at);

-- 发号器：编号只增不减，永不复用
CREATE TABLE sequences (
    name  TEXT PRIMARY KEY,
    value INTEGER NOT NULL DEFAULT 0
);
