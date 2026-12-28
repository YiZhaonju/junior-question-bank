-- ============================================================
-- 014_diagnosis_note_kind.sql
--
-- 为 student_diagnosis_notes 增加「单次考试分析 / 连续分析结论」两类区分与合并溯源字段：
-- 1. note_kind：'single'（单次考试分析，默认值，兼容全部历史记录）或 'continuous'（连续分析结论：多次合并总结）。
-- 2. source_note_ids_json：当 note_kind='continuous' 时，记录合并所依据的原始 note_id JSON 数组。
-- ============================================================

ALTER TABLE student_diagnosis_notes ADD COLUMN note_kind TEXT NOT NULL DEFAULT 'single';
ALTER TABLE student_diagnosis_notes ADD COLUMN source_note_ids_json TEXT NOT NULL DEFAULT '[]';
CREATE INDEX IF NOT EXISTS idx_sdn_student_kind_time
    ON student_diagnosis_notes(student_id, subject_id, note_kind, recorded_date DESC, created_at DESC);
