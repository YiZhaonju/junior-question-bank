-- 题目图的感知哈希（dHash 64bit），用于重复题检测。
--
-- 为什么落在 question_assets 而不是 questions：一道题可能有多张图
-- （题干 + 配图），查重时按每张图分别比对更准，也不会因为换了主图而失效。
--
-- 老数据这一列为空，查重时按需补算并回写；不强制在迁移里全量计算，
-- 否则几千张图会让升级卡住。
ALTER TABLE question_assets ADD COLUMN dhash TEXT;

CREATE INDEX IF NOT EXISTS idx_asset_dhash ON question_assets(dhash);
