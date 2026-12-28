---
name: student-mistake-paper
description: 根据 Gemini 生成的学生《错题诊断报告》（或薄弱知识点指令），查询本地题库标签与该学生历史已做题目自动避重，查看候选题目 300 DPI 原卷截图精准挑题，一键生成带卷首审题提醒框的《学生巩固卷 PDF》与《教师答案解析版 PDF》并记入该生做题档案。当用户发来学生错题诊断报告、要求针对某学生薄弱知识点从题库抽题组巩固卷时激活此技能。
---

# 学生错题诊断针对性抽题组卷工作流

当用户提供学生的《错题诊断报告》（或指定学生姓名＋薄弱知识点要求出巩固卷）时，严格按以下 4 步执行：

## 1. 盘点题库标签与该生历史防重记录
运行项目根目录下的 `targeted_paper_cli.py catalog`：
```powershell
.venv\Scripts\python.exe targeted_paper_cli.py catalog --student "<学生姓名>"
```
- 查看题库现有的精准标签词汇表（将诊断报告中的口语化描述映射到题库真实存在的标签名，例如“折叠问题”同时映射 `图形翻折, 轴对称`）；
- 查看该生 `queried_student_diagnosis_notes`（历次已归档的 Gemini 分析结论与建议），结合前期顽固薄弱点综合考量；
- 确认该学生已有的 `queried_student_blocked_qids`（绝不重复挑选未放行的旧题）。

## 2. 检索候选池并查看 300 DPI 原题截图精选题目
运行 `targeted_paper_cli.py search` 拉取超额候选池（例如目标出 8 题，先搜出 15~20 道候选）：
```powershell
.venv\Scripts\python.exe targeted_paper_cli.py search --student "<学生姓名>" --subject "<学科>" --weak "<标签1,标签2,...>" --count 18
```
- 仔细阅读候选列表中的 `question_text`、`tags`、`difficulty` 与 `has_answer`；
- 对题干文字不含图形细节的几何题、函数图像题、物理光路/电路/实验题，使用 `read_file` 工具直接查看 `image_abs_paths` 中的 300 DPI 原题 PNG 截图，确保所选题目真正贴合学生的错因与考法；
- 按**由浅入深（基础辨析 → 同类变式 → 综合强化）**排定最终的 `Qxxxxx` 题号序列。

## 3. 一键创建巩固卷并生成双份高清 PDF（自动记入做题史＋自动归档本次分析结论）
准备好 2~3 条简明、**绝不泄露具体答案**的「卷首薄弱点与审题提醒」，并将老师发来的 Gemini 诊断报告全文存入临时文件通过 `--diagnosis-file` 传入（自动归档到该生的 `student_diagnosis_notes` 个人分析档案），调用 `targeted_paper_cli.py build`：
> **★ 卷名与卷首提醒措辞规范（长期生效）**：学生版 PDF 标题与卷首提醒框是直接印给学生本人看的，**严禁出现具体分数、目标分（如“75分”“54分”）、“补底”“降维”“基础差”等容易打击学生信心的字眼**；统一使用中性、积极的专题命名（例如：`张子轩-八上数学重点题型专项巩固（一）`、`林思远-物理光学与物态变化专题强化`）。
```powershell
.venv\Scripts\python.exe targeted_paper_cli.py build --student "<学生姓名>" --title "<卷名>" --subject "<学科>" --mode practice --qids "Q00001,Q00002,..." --intro "1. 提醒一...`n2. 提醒二..." --diagnosis-file "<临时诊断文本路径>"
```
> 若老师仅要求将某次 Gemini 分析结论保存到该生档案而暂不出卷，可直接运行 `targeted_paper_cli.py note-add --student "<学生姓名>" --title "<分析主题>" --text-file "<结论路径>"`。

## 4. 向老师汇报选题清单与双端下载入口
- 用简明表格或列表说明每道入选题目（`完整标题` + `题号` + `针对哪个错因/薄弱点`）；
- 给出生成的《学生练习版 PDF》与《答案解析版 PDF》可点击文件链接，并提示该巩固卷已同步出现在网页端左侧 **`🎯 错题巩固 -> 📂 已生成的巩固卷`** 中，随时可微调或下载打印。
