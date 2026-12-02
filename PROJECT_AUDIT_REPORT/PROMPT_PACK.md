# PROMPT_PACK — ready-to-paste prompts for any AI model

Three scenarios. Use the one that matches what you are doing. All prompts assume
you also attach `AI_HANDOFF_GENERIC.md` (or paste it); for coding agents, give
repository access too.

---

## 1) Review-only (best for web chats: GPT, Gemini, Grok, Claude web)

Use when you want a **second opinion** before changing anything.

```text
You are a senior Python engineer and Telegram Bot API specialist.

Attached: AI_HANDOFF_GENERIC.md — a verified audit of my existing local Windows
Telegram forwarder. The code is in mpp/ and tests/ (attached/available).

Do NOT write code yet. Review the audit critically:
1. Which findings do you agree/disagree with, and why?
2. Which problems are actually the most dangerous for a 24/7 live forwarder?
3. Is the proposed order (P0-1 schema → P0-2 live guard → P0-3 Telethon
   removal → P1 items) correct? Any hidden dependency I missed?
4. What could break existing working functionality in each fix?
5. What is missing from the audit that you would check?
6. Give me a revised, minimal task list with acceptance criteria.

Constraints: Bot API only, local Windows, no real Telegram operations,
never reset the database, never expose secrets, no rewrite.
If you need a specific file to answer, ask for it by path instead of guessing.
```

---

## 2) Fix one problem (best for coding agents / IDE assistants)

Use for a single, well-scoped change. Replace the task card.

```text
Continue the existing project in this repository (local Windows Telegram
forwarder, Python, SQLite, Bot API). Read AI_HANDOFF_GENERIC.md first, then the
relevant files.

TASK: <paste the exact task card, e.g. P0-1 from AI_HANDOFF_GENERIC.md>

Hard rules:
- Bot API only; no Telethon/MTProto/phone/session.
- No real Telegram calls; mock mode only.
- Never reset/delete the database; back up before migrations.
- Do not print or commit secrets.
- Minimal change; preserve existing behavior; add tests.

Process:
1. Read the files involved and state what they currently do (2–4 sentences).
2. Give a short plan and the list of files you will change.
3. Implement.
4. Run: .venv/Scripts/python.exe -m pytest --tb=no
5. Report: files changed, why, test output, remaining limits.

Do not modify data/, config/settings.toml, saas/, or files being edited by
someone else.
```

---

## 3) Full handoff to an autonomous coding agent

Use when the agent can read the repo and run commands.

```text
You are taking over an existing project. Read, in order:
PROJECT_AUDIT_REPORT/AI_HANDOFF_GENERIC.md
PROJECT_AUDIT_REPORT/NEXT_AGENT_PROMPT.md
PROJECT_AUDIT_REPORT/ARCHITECTURE_MAP.md
PROJECT_AUDIT_REPORT/BUGS_AND_SECURITY_FINDINGS.md
PROJECT_AUDIT_REPORT/DATABASE_AND_DATA_SAFETY.md
PROJECT_AUDIT_REPORT/REMAINING_WORK.md

Then inspect mpp/ and tests/ before editing anything.

Execute only P0-1 (database migrations v4→v7 with an encrypted backup and
verification). Do not start any other task until I approve the result.

Rules: Bot API only, local Windows, no real Telegram operations, keep mock mode,
never reset the DB, never expose secrets, do not overwrite other agents' work,
minimal changes, tests required.

Report before and after: plan → files → tests → results → limits.
```

---

## 4) Quick triage prompt (short, for any model)

```text
Here is a verified audit of my local Telegram forwarder (Bot API, SQLite,
Windows): <attach AI_HANDOFF_GENERIC.md>.
Give me:
1) the three fixes I must do before running it 24/7,
2) for each: files to change and how to test,
3) the risks of doing them in the wrong order.
No code yet. No real Telegram operations. Do not suggest Telethon/MTProto.
```

---

## Practical notes per model type

| Model / surface | What to attach | What to expect |
|---|---|---|
| Coding agent with repo access (Claude Code, Cursor, Codex, etc.) | `AI_HANDOFF_GENERIC.md` + repo path | Can inspect, edit, run tests; use prompt 2 or 3 |
| Web chat with file upload (GPT, Gemini, Grok, Claude web) | `AI_HANDOFF_GENERIC.md` + the specific source files | Good review/planning; cannot run tests; use prompt 1 and feed files on request |
| Web chat without files | paste `AI_HANDOFF_GENERIC.md` (or sections C+E) | Use prompt 4; expect generic advice, verify against the audit |
| Anything that proposes Telethon/MTProto or a cloud server | stop | it violates the project constraints |

## Never attach

`data/mpp.db`, `data/keys/master.key`, `data/backups/*`, `config/settings.toml`,
`logs/*`, `saas/.env`, bot tokens, session files, the stale v3 zip.

## One-sentence context to include with every prompt

> “This is a local Windows Telegram Bot API forwarder; publishing is real but
> testing must stay offline; the database is SQLite and must never be reset.”
