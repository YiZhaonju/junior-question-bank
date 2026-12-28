-- V1.1.2 答案采集：答案图片也要能按原始坐标重新出图。
--
-- 001_init.sql 建 answer_assets 时只存了 asset_path 和 source_page_id，
-- 缺少几何信息，导致答案图一旦生成就无法按原始坐标重渲染（换 dpi 会模糊）。
-- 这里补齐与 question_assets 完全一致的字段，让答案图和题目图走同一条出图路径。
--
-- 老数据（本迁移之前产生的答案图片）这些列为 NULL，regenerate 时会被明确拒绝，
-- 不会产生错图。

ALTER TABLE answer_assets ADD COLUMN x0 REAL;
ALTER TABLE answer_assets ADD COLUMN y0 REAL;
ALTER TABLE answer_assets ADD COLUMN x1 REAL;
ALTER TABLE answer_assets ADD COLUMN y1 REAL;
ALTER TABLE answer_assets ADD COLUMN page_width_pt REAL;
ALTER TABLE answer_assets ADD COLUMN page_height_pt REAL;
ALTER TABLE answer_assets ADD COLUMN rotation INTEGER NOT NULL DEFAULT 0;
ALTER TABLE answer_assets ADD COLUMN render_dpi INTEGER NOT NULL DEFAULT 300;

CREATE INDEX IF NOT EXISTS idx_answer_assets_answer ON answer_assets(answer_id, sort_order);

-- 按资料查「待配答案」的题目时需要走 source_id + 页码，补一个联合索引。
CREATE INDEX IF NOT EXISTS idx_question_assets_page ON question_assets(source_page_id, y0);
