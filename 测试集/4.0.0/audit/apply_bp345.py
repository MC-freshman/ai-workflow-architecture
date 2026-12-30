"""补落 BP-3/4/5：各新增一条子款。锚点唯一断言，失败即整体不写。"""
import io
import sys

PATH = r"<workspace-root>\versions\架构基本原则.md"

NEW_37 = """- **3.7 验证结果按输入与版本复用（2026-11-30 4.0 修订）**：同一组输入（候选字节、契约版本、用例、环境、判据）验证过一次后，重复验证应复用该结果；任一相关输入变化时只重验受影响部分。**禁止**为"整体全绿"重跑与本次改动无关的格。复用必须有失效条件：输入摘要、版本、判据三者任一变化即失效，不得以"上次跑过"代替本次判定。

"""

NEW_46 = """- **4.6 项目拥有被授权的共享状态与任务入口（2026-11-30 4.0 修订）**：续跑所需的项目状态（任务 ID、锁引用、已完成阶段、验收结果、产物摘要）由**项目**持有，任何经授权的执行端按同一接口读取，**不得各自维护一份互相矛盾的项目副本**；客户端私有对话、凭据与日志仍留私有区（4.3② 不变）。项目状态写入须经同一协调入口并校验修订，框架不承诺约束绕过入口的外部程序（4.4 的明写代价照旧）。

"""

NEW_59 = """- **5.9 粒度按风险定，不按工时凑（2026-11-30 4.0 修订）**：5.2 的 2–3 小时是**上限参考**，不是最小手续。方案粒度按风险分三档——**只读**（产出读数即可停）、**候选**（停在下一次完整提交）、**生产**（交接检查点 + 结清 + 回滚锚）。小修的工时与判据可在方案里单独写明，但**不得**以"小修"为名跳过生产档的交接检查点与回滚锚；也不得为凑满 2–3 小时把一件小修改写成大表。

"""

JOBS = [
    ("\n---\n\n## BP-4　跨平台同一项目语义（协作原则）", NEW_37, "3.7"),
    ("\n---\n\n## BP-5　分步实施与完成判定（执行纪律原则）", NEW_46, "4.6"),
    ('\n**判据**：方案是否"可执行"', NEW_59, "5.9"),
]


def main():
    with io.open(PATH, encoding="utf-8") as stream:
        text = stream.read()
    before = text
    for anchor, block, label in JOBS:
        count = text.count(anchor)
        if count != 1:
            print("ABORT %s anchor count=%d" % (label, count))
            return 1
        text = text.replace(anchor, "\n" + block + anchor.lstrip("\n"), 1)
    if text == before:
        print("ABORT no change")
        return 1
    with io.open(PATH, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
    print("OK bytes %d -> %d" % (len(before.encode("utf-8")), len(text.encode("utf-8"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
