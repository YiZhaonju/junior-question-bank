-- ============================================================
-- 008_review_queue.sql  待审核区（PROJECT_RULES.md 规则2）
--
-- 背景：整卷自动切题与配套导入此前一步把识别结果写进正式 questions 表。
-- 规则2 要求「人工审核后才能正式入库」，且待审核数据必须持久保存。
--
-- 设计（增量、零改写旧表）：
--   1. 只新增 3 张表，不改任何既有表结构、不批量改历史数据 status。
--      真实库里 26 道生效题 status 全是 pending，若把正式入口默认改成
--      只认 normal，会让这些题集体消失，违反规则1 / 规则4。
--   2. review_batches 存候选计划、草稿属性、来源资料与确认进度；
--      review_files 把两份原始 PDF 以 BLOB 存在库内，审核时可直接渲染
--      原始页图，关闭程序 / 重启 / 备份恢复都不会丢；
--      review_items 一题一行，state 只能是 4 个人工可控状态。
--   3. 自动识别结果只写这三张表；只有人工明确确认后，才由 review_service
--      复用既有 question_service.create_batch() / answer_service.save_text()
--      写正式题库。questions 表本身不做任何状态语义切换。
--   4. 批次删除级联清掉文件与逐题状态；不动任何资料 / 题目。
-- ============================================================
CREATE TABLE IF NOT EXISTS review_batches (
    batch_id        TEXT PRIMARY KEY,
    kind            TEXT NOT NULL CHECK (kind IN ('pair', 'whole_paper')),
    title           TEXT NOT NULL DEFAULT '',
    source_id       TEXT,
    plan_json       TEXT NOT NULL,
    draft_json      TEXT NOT NULL DEFAULT '{}',
    source_ids_json TEXT NOT NULL DEFAULT '[]',
    meta_json       TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_files (
    batch_id   TEXT NOT NULL REFERENCES review_batches(batch_id) ON DELETE CASCADE,
    file_index INTEGER NOT NULL,
    name       TEXT NOT NULL,
    data       BLOB NOT NULL,
    PRIMARY KEY (batch_id, file_index)
);

CREATE TABLE IF NOT EXISTS review_items (
    batch_id    TEXT NOT NULL REFERENCES review_batches(batch_id) ON DELETE CASCADE,
    item_index  INTEGER NOT NULL,
    state       TEXT NOT NULL DEFAULT 'pending'
                CHECK (state IN ('pending', 'confirmed', 'rejected', 'done')),
    question_id TEXT,
    edited_json TEXT NOT NULL DEFAULT '{}',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (batch_id, item_index)
);

CREATE INDEX IF NOT EXISTS idx_review_items_state
    ON review_items(batch_id, state);
CREATE INDEX IF NOT EXISTS idx_review_batches_created
    ON review_batches(created_at DESC);
