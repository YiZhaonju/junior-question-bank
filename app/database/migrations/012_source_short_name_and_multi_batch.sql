-- ============================================================
-- 012_source_short_name_and_multi_batch.sql
--
-- 1. sources 新增 short_name：试卷概括来源简称（如「2025鼓楼期中」），用于组卷导出小字标注。
-- 2. practice_papers 新增 show_question_source：导出 PDF 时是否在每题旁显示来源简称（1=显示，0=隐藏）。
-- 3. ai_import_batches 新增 exams_json：支持多份试卷合并打包（一个题目包 + 一个答案包）识别并按原卷分卷入库。
-- ============================================================

ALTER TABLE sources ADD COLUMN short_name TEXT NOT NULL DEFAULT '';
ALTER TABLE practice_papers ADD COLUMN show_question_source INTEGER NOT NULL DEFAULT 1;
ALTER TABLE ai_import_batches ADD COLUMN exams_json TEXT NOT NULL DEFAULT '[]';
