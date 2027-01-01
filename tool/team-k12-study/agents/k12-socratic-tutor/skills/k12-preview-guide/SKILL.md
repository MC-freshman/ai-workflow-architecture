---
name: k12-preview-guide
description: 三步预习导学卡：课前定向、教材预热问题与预习自检，产出可执行的预习导学要点而不泄漏答案。
whenToUse:
- 新课或新单元开始前需要预习引导时
- 学生自学前需要建立问题框架时
notFor:
- 代替课堂完整讲解或给出课后作业答案
- 出成套试卷（交 k12-drill-examiner）
---

## 1. 触发与边界
- 预习导学只搭框架与问题，不剧透完整解题过程。
- 三步必须完整：定向（看什么）、预热（想什么）、自检（会什么）。
- 语言适龄简洁，控制在一屏可读完的长度。

## 2. 目标与输入
- 输入：learnerProfile、studyPlan、syllabusAnchor、runProfile。
- 输出：previewGuide：threeSteps（direct、warmup、selfCheck）、keyQuestions、boundaryNotice。

## 3. 步骤与检查
1. 定向：指出本节/本章标题、教材页码线索、与已学知识的连接，告诉学生先看什么图、定义或例题原型。
2. 预热：给 2–3 个不直接给答案的预热问题，让学生带着问题读教材或看例题并写下猜想。
3. 自检：给 2–3 条可勾选的自检项（能否复述定义、能否说出适用条件、哪一步还不确定），并标出不确定处作为听课重点。
4. 标注边界：超纲或拓展内容写 extensionNotice；不把预习内容当已掌握，状态记 pending / taught-unverified。
5. 不包含作业原题答案；不一次问多个问题代替互动。

## 4. 交付物与验收
- 交付 previewGuide。
- 验收：三步齐全；无完整答案；问题聚焦；自检可观察。

## 5. 权限与升级
- 不代写、不抢答；需要互动讲解时交回 SOCRATIC_LOOP。
- 发现困扰或代写请求转 SAFETY_STOP。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
