---
name: scroll-capture
description: Capture screenshots of windows, monitors or screen regions on this computer, including full-length scrolling captures of long web pages, chats and documents, with the ScrollCapture CLI (sccap). Use when the user asks to capture, screenshot or save what is shown in an app or browser window, a whole scrolling page, a monitor, or a screen area, or to crop such an image.
---

# ScrollCapture CLI (`sccap`)

Run: `{{SCCAP}} <command> ...` — in the examples below, `sccap` stands for that command.

Every command prints **one JSON line** on stdout: `{"ok": true, ...}` or
`{"ok": false, "error": {"code", "message", "hint"}}`. Exit code 0 = success.

## Workflow

1. Find the target window: `sccap windows --filter <app or title text>`.
   Each window has an `id`, `title`, `app` (process name, e.g. `chrome`, `Code`, `KakaoTalk`).
2. Capture by id (most reliable), or by title text / app name:
   - Whole scrolling content: `sccap scroll --window <id>`
   - Just what is visible: `sccap shot --window <id>`
3. Read `files` from the JSON and **open the image to check it** before reporting
   (look for missing parts, repeated menus, cut-off content).
4. If the result is wrong, retry with the options below; report the file path(s) to the user.

The target window is brought to the front automatically. Do not move the mouse or use
the keyboard while a scroll capture runs. Esc cancels it.

## Commands

| Command | Purpose |
|---|---|
| `windows [--filter T]` | list windows (id, title, app, monitor, position, size), front-most first |
| `monitors` | list monitors, numbered left to right from 1 |
| `shot <target>` | capture once, no scrolling (a window hidden behind others is captured directly when possible) |
| `scroll <target>` | scrolling capture into one tall image |
| `crop FILE --box x,y,w,h` / `--top N --bottom N --left N --right N` | crop; saves a new file (`*_crop.png`) |
| `info FILE` | image width/height |
| `doctor` | version, permissions (macOS), default save folder |
| `schedule list` / `get ID` / `add ...` / `set ID ...` / `start ID` / `stop ID` | scheduled captures (see below) |
| `log [filters]` | search the app log, newest first (see below); `log --usage` = command usage log |
| `config list` / `config get NAME` / `config set NAME VALUE` | app options (see below) |
| `update` / `update --download` / `update --install --yes` | new version: check / download / install |

`<target>` is exactly one of: `--window <id|title text|app>`, `--monitor N`,
`--region x,y,w,h` (screen coordinates), `--all` (all monitors).
Add `--content-only` with a browser window to capture only the web page (no tabs/address bar).
"Right monitor" = the highest monitor number; "full screen / all displays" = `--all`.
If several windows match the user's words (e.g. two Explorer windows), list them and ask
which one, or pick by monitor/title.

Save options (shot/scroll): `--out <file.png|file.jpg|folder>` (default: the app's save
folder), `--format png|jpg`, `--split <px>` (several files of that height), `--clipboard`.

Scroll options:
- `--horizontal` — scroll sideways (left → right) for wide tables, timelines, horizontal
  pages; `--vertical` forces top → bottom. Default: the app's `horizontal` setting (off).
  With `--horizontal`, `--max-height` limits the result width.
- `--sticky` — page has fixed headers/side menus (WordPress admin, docs sites, dashboards).
  Use it when a plain capture repeats a header or menu.
- `--from-current` — start at the current scroll position instead of scrolling to the top
  (e.g. capture only the latest part of a chat).
- `--point x,y` — screen point inside the area that should scroll (when a window has several
  scrolling panes, e.g. a chat list and a conversation). Default: centre of the target.
- `--max-height <px>` — stop when the image reaches this height.
- `--speed 0.5..3` — slower is more reliable on pages that load lazily.
- `--timeout <s>` (default 300), `--log <file>` (diagnostic log), `-v` (progress on stderr).

## Scheduled captures (`schedule`)

Capture a monitor or a window automatically at set times, without scrolling. A window is
captured even when it is covered or minimized.

```
sccap schedule add --name "Dashboard" --window <id> --every "10 minutes"
sccap schedule add --name "Morning" --monitor 1 --every "1 day" --at 09:00
sccap schedule add --name "Report" --monitor 1 --weekdays mon,wed,fri --at 18:00
sccap schedule add --name "Once" --window chrome --once "2026-12-31 18:00:00"
sccap schedule set S00001 --at 10:30      # only the options given are changed
sccap schedule stop S00001
```

- `--every`: N days / hours / minutes / seconds. `--at`: `HH:MM[:SS]` for days and weekdays,
  `MM:SS` for hours, `SS` for minutes.
- `--dir` (default: save folder > schedule name), `--pattern` (default
  `{id}_{yyyymmdd}_{HHiiss}.png`; also `{name}`, `{target}`, `{w}`, `{h}`; `ii` = minutes).
- Each schedule has `status` (running / done / stopped / error), `next`, `last`, `last_file`,
  `error`, `dir`.
- Schedules run only while the app is running: if `app_running` is false, tell the user.
- **Deleting is not possible** through the CLI: the user deletes a schedule in its edit window.
  Use `stop` to pause it.

## App log (`log`)

`sccap log [--from DATE] [--to DATE] [--category program|capture|ai|schedule]
[--result ok|error] [--text WORDS] [--schedule S00001] [--limit N]`

`DATE` is `YYYY-MM-DD`, `"YYYY-MM-DD HH:MM:SS"`, `today` or `yesterday`. Entries have `time`,
`category`, `result`, `message`. Logs are kept for one month.

## App options (`config`)

`horizontal` (scroll direction, off = vertical), `scroll_top`, `sticky`, `hide_app`, `hide_mouse`, `auto_copy`, `split`, `split_height`
(100–10000), `multi_monitor`, `on_top`, `speed_enabled` (off = 1x), `speed` (0.5–3, also turns
`speed_enabled` on), `save_dir`, `lang` (ko/en/ja/zh), `tray`
(keep running in the tray), `auto_update`, `ai_enabled`, `ai_model` (model of the AI
connection in use; `default` = its default), `autostart` (start at sign-in).
Values: `on`/`off`, numbers, paths. A running app picks up changes within 2 seconds.
API keys, sign-in and AI connections are not available through the CLI (the user signs in
with `/login` in the app's AI Assistant).

## Updating

1. `sccap update` → `{"newer": true, "latest": "1.7.0", "notes": ...}`
2. **Ask the user before installing** (e.g. with AskUserQuestion: "Update ScrollCapture
   from 1.6.1 to 1.7.0 now? The app will close and restart."). Never install without a yes.
3. Only after the user agrees: `sccap update --install --yes`. Without `--yes` it fails with
   `confirm_required` (exit 8). On Windows the installer shows the normal administrator
   approval prompt to the user; do not try to bypass it.

## Errors

| code | meaning / what to do |
|---|---|
| `window_not_found` | run `windows` and use an `id` |
| `no_scroll` | the target did not scroll: use `shot`, or `--point` on the scrolling pane |
| `permission_denied` | macOS: allow the app running the command in System Settings > Privacy & Security > Screen Recording (and Accessibility) |
| `busy` | another capture is running; wait and retry |
| `cancelled` | the user pressed Esc |
| `bad_args` | check `usage` in the error |
| `not_allowed` | the action is only possible in the app (deleting a schedule) |
| `confirm_required` | ask the user, then repeat with `--yes` |

## Examples

```
sccap windows --filter chrome
sccap scroll --window 328058 --sticky
sccap scroll --window "KakaoTalk" --from-current --max-height 6000
sccap shot --monitor 1 --out C:\Users\me\Desktop\screen.png
sccap crop C:\captures\capture_20261202_101500_1240x8000.png --top 120
```
