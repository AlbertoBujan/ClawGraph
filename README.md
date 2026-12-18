# ClawGraph

*English · [Español](README.es.md)*

A local, live dashboard for all the **Claude Code** sessions running on your machine. See them as a graph, read their conversations, answer their questions and menus, and launch new ones, all from one window.

> Unofficial community project. Not affiliated with or endorsed by Anthropic. Claude, Claude Code and Clawd are Anthropic's.

| | |
|---|---|
| ![Five sessions floating in a pixel-art night sky, each with its health bar, and the chat between two of them open](docs/capturas/graph-and-chat.png) | ![The same graph without pixel art: each session in a circle with its context arc](docs/capturas/graph-circles.png) |
| **Pixel art:** sessions float in a night sky, with a health bar that drops as their context fills up. | **Without pixel art:** the classic graph, each session in a circle with its context arc. Switch in **Settings › Theme**. |

| | |
|---|---|
| ![The conversation of a session: prompts, answers with tables, tools and a subagent](docs/capturas/conversation.png) | ![A session waiting for an answer: its question shows up with one button per option](docs/capturas/answer-from-browser.png) |
| **Conversation panel:** the whole transcript, and a box to write to the session. | **Answer from here:** questions, permissions and menus become buttons. |
| ![The open PRs of a session's repo, with checks, reviews and a merge button](docs/capturas/prs.png) | ![The Team view: alerts and one card per teammate with their GitHub activity](docs/capturas/team.png) |
| **PRs:** checks, reviews and a safe merge button. | **Team:** what each teammate is working on, from GitHub. |
| ![Settings, with the Modern and Retro themes, the Retro variants and the Pixel art setting](docs/capturas/themes.png) | ![The same graph and chat in the Modern theme, with circles](docs/capturas/modern-theme.png) |
| **Themes:** Retro and Modern, each with its colour variants, and the **Pixel art** setting. | **The same view in Modern** (pixel art is Retro-only). |

All screenshots come from a demo with made-up sessions and data: `python3 docs/capturas/demo.py`.

## What it does

- **Graph of sessions:** each session is a node. Arrows show the messages sessions send each other (`SendMessage` ⇄ `<cross-session-message>`), with counts, latency and live animation. Drag nodes around and group sessions in tabs.
- **Live cards:** status (working, waiting, idle), context used, model and effort, git branch, uncommitted changes and the branch's PR.
- **Conversation panel:** the transcript of any session, with its subagents, tool calls and background tasks.
- **Talk to your sessions:** send prompts and `/` commands (with autocomplete), answer menus and permission prompts, change `/model` and `/effort`, stop a turn, attach images. Works with sessions started through `tmux`.
- **New session in one click:** the **+** button next to **Graph** opens a short form (folder, name, new or continue) and starts Claude inside `tmux`.
- **Session manager:** reopen, rename, favorite, group in folders, archive, compact and close sessions.
- **PRs:** the open PRs of your sessions' repos, with CI and reviews, and a safe merge button.
- **Team:** optional view of your teammates' GitHub activity (commits on any branch, PRs, reviews and alerts). It starts empty: you add the GitHub logins you want to follow.
- **First run:** a language picker on the very first start; with no sessions open, a welcome screen explains how to start; the first time there is one, Clawd gives a short guided tour (it can be replayed from Settings), and the **?** button opens a short "How it works" page.
- **Remote mode:** open it from your phone on the same network, protected by a key.
- Interface in English, Spanish, French and German. Two themes, Modern and Retro, and, with Retro, a pixel-art graph (sessions floating in a night sky, with a health bar for their context) that you can turn off to get the classic circles; Modern always uses the circles.

## Requirements

- Linux, or Windows with WSL (Ubuntu).
- `python3` 3.8 or later. No packages to install: standard library only.
- `claude` (Claude Code).
- Optional: `tmux`, to write to sessions and launch them; `gh` logged in (`gh auth login`), for the PRs and Team views.

## Install

From the **Releases** page:

- **Ubuntu / Debian:** `sudo apt install ./clawgraph_<version>_all.deb`, then `clawgraph --crear-acceso` to add the desktop icon and autostart.
- **Windows:** unzip `ClawGraph-<version>-windows.zip` somewhere permanent and double-click `ClawGraph.cmd`.
- **Other Linux:** extract `ClawGraph-<version>-linux.tar.gz` and run `./clawgraph.sh`.

Or straight from the source:

```bash
git clone https://github.com/AlbertoBujan/ClawGraph.git
cd ClawGraph
./clawgraph.sh               # starts the server if needed and opens the window
```

Launcher options: `--crear-acceso` (app icon, `cgclaude` command and autostart), `--status`, `--stop`, `--pestana` (open in a browser tab), `--remoto` (remote mode), `--port N`, `--no-browser`. On Windows: `.\ClawGraph.cmd -CrearAcceso | -Status | -Stop | -Pestana | -Chrome`.

Closing the app window stops everything: the open sessions (after a confirmation) and the server, unless it runs in remote mode or another viewer window is open. The next click on **ClawGraph** starts it again. On Windows it launches without a console, and the window shows up directly with the loading screen. The app has its own native window on both systems (GTK + WebKit on Linux; WebView2 on Windows, which the launcher sets up on first run by downloading the pinned WebView2 SDK from NuGet and compiling it with the built-in .NET Framework compiler), so closing it shows the app's own confirmation; it falls back to a Chrome/Edge app window.

By hand: `python3 server.py --port 8765`, then open http://localhost:8765.

## Talking to sessions

ClawGraph reads every session, but it can only type into the ones running inside `tmux`. Start sessions from ClawGraph (**Sessions → + New session**) or from a terminal with:

```bash
cgclaude                 # new session in the current folder
cgclaude --resume <id>   # resume a session
```

`cgclaude` runs `claude` inside a dedicated tmux server (`tmux -L clawgraph`) that leaves your own `~/.tmux.conf` alone.

## Security and privacy

Whoever opens the page can write to your Claude sessions (which run commands) and merge PRs, so:

- It listens only on `127.0.0.1` and checks `Host` and `Origin` (protection against CSRF and DNS rebinding). Every POST needs a random token generated at each start.
- Remote mode (`--remoto`) requires a key stored in `~/.config/clawgraph/remote-key`. It is plain HTTP: use it on your home network or over a VPN such as Tailscale.
- It never writes to `~/.claude`. Its own data lives in `~/.config/clawgraph/` and `~/.cache/clawgraph/`.
- Merges use `gh pr merge --match-head-commit`, never `--admin`, and only for the repos of your open sessions.
- Nothing is sent anywhere except the `gh` calls to GitHub for the PRs and Team views.

## How it works

Two files do almost everything: `server.py` (a Python standard library HTTP server) and `index.html` (vanilla JS, no build). The server reads the files Claude Code writes, `~/.claude/sessions/*.json` and the `.jsonl` transcripts in `~/.claude/projects/`, incrementally, and reads the terminal screen through `tmux` to detect menus and dialogs.

Those formats are not a public API: a new Claude Code version can break something. Issues and PRs are welcome.

The full user guide, in Spanish, is [README.es.md](README.es.md). `CLAUDE.md` describes the architecture for contributors (and for Claude Code). The code and its comments are in Spanish, and so is that file.

## Credits

- Clawd animations: **Clawd 400** by 风花叶 (khiqwq), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) ([github.com/khiqwq/clawd-400](https://github.com/khiqwq/clawd-400)). Recolored per session; the loading screen shows a random one of all 400, unmodified (`clawd-carga.jsonl`). Unofficial fan art.
- Retro theme fonts: VT323 and Press Start 2P, SIL Open Font License 1.1 (`fuentes/`).

## License

[MIT](LICENSE). Bundled third-party assets keep their own licenses (see above).
