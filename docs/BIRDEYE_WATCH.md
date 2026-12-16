# BirdEye unified root watch

`birdeye watch` is represented by the repository launcher `birdeye-watch.ps1`.
The BirdEye stdio MCP server also starts this incremental watcher on demand
when an MCP service session opens and stops it when the service session closes.
The watcher is client-neutral: Cline, Codex, ChatGPT-connected runtimes,
local agents, and future MCP clients all consume the same BirdEye capability
surface. A per-state-root lease prevents concurrent BirdEye processes from
creating competing watchers for the same `workspace.db`.
The canonical inventory is the explicit root registry in `config.json`; it
starts empty and users add or remove directories through Control Center >
Configuration. No historical workspace, Memory, or Skills paths are seeded.
The legacy workspace watcher derives a compact Git receipt from the current working
directory; the unified index watcher uses the configured roots and the shared
SQLite `files` table.

The registry distinguishes:

```text
registered   BirdEye knows the path
enabled      the root participates operationally
index        files are enumerated and indexed
hash         content-hash policy, currently sha256
authority    current or historical semantic boundary
```

If you choose to register historical data, use `root_class=memory` and
`authority=historical`. Such content is never current workspace truth. No
historical source is registered automatically.

## One-time receipt

From any project workspace:

```powershell
& "C:\path\to\Letterblack_BirdEye\birdeye-watch.ps1" -Once
```

## Manual continuous watch

```powershell
& "C:\path\to\Letterblack_BirdEye\birdeye-watch.ps1"
```

The standalone watcher is optional when BirdEye MCP is running. Its default
interval is 300 seconds. Override it without changing source:

```powershell
& "C:\path\to\Letterblack_BirdEye\birdeye-watch.ps1" -IntervalSeconds 60
```

## State location

The default state root is `state` relative to the current process. Set
`-StateRoot` or `BIRDEYE_STATE_ROOT` only when you intentionally choose a
different local state directory.

## Receipt behavior

Each workspace receives a stable project ID derived from its resolved path.
BirdEye writes:

```text
state/projects/<project-id>/latest.json
state/projects/<project-id>/history.jsonl
```

The receipt contains the workspace root, origin URL, branch, Git HEAD, changed
paths, working-tree diff summary, staged diff summary, timestamp, and a SHA-256
over the stable project state. When that SHA is unchanged, no new history entry
is written.

The unified index additionally records per-file path, size, modification time,
SHA-256, hash status, root policy, and per-root run completion. New or changed
files are hashed; unchanged files reuse their prior hash. A root is not
`CURRENT` unless a completed root run proves it.

The watcher does not copy project source files and does not modify the project
repository.
