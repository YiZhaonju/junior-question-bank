-- 自定义标签：一题多标签。
--
-- 标签是全局字典（不绑定学科 / 年级 / 某道题），question_tags 是多对多关联表。
-- 两级 ON DELETE CASCADE：删标签自动解绑，删题目行自动清理关联。
-- 注意题目「永久删除」是墓碑化（保留 questions 行），所以 question_repo.purge_questions()
-- 必须显式 DELETE FROM question_tags，和它清理其他子表的做法一致。
CREATE TABLE IF NOT EXISTS tags (
    tag_id     TEXT PRIMARY KEY,
    name       TEXT NOT NULL COLLATE NOCASE UNIQUE,
    color      TEXT NOT NULL DEFAULT 'gray',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS question_tags (
    question_id TEXT NOT NULL REFERENCES questions(question_id) ON DELETE CASCADE,
    tag_id      TEXT NOT NULL REFERENCES tags(tag_id) ON DELETE CASCADE,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (question_id, tag_id)
);

CREATE INDEX IF NOT EXISTS idx_question_tags_tag ON question_tags(tag_id, question_id);
