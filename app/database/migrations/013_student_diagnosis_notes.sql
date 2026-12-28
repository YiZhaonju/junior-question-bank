-- ============================================================
-- 013_student_diagnosis_notes.sql
--
-- 学生历次 Gemini 错题/试卷分析结论与学习建议独立档案表（按学生隔离保存、支持连续追踪与历史调用组卷）：
-- - student_id：所属学生（外键级联清理，不同学生分析记录严格独立保存）
-- - subject_id：关联学科（如 math / physics / unset）
-- - title：本次分析主题或考试名称（如「第14周数学周测分析」「12月月考错题复盘」）
-- - weak_points_json：提取或人工维护的薄弱知识点标签 JSON 数组
-- - conclusion_text：完整的 Gemini 分析结论、阶段对比与针对性建议正文
-- - paper_id：可选关联据此生成的巩固练习卷编号（删除试卷时置空，不删分析档案）
-- - recorded_date：业务记录日期（YYYY-MM-DD，支持补录上周/历史日期以便按时间线对比）
-- ============================================================

CREATE TABLE student_diagnosis_notes (
    note_id          TEXT PRIMARY KEY,
    student_id       TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    subject_id       TEXT NOT NULL DEFAULT 'unset',
    title            TEXT NOT NULL DEFAULT '',
    weak_points_json TEXT NOT NULL DEFAULT '[]',
    conclusion_text  TEXT NOT NULL DEFAULT '',
    paper_id         TEXT REFERENCES practice_papers(paper_id) ON DELETE SET NULL,
    recorded_date    TEXT NOT NULL DEFAULT '',
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);

CREATE INDEX idx_sdn_student_time
    ON student_diagnosis_notes(student_id, recorded_date DESC, created_at DESC, note_id DESC);
