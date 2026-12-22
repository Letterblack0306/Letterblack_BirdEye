# Instructions for the connected Windows agent

Use this package only on the Windows machine where it has been installed.

## Browser

- Confirm `http://127.0.0.1:9222/json/version` responds before using Puppeteer.
- List tabs first: `npm run browser -- tabs`.
- Use the exact tab index from the latest listing.
- For inspection use `snapshot`; for a screenshot use `screenshot`.
- Navigate only when a task explicitly supplies the destination URL.
- Never assume this endpoint is ChatGPT's private browser session.

## Command execution

- Run supplied commands with `npm run run -- --cwd "<working-directory>" --git-diff -- <executable> <args...>`.
- Use the narrowest working directory and shortest command that meets the task.
- Preserve the exact command, stdout, stderr, exit code, Git status, patch, and hash manifest.
- Do not execute destructive operations, credential changes, service restarts, or network/firewall changes without explicit authorization.
- Do not access or disclose private keys, tokens, or browser profile secrets.
- Return the artifact directory and summarize only what the evidence proves.

The utility itself does not send data back to ChatGPT. Return results through the existing authorized BirdEye agent channel.

## BirdEye browser control

Use workspace_run on the authorized browser host with argv ["node", "<resolved bridge root>/src/browser.mjs", "describe"]. Resolve the host-local installation path from the supplied location or configuration. A mapped drive may be unavailable to SSH. Use the same entry point with tabs and the configured local --endpoint or BROWSER_CDP_URL. For browser tasks prefer this bridge over desktop coordinates. Use the exact index and expected URL from a fresh listing and one unique CSS selector for click, fill or press. Never pass secrets in arguments. Verify the intended effect with snapshot or screenshot before retrying. If the target is ambiguous, refresh the listing and resolve it first. The isolated smoke test uses npm test and accepts CHROME_PATH.
