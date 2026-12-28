-- ============================================================
-- 007_editor_draft.sql  整卷编辑候选计划的自动保存草稿（规格 V1.1 §11）
--
-- 背景：此前「页面整理」的 wp_plan 只存在于 st.session_state，刷新页面或
-- 关闭浏览器后，人工拖过的框、改过的题答案配对全部丢失。规格阶段 5 要求
-- 自动保存与重进恢复，且坐标必须是 PDF 原生 point（§10.5）。
--
-- 设计：
--   1. 一份资料（source_id）只保留一份草稿，UPSERT 覆盖，不堆历史版本；
--      revision 只是给人看的「改过多少次」，不用于并发控制。
--   2. plan_json 存候选计划的结构化快照（items / groups / answer_groups /
--      matches / warnings / token / manual_edits），不含撤销栈等运行时状态。
--   3. 草稿是**编辑中间态**，不是题库数据：不进 question / question_assets，
--      也不影响备份恢复里的业务表统计；资料被删时随外键级联清掉。
--   4. schema_ver 让将来改结构时能明确拒绝旧格式，而不是读出一堆脏数据。
-- ============================================================
CREATE TABLE IF NOT EXISTS editor_drafts (
    source_id   TEXT PRIMARY KEY REFERENCES sources(source_id) ON DELETE CASCADE,
    plan_json   TEXT NOT NULL,
    schema_ver  INTEGER NOT NULL DEFAULT 1,
    revision    INTEGER NOT NULL DEFAULT 1,
    updated_at  TEXT NOT NULL
);
