-- ============================================================
-- 009_v2_streamline.sql  V2 业务精简与流程重构
--
-- 1. 预置「未设置」(unset) 学科与题型，使试卷导入入库时无需填写属性表单，
--    仅记录来源文件名与原卷题号，后续在题库中单题或批量修改。
-- 2. questions 增加 source_question_no（原卷题号）与 difficulty_set（是否已设难度）。
-- 3. sources 增加 import_mode（single_q / single_qa / pair_qa / answer_companion）
--    与 answer_source_id（题答双文件模式下关联的答案卷资料编号）。
-- 4. practice_papers 增加 paper_mode（practice 练习顺排 / exam 标准按题型分大题）。
-- ============================================================

INSERT OR IGNORE INTO subjects(subject_id, name, sort_order, enabled, created_at)
VALUES ('unset', '未设置', 0, 1, datetime('now', 'localtime'));

INSERT OR IGNORE INTO question_types(type_code, name, subject_id, has_options, sort_order, enabled, created_at)
VALUES ('unset', '未设置', NULL, 0, 0, 1, datetime('now', 'localtime'));

ALTER TABLE questions ADD COLUMN source_question_no INTEGER;
ALTER TABLE questions ADD COLUMN difficulty_set INTEGER NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_q_source_no ON questions(source_id, source_question_no);

ALTER TABLE sources ADD COLUMN import_mode TEXT NOT NULL DEFAULT 'single_qa';
ALTER TABLE sources ADD COLUMN answer_source_id TEXT REFERENCES sources(source_id) ON DELETE SET NULL;

ALTER TABLE practice_papers ADD COLUMN paper_mode TEXT NOT NULL DEFAULT 'practice';
