-- 回收站：永久删除（或到期自动清空）后的墓碑标记。
--
-- 不能直接 DELETE FROM questions：practice_paper_items.question_id 有外键且
-- 没有 ON DELETE 动作，历史试卷的条目会挡住物理删除。而试卷快照本身不依赖
-- questions 行，只要保留一个空壳 ID 就能让外键继续成立。
--
-- 因此「永久删除」= 清空题文与所有子表数据 + 删掉不被试卷引用的图片文件
-- + 写 purged_at。所有题目查询都要排除 purged_at IS NOT NULL 的行：
-- 正常列表由 deleted_at IS NULL 自然排除，回收站列表需显式加条件。
ALTER TABLE questions ADD COLUMN purged_at TEXT;

CREATE INDEX IF NOT EXISTS idx_q_purged ON questions(purged_at, deleted_at);
