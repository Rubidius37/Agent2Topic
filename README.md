# Agent2Topic

**English** · [한국어](https://github.com/Rubidius37/Agent2Topic/blob/main/README.ko.md)

[![CI](https://github.com/Rubidius37/Agent2Topic/actions/workflows/ci.yml/badge.svg)](https://github.com/Rubidius37/Agent2Topic/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/agent2topic.svg)](https://pypi.org/project/agent2topic/)
[![Release](https://img.shields.io/github/v/release/Rubidius37/Agent2Topic?color=2563eb&label=Release)](https://github.com/Rubidius37/Agent2Topic/releases)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B%20(Zero%20Deps)-0f766e)](https://github.com/Rubidius37/Agent2Topic/blob/main/pyproject.toml)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)](https://github.com/Rubidius37/Agent2Topic/blob/main/LICENSE)

**Agent2Topic** turns daily Markdown logs into a searchable history of decisions, fixes and experiments. Find a change by topic, file or commit, then read the original passage by its `source_id`.

[Install from PyPI](#quick-start) · [Search examples](#compact-search) · [How it works](#how-it-works) · [CLI reference](#commands) · [Agent instructions](https://github.com/Rubidius37/Agent2Topic/blob/main/AGENTS.md)

---

## Why Agent2Topic?

While building and using [Log2Topic](https://github.com/Rubidius37/Log2Topic) to organize daily research and engineering logs by topic, one of its biggest strengths was **not being locked into any specific Markdown editor or plugin ecosystem**. Because everything lived in standard Markdown files on disk, any tool could read and write them.

As AI agents (Codex, Claude Code, OpenCode) became a daily part of software engineering and research, the exact same problem surfaced: agents produce diverse records—architectural decisions, root-cause bug analyses, experiments, and refactors—that scatter across chronological sessions. **Just like human research notes, I wanted to gather the diverse records left by AI agents by topic (`Topic`), so both future agent sessions and humans can trace the complete history of any subject at a glance.**

**Agent2Topic** adapts `Log2Topic`'s deterministic 5-level rule engine into an agent-native CLI (`agent2topic` / `a2t`) with discrete H6 work-event (`Entry`) tracking, instant file/commit/kind search, strictly bounded context budgets (`--max-chars`), and a local dashboard and document reader (`a2t dashboard`).

---

## How It Works

<p align="center">
  <img src="https://raw.githubusercontent.com/Rubidius37/Agent2Topic/main/assets/agent2topic-demo.gif" alt="Agent2Topic 3-step workflow demo" width="100%">
</p>

```mermaid
flowchart TD
    A["AI Agent / Developer<br/>a2t append --path ... --files ... --kind ... --git"]
    B["Single Source of Truth<br/>Workspace/Daily_Logs/*.md<br/>Workspace/Classification_Rules.md"]
    C["Deterministic Python Compiler<br/>hierarchical_classifier.py (0 LLM Tokens)"]
    D["Subject Documents & Pre-Built Index<br/>Workspace/Subject/ + organizer_metadata.json"]
    E["Bounded Topic Reviews<br/>Workspace/Topic_Reviews/"]
    F["Ranked search and source excerpts<br/>a2t search --compact / a2t source --around ..."]
    G["Local dashboard and document reader<br/>a2t dashboard"]

    A --> B
    B --> C
    C --> D
    C --> E
    D --> F
    E --> F
    D --> G
    E --> G
```

1. **Topic Hierarchy (`#`–`#####`) + Discrete Work Event Identity (`######`)**:
   - Pass the full `--path` to `a2t append`. It finds the deepest matching topic in the daily file and writes only missing headings. For A → B → A, the third entry goes under A. A parent's own entries appear before its subtopics. Each `###### <Title>` has its own permanent `Source ID` and metadata.
   - Existing duplicate headings stay in place. The last matching path wins. A2T repeats the final topic heading if needed to close a handwritten subsection. Use `--no-merge` to write the full path at the end of the file.
   - Use `a2t append --compact` for a short JSON receipt with status, source ID and index update status.
2. **Find a recorded change**
   - `a2t search --compact` ranks matches across titles, files, content, metadata and topic paths. The index holds up to 4,000 characters of searchable text per entry. If a truncated entry misses a query, the CLI checks its source.
3. **Read just the evidence you need**
   - `a2t context --compact` lists recent entries for a topic. Use `a2t source --compact` to read one entry around a phrase. The default JSON limit is 1,200 characters in compact mode and 12,000 for regular `search` and `context`.
4. **Explore your work in the local dashboard**
   - Run `a2t dashboard` to go from an activity chart to the project map and the original entries. You can also open `Workspace/` in any Markdown editor.

---

## How Does It Compare?

| Approach | Context Cost | Chronological Causality | Provenance (`Source ID` + Git SHA) | Editor / Cloud Lock-in |
| :--- | :--- | :--- | :--- | :--- |
| **Single `MEMORY.md` / `CLAUDE.md`** | Grows unbounded; overflows context | Mixed topics in one flat file | None | None |
| **Vector DB / Embedding Memory** | Requires embedding API / DB | Lost (similarity $\neq$ timeline) | Opaque chunks | Requires vector store |
| **Obsidian Plugins (Dataview / Mover)** | Manual UI only | Plugin-dependent queries | Breaks on heading rename | Locked to Obsidian GUI |
| **Agent2Topic (`a2t`)** | **Strictly bounded (`--max-chars`) & 0 LLM tokens to compile** | **Preserved per Topic (`Topic_Reviews/`)** | **Permanent `Source ID` + `Files` + `Commit` + `Agent`** | **100% Plain Markdown + Python stdlib** |

---

## Quick Start

### See your year with Codex

You can try **Codex Rewind** with existing local sessions before setting up an A2T workspace or hooks. From a checkout containing this command, run the following in a Python 3.10+ virtual environment.

```bash
python -m pip install ".[rewind]"
a2t rewind
```

1. Choose **Work** (preselected) or **Personal** before scanning. Work looks for explicit work requests such as implementing or testing a change. Personal also includes everyday plans, hobbies and general questions. To choose at launch, run `a2t rewind --mode work` or `a2t rewind --mode personal`.
2. Pick a year. All eligible projects are included automatically. Use **Edit** to leave projects out of this preview. The annual chart counts sessions by local start date through December 31. Multiple starts on one day count as one active day. Resuming a session adds no days.
3. Open the letter from December 20 to 31. The story covers starts through December 20 inclusive. You can replay opened years anytime. Each mode keeps its own opening dates, separate from workspace Rewind. Each launch recomputes results from available files.
4. The download icon saves a self-contained **private HTML** file. It includes project folder names where suitable, activity dates and counts. Keep this copy private.

The preview listens on `127.0.0.1`. Close all preview tabs or press Ctrl+C to stop it. No AI service, account or journal import is required.
If the opening date cannot be written, the player warns you that the opening will be forgotten when the preview closes. Save the HTML to replay it later.

- A2T looks in `$CODEX_HOME/sessions` (default `~/.codex/sessions`). To try a copy, run `a2t rewind --codex-home ./codex-copy` where the copy contains `sessions/`. Add `--include-archived` to include `archived_sessions/`.
- A2T checks the first metadata line of each supported `rollout-*.jsonl` or `.jsonl.zst` file for duplicates, exclusions and session type. It skips automated runs, subagents and forks. It then looks for a qualifying user request in the first 1,024 events or 16 MiB after the header, whichever comes first. A session counts once even if several requests match.
- Both modes skip requests with detected credentials, contact details, opt-outs or images. Another eligible request in the same session can still count. These local rules can miss or misclassify requests. Session counts describe activity, not hours worked or tasks completed. The output omits message text, commands, absolute paths and session IDs.
- Python 3.10–3.13 needs the `rewind` extra for compressed sessions. Python 3.14+ has built-in support. The picker reports unreadable files and missing compression support.
- Run `a2t --vault-dir ./Workspace rewind` to use an existing workspace. Configured and locally discovered workspaces are also checked. A protected workspace fixes the mode and limits the preview to allowed projects. Pausing collection or leaving its allow list empty prevents scanning. Session, project and topic exclusions still apply. The preview never imports messages into the journal.

#### Keep Work and Personal journals separate

For ongoing recording, initialize the scope you want in its own directory. For example, from a project directory, choose the matching pair of commands.

```bash
a2t --vault-dir ./Work init --mode work
a2t --vault-dir ./Work policy allow --project . --path "Projects/Sample Project"

a2t --vault-dir ./Personal init --mode personal
a2t --vault-dir ./Personal policy allow --project . --path "Personal/Daily Life"
```

- A new Personal workspace requires a separate empty directory and adds `Personal/Daily Life` and `Personal/Interests` to the starter rules. Existing protected workspaces default to Work. A workspace's mode cannot be switched in place.
- Plain `a2t init` keeps the existing manual workflow. Check protection and mode with `a2t --vault-dir ./Work policy status --json`. Use the same workspace for hooks and writes. Both modes enforce blocks and reject detected secrets in protected entries.

### 1. Install from PyPI

Use Python 3.10 or later. In an active virtual environment, install [agent2topic](https://pypi.org/project/agent2topic/) and check the CLI version.

```bash
python -m pip install agent2topic
a2t --version
```

Both `a2t` and `agent2topic` run the same CLI. The compact search examples require **v1.1.0 or later**. For an isolated CLI installation, choose `uv tool install agent2topic` or `pipx install agent2topic`.

<details>
<summary>For contributors · install an editable checkout</summary>

```bash
git clone https://github.com/Rubidius37/Agent2Topic.git
cd Agent2Topic
python -m pip install -e .
```

</details>

### 2. Create a workspace

Run these examples in a fresh directory. `init --here` creates `./Workspace/` for your local logs and classification rules.

```bash
a2t init --here
```

Stay in this directory for the remaining examples. If you already have `AGENT2TOPIC_VAULT_DIR` or `PAGENT_VAULT_DIR` set, put `--vault-dir ./Workspace` before each subcommand (for example, `a2t --vault-dir ./Workspace status`) to keep sample entries out of your existing logs.

Keep private workspaces outside public repositories or exclude them from version control.

### 3. Record a decision and a fix

The first command adds the topic with `--create-rule`. Each command writes a separate entry and updates the index. In a Git repository, add `--git` to record the current commit.

```bash
a2t append \
  --path "Projects/Alpha/Auth" \
  --title "Session cookie policy" \
  --kind decision \
  --files "src/auth.py" \
  --content "Use HttpOnly cookies for browser sessions." \
  --create-rule

a2t append \
  --path "Projects/Alpha/Auth" \
  --title "Fix login timeout" \
  --kind bugfix \
  --files "src/login.py" \
  --content "Stop retrying after a timeout and show the sign-in form."
```

<a id="compact-search"></a>

### 4. Search for the fix and read the source

Start with a title scan. `--max-entry-chars 0` hides the preview while keeping the title, date, match field and source ID.

```bash
a2t search --compact --query "login timeout" --max-entry-chars 0
```

Look for **Fix login timeout** in `results`. Replace `SOURCE_ID` below with that result’s `source_id`. The excerpt should include “Stop retrying after a timeout and show the sign-in form.”

```bash
a2t source --compact --id SOURCE_ID --around "timeout" --max-chars 800
```

#### Choose a search strategy

| Goal | Command |
| --- | --- |
| Rank matches and preview the evidence | `a2t search --compact --query "login timeout" --limit 5 --max-chars 1200` |
| Check recent fixes to one file | `a2t search --compact --file "src/login.py" --kind bugfix --sort latest` |
| Match an alternative term | `a2t search --compact --query "login deadline" --alias "deadline=timeout"` |
| Find a leaf topic | `a2t rules --compact --query "Alpha"` |
| List recent records for a topic | `a2t context --compact --topic "Projects/Alpha" --mode index` |

- **Relevance.** Compact search requires all query words, ignores spacing within matches and uses recency to break ties. Add `--topic`, `--file` or `--commit` to narrow results. If nothing matches, drop a term or try `--alias`. Regular search defaults to newest first and accepts `--sort relevance` and `--flex-space`.
- **Output size.** `--compact` emits JSON directly. A list defaults to five results and each response has a default limit of 1,200 Unicode characters. Token counts vary by model and text. If a minimum record cannot fit, increase `--max-chars`.
- **Pagination.** If `next_offset` is non-null, pass it to `--offset` with the same filters. The offset counts records in lists and characters in a source excerpt. Omit `--around` when resuming a source, or use `a2t source --id SOURCE_ID --json` to read the full record.

#### Decisions and measurements in the source checkout

The following options are available on the development branch. Check `a2t search --help` if you installed a published package.

```bash
a2t search --compact --query "Alpha login" --sort decision
a2t search --compact --query "Alpha" --quantity "200 ms"
a2t status --compact
```

- Use `append --kind decision --state active` when the decision is confirmed. The JSON response includes the permanent `source_id`. To record an explicit correction, add `--supersedes OLD_ID` to the new entry. This marks the new entry active and links the previous entry without editing its text. An immediate update is required.
- `--sort decision` prioritizes decisions and excludes explicitly inactive entries. Older entries without a state remain eligible. Use `--sort latest` for chronology or `--state active|deferred|completed|rejected|superseded` to select one state. Confirm the source before relying on it.
- `--quantity "200 ms"` matches `200.0ms` and excludes `1200 ms`. Unit case matters and prefixes are not rescaled. Use `--quantity=-5mV` for negative values.
- Choose a workspace with `--vault-dir`, an environment variable, or the current folder and its parents. If none is found, run `init --here`. The CLI no longer silently writes into the installation directory.
- Append reuses eligible classifications for unchanged records under identical rules. Every refresh still scans logs for ID conflicts and refreshes documents. Use `update` for a full refresh. After manual edits, update before searching for new IDs. `--deep` rereads indexed entries from disk.
- `update --dry-run` previews current statistics without changing files. `--rebuild-ids` replaces permanent IDs and invalidates external references. It cannot be combined with a preview or used on logs containing supersession links.

### 5. Record once and recover interrupted work

Give each independent event an opaque key. Reusing it with the same options and text returns the original Source ID. Different input under that key is rejected. Keyed writes require immediate indexing.

```bash
a2t append --task-id test-42 --path "Projects/Sample Project/Testing/Functional Test" --content "Verified the new timeout." --json
a2t recover --dry-run --limit 5
a2t recover --task-id test-42 --json
```

- A busy writer leaves a submitted job in `pending`. Recovery checks the original day's Markdown for the reserved ID before writing. A `saved` job only needs indexing and verification. If the marker was deleted, inspect the source before retrying.
- `recover` attempts one queued job by default. Use `--limit` for a batch and `status --compact` for the remaining count. The local database in `scripts/.runtime/recordings/` under the workspace holds the body until Markdown is saved, then keeps a receipt. Protect it like the logs. Removing it loses retry and duplicate protection.

#### Optional Codex recording check

Enable protection per workspace. Run the following from the project directory, using the same `--vault-dir` before every subcommand for a shared workspace. Create the topic in the rules first.

```bash
a2t policy status --json
a2t policy allow --project . --path "Projects/Sample Project"
a2t policy block-topic --path "Projects/Sample Project/Planning"
# During a new work turn with the hooks below
a2t policy check --path "Projects/Sample Project/Testing/Functional Test" --json
```

- Standalone workspaces keep the original manual CLI until a policy is set or the first prompt hook runs. The hook starts with an empty allow list. In protected mode, automatic recording requires an allowed project and topic, a matching live Codex turn and the same resolved working directory as the hook. Other agents without a trusted binding are skipped. Human entries respect pauses and blocks.
- Check for `"allowed": true` before drafting. Send only a short summary within the chosen scope through UTF-8 `--stdin` with relative file names. Protected entries use existing topics and dated Markdown logs. Session overrides, embedded classification directives and `--create-rule` are refused. Use the manual CLI to manage rules. A skipped write returns `status=skipped` with exit code zero. Do not retry it.
- Use `policy skip-turn`, `policy block-session`, `policy block-project --project .`, `policy block-topic --path PATH` or `policy pause`. Project and topic blocks cover descendants. Use the matching `unblock-*` action or `policy resume` for future turns. Blocks override allows, discard matching queued bodies and stop retries. A block preserves Markdown and hides matching history in A2T.
- Before upgrading, finish old jobs with `recover`. Unknown pending jobs from older releases are held on activation (`policy status` shows `held`). A pause or block discards those unverified bodies. Protect the entire local `scripts/.runtime/recordings/` directory. It holds the policy and opaque source associations. Removing it loses the policy.
- The local filters can miss sensitive data or skip genuine work. Never submit personal information, secrets or transcripts. The policy only governs A2T. It cannot control the host agent's transcript, shell history or direct file access.

Merge the event handlers in [hooks.json](https://github.com/Rubidius37/Agent2Topic/blob/main/examples/codex/hooks.json) into your Codex `hooks.json`. Replace `WORKSPACE_PATH` with the absolute path of an initialized workspace and use a trusted, absolute executable path. Use the same workspace for every append. Review the new commands in [Codex Hooks](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks) before use.

- `UserPromptSubmit` associates one task with the turn. An append from that session inherits the key through `CODEX_THREAD_ID` or `CODEX_SESSION_ID`. Use explicit keys for multiple independent events. `Interrupt` closes the association.
- `Stop` retries the current pending recording once. If no submission exists and the final reply indicates completed work in English or Korean, it can request one continuation to record it. Follow the existing recording policy. The check is heuristic and can miss work or produce a false reminder.
- The hooks skip recognized opt-outs, plans and casual replies. They never search history or copy the prompt, transcript or final reply into the log. A missing body requires an agent to supply it.

### 6. Explore the dashboard

```bash
a2t dashboard
```

The dashboard opens in your browser on an available local port. Use `a2t view` for port 8000. Closing the last tab stops the server after a short delay.

![Year view with activity, the letterbox and a project heatmap using fictional entries](assets/dashboard-en.png)

- **Dashboard** shows records, active days, projects and your longest streak. Choose a month, quarter or year, or explore all time. Select a tile to drill into a project, then open a record to read the source.
- **Manage groups** brings projects together under a goal or interest. Add a group, give it a name and click its symbol to change the icon and color. Drag projects onto groups or choose from the menus. Edit the display name in the project row. Suggestions appear when a single group matches category names and require your approval.
  - Expand **Subtopics** to override a project for a particular branch. The most specific assignment wins. **Inherit** restores the parent assignment. **Ungrouped** clears membership even under a grouped parent. Deleting a group unassigns its members. Cancel or save the changes together.
  - Saved groups open by default. Use **Groups** to explore a group, its projects, subtopics and sources. **Projects** uses the first two category levels. **Topics** uses the complete category path. Each record belongs to one group, and each date counts once per group in the active days view.
  - Preferences stay in the workspace's local recording database. Logs, classification rules and source IDs remain unchanged. Display names provide no anonymization.
- **My recaps** shows highlights for the topics you include. Switch between Heatmap, Cards and Kanban.
  - Saved groups guide monthly shortlists, quarterly portfolio picks, annual highlights and Rewind, including replays. A group can combine several projects. The cards favor different groups before repeating one and keep the contributing project visible.
  - Changing groups leaves your source links, reviews and public approvals intact. Reopen a recap to view the current grouping. Refresh a saved draft to update it. A previously downloaded file stays as saved.
  - The compact `a2t recap --period` index still lists the original projects. Use `a2t recap show` for the grouped selection.
- **Documents** opens the reader. Use the library on the left to search files and the outline on the right to jump to a heading. Both panels can be hidden for more reading space. On small screens, open either panel from the toolbar and select an item or press Esc to return to the document.
  - Daily logs can be read by topic, in chronological order or as Markdown. Expand record details to inspect file paths and commit references.
- **Year-end letters** keeps a count of the editions you have opened. Choose any year to replay it with your current permissions. A small reminder appears in December. When a new Rewind is ready, the sealed envelope takes the place of the letterbox. Open it December 20–31 to add it to your collection. Stories use records through December 20. Annual statistics include December 31.

![A new Rewind with previous years still available](assets/rewind-ready-en.png)

The dashboard and Rewind use Korean if your browser's first preferred language is Korean and English otherwise. Use **한글** or **EN** to switch. A link with `?lang=en` or `?lang=ko` overrides the default for that view. Set `AGENT2TOPIC_LANGUAGE` to `en` or `ko` to pin the default. In automatic mode, a newly saved private Rewind HTML file follows the browser that opens it. A manual selection stays with the file. Project names and entries retain their original text.

Daily logs open **By topic**. The article and outline group repeated H1–H5 paths in first-seen order. Each topic lists its own H6 entries before its subtopics. **Chronological** uses the sequence in source ID comments to restore recording order within the file. Unnumbered entries appear first in file order. **Markdown** shows the file as stored. Inserting entries can shift line numbers, so use source IDs for references. Switching views never rewrites a log or changes source IDs.

---

<a id="commands"></a>

## Manage sessions and topics

Run `a2t privacy` in a terminal to choose a scope and action. The web viewer cannot change privacy settings. For scripts, use `a2t privacy list --json` and `a2t privacy inspect --topic "Projects/Alpha" --json`. The list shows direct and inherited settings, visible counts, recap counts and opaque session references. A topic always includes its descendants. Use `--current-session` or `--session-ref REF` for one session. A2T never guesses a session from the date or title.

| Action | What happens |
|---|---|
| `exclude` / `include` | Change eligibility for `a2t search --for-recap`. Recording and normal search continue. Exclusions win across scopes. Entries without verified collection history need explicit inclusion. |
| `block` / `unblock` | Hide matching records from A2T, invalidate generated views and refuse new records in scope. Unblocking exposes retained originals again. It never imports missed conversations. |
| `delete` | Remove the confirmed originals across all classifications and clean managed copies. Keep the existing collection policy. |
| `delete-block` | Apply the block first, then perform the confirmed deletion. |
| `detach` | Remove the selected topic classification only from entries with at least one remaining topic. Keep the original, heading and ID. |

```sh
a2t privacy exclude --topic "Projects/Alpha/Planning"
a2t privacy delete --topic "Projects/Alpha/Testing" --json
a2t privacy delete --topic "Projects/Alpha/Testing" --confirm TOKEN
```

- Replace `TOKEN` with the preview's `confirm` value only after checking IDs, related topics, queued work, attachments, backups and private files. `delete-block` and `detach` also require a preview. Use `--id ID` to inspect, include, exclude or delete one entry. A changed scope, policy or source requires another preview.
- A first block enables protected recording. Check allowed projects and topics before relying on automatic capture. Blocking also retires unverified legacy requests. A stale index refuses reads until `a2t update` succeeds. Run `a2t privacy resume` after an interrupted cleanup. A2T pauses access while cleanup is pending.
- During a block, the viewer reconstructs mixed daily logs from verified entries and disables direct attachment access. File-system access remains possible. A2T preserves attachments, uncertain backups and user-edited copies. A `partial` result lists the remaining categories to check. Direct deletion does not create an original backup. External copies, Git history and host conversations remain outside this operation.
- Protect the entire `scripts/.runtime/recordings/` folder with the vault. Its database holds rules, opaque references, the recovery journal and optional schedule state.

## Review a month, quarter or year

```sh
a2t recap --period 2026-04
a2t recap --period 2026-Q2 --topic "Projects/Alpha" --compact
a2t recap --period 2026 --compact --limit 5 --max-chars 1200
```

- Use a calendar month, quarter or year. A2T uses the journal filename date. The first day is included and the first day of the next period is excluded. A zero month means no matching indexed records.
- All counts respect blocks and recap exclusions. Older work without a verified origin needs explicit inclusion. Check `a2t privacy list` and review the scope before using `a2t privacy include --topic "Projects/Alpha"`.
- `record_count` and `month_counts` count distinct permitted sources. `total_entries` counts candidates for review. Completed work and work with unknown status can qualify. Deferred, rejected, superseded and `kind=recap` records only contribute to activity counts. A later correction retires the earlier candidate even across years. When space permits, `corrections` links to visible replacements using their actual dates.
- `--topic` matches any assigned path and its descendants. Each candidate contributes to one project, the first two levels of its primary classification. The list rotates across projects, newest first within each. Use `--topic` to narrow a long project list. A candidate is a record to verify before claiming an achievement.
- `undated_in_scope` covers permitted records without a date across the selected topics. These stay outside period totals. `pending_in_scope` signals unfinished recordings in the selected period whose scope can be verified. An older receipt without a session may be omitted when a session exclusion applies.
- The command reads the current index, local policies and queue routing fields. It never opens journal bodies or generated documents, updates the index, retries work, writes a draft or schedules a run. Manual edits since the last index build are invisible until you run `a2t update` separately.
- `--compact` defaults to five candidates and 1,200 JSON characters including metadata. `--json` defaults to ten and 12,000 characters. Pass `next_offset` to `--offset` on the same query and unchanged index. Increase `--max-chars` if the summary and one candidate cannot fit.

## Private monthly, quarterly and annual recaps

Use the same workspace throughout. Put `--vault-dir PATH` before `recap` for an external vault. Start with the read-only view, then save a draft when ready.

```sh
a2t recap show --period 2026-04
a2t recap refresh --period 2026-04
a2t recap show --period 2026-04 --project "Projects/Alpha" --all
a2t view --no-update-check
```

Run `a2t dashboard` to open the local dashboard on an available loopback port, even while Log2Topic is running. `a2t view` keeps its default port of 8000. On Windows the source distribution also includes `Dashboard.bat`. The dashboard opens with four counts, an activity chart and a project heatmap for all visible records. Filter by period or search titles, topics and dates. Choose a project and subtopic, then open a single verified record from the list. **Documents** opens the folder reader. Recap-only exclusions remain readable on Home. Blocked sessions and topics stay hidden.

Open **My recaps** and select a month, quarter or year. All periods start in **Heatmap**. Switch between **Heatmap**, **Cards** and **Kanban** for any period. Small tiles show project symbols, with ranks in the list. Project symbols and colors come from the project path locally.

Size heatmap tiles by candidate count or by active days. Work on two projects in the same group counts as one active day for that group. The list beside or below the map lets you open even the smallest tiles. Open a project and select **All candidates** to browse in batches of 20, starting with cases that need another review.

Each group gets up to three highlights per month. Without groups the same limit applies per project. Selection favors cases you confirmed, outcomes you wrote, completed work, record types, titles and labeled results. It favors different subtopics and avoids duplicate titles and overlapping evidence. **Selection and sources** explains each choice. A group can have no highlights. Only you can confirm a case.

The viewer and `show` recompute the preview under current permissions without writing. The viewer can quote up to 160 characters from a checked source if you have not written an outcome. Those excerpts stay out of saved drafts. By default, `show` returns up to three candidates in total, starting with highlights across groups or projects. Use `--all` for the full list.

Refresh saves the selected period and updates changed drafts of the same cycle, including late or corrected records. It never recovers pending work, calls AI or publishes results. Journal dates have day precision. The timestamp records the cutoff of the saved inputs. Unchanged inputs keep the original file and timestamp.

### Review one case

Use the ID and revision from `show`. Check the original with `a2t source --compact --id ID --max-chars 800`. Replace `ID` below and pipe a UTF-8 JSON object containing just the edited fields. These examples use a POSIX shell.

```sh
printf '%s' '{"problem":"Flaky build","my_role":"Designed the test","team_role":"Fixed the runner","outcome":"Reproduced the failure","verification":"Tested"}' | a2t recap review --period 2026-04 --id ID --revision 0 --stdin
a2t recap show --period 2026-04 --id ID
a2t recap review --period 2026-04 --id ID --revision 1 --state confirmed
a2t recap refresh --period 2026-04
```

- Edits default to draft. A stale revision stops the save. Add supporting records with repeated `--add-id ID`. Each case keeps its original primary ID. Use `--state excluded` to omit one case. Reopen with `show --id ID` and save its current revision as `draft` to restore it. Use `privacy exclude` to remove a source from all recap statistics.
- Confirmation requires a personal role and observed outcome. It records your judgment. A2T checks source identity and fingerprints. It cannot verify numerical claims or determine individual credit. Keep team and AI work separate. See `recap review --help` for measurement conditions, attribution and public wording fields. Changed evidence requires review. Missing originals or a stale index may require `a2t update`.
- Keep `Career/private/` private. A2T writes generated monthly JSON and separate versioned case files there. An edit invalidates the saved draft until refresh. Blocking, exclusion or deletion can hide a whole case when one of its sources becomes unavailable. Manual files survive cleanup and need a separate check. Files are Git-ignored, stored locally in plain text and accessible to anyone with filesystem access.
- The optional [a2t-career skill](https://github.com/Rubidius37/Agent2Topic/tree/main/skills/a2t-career) is also shipped under the installation prefix in `share/agent2topic/skills/a2t-career`. Install it in your agent only if desired. The scheduler works independently.

### Quarterly portfolios

Use `recap show --period 2026-Q2` for a preview and `recap refresh --period 2026-Q2` to save it under `Career/private/quarterly/`. The quarter can run without monthly drafts. Each refresh rechecks previously prepared periods of the same cycle. An edited generated file stops refresh until you move it aside.

- Open **Quarterly portfolio** for new cases, updates, verification changes and evidence needing another review. The heatmap shows activity. Only cases you confirm and assign to the quarter with `credit_period` (YYYY-MM) count as credited outcomes.
- Use `--add-id` across months or quarters. Detach secondary evidence with `--remove-id` before reusing it. To replace a corrected supporting record, remove the old ID and add its replacement together. Revisions preserve the previous wording and links.
- Use `--focus validation` or `--focus engineering` with quarterly `show` to reorder the same evidence. Compare your draft and previous confirmation before confirming changes. Evidence added in another quarter does not earn a second credit.

```sh
a2t recap show --period 2026-Q2
printf '%s' '{"credit_period":"2026-04","verified_on":"2026-06-15","my_role":"Designed the test","outcome":"Reproduced the failure"}' | a2t recap review --period 2026-Q2 --id ID --revision 0 --add-id OTHER_ID --stdin
a2t recap show --period 2026-Q2 --id ID --focus validation
a2t recap refresh --period 2026-Q2
```

### Year in review

Select a year to see the twelve months and open a month directly. **Annual review** shows the review scope, leading projects, confirmed statements, comparable totals and evidence. You can start with the existing index even if you never saved a monthly or quarterly draft.

```sh
a2t recap show --period 2025
a2t recap show --period 2025 --project Projects/Alpha --all
a2t recap refresh --period 2025
```

- The activity summary compares monthly record counts. Credit requires a confirmed case with a `credit_period` in the year. Evidence counts distinct source IDs across cases and highlights plus manual references. Additional evidence in another year earns no extra credit.
- Review the same cases with `recap review --period 2025`. Include a `turning_point` and `career_statement` when supported. Only credited statements appear in the summary. The default preview limits statements, corrections and manual references to three each. Use `--all` for the full lists. Project and ID filters narrow case details while totals still describe the year.
- Mark additive measurements with `"aggregation":"sum"` only when summing is meaningful. Totals require two or more credited cases with numeric `before` and `after` values and matching `metric`, `unit`, `baseline`, `conditions`, sample size and exclusions. Percentages and logarithmic units such as dB are skipped.
- Unknown months have insufficient evidence. Only mark a reviewed month as having no results by explicit choice. Changes to its inputs require another review. Pending records, unreviewed activity, credited outcomes and future months have distinct labels.

To add a dated work reference, choose a topic explicitly included in recaps. Provide a short label without a path or URL. A2T does not read external files. Use the current `annual.annotations_revision` from `show` (initially 0). Each supplied list replaces that field. An empty list clears it.

```sh
printf '%s' '{"sources":[{"date":"2025-04-10","source":"Test report","topic":"Projects/Alpha/Testing"}],"no_results":["2025-05"]}' | a2t recap annotate --period 2025 --revision 0 --stdin
a2t recap refresh --period 2025
```

Generated drafts live under `Career/private/annual/`. User annotations stay separately under `Career/private/annotations/` when drafts are invalidated. Excluded references are hidden when rereading the year.

### Dashboard shortcuts on Windows

Run `a2t shortcut` once in your project to create a desktop shortcut for its workspace. For an external workspace, put `--vault-dir PATH` before the command. Use `--output PATH.lnk` to choose a new location. Existing files are preserved. The shortcut runs the dashboard without a terminal or an automatic update check. Close all dashboard tabs to stop the local server.

Use `a2t tray` for an optional tray icon or `a2t shortcut --tray` to create a shortcut to it. Double-click the icon or choose **Open dashboard**. **Exit tray** removes the icon. These commands do not enable autostart, classify records or schedule tasks.

### Rewind and offline portfolios

First open an edition using the Rewind envelope from December 20 through 31, local time. Earlier unopened years can be opened in a later December window. An edition needs at least one eligible record. The workspace stores its year and first opening date locally. The dashboard does not edit journal text, permissions or drafts. Replays use the current eligible records through December 20 of that year. Annual statistics and the annual portfolio continue through December 31. Opening the annual dashboard alone never opens an edition.

Private HTML files are standalone snapshots. They can contain project names and music. Subsequent exclusions cannot change a copy you have saved.

Open **My recaps → Recap cards** to play responsive cards. Switch month, quarter and year, use the arrow keys or Home and End, or pause to inspect evidence. Annual cards wait for input. Monthly and quarterly cards advance every six seconds. Opening evidence or hiding the tab pauses playback. Reduced motion starts paused. Monthly and quarterly **Video** renders a private activity summary. Annual stories show project names and omit journal text. **Public preview** lists only current approvals.

Annual Rewind looks for up to seven patterns in eligible candidates. These include consecutive days,
a change of monthly leader, projects recorded together, recurring activity types, the most projects
on a single day, a return after at least 14 clear days and a project first seen late in the selected year.
Dates describe journal entries. They cannot establish hours worked, project start dates or personal impact.
Choose **Reveal** to pause and inspect sample records. When no pattern qualifies, the regular recap plays.
The viewer recalculates stories when it loads the year and leaves saved drafts unchanged.

Select an available envelope or **Open Rewind** on the dashboard. The seal lifts and the letter unfolds into the calendar. In a saved HTML file, press the seal to begin. Choose **Skip intro** to go straight to the calendar.

The annual edition fills the browser and adapts when you rotate the screen. Each long tick on the ring marks one date with eligible activity. Select the number to see monthly totals of active days, pull a book to see a project's record count, or flip the streak pass. The four books are ranked by active days, then record count. Titles and icons match the dashboard.

Inside each book, browse subcategory names, record counts, date ranges and active days. Reading one book is enough to continue. The saved HTML includes those details.

**Next →** appears when the result is fully visible. Press the right arrow to perform the suggested action, then press it again to continue. The left arrow returns to your previous result. Each scene waits for you unless you turn on automatic playback. The music loops and the graphics keep moving while you wait. Reduced motion keeps the scene still. Use the note and sparkle buttons to control music and effects separately. The card icon opens the evidence view. Closing Rewind returns to annual statistics.

Three instrumental themes ship with the viewer. A project with at least 70% of candidates selects **In Orbit**. Otherwise a project streak of at least 14 days selects **Day by Day**. With at least three projects and a leading share below 60%, the remaining years use **Crossfade**. The fallback is **Day by Day**. Selection runs locally.

The download arrow saves a private HTML file with project names, dates, counts, interactive scenes and the selected music. Open it in a JavaScript-enabled browser. This player works offline without FFmpeg. Public portfolio and MP4 exports remain separate.

The interactive cards and portfolio HTML require no extra packages. For PDF and PNG, install `python -m pip install "agent2topic[export]"` and a Korean-capable TrueType font such as Malgun Gothic or NanumGothic. The CLI accepts an embeddable font via `--font`. Video also requires FFmpeg with libx264 on PATH.

1. Confirm a case and assign a credit month. Supply separate public text for the title (50 characters), role (100), result (160) and evidence summary (100). Omit private identifiers, source IDs, paths and links.
2. Preview that revision with `approve`. To include the comparison use `--include-metric` on both approval commands. This includes the metric, before and after values, unit, baseline, conditions and any sample size and exclusions. Check every field for names and internal details before using the returned `confirm` value.
3. Preview the approved collection with `export`. Download from the viewer or use the collection's own `confirm` value to create a new directory outside the vault. No eligible approvals means no public files.

```sh
printf '%s' '{"my_role":"Designed the test","outcome":"Verified the fix","credit_period":"2025-04","public_title":"Build checks","public_role":"Test design","public_copy":"Reproduced a build failure","public_evidence":"Repeated test runs"}' | a2t recap review --period 2025 --id ID --revision 0 --state confirmed --stdin
a2t recap approve --period 2025 --id ID --revision 1
a2t recap approve --period 2025 --id ID --revision 1 --confirm CASE_TOKEN
a2t recap export --period 2025
a2t recap export --period 2025 --confirm EXPORT_TOKEN --output ./portfolio-2025 --format all
a2t recap revoke --period 2025 --id ID --revision 1
```

Choose `html` (default), `pdf`, `cards` (PNG), `mp4`, `movie` (responsive offline HTML with embedded MP4) or `all`. Case edits, evidence changes, revocation or scope changes invalidate prior approvals for future output. Files you already saved remain independent. Scheduling never authorizes publication. No uploads are performed.

### Optional Windows scheduling

Choose any combination of cycles. Monthly is the default. Use `--cycle quarterly` or `--cycle annual` to enable, pause, resume, disable or inspect each schedule independently. Quarters close on the last day of March, June, September and December. Annual drafts run on December 31 at the configured local time. One Windows trigger per workspace runs the earliest deadline. A shared `run` checks all enabled cycles and sends at most one optional notice.

```sh
a2t recap schedule enable --at 18:00 --timezone local
a2t recap schedule enable --cycle quarterly --at 18:00 --timezone local
a2t recap schedule status --cycle quarterly
a2t recap schedule enable --cycle annual --at 18:00 --timezone local
a2t recap schedule status --cycle annual
a2t recap schedule status
a2t recap schedule pause
a2t recap schedule resume
a2t recap schedule disable
```

- Scheduling and notifications start off. Windows runs the task under your signed-in account. Choose local time, UTC, an offset such as `+09:00` or an installed IANA zone. Add `--notify` for a generic completion notice. Keep the installation and workspace paths available. Re-enable after a move or change of time zone.
- The task runs without a chat session, catches up missed periods once Windows and the account are available, then registers the next date. Enrollment and resume skip earlier deadlines. Pausing the schedule leaves recording active. `policy pause` stops collection independently. Use `recap schedule pause-all` and `resume-all` for both. Disabling keeps existing drafts and removes the trigger when no active cycles remain.
- Check `registration`, `last_success`, `incomplete` and `next_run` separately. Fix index issues before retrying with `a2t recap schedule run`. Manual `refresh` works without scheduling on all supported systems.

## CLI Reference (`a2t` / `agent2topic`)

| Subcommand | Example | Description |
| :--- | :--- | :--- |
| `rewind` | `a2t rewind [--mode MODE] [--year YYYY] [--codex-home DIR] [--include-archived] [--no-browser] [--port PORT]` | Open a local year in review from Codex session starts. MODE accepts `work` and `personal`. |
| `init` | `a2t init [--here] [--mode MODE] [--json]` | Initialize `Workspace/Daily_Logs/`, `attachments/`, and `Classification_Rules.md`. Set MODE to `work` or `personal` for protected recording. |
| `rules` | `a2t rules [--compact --query "Alpha"] [--json]` | List all rules or filter leaf paths in compact mode. |
| `rule-add` | `a2t rule-add --path "Projects/Alpha/API" --keywords "rest, endpoint" [--json]` | Add a new topic path or keywords to the inherited table in `Classification_Rules.md`. |
| `append` | `a2t append --path "Projects/Alpha/Auth" --title "Login" --kind bugfix --files "src/login.py" --content "Fixed timeout" --create-rule` | Write an entry and refresh the index. Use `--stdin` for a multiline body. |
| `search` | `a2t search [--compact] [--query "..."] [--sort relevance\|latest\|decision] [--quantity "200 ms"] [--deep]` | Filter by `--topic`, `--file`, `--kind`, `--state`, `--commit`, `--agent` or `--session`. Use `--alias a=b` or `--flex-space` for variants. |
| `context` | `a2t context --topic "Projects/Alpha" [--compact] [--mode index\|entries\|review]` | Compact mode defaults to the index. Choose `entries` for body previews or `review` to include a review in the remaining space. |
| `update` | `a2t update [--incremental] [--dry-run \| --rebuild-ids] [--json]` | Compile daily logs into subject documents, topic reviews and the index. |
| `status` | `a2t status [--compact] [--json]` | Show indexed counts and pending recordings. Full JSON includes records needing review. |
| `recover` | `a2t recover [--dry-run] [--task-id KEY] [--limit 1] [--json]` | Inspect or retry incomplete keyed recordings. |
| `codex-hook` | `a2t codex-hook` | Read a Codex event on stdin and return JSON. |
| `policy` | `a2t policy check --path "Projects/Alpha" --json` | Check automatic recording eligibility before drafting a summary. |
| `privacy` | `a2t privacy list --json` | Inspect and manage sessions, topics and recap eligibility locally. |
| `recap` | `a2t recap --period 2026-Q2 [--topic "Projects/Alpha"] [--compact]` | Count eligible activity and browse candidates across projects. |
| `classify` | `a2t classify --source-id <ID> --path "Projects/Alpha/API" [--json]` | Assign or clear a manual `Category:` override for a specific `Source ID`. |
| `source` | `a2t source --id SOURCE_ID [--compact] [--around "phrase" \| --offset N] [--max-chars N] [--json]` | Read an exact source window by position or first literal match. Bounded JSON includes the source location and omits duplicate index fields. |
| `dashboard` | `a2t dashboard` | Open the local dashboard on an available port. |
| `view` | `a2t view [--port 8000] [--refresh]` | Open the same dashboard and document reader on port 8000 by default. |
| `version` | `a2t version [--check] [--json]` | Show installation details. Add `--check` for a fresh release lookup. |
| `upgrade` | `a2t upgrade [--dry-run] [--version X.Y.Z] [--yes] [--json]` | Preview or install a stable release using the original manager. |

---

## Updating

From 1.3.0, run `a2t upgrade --dry-run` to preview the target and command, then `a2t upgrade` to confirm. `a2t update` still refreshes the workspace index. To upgrade **from 1.2.0** or earlier, use the original installer in the same environment.

| Installation | Update |
| --- | --- |
| pip | `python -m pip install --upgrade agent2topic` |
| uv | `uv tool upgrade agent2topic` |
| pipx | `pipx upgrade agent2topic` |
| Git | `git pull --ff-only` |

- `a2t version --check` queries PyPI for pip, uv tool and pipx installations or GitHub Releases for a source checkout. `--repo` overrides the lookup only. Git upgrades require a clean official checkout on `main` and fast-forward to the exact release tag. Source archives require manual installation.
- Use `--version X.Y.Z` to select a stable release. Downgrades are blocked. Noninteractive installs require `--yes`. On Windows a running launcher must exit before installation. A `started` response points to a JSON result file. Wait for `upgraded` or `error` and verify with `a2t --version`.
- Close active writers first. Use `a2t --vault-dir PATH upgrade --dry-run` for an external workspace. Only the selected or discovered workspace is checked for invalid rules, unsupported index versions and pending or held work. Without a workspace, no queue is checked.
- The viewer checks the release channel once per 24 hours, caching the result outside the workspace. It sends no journal content. Use `a2t view --no-update-check` or set `AGENT2TOPIC_NO_UPDATE_CHECK=1` to disable automatic checks. Recording, hooks and retrieval never check for releases. The viewer cannot install packages.

---

## Running Tests

```bash
python -B -m unittest discover -s tests
```

## License

Distributed under the [GNU General Public License v3.0 (GPL-3.0)](https://github.com/Rubidius37/Agent2Topic/blob/main/LICENSE).
