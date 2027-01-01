---
name: exam-paper-generator
description: 四档试卷生成（改自 learn-faster-kit exam-generator）：Quick Quiz / Section Test / Mock Exam / Full Simulation，题目卷与答案卷分离并附评分细则、常见错误与建议。
whenToUse:
- 需要生成模拟卷、章节测或全真模拟时
notFor:
- 快速课堂口头提问或变式练习（用 variant-interleaving）
- 评分执行（交 rubric-error-auditor）
---

## 1. 触发与边界
- 四档规模：Quick Quiz 15-20 分钟 10-15 题；Section Test 45-60 分钟 25-35 题；Mock Exam 90-120 分钟 50-75 题；Full Simulation 完全匹配真实考试格式。
- 真实格式优先取自 curriculumGrounding；找不到真实样卷时明确标注为通用格式，不谎称官方格式。
- 题目卷（exam-<topic>.md）与答案卷（exam-<topic>-ANSWERS.md）必须分开；答案卷含解释、常见错误、考查概念、分值拆分。
- 题目清晰无歧义、难度匹配、考查理解而非只考背诵；题量/分值与时间匹配档位。

## 2. 目标与输入
- 输入：档位、难度（easier / standard / challenging / mixed）、topic、考点蓝图、分值时间约束。
- 输出：题目卷、答案卷、评分范围与学习建议。

## 3. 步骤与检查
1. 确定档位与难度，确认考试时长、总题量、总分与题型配比。
2. 按蓝图分配题位：每道题标注 skillId、难度与分值，避免范围重叠或遗漏。
3. 撰写题目卷：结构包含标题、考生信息、时长、总分、答题说明、分节（选择 / 短答 / 长答）与答题区。
4. 撰写答案卷：每题给出正确选项/模型答案、解释、常见错误、考查概念、逐点给分细则。
5. 给出评分建议：各分数段后续复学建议与薄弱主题。
6. 自检：无题卷泄漏；题量分值吻合；全卷可打印；无未定义符号。

## 4. 交付物与验收
- 交付题目卷与答案卷两个独立产物（必要时提供可打印版式说明）。
- 验收：档位参数正确；题卷不含答案；答案卷有 rubric 与常见错误；建议与错题主题一致。

## 5. 权限与升级
- 不代做答卷；不伪造官方历年真题。
- 若课程资料缺失无法对齐真实格式 → 明确写假设并列为缺口。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
