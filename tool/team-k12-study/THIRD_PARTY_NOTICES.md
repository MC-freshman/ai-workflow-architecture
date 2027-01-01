# Third-Party Notices

`team-k12-study` (v1.0.0) adapts teaching methods, spaced-repetition scheduling and
skill-card conventions from the upstream projects listed below. Files copied under
`licenses/` are the original license texts; upstream repositories remain untouched.
This team is a K12 (初高中同步与中高考备考) adaptation with its own Chinese-authoring,
dual-mode line, minor-protection gate and K12 v2 contracts.

| Upstream repository | License (SPDX) | Copyright holder | Upstream content adapted |
|---|---|---|---|
| https://github.com/open-spaced-repetition/py-fsrs | MIT | Copyright (c) 2022 Open Spaced Repetition | `scripts/fsrs/{__init__,card,rating,review_log,scheduler,state}.py` (FSRS-6.3.5 21-parameter DSR scheduler). Adapted for Python 3.9 with zero third-party dependencies; `optimizer.py` excluded. `scripts/fsrs_scheduler.py` is retargeted to `ai-k12-fsrs-queue/v2` with the extra `memorization` source for K12 recitation cards. |
| https://github.com/janestreet/agent_skills | MIT | Copyright (c) 2026 Jane Street Group, LLC | Skill-card method antecedents for earned levels, single-question wait loop and anti-flattery discipline, re-authored for `k12-socratic-tutor` and `k12-minor-guard`. |
| https://github.com/Dooc-Nuken/teaching-skills | MIT | Copyright (c) 2026 Doryann Ochaba | Progressive hint levels (L1–L4), example-first fading and neutral rubric discipline, adapted into `k12-worked-example-fading` and `k12-rubric-auditor` skills. |
| https://github.com/Li-Evan/BloomTutor | MIT | Copyright (c) 2026 Li Zhengping | Confirmed-prior-knowledge transfer, minimal example fading and curious-student gap probing, adapted into `k12-socratic-tutor` and `k12-coach` skills. |
| https://github.com/hluaguo/learn-faster-kit | MIT | Copyright (c) 2025 Hugo Lau | Four-tier exam generation with separated question paper / answer key / rubric / common mistakes, adapted into `k12-exam-paper-generator`, `k12-drill-examiner` and `k12-rubric-auditor` skills. |
| https://github.com/akeildev/personalized-learning-terminal | MIT | Copyright (c) 2026 Akeil Smith | Approval gate before content generation, gap ledger closure requiring ≥2 spaced demonstrations, and `taught-unverified` state, adapted into `k12-coach`, `k12-minor-guard`, v2 schemas and the K12 graph. |
| https://github.com/GeminiLight/gen-mentor | CC0-1.0 | Creative Commons CC0 1.0 waiver (no copyright asserted) | Goal-to-skill gap modeling and learner profiling, adapted into `k12-coach` and `learner-profile-v2.schema.json`. |

## K12-specific additions and adaptations

- All six new K12 domain experts and all 23 self-authored skill cards are written in
  age-appropriate Simplified Chinese and contain no vendor, model or harness literals; no
  adult commercial "ROI / depreciation" terminology is used.
- K12-specific contracts (`run-profile-v2`, `learner-profile-v2`, `syllabus-anchor-v2`,
  `outcome-contract-v2`, `attempt-gate-v2`, `mistake-ledger-v2`, `calibration-log-v2`,
  `guard-audit-v2`, `fsrs-queue-v2`, `parent-digest-v2`, `decisions-log-v2`, `closure-v2`)
  are newly authored for tracks (`junior-daily` / `senior-daily` / `zhongkao-prep` /
  `gaokao-prep`), review rounds (`sync` / `round-1-foundation` / `round-2-special-topic` /
  `round-3-mock-sprint`), learner levels (`foundation` / `core` / `stretch`), subjects and
  the dual-mode constraint profile (`standard` / `frontier`).
- Minor-protection, anti-ghostwriting, out-of-syllabus flagging with `extensionNotice`,
  two-spaced-independent-variant closure, prohibition of the "粗心" label and non-waivable
  `SAFETY_STOP` are team-specific rules added on top of the adapted methods.
- The `visualization-engineer` (1.8.1), `document-engineer` (1.0.1) and `data-analyst`
  (1.0.1) support experts are copied byte-for-byte from the workspace `agent/` tree,
  including their original `SHA256SUMS`, `SOURCE.json` and `skills/domain-source-catalog/`
  upstream reference catalog; those bytes are not modified by this team.

## License texts

- `licenses/py-fsrs-LICENSE`
- `licenses/janestreet-agent_skills-LICENSE.md`
- `licenses/teaching-skills-LICENSE`
- `licenses/bloom-tutor-LICENSE`
- `licenses/learn-faster-kit-LICENSE`
- `licenses/personalized-learning-terminal-LICENSE`
- `licenses/gen-mentor-LICENSE`
