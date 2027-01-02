// Resume-preview whitelist remains fail-closed for paths outside the allowed
// onboarding runtime areas. The retired entry-skill staging export is gone.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { automaticJournalPath, onboardingResumePreview } from '../src/domains/platforms/onboarding-resume.mjs';

const PYTHON = 'C:/Users/example/.workbuddy/binaries/python/versions/3.13.12/python.exe';
const PLATFORM = 'doubao';

function journalFixture(t, label) {
  const root = mkdtempSync(join(tmpdir(), `resume-entry-skills-${label}-`));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const configPath = join(root, PLATFORM, 'bridge', `${PLATFORM}-config.json`);
  mkdirSync(dirname(configPath), { recursive: true });
  writeFileSync(configPath, JSON.stringify({ interpreters: { '.py': PYTHON } }, null, 2) + '\n');
  const journal = automaticJournalPath(root, PLATFORM);
  mkdirSync(dirname(journal), { recursive: true });
  const writeJournal = (value) => writeFileSync(journal, JSON.stringify(value, null, 2) + '\n');
  return { root, writeJournal };
}

test('D-170: the whitelist is still fail-closed for anything else under runtime/', (t) => {
  const { root, writeJournal } = journalFixture(t, 'fail-closed');
  for (const path of [`${PLATFORM}/runtime/entry-skills-export/../elsewhere/x.json`, `${PLATFORM}/runtime/other/x.json`, `${PLATFORM}/bridge/../runtime/entry-skills-export-2/wf/SKILL.md`, 'runtime/entry-skills-export/wf/SKILL.md']) {
    writeJournal({ schema: 'architecture-manager-auto/v1', planId: 'original', platformId: PLATFORM, status: 'running', steps: [], finalTargets: { [path]: 'a'.repeat(64) } });
    assert.throws(() => onboardingResumePreview(root, PLATFORM, 'strict'), /ONBOARDING_JOURNAL_INVALID/, `${path} must stay outside the whitelist`);
  }
  writeJournal({ schema: 'architecture-manager-auto/v1', planId: 'original', platformId: PLATFORM, status: 'running', steps: [], finalTargets: { [`${PLATFORM}/runtime/entry-skills-export/wf/SKILL.md`]: 'not-a-hash' } });
  assert.throws(() => onboardingResumePreview(root, PLATFORM, 'strict'), /ONBOARDING_JOURNAL_INVALID/);
  writeJournal({ schema: 'architecture-manager-auto/v1', planId: 'original', platformId: PLATFORM, status: 'running', steps: [], finalTargets: { [`zcode/runtime/entry-skills-export/wf/SKILL.md`]: 'a'.repeat(64) } });
  assert.throws(() => onboardingResumePreview(root, PLATFORM, 'strict'), /ONBOARDING_JOURNAL_INVALID/);
});
