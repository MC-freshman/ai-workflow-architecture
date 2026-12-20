# -*- coding: utf-8 -*-
"""repo-lint 0.10.0: governance_lint contract after BP retirement (Map 3 / #37 §3, #42 §5).

BP-1..BP-7 are retired; the current surface (AGENTS.md / README.md / invocation-adapters-spec.md)
no longer restates them, so RESTATED converges to an empty list and GT1/GT2/GT3/GT5 no longer
point at any current document. AUTHORITY stays in place as a historical block check: the §8
compact block completeness and version-stamp consistency must still be verified without
false positives, and archived documents must not be demanded as restatements.
"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

import governance_lint  # noqa: E402

AUTHORITY = governance_lint.AUTHORITY

AUTHORITY_TEXT = '''# 架构基本原则（历史）

> 版本：**1.4**

## 8 紧凑条文块

```markdown
- **BP-1 三仓职责与环境三归属**：tool/ agent/ software/ 各归其位。
- **BP-2 结论不互抄**：每端自证。
- **BP-3 验收三问**：真失败 / 增量 / 并进 conform。
- **BP-4 平台隔离**：不读别端 runtime。
- **BP-5 分步实施**：P 表分步，可安全停手。
- **BP-6 入库先行**：先 commit 再改。
- **BP-7 备份与平台隔离**：改前备份。
```

**1.4 修订**：BP 退役横幅与附录见顶部/文末，正文未改。
'''


def make_root(tmp, authority_text=AUTHORITY_TEXT):
    root = Path(tmp)
    authority = root / AUTHORITY
    authority.parent.mkdir(parents=True, exist_ok=True)
    authority.write_text(authority_text, encoding='utf-8')
    return root


def codes(findings):
    return {(item['code'], item['severity']) for item in findings}


class RestatedIsEmptyTests(unittest.TestCase):
    def test_restated_is_empty_after_bp_retirement(self):
        self.assertEqual(governance_lint.RESTATED, [])

    def test_archived_restatement_documents_are_not_demanded(self):
        """The four archived documents must not raise restated-missing once RESTATED is empty."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            # Archived docs are absent from the root; current docs carry no BP entries.
            for name in ('AGENTS.md', 'README.md', 'invocation-adapters-spec.md'):
                (Path(tmp) / name).write_text('# 现行文档\n\n不含 BP 条文。\n', encoding='utf-8')
            findings = governance_lint.lint_governance(root)
            self.assertEqual(findings, [])

    def test_restating_document_is_ignored_while_restated_is_empty(self):
        """A doc that happens to list BP titles is not compared while RESTATED is empty."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            (Path(tmp) / 'AGENTS.md').write_text(
                '- **BP-4 别的标题**：历史引用不是现行复述。\n', encoding='utf-8')
            findings = governance_lint.lint_governance(root)
            self.assertEqual(findings, [])


class HistoricalAuthorityStillCheckedTests(unittest.TestCase):
    def test_authority_missing_still_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            findings = governance_lint.lint_governance(Path(tmp))
            self.assertIn(('authority-missing', 'error'), codes(findings))

    def test_authority_block_incomplete_still_errors(self):
        text = AUTHORITY_TEXT.replace('- **BP-6 入库先行**：先 commit 再改。\n', '')
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp, text)
            findings = governance_lint.lint_governance(root)
            self.assertIn(('authority-block-incomplete', 'error'), codes(findings))

    def test_authority_version_stamp_drift_still_errors(self):
        text = AUTHORITY_TEXT.replace('**1.4 修订**', '**1.5 修订**')
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp, text)
            findings = governance_lint.lint_governance(root)
            self.assertIn(('authority-drift', 'error'), codes(findings))

    def test_valid_historical_authority_produces_no_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_root(tmp)
            findings = governance_lint.lint_governance(root)
            self.assertEqual(findings, [])


if __name__ == '__main__':
    unittest.main()
