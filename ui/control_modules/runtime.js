"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, pill, empty, loadText, showToast, error, fmt, date, bytes, confirmInline } = shell.ui;

  shell.registerModule({
    id: "runtime",
    name: "Runtime",
    eyebrow: "SERVICE LIFECYCLE",
    subtitle: "Inspect live gateway process health, execute operational maintenance actions, and restore configuration backups.",
    desc: "Lifecycle, health & backups",
    glyph: "activity",
    group: "operations",
    order: 60,
    render(ctx) {
      const { host, token } = ctx;
      const statusPanel = panel("Live service & EYES health", "Authoritative process, lock, and projection metrics from the running HTTP gateway.", "LIVE RUNTIME");
      const opsPanel = panel("Operational controls", "Execute real local maintenance actions directly against BirdEye without an agent.", "LIVE ACTIONS");
      const backupsPanel = panel("Configuration backups & recovery", "Automatic pre-save snapshots in state/config_backups/. Restore atomically if a config change breaks runtime.", "RECOVERY");
      append(host, statusPanel.outer, opsPanel.outer, backupsPanel.outer);
      loadText(statusPanel.body); loadText(backupsPanel.body);

      const outputBox = el("div");
      const toolbar = el("div", "form-actions");
      const actions = [
        ["Re-index all roots", { action: "reindex_roots" }, "primary-button"],
        ["Rebuild workspace EYES", { action: "rebuild_eyes", domain: "workspace" }, "secondary-button"],
        ["Refresh skills index", { action: "refresh_skills" }, "secondary-button"],
        ["Run live self-test", { action: "self_test" }, "secondary-button"],
        ["Check reload readiness", { action: "reload_service", apply: false }, "secondary-button"],
      ];
      for (const [label, body, cls] of actions) {
        const btn = el("button", cls, label); btn.type = "button";
        btn.onclick = async () => {
          btn.disabled = true; error("");
          loadText(outputBox);
          try {
            const res = await shell.api.post("/control/api/runtime", body);
            outputBox.replaceChildren();
            if (res.checks) {
              for (const c of res.checks) {
                outputBox.append(row(c.name, c.detail, c.ok ? "PASS" : "FAIL", c.ok ? "good" : "warn", "shield"));
              }
            } else {
              const pre = el("pre", "code-block", JSON.stringify(res, null, 2));
              outputBox.append(pre);
            }
            showToast(label + " completed");
            loadRuntime();
            shell.state.refresh();
          } catch (e) {
            empty(outputBox, label + " failed", e.message);
            error(e.message);
          } finally { btn.disabled = false; }
        };
        toolbar.append(btn);
      }
      append(opsPanel.body, toolbar, outputBox);

      async function loadRuntime() {
        try {
          const data = await shell.api.get("/control/api/runtime");
          if (shell.state.isStale(token)) return;
          statusPanel.body.replaceChildren();
          const svc = data.service || {};
          statusPanel.body.append(
            row("BirdEye HTTP MCP", svc.http_host + ":" + svc.http_port + "/mcp · PID " + svc.pid + " · uptime " + svc.uptime_seconds + "s", "RUNNING", "good", "activity"),
            row("Authentication boundary", "Mode: " + (svc.auth === "loopback-only" ? "local machine" : svc.auth) + " · Python: " + svc.python, svc.auth === "loopback-only" ? "LOCAL" : "BEARER", "good", "shield"),
            row("Process & watcher locks", "MCP lock: " + (svc.mcp_lock || "none") + " · Watcher lock: " + (svc.watcher_lock || "none"), svc.watcher_lock ? "WATCHING" : "IDLE", svc.watcher_lock ? "good" : "neutral", "database")
          );
          const domains = ((data.eyes || {}).eyes || {}).domains || {};
          for (const [name, d] of Object.entries(domains)) {
            const ok = d.lag === 0 && !d.reason;
            statusPanel.body.append(row("EYES " + name, "Generation " + fmt(d.applied_generation) + " / " + fmt(d.canonical_generation) + (d.reason ? " · " + d.reason : ""), ok ? "IN SYNC" : "LAG " + d.lag, ok ? "good" : "warn", "database"));
          }
          statusPanel.body.append(el("p", "source-foot", "Started " + date(svc.started_at) + " · observed " + date(data.observed_at)));
        } catch (e) {
          if (!shell.state.isStale(token)) empty(statusPanel.body, "Runtime metrics unavailable", e.message);
        }
      }

      async function loadBackups() {
        try {
          const data = await shell.api.get("/control/api/backups");
          if (shell.state.isStale(token)) return;
          backupsPanel.body.replaceChildren();
          const list = data.backups || [];
          if (!list.length) {
            empty(backupsPanel.body, "No backups yet", "A snapshot is created automatically whenever configuration is modified through the UI.");
            return;
          }
          for (const b of list.slice(0, 12)) {
            const line = row(b.name, "Target: " + b.target + " · " + bytes(b.bytes) + " · " + date(b.modified_at), "BACKUP", "neutral", "file");
            const restoreBtn = el("button", "secondary-button", "Restore"); restoreBtn.type = "button";
            restoreBtn.onclick = () => {
              const doRestore = async () => {
                restoreBtn.disabled = true; error("");
                try {
                  const res = await shell.api.post("/control/api/backups/restore", { name: b.name });
                  showToast("Restored " + res.restored + " to " + res.target);
                  loadBackups(); loadRuntime(); shell.state.refresh();
                } catch (e) { error(e.message); }
                finally { restoreBtn.disabled = false; }
              };
              if (confirmInline) confirmInline(restoreBtn, "Confirm restore", doRestore); else doRestore();
            };
            line.append(restoreBtn);
            backupsPanel.body.append(line);
          }
        } catch (e) {
          if (!shell.state.isStale(token)) empty(backupsPanel.body, "Backups unavailable", e.message);
        }
      }

      loadRuntime();
      loadBackups();
    },
  });
})();
