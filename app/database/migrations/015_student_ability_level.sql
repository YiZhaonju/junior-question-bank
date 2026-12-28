-- ============================================================
-- 015_student_ability_level.sql
--
-- 为 students 增加平时水平档位字段 ability_level，用于在智能抽题时自动定调难度硬门槛与排序倾向：
-- - 'foundation' : 夯实基础（60分及以下，默认锁 D1-D2）
-- - 'standard'   : 常规均衡（默认兼容全部历史学生，按诊断报告或手动难度范围）
-- - 'advanced'   : 冲刺拔高（80分及以上，硬锁 D3-D5 且优先 D4-D5、避开入门题）
-- - 'elite'      : 压轴专攻（90分及以上，硬锁 D4-D5，专练综合压轴）
-- ============================================================

ALTER TABLE students ADD COLUMN ability_level TEXT NOT NULL DEFAULT 'standard';
