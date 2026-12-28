-- ============================================================
-- 011_student_practice.sql  学生极简档案、错题巩固做题记录与卷首提醒框
--
-- 1. students：极简学生名单（姓名 + 年级/备注），用于区分不同学生的做题记录。
-- 2. student_question_history：记录每位学生已出卷练习过的题目（自动防重抽），
--    支持 allow_repractice = 1（二刷放行：允许后续再次抽到该题）。
-- 3. practice_papers 新增：
--    - student_id：关联的学生编号（通用试卷为空）
--    - intro_note：卷首「薄弱点与审题提醒」文本（不含答案，仅提醒易错审题点）
--    - show_intro_note：导出学生版 PDF 时是否印出卷首提醒框（1=印出，0=不印）
--    - diagnosis_raw：保存原始《错题诊断报告》备查
-- ============================================================

CREATE TABLE students (
    student_id  TEXT PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    grade_note  TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE student_question_history (
    history_id       TEXT PRIMARY KEY,
    student_id       TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    question_id      TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    paper_id         TEXT REFERENCES practice_papers(paper_id) ON DELETE SET NULL,
    paper_name       TEXT NOT NULL DEFAULT '',
    practice_count   INTEGER NOT NULL DEFAULT 1,
    allow_repractice INTEGER NOT NULL DEFAULT 0 CHECK (allow_repractice IN (0, 1)),
    practiced_at     TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    UNIQUE (student_id, question_id)
);

CREATE INDEX idx_sqh_student ON student_question_history(student_id, allow_repractice, practiced_at DESC);

ALTER TABLE practice_papers ADD COLUMN student_id TEXT;
ALTER TABLE practice_papers ADD COLUMN intro_note TEXT NOT NULL DEFAULT '';
ALTER TABLE practice_papers ADD COLUMN show_intro_note INTEGER NOT NULL DEFAULT 1;
ALTER TABLE practice_papers ADD COLUMN diagnosis_raw TEXT NOT NULL DEFAULT '';
