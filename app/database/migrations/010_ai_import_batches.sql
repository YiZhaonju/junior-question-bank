-- ============================================================
-- 010_ai_import_batches.sql  AI 拆解导入待审核批次与解析源码存储
--
-- 1. 新增 ai_import_batches 表：持久保存客户端 Gemini 拆解出的题目与答案候选，
--    严格遵守 PROJECT_RULES.md 规则 2（自动/AI 拆解结果一律先进待审核区，重启不丢，
--    仅在人工逐题查看、明确勾选确认后才写入 questions / question_answers）。
-- 2. question_answers 新增 raw_markdown 字段：保存 LaTeX / SVG 原始文本以便二次编辑重绘；
--    同时 answer_text 保持空串、由 300 DPI 公式与图形渲染图走 answer_assets 输出，
--    避免浏览器或导出答案版 PDF 时泄漏原始 LaTeX 代码或重复印两遍。
-- ============================================================

CREATE TABLE ai_import_batches (
    batch_id            TEXT PRIMARY KEY,
    batch_mode          TEXT NOT NULL DEFAULT 'new_exam'
                        CHECK (batch_mode IN ('new_exam', 'attach_answers')),
    source_name         TEXT NOT NULL DEFAULT '',
    target_source_id    TEXT REFERENCES sources(source_id) ON DELETE SET NULL,
    committed_source_id TEXT REFERENCES sources(source_id) ON DELETE SET NULL,
    orig_file_path      TEXT,
    orig_file_type      TEXT NOT NULL DEFAULT '',
    subject_id          TEXT NOT NULL DEFAULT 'unset',
    paper_tags_json     TEXT NOT NULL DEFAULT '[]',
    items_json          TEXT NOT NULL DEFAULT '[]',
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'partial', 'committed', 'archived')),
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX idx_ai_batches_status ON ai_import_batches(status, updated_at DESC);

ALTER TABLE question_answers ADD COLUMN raw_markdown TEXT NOT NULL DEFAULT '';
