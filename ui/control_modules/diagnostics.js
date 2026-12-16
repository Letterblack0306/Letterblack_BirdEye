"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, pill, empty, loadText, showToast, error, date, short } = shell.ui;

  shell.registerModule({
    id: "diagnostics",
    name: "Diagnostics",
    eyebrow: "VERIFICATION EVIDENCE",
    subtitle: "Inspect LBE status, execution receipts, command journal errors, root indexing issues, and live verification probes.",
    desc: "LBE, history & receipts",
    glyph: "activity",
    group: "operations",
    order: 80,
    render(ctx) {
      const { host, token } = ctx;
      const probePanel = panel("Live verification suite", "Run an immediate end-to-end health check across EYES, roots, workspace identity, and Linear.", "SELF-TEST");
      const errPanel = panel("Execution errors & journal", "Recent command journal entries from state/workspace_journal.jsonl.", "JOURNAL");
      const rootPanel = panel("Non-CURRENT root diagnostics", "Exact unresolved, size-limited, or unreadable files reported by birdeye_roots.", "ROOT ISSUES");
      const receiptsPanel = panel("Recent execution receipts", "Click any receipt to open the full Execution Ledger inspector.", "RECEIPTS");
      const ledgerPanel = panel("Project ledger & owed items", "Local task contracts and publication gates.", "LOCAL LEDGER");
      const lbePanel = panel("LBE governance & memory", "Local LBE guard runtime and preserved MINI memory provenance.", "LBE LOCAL");
      append(host, probePanel.outer, ledgerPanel.outer, errPanel.outer, rootPanel.outer, receiptsPanel.outer, lbePanel.outer);

      const probeOut = el("div");
      const runBtn = el("button", "primary-button", "Run live self-test"); runBtn.type = "button";
      runBtn.onclick = async () => {
        runBtn.disabled = true; loadText(probeOut); error("");
        try {
          const res = await shell.api.post("/control/api/runtime", { action: "self_test" });
          probeOut.replaceChildren();
          for (const c of res.checks || []) {
            probeOut.append(row(c.name, c.detail, c.ok ? "PASS" : "FAIL", c.ok ? "good" : "warn", "shield"));
          }
          showToast(res.all_passed ? "All self-test checks passed" : "One or more checks reported issues");
        } catch (e) { empty(probeOut, "Self-test failed", e.message); error(e.message); }
        finally { runBtn.disabled = false; }
      };
      append(probePanel.body, el("div", "form-actions")).lastChild.append(runBtn);
      probePanel.body.append(probeOut);

      loadText(errPanel.body); loadText(rootPanel.body); loadText(receiptsPanel.body); loadText(ledgerPanel.body); loadText(lbePanel.body);
      shell.api.get("/control/api/diagnostics").then((data) => {
        if (shell.state.isStale(token)) return;

        // 1. Journal & errors
        errPanel.body.replaceChildren();
        const errors = data.errors || [];
        const journal = data.journal || [];
        if (!errors.length) {
          errPanel.body.append(row("Execution journal errors", "0 failed or timed-out commands in the last " + journal.length + " journal entries", "CLEAN", "good", "shield"));
        } else {
          for (const item of errors.slice(0, 12)) {
            errPanel.body.append(row(
              short((item.argv || []).join(" "), 90),
              date(item.timestamp) + " · " + (item.workspace || "") + " · " + (item.error || ("exit " + item.exit_code)),
              item.timed_out ? "TIMEOUT" : "EXIT " + item.exit_code, "warn", "activity"
            ));
          }
        }

        // 2. Root issues
        rootPanel.body.replaceChildren();
        const issues = data.root_issues || [];
        if (!issues.length) {
          rootPanel.body.append(row("All configured roots", "Every indexed root is CURRENT with zero unresolved files (excluded roots use live discovery)", "CURRENT", "good", "folder"));
        } else {
          for (const r of issues) {
            const ex = (r.examples || []).map((x) => x.path + " (" + x.hash_status + ")").join(" · ");
            rootPanel.body.append(row(
              r.id,
              "Size-limited: " + (r.size_limited_files || 0) + " · Unreadable: " + (r.unreadable_files || 0) + (ex ? " · " + short(ex, 110) : ""),
              r.status, r.status === "FAILED" || r.status === "UNAVAILABLE" ? "warn" : "neutral", "folder"
            ));
          }
        }

        // 3. Recent receipts
        receiptsPanel.body.replaceChildren();
        const recs = ((data.receipts || {}).records) || [];
        if (!recs.length) {
          empty(receiptsPanel.body, "No execution receipts found", "Receipts appear in state/executions/*/receipt.json when commands run.");
        } else {
          for (const r of recs.slice(0, 12)) {
            const btn = el("button", "receipt-item"); btn.type = "button";
            const left = el("div");
            append(left, el("div", "name", short((r.argv || []).join(" "), 100)), el("div", "date", date(r.completed_at) + " · " + r.execution_id));
            append(btn, left, pill(r.overall_evidence || "OBSERVED", r.exit_code === 0 && r.overall_evidence === "PROVEN" ? "good" : "warn"));
            btn.onclick = () => { shell.state.openReceipt(r.execution_id); };
            receiptsPanel.body.append(btn);
          }
        }
        receiptsPanel.body.append(el("p", "source-foot", "Observed " + date(data.observed_at)));
        lbePanel.body.replaceChildren();
        const lbe = data.lbe || {};
        if (!lbe.ok) {
          lbePanel.body.append(row("LBE status unavailable", lbe.message || lbe.error || "Local LBE state could not be read", "UNAVAILABLE", "warn", "shield"));
        } else {
          const archive = lbe.memory_archive || {};
          const counts = archive.validation_status_counts || {};
          lbePanel.body.append(
            row("Local LBE runtime", "BirdEye roots and search are authoritative; Oracle fallback is disabled", "LOCAL ONLY", "good", "shield"),
            row("Configured workspace roots", String((lbe.configured_roots || []).filter((root) => root.root_class === "workspace").length), "BIRDEYE", "neutral", "folder"),
            row("Historical MINI memory", (archive.memory_records || 0) + " records · " + (counts.verified || 0) + " verified · " + (counts.unverified || 0) + " unverified", "READ ONLY", "good", "database")
          );
        }
        function appendRowActions(targetRow, bar) {
          const copyBox = targetRow.querySelector(".info-row-main > div:last-child") || targetRow;
          copyBox.append(bar);
        }
        function renderLedger(ledger) {
          ledgerPanel.body.replaceChildren();
          const pubs = ledger.publication_receipts || [];
          const summaryRow = row(
            "Project ledger",
            ledger.task_count + " tasks · " + ledger.open_owed_count + " open owed items · " + pubs.length + " publication receipts",
            ledger.publication_ready ? "PUBLICATION READY" : "PUBLICATION BLOCKED",
            ledger.publication_ready ? "good" : "warn",
            "shield"
          );
          const gateRow = el("div", "control-action-row");
          const gateBtn = el("button", "secondary-button control-btn", "Run publication gate");
          gateBtn.type = "button";
          const gateStatus = el("span", "helper-text");
          gateStatus.setAttribute("role", "status");
          gateBtn.onclick = async () => {
            gateBtn.disabled = true; gateStatus.textContent = "Checking gate…"; error("");
            try {
              await shell.api.post("/control/api/ledger", { action: "gate", target: "control-center" });
              const fresh = await shell.api.get("/control/api/ledger");
              renderLedger(fresh);
              showToast(fresh.publication_ready ? "Publication gate passed" : "Publication blocked by open items");
            } catch (err) {
              const fresh = await shell.api.get("/control/api/ledger").catch(() => null);
              if (fresh) renderLedger(fresh);
              showToast(err.message);
            } finally { gateBtn.disabled = false; }
          };
          append(gateRow, gateBtn, gateStatus);
          appendRowActions(summaryRow, gateRow);
          ledgerPanel.body.append(summaryRow);

          for (const task of (ledger.tasks || []).slice(0, 8)) {
            const done = task.status === "completed";
            const taskRow = row(
              task.title || task.task_id,
              (task.workspace || "workspace") + " · " + task.task_id,
              String(task.status || "in_progress").toUpperCase(),
              done ? "good" : "neutral",
              "activity"
            );
            if (!done) {
              const bar = el("div", "control-action-row");
              const completeBtn = el("button", "primary-button control-btn", "Complete & verify");
              completeBtn.type = "button";
              completeBtn.onclick = async () => {
                completeBtn.disabled = true; error("");
                try {
                  await shell.api.post("/control/api/ledger", { action: "complete", task_id: task.task_id, target: task.workspace || "workspace" });
                  const fresh = await shell.api.get("/control/api/ledger");
                  renderLedger(fresh);
                  showToast("Task completed and verified: " + task.task_id);
                } catch (err) {
                  error(err.message);
                  showToast("Completion blocked: " + err.message);
                } finally { completeBtn.disabled = false; }
              };
              bar.append(completeBtn);
              appendRowActions(taskRow, bar);
            }
            ledgerPanel.body.append(taskRow);
          }
          for (const owed of (ledger.owed_items || []).slice(0, 12)) {
            const isOpen = owed.status !== "resolved";
            const owedRow = row(
              owed.area,
              owed.description,
              owed.status.toUpperCase(),
              isOpen ? "warn" : "good",
              "activity"
            );
            if (isOpen && owed.owed_id) {
              const bar = el("div", "control-action-row");
              const resBtn = el("button", "secondary-button control-btn", "Resolve");
              resBtn.type = "button";
              resBtn.onclick = async () => {
                resBtn.disabled = true; error("");
                try {
                  await shell.api.post("/control/api/ledger", {
                    action: "resolve",
                    owed_id: owed.owed_id,
                    evidence: { resolved_by: "control-center-ui" }
                  });
                  const fresh = await shell.api.get("/control/api/ledger");
                  renderLedger(fresh);
                  showToast("Resolved owed item: " + owed.area);
                } catch (err) { error(err.message); }
                finally { resBtn.disabled = false; }
              };
              bar.append(resBtn);
              appendRowActions(owedRow, bar);
            }
            ledgerPanel.body.append(owedRow);
          }
          for (const pub of pubs.slice(0, 6)) {
            ledgerPanel.body.append(row(
              "Publication · " + (pub.target || "target"),
              (pub.reason || "") + (pub.evidence_sha256 ? " · " + short(pub.evidence_sha256, 16) : ""),
              String(pub.status || "ready").toUpperCase(),
              pub.status === "ready" ? "good" : "warn",
              "shield"
            ));
          }
          ledgerPanel.body.append(el("p", "source-foot", "Observed " + date(ledger.observed_at)));
        }
      }).catch((e) => {
        if (!shell.state.isStale(token)) empty(errPanel.body, "Diagnostics unavailable", e.message);
      });

      function renderLedgerStandalone(ledger) {
        ledgerPanel.body.replaceChildren();
        const pubs = ledger.publication_receipts || [];
        const appendActions = (targetRow, bar) => {
          const copyBox = targetRow.querySelector(".info-row-main > div:last-child") || targetRow;
          copyBox.append(bar);
        };
        const summaryRow = row(
          "Project ledger",
          ledger.task_count + " tasks · " + ledger.open_owed_count + " open owed items · " + pubs.length + " publication receipts",
          ledger.publication_ready ? "PUBLICATION READY" : "PUBLICATION BLOCKED",
          ledger.publication_ready ? "good" : "warn",
          "shield"
        );
        const gateRow = el("div", "control-action-row");
        const gateBtn = el("button", "secondary-button control-btn", "Run publication gate");
        gateBtn.type = "button";
        const gateStatus = el("span", "helper-text");
        gateStatus.setAttribute("role", "status");
        gateBtn.onclick = async () => {
          gateBtn.disabled = true; gateStatus.textContent = "Checking gate…"; error("");
          try {
            await shell.api.post("/control/api/ledger", { action: "gate", target: "control-center" });
            const fresh = await shell.api.get("/control/api/ledger");
            renderLedgerStandalone(fresh);
            showToast(fresh.publication_ready ? "Publication gate passed" : "Publication blocked by open items");
          } catch (err) {
            const fresh = await shell.api.get("/control/api/ledger").catch(() => null);
            if (fresh) renderLedgerStandalone(fresh);
            showToast(err.message);
          } finally { gateBtn.disabled = false; }
        };
        append(gateRow, gateBtn, gateStatus);
        appendActions(summaryRow, gateRow);
        ledgerPanel.body.append(summaryRow);

        for (const task of (ledger.tasks || []).slice(0, 8)) {
          const done = task.status === "completed";
          const taskRow = row(
            task.title || task.task_id,
            (task.workspace || "workspace") + " · " + task.task_id,
            String(task.status || "in_progress").toUpperCase(),
            done ? "good" : "neutral",
            "activity"
          );
          if (!done) {
            const bar = el("div", "control-action-row");
            const completeBtn = el("button", "primary-button control-btn", "Complete & verify");
            completeBtn.type = "button";
            completeBtn.onclick = async () => {
              completeBtn.disabled = true; error("");
              try {
                await shell.api.post("/control/api/ledger", { action: "complete", task_id: task.task_id, target: task.workspace || "workspace" });
                const fresh = await shell.api.get("/control/api/ledger");
                renderLedgerStandalone(fresh);
                showToast("Task completed and verified: " + task.task_id);
              } catch (err) {
                error(err.message);
                showToast("Completion blocked: " + err.message);
              } finally { completeBtn.disabled = false; }
            };
            bar.append(completeBtn);
            appendActions(taskRow, bar);
          }
          ledgerPanel.body.append(taskRow);
        }
        for (const owed of (ledger.owed_items || []).slice(0, 12)) {
          const isOpen = owed.status !== "resolved";
          const owedRow = row(
            owed.area,
            owed.description,
            owed.status.toUpperCase(),
            isOpen ? "warn" : "good",
            "activity"
          );
          if (isOpen && owed.owed_id) {
            const bar = el("div", "control-action-row");
            const resBtn = el("button", "secondary-button control-btn", "Resolve");
            resBtn.type = "button";
            resBtn.onclick = async () => {
              resBtn.disabled = true; error("");
              try {
                await shell.api.post("/control/api/ledger", {
                  action: "resolve",
                  owed_id: owed.owed_id,
                  evidence: { resolved_by: "control-center-ui" }
                });
                const fresh = await shell.api.get("/control/api/ledger");
                renderLedgerStandalone(fresh);
                showToast("Resolved owed item: " + owed.area);
              } catch (err) { error(err.message); }
              finally { resBtn.disabled = false; }
            };
            bar.append(resBtn);
            appendActions(owedRow, bar);
          }
          ledgerPanel.body.append(owedRow);
        }
        for (const pub of pubs.slice(0, 6)) {
          ledgerPanel.body.append(row(
            "Publication · " + (pub.target || "target"),
            (pub.reason || "") + (pub.evidence_sha256 ? " · " + short(pub.evidence_sha256, 16) : ""),
            String(pub.status || "ready").toUpperCase(),
            pub.status === "ready" ? "good" : "warn",
            "shield"
          ));
        }
        ledgerPanel.body.append(el("p", "source-foot", "Observed " + date(ledger.observed_at)));
      }
      shell.api.get("/control/api/ledger").then((ledger) => {
        if (!shell.state.isStale(token)) renderLedgerStandalone(ledger);
      }).catch((ledgerError) => {
        if (!shell.state.isStale(token)) empty(ledgerPanel.body, "Project ledger unavailable", ledgerError.message);
      });
    },
  });
})();
