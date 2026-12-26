# RadicleGIT

A **GitHub Desktop-style** native Linux desktop application with **100% Git + Radicle CLI (`rad 1.10+`) feature parity** — no Radicle CLI command left behind.

Built with **Python 3 + GTK4 + Libadwaita + WebKitGTK 6.0** (zero build step, native file dialogs, optional `--web` browser mode).

![RadicleGIT Changes Workspace](docs/screenshot.png)

---

## Install via FlatPark (Flatpak)

Once published on [FlatPark](https://flatpark.org/apps/io.github.rwnicholas.RadicleGIT/):

```bash
flatpak remote-add --if-not-exists --user flatpark https://dl.flatpark.org/flatpark.flatpakrepo
flatpak install --user flatpark io.github.rwnicholas.RadicleGIT
```

---

## Quick Start (From Source)

```bash
# Launch native desktop app
./radiclegit

# Launch opening a specific local Git/Radicle repository
./radiclegit --repo /path/to/your/repo

# Optional: run in browser mode on a local port
./radiclegit --web --port 8788

# Optional: install desktop launcher (~/.local/share/applications/radiclegit.desktop)
./install-desktop.sh
```

---

## GitHub Desktop-Style Git Capabilities

- **Repository Switcher**: Track unlimited local Git & Radicle working copies alongside all repositories in Radicle local storage (`rad ls --all`), with one-click `rad checkout`, `rad clone`, `git clone`, `git init + rad init`, and external Editor / Terminal / File Manager launchers.
- **Changes View**: Staged/unstaged/untracked file lists with status badges, **Unified & Split diff viewer**, **hunk-level staging, unstaging, and discarding**, commit summary/description, **Amend**, **Commit Signing (`-S`)**, **Undo Last Commit**, **Git Stash manager** (push/apply/pop/drop), and in-progress merge/rebase/cherry-pick/revert conflict banners.
- **History View**: Searchable commit log (current branch or `--all`), signature verification badges, commit diff viewer, Copy SHA, Checkout, Create Branch, Create Tag, Cherry-Pick, Revert, and **Push Commit as Radicle Patch**.
- **Branches, Tags & Remotes**: Local/remote/peer branch switching, creation, merge, rebase, rename, delete, tags, standard Git remotes + Radicle peer remotes (`rad remote`) side-by-side.
- **Live CLI Activity Drawer**: Every `git` and `rad` command executed by the UI is streamed live with exact command line, exit code, duration, and expandable stdout/stderr.

---

## Complete Radicle 1.10.3 CLI Parity Checklist

| `rad` Command | Subcommands / Options Implemented in UI | Where in UI |
|---|---|---|
| `rad auth` | `--alias`, `--stdin` passphrase (never logged) | Settings → Identity & Auth |
| `rad self` | `--did`, `--alias`, `--home`, `--config`, `--ssh-key`, `--ssh-fingerprint` | Settings → Identity & Auth |
| `rad path` | Display Radicle home directory | Settings → Identity & Auth |
| `rad version` | `--json` version & commit info | Settings → Identity & Auth |
| `rad debug` | Generate & copy full diagnostic report | Settings → Identity & Auth |
| `rad ls` | `--all`, `--seeded`, `--public`, `--private`, `--verbose` | Topbar Repository Switcher |
| `rad init` | `--name`, `--description`, `--default-branch`, `--scope`, `--public`/`--private`, `--existing`, `--set-upstream`, `--setup-signing`, `--no-seed` | Topbar → New Repo / `rad init` |
| `rad clone` | `<RID>`, `[PATH]`, `--scope`, `--seed` (multi), `--timeout`, `--signed-refs-feature-level`, `--bare` | Topbar → `rad clone` / Routing Table |
| `rad checkout` | `<RID>`, `--remote <DID>`, `--no-confirm`, target directory | Topbar → Storage Repos → Checkout |
| `rad publish` | Publish private single-delegate repo | Identity → Publish |
| `rad inspect` | All 9 flags: `--identity`, `--payload`, `--delegates`, `--history`, `--policy`, `--refs`, `--sigrefs`, `--visibility`, `--rid` | Identity → Inspect |
| `rad clean` | Remove non-delegate remotes (`--no-confirm`) | Identity → Inspect & Clean |
| `rad remote` | `list` (`--all`, `--tracked`, `--untracked`), `add` (`--name`, `--fetch`/`--no-fetch`, `--sync`/`--no-sync`), `rm` | Branches → Remotes |
| `rad sync` | `--fetch`, `--announce`, `--seed`, `--timeout`, `--replicas`, `--max-replicas`, `--signed-refs-feature-level`, `--debug`, `--inventory`, `sync status` (`--sort-by`) | Topbar Sync Split Menu & Identity → Sync Status |
| `rad watch` | `--refstr`, `--target`, `--node`, `--interval`, `--timeout` (managed background watchers with live toast alerts) | Identity → Ref Watchers |
| `rad patch` + `git-remote-rad` | All 18 subcommands (`list`, `show`, `diff`, `archive [--undo]`, `update`, `checkout`, `review`, `resolve [--unresolve]`, `delete`, `redact`, `react [--undo]`, `assign`, `label`, `ready [--undo]`, `edit`, `set`, `comment` [reply/edit/react/redact], `cache`) + **Open/Update Patch via `git push rad HEAD:refs/patches`** (`-o patch.message`, `-o patch.draft`, `-o patch.base`, `-o sync`/`no-sync`) + **Merge via Git** | Patches |
| `rad issue` | All 11 subcommands (`list`, `open`, `show`, `comment` [reply-to/edit], `state` [open/closed/solved], `label`, `assign`, `edit`, `react`, `delete`, `cache`) | Issues |
| `rad id` | All 8 subcommands (`list`, `show`, `update` [delegates/rescind/threshold/visibility/allow/disallow/payload], `accept`, `reject`, `edit`, `redact`, `cache`) | Identity → Identity & Governance |
| `rad inbox` | `list` (`--all`/`--repo`, `--sort-by`, `--reverse`, `--show-unknown`), `show` (marks read), `clear` (selected/repo/all) | Topbar Bell & Network → Inbox |
| `rad node` | All 11 subcommands (`status`, `start` [custom `--listen`/`--log-level`/`--force`/`--path`], `stop`, `connect`, `routing` [`--json`/`--rid`/`--nid`], `inventory` [`--nid`], `events` [live SSE stream], `logs` [`--lines`], `debug`, `config` [`--addresses`], `db exec`) + read-only SQLite browser | Network |
| `rad seed` / `unseed` | List, seed (`--scope`, `--from`, `--timeout`, `--no-fetch`), unseed | Network → Policies |
| `rad follow` / `unfollow` | List, follow (`--alias`), unfollow | Network → Policies |
| `rad block` / `unblock` | Block & unblock RIDs or NIDs | Network → Policies |
| `rad stats` | Local & global Radicle network telemetry dashboard | Network → Logs, Debug & Stats |
| `rad config` | `show`, `init --alias`, `schema`, visual form editor + rollback-safe JSON editor | Settings → Radicle Config |
| `rad cob` | All 6 subcommands (`list`, `show`, `log`, `create`, `update`, `migrate`) | Settings → COB Explorer |
