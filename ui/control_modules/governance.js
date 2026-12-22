"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, pill, empty, fieldLabel, loadText, showToast, error, date } = shell.ui;

  shell.registerModule({
    id: "governance",
    name: "Governance",
    eyebrow: "POLICIES & AUTHORITY",
    subtitle: "Inspect and update BirdEye governance.json policies, review local execution authority, and audit configuration changes.",
    desc: "Policies & authorization",
    glyph: "shield",
    group: "operations",
    order: 70,
    render(ctx) {
      const { host, token } = ctx;
      const authPanel = panel("Local BirdEye authority", "Current execution authority and registered workspaces.", "AUTHORITY");
      const policyPanel = panel("Governance policy editor", "Directly edits governance.json with schema validation, backup, and SHA-256 concurrency check.", "governance.json");
      const auditPanel = panel("Configuration audit log", "Recent persisted entries from state/config_changes.jsonl.", "AUDIT TRAIL");
      append(host, authPanel.outer, policyPanel.outer, auditPanel.outer);
      loadText(authPanel.body); loadText(policyPanel.body); loadText(auditPanel.body);

      shell.api.get("/control/api/governance").then((data) => {
        if (shell.state.isStale(token)) return;
        let revision = data.revision;
        const auth = data.authority || {};
        const gov = data.governance || {};

        // 1. Authority
        authPanel.body.replaceChildren();
        const modeLabel = auth.mode || "unknown";
        const hostLabel = auth.host ? (" · host: " + auth.host) : "";
        const enfMode = String(auth.enforcement_mode || "optional");
        authPanel.body.append(
          row(
            "Execution authority mode",
            "Runtime mode: " + modeLabel + hostLabel + " · Auth enforcement: " + enfMode,
            enfMode.toUpperCase(),
            enfMode === "enforced" ? "good" : "neutral",
            "shield"
          )
        );
        if (!(auth.registered_workspaces || []).length) {
          authPanel.body.append(row("Source roots", "Add local roots from Configuration when ready.", "UNCONFIGURED", "neutral", "folder"));
        }
        for (const ws of auth.registered_workspaces || []) {
          const meta = [ws.class, ws.path, ws.machine ? ("machine: " + ws.machine) : "", ws.permission || ""].filter(Boolean).join(" · ");
          authPanel.body.append(row(
            ws.id,
            meta,
            ws.enabled ? "SAVED · ENABLED" : "SAVED · DISABLED",
            "neutral",
            "folder"
          ));
        }

        // 2. Policy editor
        policyPanel.body.replaceChildren();
        const form = el("form", "config-form");
        function formatAllowedCommands(list) {
          return (Array.isArray(list) ? list : []).map((entry) => {
            if (!Array.isArray(entry)) return String(entry);
            const simple = entry.every((tok) => typeof tok === "string" && tok && !/\s/.test(tok) && !tok.startsWith("["));
            return simple ? entry.join(" ") : JSON.stringify(entry);
          }).join("\n");
        }
        function parseAllowedCommands(text) {
          const out = [];
          for (const raw of text.split("\n")) {
            const line = raw.trim();
            if (!line) continue;
            if (line.startsWith("[")) {
              let arr;
              try { arr = JSON.parse(line); } catch (_e) { throw new Error("Invalid JSON argv entry: " + line); }
              if (!Array.isArray(arr) || !arr.length || !arr.every((t) => typeof t === "string" && t.length > 0)) {
                throw new Error("Allowed command JSON must be a non-empty array of strings: " + line);
              }
              out.push(arr);
            } else {
              out.push(line.split(/\s+/).filter(Boolean));
            }
          }
          if (out.length > 100) throw new Error("allowed_commands supports up to 100 entries");
          return out;
        }
        const readPaths = el("textarea", "field"); readPaths.rows = 2; readPaths.value = (gov.allowed_read_paths || []).join("\n");
        const allowedCmds = el("textarea", "field"); allowedCmds.rows = 4;
        allowedCmds.placeholder = "python -m pytest\n[\"git\", \"status\"]";
        allowedCmds.value = formatAllowedCommands(gov.allowed_commands);
        const forbidden = el("textarea", "field"); forbidden.rows = 6; forbidden.value = (gov.forbidden_globs || []).join("\n");
        const blocked = el("textarea", "field"); blocked.rows = 6; blocked.value = (gov.blocked_commands || []).join("\n");
        const cleanCheck = el("input"); cleanCheck.type = "checkbox"; cleanCheck.checked = !!gov.require_clean_base_hash;
        const verifiedCheck = el("input"); verifiedCheck.type = "checkbox"; verifiedCheck.checked = !!gov.store_only_verified_repairs;
        const checks = el("div", "config-checks");
        const l1 = el("label", "check-label"); append(l1, cleanCheck, document.createTextNode("Require clean base hash"));
        const l2 = el("label", "check-label"); append(l2, verifiedCheck, document.createTextNode("Store only verified repairs"));
        append(checks, l1, l2);

        const actions = el("div", "form-actions");
        const valBtn = el("button", "secondary-button", "Validate policy"); valBtn.type = "button";
        const saveBtn = el("button", "primary-button", "Save governance.json"); saveBtn.type = "submit";
        const resetBtn = el("button", "secondary-button", "Reset"); resetBtn.type = "reset";
        const status = el("span", "helper-text"); status.setAttribute("role", "status");
        append(actions, valBtn, saveBtn, resetBtn, status);
        append(form,
          fieldLabel("Allowed read paths (one per line)", readPaths),
          fieldLabel("Allowed commands (one argv command per line, or JSON array)", allowedCmds),
          fieldLabel("Forbidden globs (one per line)", forbidden),
          fieldLabel("Blocked commands (one per line)", blocked),
          checks, actions
        );

        function collectPatch() {
          const lines = (v) => v.split("\n").map((x) => x.trim()).filter(Boolean);
          return {
            allowed_read_paths: lines(readPaths.value),
            allowed_commands: parseAllowedCommands(allowedCmds.value),
            forbidden_globs: lines(forbidden.value),
            blocked_commands: lines(blocked.value),
            require_clean_base_hash: cleanCheck.checked,
            store_only_verified_repairs: verifiedCheck.checked,
          };
        }

        form.onreset = (e) => {
          e.preventDefault();
          readPaths.value = (gov.allowed_read_paths || []).join("\n");
          allowedCmds.value = formatAllowedCommands(gov.allowed_commands);
          forbidden.value = (gov.forbidden_globs || []).join("\n");
          blocked.value = (gov.blocked_commands || []).join("\n");
          cleanCheck.checked = !!gov.require_clean_base_hash;
          verifiedCheck.checked = !!gov.store_only_verified_repairs;
          status.textContent = "Reset to saved values";
        };
        valBtn.onclick = async () => {
          status.textContent = "Validating…"; error("");
          try {
            await shell.api.post("/control/api/governance", { revision, patch: collectPatch(), validate_only: true });
            status.textContent = "Policy validation passed";
            showToast("Governance policy is valid");
          } catch (e) { status.textContent = e.message; error(e.message); }
        };
        form.onsubmit = async (ev) => {
          ev.preventDefault(); saveBtn.disabled = true; status.textContent = "Saving…"; error("");
          try {
            const res = await shell.api.post("/control/api/governance", { revision, patch: collectPatch() });
            revision = res.revision;
            Object.assign(gov, res.governance || {});
            status.textContent = res.changed ? ("Saved & verified (backup: " + (res.backup || "none") + ")") : "No changes";
            showToast(status.textContent);
          } catch (e) { status.textContent = e.message; error(e.message); }
          finally { saveBtn.disabled = false; }
        };
        policyPanel.body.append(form, el("p", "source-foot", "Source: " + data.governance_path + " · observed " + date(data.observed_at)));

        // 3. Audit trail
        auditPanel.body.replaceChildren();
        const audit = data.recent_audit || [];
        if (!audit.length) {
          empty(auditPanel.body, "No config changes recorded yet", "Saved changes will appear here with SHA-256 verification.");
        } else {
          for (const ev of audit.slice(0, 12)) {
            auditPanel.body.append(row(
              (ev.source || "config") + " · " + (ev.action || ev.root_id || ev.target || "update"),
              date(ev.timestamp) + (ev.backup ? " · backup: " + ev.backup : ""),
              ev.effect_verified === false ? "UNVERIFIED" : "VERIFIED",
              ev.effect_verified === false ? "warn" : "good", "shield"
            ));
          }
        }
      }).catch((e) => {
        if (!shell.state.isStale(token)) empty(authPanel.body, "Governance data unavailable", e.message);
      });
    },
  });
})();
