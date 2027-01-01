# Third-Party Notices

`team-study` (v2.0.0) adapts teaching methods, learning-state rules and the FSRS-6.3.5
spaced-repetition scheduler from the open-source repositories below. All upstream originals
remain untouched; only adapted material is embedded here. Full license texts are copied under
`licenses/`.

| Upstream repository | License (SPDX) | Copyright holder | Upstream content adapted |
|---|---|---|---|
| https://github.com/janestreet/agent_skills | MIT | Copyright (c) 2026 Jane Street Group, LLC | `socratic-tutor/SKILL.md`: 0-5 skill map, single-question wait loop, anti-flattery, earned levels, override commands, final assessment. Adapted into `socratic-tutor` skills and `pedagogy-guard`. |
| https://github.com/Dooc-Nuken/teaching-skills | MIT | Copyright (c) 2026 Doryann Ochaba | `skills/learning-by-doing/SKILL.md` (example-first, confront broken case, Bloom climb, PEAR loop, L1-L4 progressive hints), `skills/oral-examiner/SKILL.md` (neutral oral grading, transfer discriminator), `skills/anki-flashcards/SKILL.md` (atomic cloze/causal cards). Adapted into `socratic-tutor`, `rubric-error-auditor` and `variant-drill-designer`. |
| https://github.com/Li-Evan/BloomTutor | MIT | Copyright (c) 2026 Li Zhengping | `skills/learn-occam` (ROI brake), `learn-crossover` (confirmed-prior-knowledge structural crossing), `learn-graph` (co-built knowledge graph), `learn-prototype` (minimal-prototype defect discovery), `learn-feynman` (curious-student gap probe). Adapted into `study-planner` and `socratic-tutor` skills. |
| https://github.com/hluaguo/learn-faster-kit | MIT | Copyright (c) 2025 Hugo Lau | `modes/exam/agents/exam-generator.md`: four exam tiers (Quick Quiz, Section Test, Mock Exam, Full Simulation), separated paper / answer key / rubric / common mistakes / study recommendations. Adapted into `exam-paper-generator` skill. |
| https://github.com/akeildev/personalized-learning-terminal | MIT | Copyright (c) 2026 Akeil Smith | `SKILL.md` and `references/05-state.md`: goal-weighted curriculum, productive-failure ordering, approval gate before content generation, real-time state updates, open-gap ledger (closure requires >=2 spaced demonstrations), inline questions logged as `taught-unverified`. Adapted into `study-planner`, `pedagogy-guard`, v2 schemas and the learning graph. |
| https://github.com/GeminiLight/gen-mentor | CC0-1.0 | Creative Commons CC0 1.0 waiver (no copyright asserted) | Goal-to-skill gap modeling (`deltaS = S1 - S0`), learner profiling and evolving path scheduling. Adapted into `study-planner` and `learner-profile-v2.schema.json`. |
| https://github.com/open-spaced-repetition/py-fsrs | MIT | Copyright (c) 2022 Open Spaced Repetition | `fsrs/{__init__,card,rating,review_log,scheduler,state}.py` (FSRS-6.3.5 21-parameter DSR scheduler). Adapted for Python 3.9 with zero third-party dependencies (match/case converted to if/elif, `typing_extensions` removed); `optimizer.py` excluded. `scripts/fsrs_scheduler.py` is a new CLI wrapper. |
| Local workspace reference (not third-party) | workspace-authored | Workspace maintainers | `tool/skills/matt-teach` and `tool/skills/matt-learning-record-format`: fluency vs storage strength and `LR-NNNN` ADR-style learning record format. No bytes copied. |

## Adaptations summarized

- All upstream prompts containing provider/model/harness-specific names were excluded. The adapted
  skill cards and agent packages in this directory contain no provider-model literals; raw upstream
  files were not copied except license texts.
- `scripts/fsrs/` is derived from `py-fsrs` v6.3.5 (commit `cd21367`) under MIT; see
  `licenses/py-fsrs-LICENSE`. The `optimizer.py` module (requiring heavy numeric dependencies) is
  intentionally absent. Only the deterministic scheduler core is retained.
- Skill methods were rewritten in Chinese as compact operational cards with explicit boundaries,
  inputs, steps, deliverables, permission/upgrade rules and references (6-section cards).

## License texts

- `licenses/janestreet-agent_skills-LICENSE.md`
- `licenses/teaching-skills-LICENSE`
- `licenses/bloom-tutor-LICENSE`
- `licenses/learn-faster-kit-LICENSE`
- `licenses/personalized-learning-terminal-LICENSE`
- `licenses/gen-mentor-LICENSE`
- `licenses/py-fsrs-LICENSE`
