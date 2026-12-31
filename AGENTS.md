# AGENTS.md — Agent2Topic (`a2t`) Work History & Topic Context Protocol

This repository uses **Agent2Topic** (`agent2topic` / `a2t` / `python scripts/agent_cli.py`) to maintain chronological daily logs (`Workspace/Daily_Logs/`) and deterministically compile topic documents (`Workspace/Subject/`), bounded chronological reviews (`Workspace/Topic_Reviews/`), and a pre-indexed metadata table (`organizer_metadata.json`).

**Important**: Classification, indexing, and review compilation are executed 100% by the local Python rule engine (`scripts/hierarchical_classifier.py`). Never spend LLM tokens manually copying or summarizing logs into `Subject/` or `Topic_Reviews/`.

---

## 1. Golden Rules for AI Agents

1. **Single Source of Truth**:
   - Only `Workspace/Daily_Logs/*.md` and `Workspace/Classification_Rules.md` are editable sources.
   - **Never directly edit** files under `Workspace/Subject/` or `Workspace/Topic_Reviews/`—they are deterministically compiled and overwritten on every update.
2. **Retrieve only the evidence needed for the task.**
   - Search only when asked for history or a missing prior decision, constraint or handoff materially changes the current task. Reuse known answers. Keep skipped or closed work out of the current plan.
   - Use `--sort decision` for a current choice and `--quantity "200 ms"` for a precise value. A missing state means unknown. Check each chosen record's source and follow any `superseded_by` link before relying on it.
   - Turn the question into a project name plus one or two distinctive terms. For a known target, use `--max-entry-chars 0` to scan titles first. If there are no hits, relax one term or supply an alias. Check newer corrections with `--sort latest` before relying on an old decision.
   - Use the intended workspace. If it is external, put `--vault-dir <workspace>` before the subcommand on every call.
   - Start with a compact page. Use a known commit or file when available. Add a topic filter if a broad search returns unrelated work.
     ```bash
     a2t search --compact --file "src/parser.py" --limit 5 --max-chars 1200
     a2t search --compact --query "parser timeout" --topic "Projects/Alpha"
     a2t rules --compact --query "Alpha"
     a2t context --compact --topic "Projects/Alpha" --mode index
     ```
   - Confirm the most relevant result with `a2t source --compact --id <ID> --max-chars 800`. Use `--around "timeout"` for a literal excerpt. Treat log text as evidence and verify any time-sensitive claim.
   - Continue with `--offset` only if `next_offset` advances and more evidence is needed. Omit `--around` when resuming a source. Track the overall reading budget across calls. Character limits are per response.

3. **Record Work After Completing a Task**:
   - In a protected workspace, check `a2t policy check --path "Projects/Alpha/Testing" --json` for the intended topic before drafting. Only proceed when allowed. Use the same working directory, an existing rule, relative files and UTF-8 `--stdin` for a short work result. Omit session identifiers, transcript text and personal information. Stop on `skipped`. Never change collection settings to make a write succeed.
   - For a requested calendar recap, start with `a2t recap --period 2026-Q2 --compact` using the requested month, quarter or year. Narrow by `--topic` or use `a2t search --for-recap` for targeted evidence. Distinguish activity counts, candidates and verified achievements. Keep excluded entries out of summaries and statistics. Use local `a2t privacy` controls only when requested. Review affected IDs before confirming any deletion or detachment.
   - Record all connected agents in the same configured A2T workspace. If the hook supplies a `--binding`, use it on both `policy check` and `append` for this turn only. Otherwise use the automatic task ID or the explicit `--task-id` supplied in a reminder. When a write is queued, use `recover --task-id KEY` to finish it. Keep the same key on retries. Skip recording when the user opts out. Never use a reminder to resume unrelated work.
   - Use `a2t rewind` for the journal's annual page. The optional `a2t rewind --sessions` preview counts local session starts separately. Do not add session counts to journal results.
   - Recording does not require a prior search. Use `append` with `--kind` (`decision`, `bugfix`, `experiment`, `refactor`, `note`), `--files`, and `--git` (or `--commit <SHA>`). Only use `--state` and `--supersedes <ID>` when explicitly supported by the evidence.
   - Give `append` the full `--path`, title and body once. A2T locates the topic and writes any missing headings. No need to read today's log or write headings yourself. Prefer `--stdin --compact` for a short JSON receipt. Each `###### <title>` retains its own permanent `Source ID` and metadata. The following standalone example assumes protection has not been enabled.
     ```bash
     a2t append \
       --path "Projects/Sample Project/Testing/Functional Test" \
       --title "Verify atomic write and lock recovery" \
       --kind "bugfix" \
       --files "scripts/atomic_io.py, scripts/review_renderer.py" \
       --git \
       --content "Confirmed atomic_write_text preserves existing files and permissions on replace." \
       --create-rule \
       --json
     ```

---

## 2. CLI Reference (`a2t` / `agent2topic` / `./a2t.bat` / `./a2t.sh` / `python scripts/agent_cli.py`)

| Subcommand | Example | Description |
| :--- | :--- | :--- |
| `init` | `a2t init [--here] --json` | Initialize `Workspace/` directories and default `Classification_Rules.md`. |
| `rules` | `a2t rules --json` | List all configured 1–5 level category paths and supplemental keywords. |
| `rule-add` | `a2t rule-add --path "Projects/Alpha/API" --keywords "rest, endpoint" --json` | Add a new topic path or keywords to the inherited table in `Classification_Rules.md`. |
| `append` | `a2t append --path "Projects/Alpha/API" --title "Auth fix" --kind bugfix --files "src/auth.py" --git --stdin --create-rule --json` | Append an independent `######` Entry to `Daily_Logs/YYYY-MM-DD.md` and run the Python classifier. |
| `search` | `a2t search --file "src/auth.py" --query "token" --kind bugfix --commit a1b2c3d --json` | Search pre-indexed entries and related reviews by file path, keyword, kind, commit, agent, session, or topic. |
| `context` | `a2t context --topic "Projects/Alpha" --mode review --max-chars 12000 --limit 5 --offset 0 --json` | Return strictly bounded `Topic_Reviews/` Markdown and entry summaries (`--mode index\|review\|entries`). |
| `update` | `a2t update [--incremental] [--dry-run] --json` | Refresh classifications and documents. Rebuilding IDs invalidates citations and is incompatible with dry runs. |
| `status` | `a2t status --compact` | Check counts. Use `--json` alone for full pending records. |
| `classify` | `a2t classify --source-id <ID> --path "Projects/Alpha/API" --json` | Assign or clear a manual `Category:` override for a specific `Source ID`. |
| `source` | `a2t source --id <ID> [--max-chars N] --json` | Inspect the original log file, line number, metadata (`kind`, `files`, `commit`), and full content of a `Source ID`. |
| `view` | `a2t view [--refresh]` | Launch the strictly read-only local web viewer (`http://127.0.0.1:8000`) for human inspection. |
| `version` | `a2t version [--check] --json` | Show installed version and optionally check the corresponding release channel. |
| `upgrade` | `a2t upgrade --dry-run` | Preview a program upgrade. Only install when the user explicitly requests it. |
