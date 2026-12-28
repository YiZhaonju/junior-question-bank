-- 试卷自定义页眉页脚。
-- 留空表示沿用系统默认（卷名 / 版本·日期 / 页码）。
-- 这是「试卷级元数据」，不属于 practice_paper_items 的题目快照：
-- 老师改了页眉后重新导出 PDF 就该生效，不需要重拍题目快照。
ALTER TABLE practice_papers ADD COLUMN header_text TEXT NOT NULL DEFAULT '';
ALTER TABLE practice_papers ADD COLUMN footer_text TEXT NOT NULL DEFAULT '';
