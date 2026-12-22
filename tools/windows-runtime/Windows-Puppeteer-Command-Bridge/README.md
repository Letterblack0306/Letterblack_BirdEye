# Windows Puppeteer + Command Result Bridge

A small, local-only Windows toolkit for:

- Connecting Puppeteer to a Chrome instance explicitly started with a local Chrome DevTools Protocol (CDP) endpoint.
- Listing tabs, reading a bounded page-text snapshot, navigating to an explicitly supplied HTTP(S) URL, and taking screenshots.
- Running an explicitly supplied local command and saving its stdout, stderr, exit code, Git status/diff, and SHA-256 hashes of changed files.

This is a **local utility package**, not a hosted service. It does not upload results, open a network listener, copy credentials, or automatically connect to ChatGPT. A connected Cline/BirdEye agent can invoke these commands on this Windows machine and return the resulting artifact bundle.

## Requirements

- Windows 10/11
- Node.js 22 or newer
- Google Chrome
- PowerShell 5.1 or newer
- Git for Windows (optional; needed for Git diff/status/hash inventory)

## Install

Extract the ZIP to a local folder, open PowerShell in that folder, and run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\Install.ps1
```

The script checks Node.js and installs the pinned `puppeteer-core` dependency. It does not install or change Chrome, Windows services, firewall rules, SSH keys, or scheduled tasks.

## Start a browser

```powershell
.\scripts\Start-Browser.ps1
```

This starts Chrome and exposes CDP on `127.0.0.1:9222`.

Open the sites you intend to automate in that Chrome window. Do not sign into sensitive accounts unless you trust the local agent that will control this browser. Anyone able to connect to the debugging port can control that browser session.

Check the endpoint:

```powershell
Invoke-RestMethod http://127.0.0.1:9222/json/version
```

### Browser commands

List tabs:

```powershell
npm run browser -- tabs
```

Read text from tab index 0:

```powershell
npm run browser -- snapshot --index 0
```

Navigate tab index 0 to a URL:

```powershell
npm run browser -- goto --index 0 --url https://example.com
```

Capture a screenshot:

```powershell
npm run browser -- screenshot --index 0 --output artifacts\example.png
```

The browser client disconnects without closing Chrome. It does not close tabs or the browser.

## Important Chrome session limitation

This package does not attach to an arbitrary Chrome window that was already running without remote debugging enabled. Since Chrome 136, remote-debugging switches require a non-default `--user-data-dir`; the included launcher follows that rule. It also does not attach to ChatGPT's private internal browser session. Use the included browser automation or an explicitly authorized browser relay.

## Run a command and collect evidence

Example read-only command:

```powershell
npm run run -- --cwd "$PWD" --git-diff --timeout-ms 120000 -- powershell.exe -NoProfile -Command "Get-ChildItem -Force | Select-Object -First 20 Name,Length"
```

Example Git inspection:

```powershell
npm run run -- --cwd "C:\path\to\your\repo" --git-diff -- git.exe status --short
```

Each run creates a timestamped folder under `artifacts\` containing:

- `result.json` — command, working directory, timestamps, duration, timeout state, exit code, Git evidence references.
- `stdout.log` and `stderr.log` — captured output streams.
- `git-status.txt` — Git working-tree status when the directory is a repository.
- `git-diff.patch` — binary-safe diff against `HEAD` when `--git-diff` is supplied.
- `sha256.json` — SHA-256 and size for changed tracked files and untracked files (files over 100 MB are skipped).

Commands are executed exactly as supplied after `--`. The runner has a 2-minute default timeout, capped at 30 minutes. Review commands before execution; this tool is not a sandbox and a command can modify anything the Windows account is allowed to modify.

## Cline/BirdEye handoff

Tell the connected Windows agent to:

1. Run browser commands against the local CDP endpoint `http://127.0.0.1:9222` if a browser is running.
2. Run terminal tasks through `npm run run -- ... -- <command> <args>`.
3. Return the complete `result.json`, stdout/stderr, relevant patch, and SHA-256 manifest (or copy the artifact folder to the approved evidence location).
4. Report errors and nonzero exit codes without relabeling them as success.
5. Never read or return private-key files, token files, password stores, or browser profile secrets.

No network callback is built in. The agent must use its already-authorized BirdEye execution channel to return results.

## Security notes

- CDP is effectively full control of the automation browser. Keep it bound to loopback; do not expose port 9222 to LAN, VPN, or the public internet.
- Use a Chrome profile for CDP. Do not point CDP at your normal Chrome profile.
- The command runner executes user-supplied commands. It is not a permission boundary; use OS account permissions and review commands.
- Artifacts may contain sensitive command output. Inspect them before sharing.
- The package does not manage SSH keys, Windows scheduled tasks, SSHFS mounts, Oracle firewall rules, or BirdEye services.
