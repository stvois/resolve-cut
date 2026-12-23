---
name: resolve-cut
description: Use the installed Resolve Cut CLI for DaVinci Resolve cut analysis and grading. Activate for “리졸브컷 사용해줘”, “리졸브 컷”, “Use Resolve Cut”, or “ResolveCut”, and subsequent scene-number requests in that workflow.
---

# Resolve Cut managed skill

Use the existing installation through CLI and Blackmagic's official scripting API. Do not automate the screen, menus or console. Preserve existing projects and media.

For an explicit web-app request, read the installed docs and start `web` without `--open`, then give the printed loopback URL. The user registers project roots and starts individual jobs in the browser. Do not ask for a first video path or initiate grading merely to open web mode. Do not automate the browser. Browser opening via `--open` is for the user's own command or explicit request.

Read local discovery settings from `RESOLVE_CUT_CONFIG` when set, otherwise `%LOCALAPPDATA%/ResolveCut/settings.json` (fallback `~/.local/share/ResolveCut/settings.json`). Its `cli_command` argument array and `cli_workdir` identify the installed CLI; `docs_dir` contains README.md and AGENTS.md. Read those documents first. If registration is missing, locate an existing installation or ask for its folder; do not assume another computer's paths. If needed, install the latest portable CLI from https://github.com/stvois/resolve-cut/releases/latest and run `setup-agent` once. Keep its entire folder including `_internal`.

On an initial “use Resolve Cut” request, run `--help` and `doctor`, report the connection, and ask for the first video path if none was supplied. Do not process a remembered video merely because the skill was invoked. A doctor success is not a grading test. Resolve startup and External scripting=Local are the user's steps.

For an explicit processing request, default to **level 1** unless the user requests level 2 or 3; pass `--level` explicitly. Do not ask for a level when omitted. A stated level for a batch applies throughout that batch; do not permanently carry an exceptional level to the next unrelated request.

Run full video paths through `run`. After a successful run the CLI remembers the scene library inferred from the nearest `s12`/`012` ancestor. If inference is unavailable, ask for the scene-library folder and use `context set <folder>`. An explicit new project video path takes precedence over old context. Settings stay local and are never published.

Suffix scene IDs such as “S#83a” and “s96_1” stay distinct from their base scene. Use the full suffix in scene/run commands. For later “s21”, “21씬” or “21” requests in this workflow, run `scene s21` to preview the exact source under the active library, then `run s21 --level 1` (or the requested level). If this chat established a different library, set it first; if the request conflicts with saved context, ask. Never search unrelated drives as a fallback. Missing or multiple matching folders/files require a choice; do not select a draft or render arbitrarily. Output defaults to that source's `drt`, with a new video-named Resolve project.

Report the actual project, DRT path, cut count and remaining warnings from the result. Consult installed documentation for limitations and preservation rules.

New jobs default to balanced (ai애니노드버전2), separately from processing level 1. Honor an explicit current/version-1 request and pass --recovery-method current. Never reinterpret old queued jobs without a saved method as balanced. Claude/Codex web starts open persistent per-scene chat inside the app. Each engine resumes its exact stored native CLI session; only an explicitly reviewed action card enters the protected official-API queue. Chat opening/sending alone never starts grading.
