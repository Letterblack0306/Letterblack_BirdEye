"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, pill, note, empty, fieldLabel, loadText, showToast, error, date, confirmInline } = shell.ui;

  const ISSUE_STATUSES = ["backlog", "todo", "in_progress", "blocked", "resolved", "closed"];
  const ISSUE_PRIORITIES = ["urgent", "high", "medium", "low", "none"];
  const SOLUTION_STATUSES = ["proposed", "verified", "applied", "rejected"];
  const PLAN_STATUSES = ["draft", "active", "completed", "archived"];

  const AUDIT_LEVELS = ["P0", "P1", "P2", "P3"];
  const AUDIT_ORDER = { P0: 0, P1: 1, P2: 2, P3: 3 };
  const ACCEPTANCE_STATUSES = ["unverified", "partial", "verified", "failed", "not_applicable"];
  const ACCEPTANCE_TONE = { verified: "good", partial: "warn", unverified: "neutral", failed: "bad", not_applicable: "neutral" };
  const DISPOSITION_TONE = {
    "revalidate": "warn",
    "partially corrected": "warn",
    "causal testing required": "bad",
    "remediation required": "bad",
    "implementation required": "warn",
    "verification required": "neutral",
  };
  function dispTone(d) {
    const k = String(d || "").trim().toLowerCase();
    return DISPOSITION_TONE[k] || "neutral";
  }
  const STATUS_TONE = {
    backlog: "neutral",
    todo: "neutral",
    in_progress: "warn",
    blocked: "bad",
    resolved: "good",
    closed: "neutral",
    proposed: "warn",
    verified: "good",
    applied: "good",
    rejected: "bad",
    draft: "neutral",
    active: "good",
    completed: "good",
    archived: "neutral",
  };

  function prettyStatus(s) {
    return String(s || "").replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function slugifyHeading(text) {
    return String(text || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 64) || "section";
  }

  function parseHeadings(markdown) {
    const out = [];
    const seen = Object.create(null);
    const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
    let inFence = false;
    for (const line of lines) {
      if (/^```/.test(line.trim())) { inFence = !inFence; continue; }
      if (inFence) continue;
      const m = /^(#{1,6})\s+(.+?)\s*$/.exec(line);
      if (!m) continue;
      const title = m[2].replace(/\s*#+\s*$/, "").trim();
      if (!title) continue;
      const base = slugifyHeading(title);
      const count = seen[base] || 0;
      seen[base] = count + 1;
      out.push({ level: m[1].length, title, anchor: count === 0 ? base : base + "-" + count });
    }
    return out;
  }

  function safeUrl(raw) {
    try {
      const u = new URL(raw, location.origin);
      if (u.protocol === "http:" || u.protocol === "https:") return u.href;
    } catch (_e) {}
    return null;
  }

  // Pure DOM inline Markdown renderer (never uses innerHTML — zero XSS risk).
  function appendInline(target, text) {
    const s = String(text || "");
    const rx = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)\s]+\)|(?<![A-Za-z0-9_])@[a-zA-Z][a-zA-Z0-9._-]{0,48}|(?<![A-Za-z0-9_])#[A-Z]{2,8}-\d+)/g;
    let last = 0;
    let m;
    while ((m = rx.exec(s)) !== null) {
      if (m.index > last) target.append(document.createTextNode(s.slice(last, m.index)));
      const tok = m[0];
      if (tok.startsWith("`") && tok.endsWith("`")) {
        target.append(el("code", "md-code", tok.slice(1, -1)));
      } else if (tok.startsWith("**") && tok.endsWith("**")) {
        const strong = el("strong");
        appendInline(strong, tok.slice(2, -2));
        target.append(strong);
      } else if (tok.startsWith("*") && tok.endsWith("*")) {
        const em = el("em");
        appendInline(em, tok.slice(1, -1));
        target.append(em);
      } else if (tok.startsWith("[")) {
        const lm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(tok);
        const href = lm ? safeUrl(lm[2]) : null;
        if (lm && href) {
          const a = el("a", "md-link", lm[1]);
          a.href = href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          target.append(a);
        } else {
          target.append(document.createTextNode(tok));
        }
      } else if (tok.startsWith("@")) {
        const cls = tok.toLowerCase() === "@linear" ? "md-mention md-mention-linear" : "md-mention";
        target.append(el("span", cls, tok));
      } else if (tok.startsWith("#")) {
        target.append(el("span", "md-issue-ref", tok));
      } else {
        target.append(document.createTextNode(tok));
      }
      last = m.index + tok.length;
    }
    if (last < s.length) target.append(document.createTextNode(s.slice(last)));
  }

  function renderMarkdown(container, markdown) {
    container.replaceChildren();
    const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
    const seen = Object.create(null);
    let i = 0;
    let hasContent = false;
    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }
      hasContent = true;
      // Fenced code block
      if (/^```/.test(line.trim())) {
        const lang = line.trim().slice(3).trim();
        const codeLines = [];
        i++;
        while (i < lines.length && !/^```/.test(lines[i].trim())) { codeLines.push(lines[i]); i++; }
        i++;
        const pre = el("pre", "md-pre");
        if (lang) pre.dataset.lang = lang;
        pre.append(el("code", "", codeLines.join("\n")));
        container.append(pre);
        continue;
      }
      // Horizontal rule
      if (/^(\*{3,}|-{3,}|_{3,})$/.test(line.trim())) {
        container.append(el("hr", "md-hr"));
        i++;
        continue;
      }
      // Heading
      const hm = /^(#{1,4})\s+(.+?)\s*$/.exec(line);
      if (hm) {
        const title = hm[2].replace(/\s*#+\s*$/, "").trim();
        const base = slugifyHeading(title);
        const count = seen[base] || 0;
        seen[base] = count + 1;
        const anchor = count === 0 ? base : base + "-" + count;
        const h = el("h" + Math.min(4, hm[1].length + 1), "md-heading");
        h.dataset.anchor = anchor;
        appendInline(h, title);
        h.append(el("span", "md-anchor-tag", "#" + anchor));
        container.append(h);
        i++;
        continue;
      }
      // Blockquote
      if (/^\s*>/.test(line)) {
        const qLines = [];
        while (i < lines.length && /^\s*>/.test(lines[i])) {
          qLines.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        const bq = el("blockquote", "md-quote");
        qLines.forEach((ql, idx) => {
          if (idx > 0) bq.append(el("br"));
          appendInline(bq, ql);
        });
        container.append(bq);
        continue;
      }
      // Pipe table
      if (line.includes("|") && i + 1 < lines.length && /^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1])) {
        const splitRow = (r) => r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
        const headers = splitRow(line);
        i += 2;
        const table = el("table", "md-table");
        const thead = el("thead");
        const tr = el("tr");
        headers.forEach((h) => { const th = el("th"); appendInline(th, h); tr.append(th); });
        thead.append(tr);
        table.append(thead);
        const tbody = el("tbody");
        while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
          const rtr = el("tr");
          splitRow(lines[i]).forEach((cell) => { const td = el("td"); appendInline(td, cell); rtr.append(td); });
          tbody.append(rtr);
          i++;
        }
        table.append(tbody);
        const wrap = el("div", "md-table-wrap");
        wrap.append(table);
        container.append(wrap);
        continue;
      }
      // Unordered / task list
      if (/^\s*[-*]\s+/.test(line)) {
        const ul = el("ul", "md-list");
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
          const rawItem = lines[i].replace(/^\s*[-*]\s+/, "");
          const tm = /^\[([ xX])\]\s+(.*)$/.exec(rawItem);
          const li = el("li", tm ? "md-task-item" : "");
          if (tm) {
            const box = el("span", "md-checkbox" + (tm[1].toLowerCase() === "x" ? " checked" : ""), tm[1].toLowerCase() === "x" ? "✓" : "");
            li.append(box);
            const span = el("span", tm[1].toLowerCase() === "x" ? "md-task-done" : "");
            appendInline(span, tm[2]);
            li.append(span);
          } else {
            appendInline(li, rawItem);
          }
          ul.append(li);
          i++;
        }
        container.append(ul);
        continue;
      }
      // Ordered list
      if (/^\s*\d+\.\s+/.test(line)) {
        const ol = el("ol", "md-list md-ol");
        while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
          const li = el("li");
          appendInline(li, lines[i].replace(/^\s*\d+\.\s+/, ""));
          ol.append(li);
          i++;
        }
        container.append(ol);
        continue;
      }
      // Paragraph
      const pLines = [];
      while (i < lines.length && lines[i].trim() && !/^(```|#{1,4}\s|\s*>|\s*[-*]\s+|\s*\d+\.\s+|\*{3,}$|-{3,}$|_{3,}$)/.test(lines[i])) {
        pLines.push(lines[i]);
        i++;
      }
      const p = el("p", "md-p");
      pLines.forEach((pl, idx) => {
        if (idx > 0) p.append(el("br"));
        appendInline(p, pl);
      });
      container.append(p);
    }
    if (!hasContent) {
      container.append(el("p", "helper-text", "Nothing written yet. Switch to Write or Split mode to author this plan."));
    }
  }

  function insertAtCursor(textarea, before, after, placeholder) {
    const start = textarea.selectionStart || 0;
    const end = textarea.selectionEnd || 0;
    const val = textarea.value;
    const sel = val.slice(start, end) || placeholder || "";
    textarea.value = val.slice(0, start) + before + sel + (after || "") + val.slice(end);
    textarea.focus();
    const pos = start + before.length + sel.length;
    textarea.setSelectionRange(pos, pos);
    textarea.dispatchEvent(new Event("input", { bubbles: true }));
  }

  function downloadMarkdown(filename, text) {
    const blob = new Blob([text], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function getActiveAuthor() {
    const chip = document.getElementById("account-label");
    const txt = chip ? chip.textContent.trim() : "";
    if (!txt) return "owner";
    return txt.replace(/\s*\([^)]*\)\s*$/, "").trim() || "owner";
  }

  shell.registerModule({
    id: "plans",
    name: "Plans & Issues",
    eyebrow: "LOCAL WORKSPACE PLANNER",
    subtitle: "Author Markdown plans inside BirdEye while users and agents mark issues, verified solutions, and threaded comments.",
    desc: "Markdown plans, issues & solutions",
    glyph: "file",
    group: "core",
    order: 25,
    render(ctx) {
      const { host, token } = ctx;
      let plansList = [];
      let activePlanId = null;
      let activePlan = null;
      let editorMode = "split";
      let activeTab = "issues";
      let issueStatusFilter = "all";
      let issuePriorityFilter = "all";
      let auditLevelFilter = "all";
      let issueSearch = "";
      let expandedIssues = new Set();
      let linearConnected = false;

      const shellWrap = el("div", "plans-shell");
      const sidebar = el("aside", "plans-sidebar");
      const mainPane = el("div", "plans-main");
      append(shellWrap, sidebar, mainPane);
      host.append(shellWrap);

      // Sidebar header + new plan form
      const sideHead = el("div", "plans-sidebar-head");
      const sideTitle = el("strong", "", "Plans");
      const linearBadge = el("span", "pill neutral", "Local only");
      const newBtn = el("button", "primary-button", "+ New plan");
      newBtn.type = "button";
      append(sideHead, sideTitle, newBtn);

      const searchIn = el("input", "field plans-search");
      searchIn.type = "search";
      searchIn.placeholder = "Filter plans…";
      searchIn.setAttribute("aria-label", "Filter plans");

      const createForm = el("form", "plans-create-form");
      createForm.hidden = true;
      const newTitle = el("input", "field");
      newTitle.required = true;
      newTitle.placeholder = "Plan title (e.g. v2 Local Indexing)";
      const newWs = el("select", "field");
      newWs.add(new Option("All / general", ""));
      const model = shell.state.model();
      if (model && model.roots && Array.isArray(model.roots.roots)) {
        for (const r of model.roots.roots) {
          newWs.add(new Option(r.id + " (" + (r.class || "root") + ")", r.id));
        }
      }
      const createActions = el("div", "form-actions");
      const createGo = el("button", "primary-button", "Create");
      createGo.type = "submit";
      const createCancel = el("button", "secondary-button", "Cancel");
      createCancel.type = "button";
      createCancel.onclick = () => { createForm.hidden = true; newTitle.value = ""; };
      append(createActions, createGo, createCancel);
      append(createForm, fieldLabel("Title", newTitle), fieldLabel("Workspace (optional)", newWs), createActions);

      const listHost = el("div", "plans-list");
      append(sidebar, sideHead, linearBadge, searchIn, createForm, listHost);

      newBtn.onclick = () => {
        createForm.hidden = !createForm.hidden;
        if (!createForm.hidden) newTitle.focus();
      };

      createForm.onsubmit = async (ev) => {
        ev.preventDefault();
        createGo.disabled = true;
        error("");
        try {
          const starter = "## Goal\nDescribe what this plan delivers.\n\n## Milestones\n- [ ] Define requirements\n- [ ] Verify changes with evidence\n\n## Open Questions\nMention `@agent` or `@linear` in issues or comments below.\n";
          const res = await shell.api.post("/control/api/plans", {
            action: "create_plan",
            title: newTitle.value.trim(),
            workspace: newWs.value,
            markdown: starter,
            status: "active",
            owner: getActiveAuthor(),
          });
          createForm.hidden = true;
          newTitle.value = "";
          activePlan = res.plan;
          activePlanId = res.plan.id;
          showToast("Created plan: " + res.plan.title);
          await loadList();
          renderActivePlan();
        } catch (e) {
          error(e.message);
        } finally {
          createGo.disabled = false;
        }
      };

      searchIn.oninput = () => renderPlanList();

      function renderPlanList() {
        listHost.replaceChildren();
        const q = searchIn.value.trim().toLowerCase();
        const items = plansList.filter((p) => !q || (p.title + " " + (p.workspace || "") + " " + (p.labels || []).join(" ")).toLowerCase().includes(q));
        if (!items.length) {
          listHost.append(el("p", "helper-text", plansList.length ? "No matching plans." : "No plans yet. Click + New plan to start."));
          return;
        }
        for (const p of items) {
          const btn = el("button", "plan-list-item" + (p.id === activePlanId ? " active" : ""));
          btn.type = "button";
          const top = el("div", "plan-list-top");
          top.append(el("strong", "", p.title));
          if (p.counts && p.counts.audit_counts && (p.counts.audit_counts.P0 + p.counts.audit_counts.P1 + p.counts.audit_counts.P2 + p.counts.audit_counts.P3) > 0) {
            const ac = p.counts.audit_counts;
            top.append(el("span", "plan-open-badge", (ac.P0 ? ac.P0 + " P0 · " : "") + p.counts.open + " open"));
          } else if (p.counts && p.counts.open > 0) {
            top.append(el("span", "plan-open-badge", p.counts.open + " open"));
          }
          const meta = el("div", "plan-list-meta");
          meta.append(
            el("span", "", prettyStatus(p.status)),
            el("span", "", (p.counts ? p.counts.issues : 0) + " issues"),
            el("span", "", (p.counts ? p.counts.solutions : 0) + " solutions")
          );
          append(btn, top, meta);
          btn.onclick = () => openPlan(p.id);
          listHost.append(btn);
        }
      }

      function renderEmptyMain() {
        mainPane.replaceChildren();
        const card = panel(
          "Markdown Plans & Issue Tracker",
          "Built right into BirdEye's local ecosystem — no external Linear account required. Create a plan to write in Markdown and let users or agents mark issues, verified solutions, and comments underneath.",
          "LOCAL-FIRST"
        );
        const startBtn = el("button", "primary-button", "Create your first plan");
        startBtn.type = "button";
        startBtn.onclick = () => { createForm.hidden = false; newTitle.focus(); };
        card.body.append(startBtn);
        mainPane.append(card.outer);
      }

      function renderActivePlan() {
        if (!activePlan) { renderEmptyMain(); return; }
        const plan = activePlan;
        mainPane.replaceChildren();

        const issuesAll = Array.isArray(plan.issues) ? plan.issues : [];
        const ac = (plan.counts && plan.counts.audit_counts) || issuesAll.reduce((acc, i) => {
          const k = String(i.audit_level || "").toUpperCase();
          if (k in acc) acc[k]++;
          return acc;
        }, { P0: 0, P1: 0, P2: 0, P3: 0 });
        const hasAudit = (ac.P0 + ac.P1 + ac.P2 + ac.P3) > 0;
        if (!hasAudit && activeTab !== "markdown" && activeTab !== "issues" && activeTab !== "ownership" && activeTab !== "acceptance") {
          activeTab = "markdown";
        }
        const accCounts = (plan.counts && plan.counts.acceptance_counts) || issuesAll.reduce((acc, i) => {
          const k = String(i.acceptance_status || "unverified").toLowerCase();
          if (k in acc) acc[k]++;
          return acc;
        }, { verified: 0, partial: 0, unverified: 0, failed: 0, not_applicable: 0 });

        // Top Overview Card — BirdEye Architecture & Implementation
        const overview = el("section", "surface fade-in plans-arch-header");
        const ovTop = el("div", "plans-arch-top");
        const ovTitleBox = el("div", "plans-arch-titlebox");
        ovTitleBox.append(
          el("span", "plans-arch-eyebrow", "BIRDEYE — ARCHITECTURE & IMPLEMENTATION"),
          el("h2", "plans-arch-title", plan.title),
          el("p", "helper-text", "Destination: " + plan.id + " · rev " + plan.revision + " · " + issuesAll.length + " tracked · updated " + date(plan.updated_at))
        );
        const ovActions = el("div", "plans-head-actions");
        const ovExport = el("button", "secondary-button", "Export .md");
        ovExport.type = "button";
        ovExport.onclick = async () => {
          try {
            const res = await shell.api.post("/control/api/plans", { action: "export_plan", id: plan.id });
            downloadMarkdown(res.filename || (plan.id + ".md"), res.markdown || "");
            showToast("Exported " + (res.filename || "plan.md"));
          } catch (e) { error(e.message); }
        };
        const ovMarkBtn = el("button", "primary-button", "+ Mark issue");
        ovMarkBtn.type = "button";
        append(ovActions, pill(prettyStatus(plan.status), STATUS_TONE[plan.status] || "neutral"), ovExport, ovMarkBtn);
        append(ovTop, ovTitleBox, ovActions);

        // Live P0-P3 KPI Strip
        const kpiGrid = el("div", "plans-kpi-grid");
        const kpiDesc = {
          P0: "Runtime & safety blockers",
          P1: "Portability & isolation",
          P2: "Coupling & hygiene",
          P3: "Release & acceptance",
        };
        AUDIT_LEVELS.forEach((lvl) => {
          const btn = el("button", "plans-kpi-card level-" + lvl.toLowerCase() + (auditLevelFilter === lvl && activeTab === "issues" ? " active" : ""));
          btn.type = "button";
          btn.onclick = () => {
            if (activeTab === "issues" && auditLevelFilter === lvl) {
              auditLevelFilter = "all";
            } else {
              auditLevelFilter = lvl;
              activeTab = "issues";
            }
            renderActivePlan();
          };
          append(
            btn,
            el("span", "plans-kpi-lvl", lvl),
            el("strong", "plans-kpi-num", String(ac[lvl] || 0)),
            el("span", "plans-kpi-sub", kpiDesc[lvl])
          );
          kpiGrid.append(btn);
        });

        // View tabs
        const navBar = el("div", "plans-view-tabs");
        const viewDefs = [
          ["issues", "Issues (" + issuesAll.length + ")"],
          ["ownership", "Ownership (" + ((plan.counts && plan.counts.assigned_count) || 0) + ")"],
          ["acceptance", "Acceptance (" + (accCounts.verified || 0) + "/" + issuesAll.length + ")"],
          ["markdown", "Plan Markdown"],
        ];
        viewDefs.forEach(([id, label]) => {
          const tb = el("button", "plans-view-tab" + (activeTab === id ? " active" : ""), label);
          tb.type = "button";
          tb.onclick = () => { activeTab = id; renderActivePlan(); };
          navBar.append(tb);
        });

        append(overview, ovTop, kpiGrid, navBar);
        mainPane.append(overview);

        // Shared tab content container
        const tabHost = el("div", "plans-tab-host");
        mainPane.append(tabHost);

        const jumpToIssue = (issueId) => {
          activeTab = "issues";
          auditLevelFilter = "all";
          issueStatusFilter = "all";
          issuePriorityFilter = "all";
          issueSearch = "";
          expandedIssues.add(issueId);
          renderActivePlan();
        };

        // 1. ISSUES TAB (Findings -> Phases -> Disposition -> Owner -> Solutions -> Source -> Receipts)
        const buildIssuesView = (autoOpenForm) => {
          const issuesCard = panel(
            "Reconciled findings & issues",
            "Explicit links between audit findings, plan phases (A–K), responsible agents, proposed solutions, source changes, and acceptance receipts.",
            (plan.counts ? plan.counts.open : 0) + " OPEN · " + (plan.counts ? plan.counts.solutions : 0) + " SOLUTIONS"
          );

          const filterBar = el("div", "plans-filter-bar");
          const lvlTabs = el("div", "plans-status-tabs");
          ["all", ...AUDIT_LEVELS].forEach((lvl) => {
            const cnt = lvl === "all" ? issuesAll.length : (ac[lvl] || 0);
            const b = el("button", "plans-tab-btn" + (auditLevelFilter === lvl ? " active" : ""), (lvl === "all" ? "All" : lvl) + " (" + cnt + ")");
            b.type = "button";
            b.onclick = () => { auditLevelFilter = lvl; renderActivePlan(); };
            lvlTabs.append(b);
          });

          const statusSelFilter = el("select", "field plans-meta-select");
          statusSelFilter.add(new Option("All statuses", "all"));
          ISSUE_STATUSES.forEach((s) => statusSelFilter.add(new Option(prettyStatus(s), s)));
          statusSelFilter.value = issueStatusFilter;
          statusSelFilter.onchange = () => { issueStatusFilter = statusSelFilter.value; renderIssues(); };

          const prioSel = el("select", "field plans-meta-select");
          prioSel.add(new Option("All priorities", "all"));
          ISSUE_PRIORITIES.forEach((p) => prioSel.add(new Option(prettyStatus(p), p)));
          prioSel.value = issuePriorityFilter;
          prioSel.onchange = () => { issuePriorityFilter = prioSel.value; renderIssues(); };

          const issSearch = el("input", "field plans-issue-search");
          issSearch.type = "search";
          issSearch.placeholder = "Search keys, disposition, phase, agent, receipt…";
          issSearch.value = issueSearch;
          issSearch.oninput = () => { issueSearch = issSearch.value; renderIssues(); };

          const toggleNewIssue = el("button", "secondary-button", "+ New issue");
          toggleNewIssue.type = "button";
          append(filterBar, lvlTabs, statusSelFilter, prioSel, issSearch, toggleNewIssue);

          // New issue form
          const newIssueForm = el("form", "config-form plans-issue-form");
          newIssueForm.hidden = !autoOpenForm;
          const iTitle = el("input", "field"); iTitle.required = true; iTitle.placeholder = "Issue or audit finding title";
          const iDesc = el("textarea", "field"); iDesc.rows = 3; iDesc.placeholder = "Evidence, scope, and corrections in Markdown (supports @agent, @linear)";
          const iSection = el("select", "field");
          iSection.add(new Option("General (entire plan)", ""));
          parseHeadings(plan.markdown || "").forEach((h) => iSection.add(new Option("#" + h.anchor + " — " + h.title, h.anchor)));
          const iAudit = el("select", "field");
          iAudit.add(new Option("None (task)", ""));
          AUDIT_LEVELS.forEach((l) => iAudit.add(new Option(l, l)));
          const iPhases = el("input", "field"); iPhases.placeholder = "e.g. A, B, F";
          const iDisp = el("input", "field"); iDisp.placeholder = "e.g. Revalidate, Causal testing required";
          const iStatus = el("select", "field"); ISSUE_STATUSES.forEach((s) => iStatus.add(new Option(prettyStatus(s), s))); iStatus.value = "todo";
          const iPrio = el("select", "field"); ISSUE_PRIORITIES.forEach((p) => iPrio.add(new Option(prettyStatus(p), p))); iPrio.value = "medium";
          const iAccept = el("select", "field"); ACCEPTANCE_STATUSES.forEach((a) => iAccept.add(new Option(prettyStatus(a), a))); iAccept.value = "unverified";
          const iRole = el("select", "field"); iRole.add(new Option("User", "user")); iRole.add(new Option("Agent", "agent"));
          const iAssignee = el("input", "field"); iAssignee.placeholder = "e.g. @birdeye-core";
          const iReceipt = el("input", "field"); iReceipt.placeholder = "exec_... (optional)";
          const iTask = el("input", "field"); iTask.placeholder = "job-... (optional)";
          const iLinear = el("input", "field"); iLinear.placeholder = linearConnected ? "Linear ref (e.g. LB-12)" : "Optional @linear ref";
          const iSources = el("input", "field"); iSources.placeholder = "Comma-separated paths (e.g. source/control/plans_store.py)";
          const iActions = el("div", "form-actions");
          const iSubmit = el("button", "primary-button", "Create issue"); iSubmit.type = "submit";
          const iCancel = el("button", "secondary-button", "Cancel"); iCancel.type = "button";
          iCancel.onclick = () => { newIssueForm.hidden = true; };
          append(iActions, iSubmit, iCancel);
          const iGrid = el("div", "plans-form-grid");
          append(iGrid,
            fieldLabel("Audit level", iAudit),
            fieldLabel("Plan phases", iPhases),
            fieldLabel("Disposition", iDisp),
            fieldLabel("Acceptance", iAccept),
            fieldLabel("Section", iSection),
            fieldLabel("Status", iStatus),
            fieldLabel("Priority", iPrio),
            fieldLabel("Marked by", iRole),
            fieldLabel("Responsible agent", iAssignee),
            fieldLabel("Acceptance receipt ID", iReceipt),
            fieldLabel("Linked task ID", iTask),
            fieldLabel("@linear ref (optional)", iLinear)
          );
          append(newIssueForm, fieldLabel("Title", iTitle), fieldLabel("Details (Markdown)", iDesc), iGrid, fieldLabel("Source changes (paths / commits)", iSources), iActions);
          toggleNewIssue.onclick = () => {
            newIssueForm.hidden = !newIssueForm.hidden;
            if (!newIssueForm.hidden) iTitle.focus();
          };
          newIssueForm.onsubmit = async (ev) => {
            ev.preventDefault();
            iSubmit.disabled = true;
            error("");
            try {
              const res = await shell.api.post("/control/api/plans", {
                action: "create_issue",
                plan_id: plan.id,
                title: iTitle.value.trim(),
                description_md: iDesc.value,
                section_anchor: iSection.value,
                audit_level: iAudit.value,
                plan_phases: iPhases.value,
                disposition: iDisp.value.trim(),
                acceptance_status: iAccept.value,
                status: iStatus.value,
                priority: iPrio.value,
                author_role: iRole.value,
                author: iRole.value === "agent" ? "agent" : getActiveAuthor(),
                assignee: iAssignee.value.trim(),
                linked_receipt_id: iReceipt.value.trim(),
                linked_task_id: iTask.value.trim(),
                linear_ref: iLinear.value.trim(),
                source_changes: iSources.value,
              });
              activePlan = res.plan;
              const created = activePlan.issues[activePlan.issues.length - 1];
              if (created) expandedIssues.add(created.id);
              showToast("Marked " + (created ? created.issue_key : "issue"));
              await loadList();
              renderActivePlan();
            } catch (e) { error(e.message); }
            finally { iSubmit.disabled = false; }
          };

          const issuesHost = el("div", "plans-issues-list");
          append(issuesCard.body, filterBar, newIssueForm, issuesHost);
          tabHost.append(issuesCard.outer);

          function renderIssues() {
            issuesHost.replaceChildren();
            const q = issueSearch.trim().toLowerCase();
            const filtered = issuesAll.filter((i) => {
              if (auditLevelFilter !== "all" && (i.audit_level || "") !== auditLevelFilter) return false;
              if (issueStatusFilter !== "all" && i.status !== issueStatusFilter) return false;
              if (issuePriorityFilter !== "all" && i.priority !== issuePriorityFilter) return false;
              if (q) {
                const hay = [
                  i.issue_key, i.title, i.description_md, i.section_anchor, i.assignee,
                  i.linear_ref, i.author, i.audit_level, i.disposition, i.acceptance_status,
                  (i.plan_phases || []).join(" "), (i.source_changes || []).join(" "), i.linked_receipt_id,
                ].join(" ").toLowerCase();
                if (!hay.includes(q)) return false;
              }
              return true;
            }).slice().sort((a, b) => {
              const oa = a.audit_level in AUDIT_ORDER ? AUDIT_ORDER[a.audit_level] : 9;
              const ob = b.audit_level in AUDIT_ORDER ? AUDIT_ORDER[b.audit_level] : 9;
              if (oa !== ob) return oa - ob;
              return (a.issue_num || 0) - (b.issue_num || 0);
            });

            if (!filtered.length) {
              issuesHost.append(note(issuesAll.length ? "No findings match the current filter." : "No issues marked on this plan yet. Click + Mark issue to add one."));
              return;
            }

            for (const iss of filtered) {
              const isOpen = expandedIssues.has(iss.id);
              const lvlCls = iss.audit_level ? " level-" + iss.audit_level.toLowerCase() : "";
              const card = el("div", "plans-issue-card" + lvlCls + (isOpen ? " expanded" : ""));
              const rowHead = el("div", "plans-issue-head");
              const expandBtn = el("button", "plans-issue-toggle");
              expandBtn.type = "button";
              expandBtn.setAttribute("aria-expanded", String(isOpen));
              if (iss.audit_level) {
                expandBtn.append(el("span", "plans-audit-badge level-" + iss.audit_level.toLowerCase(), iss.audit_level));
              }
              append(
                expandBtn,
                el("span", "plans-issue-key", iss.issue_key),
                el("strong", "plans-issue-title", iss.title)
              );
              if (iss.disposition) {
                expandBtn.append(pill(iss.disposition, dispTone(iss.disposition)));
              } else {
                expandBtn.append(pill(prettyStatus(iss.status), STATUS_TONE[iss.status] || "neutral"));
              }
              expandBtn.append(pill(prettyStatus(iss.acceptance_status || "unverified"), ACCEPTANCE_TONE[iss.acceptance_status || "unverified"] || "neutral"));

              const metaLine = el("div", "plans-issue-submeta");
              if (iss.plan_phases && iss.plan_phases.length) {
                metaLine.append(el("span", "plans-phase-chip", "Phase " + iss.plan_phases.join(", ")));
              }
              if (iss.assignee) metaLine.append(el("span", "plans-owner-chip", iss.assignee));
              if (iss.section_anchor) metaLine.append(el("span", "md-issue-ref", "#" + iss.section_anchor));
              if (iss.linked_receipt_id) metaLine.append(el("span", "plans-receipt-chip", iss.linked_receipt_id));
              if (iss.source_changes && iss.source_changes.length) {
                metaLine.append(el("span", "", iss.source_changes.length + " source refs"));
              }
              if (iss.linear_ref) metaLine.append(el("span", "md-mention md-mention-linear", "@linear:" + iss.linear_ref));
              metaLine.append(
                el("span", "", (iss.solutions || []).length + " solutions"),
                el("span", "", (iss.comments || []).length + " comments")
              );
              append(rowHead, expandBtn, metaLine);

              const detail = el("div", "plans-issue-detail");
              detail.hidden = !isOpen;
              expandBtn.onclick = () => {
                const nowOpen = detail.hidden;
                detail.hidden = !nowOpen;
                card.classList.toggle("expanded", nowOpen);
                expandBtn.setAttribute("aria-expanded", String(nowOpen));
                if (nowOpen) expandedIssues.add(iss.id); else expandedIssues.delete(iss.id);
              };

              // Relationship edit form (Status, Priority, Audit Level, Acceptance, Disposition, Phases, Owner, Receipt, Sources)
              const relForm = el("form", "plans-rel-form");
              const eStatus = el("select", "field plans-meta-select");
              ISSUE_STATUSES.forEach((s) => eStatus.add(new Option(prettyStatus(s), s)));
              eStatus.value = iss.status;
              const ePrio = el("select", "field plans-meta-select");
              ISSUE_PRIORITIES.forEach((p) => ePrio.add(new Option(prettyStatus(p), p)));
              ePrio.value = iss.priority;
              const eAudit = el("select", "field plans-meta-select");
              eAudit.add(new Option("None", ""));
              AUDIT_LEVELS.forEach((l) => eAudit.add(new Option(l, l)));
              eAudit.value = iss.audit_level || "";
              const eAccept = el("select", "field plans-meta-select");
              ACCEPTANCE_STATUSES.forEach((a) => eAccept.add(new Option(prettyStatus(a), a)));
              eAccept.value = iss.acceptance_status || "unverified";
              const eDisp = el("input", "field"); eDisp.value = iss.disposition || ""; eDisp.placeholder = "e.g. Revalidate";
              const ePhases = el("input", "field"); ePhases.value = (iss.plan_phases || []).join(", "); ePhases.placeholder = "A, B";
              const eOwner = el("input", "field"); eOwner.value = iss.assignee || ""; eOwner.placeholder = "@birdeye-core";
              const eReceipt = el("input", "field"); eReceipt.value = iss.linked_receipt_id || ""; eReceipt.placeholder = "exec_...";
              const eSources = el("input", "field"); eSources.value = (iss.source_changes || []).join(", "); eSources.placeholder = "file paths or commit SHAs";

              const relGrid = el("div", "plans-form-grid");
              append(relGrid,
                fieldLabel("Audit level", eAudit),
                fieldLabel("Acceptance", eAccept),
                fieldLabel("Status", eStatus),
                fieldLabel("Priority", ePrio),
                fieldLabel("Disposition", eDisp),
                fieldLabel("Plan phases", ePhases),
                fieldLabel("Responsible agent", eOwner),
                fieldLabel("Receipt ID", eReceipt)
              );
              const relBar = el("div", "plans-issue-controls");
              const saveRel = el("button", "primary-button", "Save relationships");
              saveRel.type = "submit";
              const delIss = el("button", "secondary-button", "Delete issue");
              delIss.type = "button";
              delIss.onclick = () => {
                const doDel = async () => {
                  try {
                    const res = await shell.api.post("/control/api/plans", { action: "delete_issue", id: iss.id });
                    activePlan = res.plan;
                    expandedIssues.delete(iss.id);
                    showToast("Removed " + iss.issue_key);
                    await loadList();
                    renderActivePlan();
                  } catch (e) { error(e.message); }
                };
                if (confirmInline) confirmInline(delIss, "Confirm delete", doDel); else doDel();
              };
              append(relBar, saveRel, delIss);
              append(relForm, relGrid, fieldLabel("Source changes (comma-separated paths / commits)", eSources), relBar);
              relForm.onsubmit = async (ev) => {
                ev.preventDefault();
                saveRel.disabled = true;
                try {
                  const res = await shell.api.post("/control/api/plans", {
                    action: "update_issue",
                    id: iss.id,
                    status: eStatus.value,
                    priority: ePrio.value,
                    audit_level: eAudit.value,
                    acceptance_status: eAccept.value,
                    disposition: eDisp.value.trim(),
                    plan_phases: ePhases.value,
                    assignee: eOwner.value.trim(),
                    linked_receipt_id: eReceipt.value.trim(),
                    source_changes: eSources.value,
                  });
                  activePlan = res.plan;
                  showToast("Updated " + iss.issue_key);
                  await loadList();
                  renderActivePlan();
                } catch (e) { error(e.message); }
                finally { saveRel.disabled = false; }
              };
              detail.append(relForm);

              if (iss.source_changes && iss.source_changes.length) {
                const srcWrap = el("div", "plans-source-chips");
                srcWrap.append(el("span", "helper-text", "Source refs:"));
                iss.source_changes.forEach((sc) => srcWrap.append(el("span", "md-code", sc)));
                detail.append(srcWrap);
              }
              if (iss.description_md) {
                const descBox = el("div", "plans-md-preview plans-issue-desc");
                renderMarkdown(descBox, iss.description_md);
                detail.append(descBox);
              }

              // Solutions subsection
              const solBox = el("div", "plans-subsection");
              solBox.append(el("h4", "", "Proposed & verified solutions (" + (iss.solutions || []).length + ")"));
              for (const sol of iss.solutions || []) {
                const sc = el("div", "plans-solution-card");
                const sh = el("div", "plans-solution-head");
                const sStatus = el("select", "field plans-meta-select");
                SOLUTION_STATUSES.forEach((st) => sStatus.add(new Option(prettyStatus(st), st)));
                sStatus.value = sol.status;
                sStatus.onchange = async () => {
                  try {
                    const res = await shell.api.post("/control/api/plans", { action: "update_solution", id: sol.id, status: sStatus.value });
                    activePlan = res.plan;
                    showToast("Solution → " + prettyStatus(sStatus.value));
                    renderActivePlan();
                  } catch (e) { error(e.message); }
                };
                const sDel = el("button", "secondary-button", "Remove");
                sDel.type = "button";
                sDel.onclick = () => {
                  const doDel = async () => {
                    try {
                      const res = await shell.api.post("/control/api/plans", { action: "delete_solution", id: sol.id });
                      activePlan = res.plan;
                      await loadList();
                      renderActivePlan();
                    } catch (e) { error(e.message); }
                  };
                  if (confirmInline) confirmInline(sDel, "Confirm", doDel); else doDel();
                };
                append(
                  sh,
                  pill(prettyStatus(sol.status), STATUS_TONE[sol.status] || "neutral"),
                  el("strong", "", sol.summary),
                  el("span", "plans-role-badge role-" + sol.author_role, sol.author_role.toUpperCase()),
                  sStatus,
                  sDel
                );
                sc.append(sh);
                if (sol.evidence_ref) sc.append(el("p", "helper-text mono", "Evidence: " + sol.evidence_ref));
                if (sol.markdown) {
                  const smd = el("div", "plans-md-preview plans-comment-body");
                  renderMarkdown(smd, sol.markdown);
                  sc.append(smd);
                }
                solBox.append(sc);
              }
              const addSolForm = el("form", "plans-inline-form");
              const sSum = el("input", "field"); sSum.required = true; sSum.placeholder = "Propose or record a solution summary…";
              const sMd = el("textarea", "field"); sMd.rows = 2; sMd.placeholder = "Solution steps / diff summary (Markdown)";
              const sEv = el("input", "field"); sEv.placeholder = "Evidence ref (receipt ID, commit SHA, or file path)";
              const sSt = el("select", "field plans-meta-select"); SOLUTION_STATUSES.forEach((st) => sSt.add(new Option(prettyStatus(st), st))); sSt.value = "proposed";
              const sRole = el("select", "field plans-meta-select"); sRole.add(new Option("Agent", "agent")); sRole.add(new Option("User", "user"));
              const sBtn = el("button", "secondary-button", "Add solution"); sBtn.type = "submit";
              const sRow = el("div", "plans-inline-row");
              append(sRow, sSt, sRole, sEv, sBtn);
              append(addSolForm, sSum, sMd, sRow);
              addSolForm.onsubmit = async (ev) => {
                ev.preventDefault();
                sBtn.disabled = true;
                try {
                  const res = await shell.api.post("/control/api/plans", {
                    action: "create_solution",
                    issue_id: iss.id,
                    summary: sSum.value.trim(),
                    markdown: sMd.value,
                    evidence_ref: sEv.value.trim(),
                    status: sSt.value,
                    author_role: sRole.value,
                    author: sRole.value === "agent" ? "agent" : getActiveAuthor(),
                  });
                  activePlan = res.plan;
                  showToast("Solution recorded on " + iss.issue_key);
                  await loadList();
                  renderActivePlan();
                } catch (e) { error(e.message); }
                finally { sBtn.disabled = false; }
              };
              solBox.append(addSolForm);
              detail.append(solBox);

              // Comments subsection
              const cmtBox = el("div", "plans-subsection");
              cmtBox.append(el("h4", "", "Comments (" + (iss.comments || []).length + ")"));
              renderCommentsList(cmtBox, iss.comments || []);
              cmtBox.append(buildCommentForm(plan.id, iss.id, "Comment on " + iss.issue_key + " (supports @agent, @linear, Markdown)…"));
              detail.append(cmtBox);

              append(card, rowHead, detail);
              issuesHost.append(card);
            }
          }
          renderIssues();
        };

        // 2. OWNERSHIP TAB (Grouped by responsible agent / owner)
        const buildOwnershipView = () => {
          const ownCard = panel(
            "Ownership & agent responsibility",
            "Shows which agent or owner is responsible for each reconciled finding, linked plan phases, and source files.",
            ((plan.counts && plan.counts.assigned_count) || 0) + " / " + issuesAll.length + " ASSIGNED"
          );
          const groups = new Map();
          issuesAll.forEach((iss) => {
            const owner = (iss.assignee || "").trim() || "Unassigned";
            if (!groups.has(owner)) groups.set(owner, []);
            groups.get(owner).push(iss);
          });
          const grid = el("div", "plans-owner-grid");
          const sortedOwners = Array.from(groups.entries()).sort((a, b) => {
            if (a[0] === "Unassigned") return 1;
            if (b[0] === "Unassigned") return -1;
            return b[1].length - a[1].length;
          });
          if (!sortedOwners.length) {
            ownCard.body.append(note("No findings recorded yet."));
          }
          sortedOwners.forEach(([owner, list]) => {
            const box = el("div", "plans-owner-card");
            const head = el("div", "plans-owner-head");
            const verifiedCnt = list.filter((i) => i.acceptance_status === "verified").length;
            append(
              head,
              el("strong", "plans-owner-name", owner),
              pill(list.length + " items · " + verifiedCnt + " verified", verifiedCnt === list.length && list.length > 0 ? "good" : "neutral")
            );
            const phasesSet = new Set();
            list.forEach((i) => (i.plan_phases || []).forEach((ph) => phasesSet.add(ph)));
            if (phasesSet.size) {
              box.append(head, el("div", "helper-text", "Phases: " + Array.from(phasesSet).sort().join(", ")));
            } else {
              box.append(head);
            }
            const ul = el("div", "plans-owner-list");
            list.slice().sort((a, b) => {
              const oa = a.audit_level in AUDIT_ORDER ? AUDIT_ORDER[a.audit_level] : 9;
              const ob = b.audit_level in AUDIT_ORDER ? AUDIT_ORDER[b.audit_level] : 9;
              return oa - ob || (a.issue_num || 0) - (b.issue_num || 0);
            }).forEach((iss) => {
              const row = el("button", "plans-owner-row");
              row.type = "button";
              row.onclick = () => jumpToIssue(iss.id);
              if (iss.audit_level) row.append(el("span", "plans-audit-badge level-" + iss.audit_level.toLowerCase(), iss.audit_level));
              append(
                row,
                el("span", "plans-issue-key", iss.issue_key),
                el("span", "plans-owner-item-title", iss.title),
                pill(iss.disposition || prettyStatus(iss.status), dispTone(iss.disposition))
              );
              ul.append(row);
            });
            box.append(ul);
            grid.append(box);
          });
          ownCard.body.append(grid);
          tabHost.append(ownCard.outer);
        };

        // 3. ACCEPTANCE TAB (Receipts, Solutions Evidence & Verification Matrix)
        const buildAcceptanceView = () => {
          const accCard = panel(
            "Acceptance & evidence matrix",
            "No finding counts as complete without runtime acceptance receipts tied to its exact scope. Historical failures remain visible alongside fresh revalidations.",
            (accCounts.verified || 0) + " VERIFIED · " + ((plan.counts && plan.counts.receipted_count) || 0) + " WITH RECEIPT"
          );
          const summaryBar = el("div", "plans-acc-summary");
          [
            ["Verified", accCounts.verified || 0, "good"],
            ["Partial", accCounts.partial || 0, "warn"],
            ["Unverified", accCounts.unverified || 0, "neutral"],
            ["Failed", accCounts.failed || 0, "bad"],
            ["Receipts linked", (plan.counts && plan.counts.receipted_count) || 0, "neutral"],
          ].forEach(([lbl, val, tone]) => {
            const c = el("div", "plans-acc-stat");
            append(c, el("span", "helper-text", lbl), pill(String(val), tone));
            summaryBar.append(c);
          });

          const tableWrap = el("div", "md-table-wrap");
          const table = el("table", "md-table plans-acc-table");
          const thead = el("thead");
          const htr = el("tr");
          ["Level", "Key & finding", "Phases", "Disposition", "Acceptance", "Receipt / evidence", "Solutions"].forEach((h) => htr.append(el("th", "", h)));
          thead.append(htr);
          const tbody = el("tbody");
          issuesAll.slice().sort((a, b) => {
            const oa = a.audit_level in AUDIT_ORDER ? AUDIT_ORDER[a.audit_level] : 9;
            const ob = b.audit_level in AUDIT_ORDER ? AUDIT_ORDER[b.audit_level] : 9;
            return oa - ob || (a.issue_num || 0) - (b.issue_num || 0);
          }).forEach((iss) => {
            const tr = el("tr");
            const tdLvl = el("td");
            tdLvl.append(iss.audit_level ? el("span", "plans-audit-badge level-" + iss.audit_level.toLowerCase(), iss.audit_level) : el("span", "helper-text", "—"));
            const tdTitle = el("td");
            const jump = el("button", "plans-table-link");
            jump.type = "button";
            jump.onclick = () => jumpToIssue(iss.id);
            append(jump, el("span", "plans-issue-key", iss.issue_key), document.createTextNode(" " + iss.title));
            tdTitle.append(jump);
            if (iss.source_changes && iss.source_changes.length) {
              tdTitle.append(el("div", "helper-text mono", iss.source_changes.slice(0, 2).join(", ") + (iss.source_changes.length > 2 ? " (+" + (iss.source_changes.length - 2) + ")" : "")));
            }
            const tdPh = el("td", "mono", (iss.plan_phases && iss.plan_phases.length) ? iss.plan_phases.join(", ") : "—");
            const tdDisp = el("td");
            tdDisp.append(iss.disposition ? pill(iss.disposition, dispTone(iss.disposition)) : el("span", "helper-text", "—"));
            const tdAcc = el("td");
            tdAcc.append(pill(prettyStatus(iss.acceptance_status || "unverified"), ACCEPTANCE_TONE[iss.acceptance_status || "unverified"] || "neutral"));
            const tdRec = el("td", "mono");
            if (iss.linked_receipt_id) {
              tdRec.append(el("span", "plans-receipt-chip", iss.linked_receipt_id));
            } else {
              tdRec.append(el("span", "helper-text", "No receipt"));
            }
            const solEvCount = (iss.solutions || []).filter((s) => s.evidence_ref).length;
            const tdSol = el("td", "", (iss.solutions || []).length + " (" + solEvCount + " ref)");
            append(tr, tdLvl, tdTitle, tdPh, tdDisp, tdAcc, tdRec, tdSol);
            tbody.append(tr);
          });
          append(table, thead, tbody);
          tableWrap.append(table);
          append(accCard.body, summaryBar, tableWrap);
          tabHost.append(accCard.outer);
        };

        // 4. PLAN MARKDOWN TAB (Full Write/Split/Preview editor + Plan Discussion)
        const buildMarkdownView = () => {
          const editorCard = el("section", "surface fade-in plans-editor-card");
          const head = el("div", "plans-editor-head");
          const titleIn = el("input", "field plans-title-input");
          titleIn.value = plan.title;
          titleIn.setAttribute("aria-label", "Plan title");

          const statusSel = el("select", "field plans-meta-select");
          PLAN_STATUSES.forEach((s) => statusSel.add(new Option(prettyStatus(s), s)));
          statusSel.value = plan.status;

          const labelsIn = el("input", "field plans-labels-input");
          labelsIn.placeholder = "Labels (comma separated)";
          labelsIn.value = (plan.labels || []).join(", ");

          const modeBar = el("div", "plans-mode-bar");
          ["write", "split", "preview"].forEach((m) => {
            const b = el("button", "secondary-button plans-mode-btn" + (editorMode === m ? " active" : ""), prettyStatus(m));
            b.type = "button";
            b.onclick = () => { editorMode = m; applyMode(); };
            modeBar.append(b);
          });

          const dirtyDot = el("span", "helper-text plans-dirty", "Saved");
          const saveBtn = el("button", "primary-button", "Save plan");
          saveBtn.type = "button";
          const deleteBtn = el("button", "secondary-button", "Delete");
          deleteBtn.type = "button";

          const headActions = el("div", "plans-head-actions");
          append(headActions, statusSel, dirtyDot, saveBtn, deleteBtn);
          append(head, titleIn, headActions);

          const metaRow = el("div", "plans-meta-row");
          metaRow.append(
            el("span", "helper-text", "Workspace: " + (plan.workspace || "general") + " · rev " + plan.revision + " · updated " + date(plan.updated_at)),
            labelsIn,
            modeBar
          );

          const toolbar = el("div", "plans-md-toolbar");
          const textarea = el("textarea", "field plans-md-textarea");
          textarea.value = plan.markdown || "";
          textarea.spellcheck = true;
          textarea.setAttribute("aria-label", "Plan Markdown editor");

          const preview = el("div", "plans-md-preview");
          const tools = [
            ["H2", () => insertAtCursor(textarea, "\n## ", "\n", "Section title")],
            ["Bold", () => insertAtCursor(textarea, "**", "**", "bold text")],
            ["Italic", () => insertAtCursor(textarea, "*", "*", "italic text")],
            ["Code", () => insertAtCursor(textarea, "`", "`", "code")],
            ["Block", () => insertAtCursor(textarea, "\n```\n", "\n```\n", "command or snippet")],
            ["Checklist", () => insertAtCursor(textarea, "\n- [ ] ", "", "Action item")],
            ["Quote", () => insertAtCursor(textarea, "\n> ", "", "Note or decision")],
            ["Table", () => insertAtCursor(textarea, "\n| Item | Owner | Status |\n| --- | --- | --- |\n| ", " | | todo |\n", "Task")],
            ["@agent", () => insertAtCursor(textarea, "@agent ", "", "")],
            ["@linear", () => insertAtCursor(textarea, "@linear ", "", "")],
          ];
          tools.forEach(([label, fn]) => {
            const b = el("button", "plans-tool-btn", label);
            b.type = "button";
            b.onclick = fn;
            toolbar.append(b);
          });

          const bodyGrid = el("div", "plans-editor-grid mode-" + editorMode);
          append(bodyGrid, textarea, preview);

          function applyMode() {
            bodyGrid.className = "plans-editor-grid mode-" + editorMode;
            modeBar.querySelectorAll(".plans-mode-btn").forEach((b) => {
              b.classList.toggle("active", b.textContent.toLowerCase() === editorMode);
            });
            if (editorMode !== "write") renderMarkdown(preview, textarea.value);
          }

          function markDirty() {
            dirtyDot.textContent = "Unsaved changes";
            dirtyDot.classList.add("is-dirty");
          }

          let previewTimer = 0;
          textarea.oninput = () => {
            markDirty();
            clearTimeout(previewTimer);
            previewTimer = setTimeout(() => {
              if (editorMode !== "write") renderMarkdown(preview, textarea.value);
            }, 80);
          };
          titleIn.oninput = markDirty;
          statusSel.onchange = markDirty;
          labelsIn.oninput = markDirty;

          async function savePlan() {
            saveBtn.disabled = true;
            dirtyDot.textContent = "Saving…";
            error("");
            try {
              const res = await shell.api.post("/control/api/plans", {
                action: "update_plan",
                id: plan.id,
                title: titleIn.value.trim(),
                markdown: textarea.value,
                status: statusSel.value,
                labels: labelsIn.value,
                revision: plan.revision,
              });
              activePlan = res.plan;
              dirtyDot.textContent = "Saved";
              dirtyDot.classList.remove("is-dirty");
              showToast("Plan saved");
              await loadList();
              renderActivePlan();
            } catch (e) {
              dirtyDot.textContent = "Save failed";
              error(e.message);
            } finally {
              saveBtn.disabled = false;
            }
          }

          saveBtn.onclick = savePlan;
          textarea.onkeydown = (ev) => {
            if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "s") {
              ev.preventDefault();
              savePlan();
            }
          };
          deleteBtn.onclick = () => {
            const doDelete = async () => {
              deleteBtn.disabled = true;
              try {
                await shell.api.post("/control/api/plans", { action: "delete_plan", id: plan.id });
                showToast("Deleted plan: " + plan.title);
                activePlan = null;
                activePlanId = null;
                await loadList();
                if (plansList.length) await openPlan(plansList[0].id);
                else renderEmptyMain();
              } catch (e) { error(e.message); deleteBtn.disabled = false; }
            };
            if (confirmInline) confirmInline(deleteBtn, "Confirm delete", doDelete); else doDelete();
          };

          append(editorCard, head, metaRow, toolbar, bodyGrid);
          tabHost.append(editorCard);
          applyMode();

          const planCmtCard = panel("Plan discussion", "General comments, handoffs, and @agent or @linear notes for the whole plan.", (plan.comments || []).length + " COMMENTS");
          renderCommentsList(planCmtCard.body, plan.comments || []);
          planCmtCard.body.append(buildCommentForm(plan.id, null, "Add a plan comment (supports @agent, @linear, #PLN-1, Markdown)…"));
          tabHost.append(planCmtCard.outer);
        };

        ovMarkBtn.onclick = () => {
          activeTab = "issues";
          tabHost.replaceChildren();
          buildIssuesView(true);
        };

        if (activeTab === "issues") buildIssuesView(false);
        else if (activeTab === "ownership") buildOwnershipView();
        else if (activeTab === "acceptance") buildAcceptanceView();
        else buildMarkdownView();
      }

      function renderCommentsList(hostEl, comments) {
        if (!comments.length) {
          hostEl.append(el("p", "helper-text", "No comments yet."));
          return;
        }
        for (const c of comments) {
          const item = el("div", "plans-comment");
          const ch = el("div", "plans-comment-head");
          const cDel = el("button", "secondary-button plans-mini-btn", "Delete");
          cDel.type = "button";
          cDel.onclick = () => {
            const doDel = async () => {
              try {
                const res = await shell.api.post("/control/api/plans", { action: "delete_comment", id: c.id });
                activePlan = res.plan;
                await loadList();
                renderActivePlan();
              } catch (e) { error(e.message); }
            };
            if (confirmInline) confirmInline(cDel, "Confirm", doDel); else doDel();
          };
          append(
            ch,
            el("strong", "", c.author),
            el("span", "plans-role-badge role-" + c.author_role, c.author_role.toUpperCase()),
            el("span", "helper-text", date(c.created_at)),
            cDel
          );
          const body = el("div", "plans-md-preview plans-comment-body");
          renderMarkdown(body, c.body_md);
          append(item, ch, body);
          hostEl.append(item);
        }
      }

      function buildCommentForm(planId, issueId, placeholder) {
        const f = el("form", "plans-inline-form");
        const ta = el("textarea", "field"); ta.rows = 2; ta.required = true; ta.placeholder = placeholder;
        const role = el("select", "field plans-meta-select"); role.add(new Option("User", "user")); role.add(new Option("Agent", "agent"));
        const mAgent = el("button", "plans-tool-btn", "@agent"); mAgent.type = "button"; mAgent.onclick = () => insertAtCursor(ta, "@agent ", "", "");
        const mLinear = el("button", "plans-tool-btn", "@linear"); mLinear.type = "button"; mLinear.onclick = () => insertAtCursor(ta, "@linear ", "", "");
        const submit = el("button", "primary-button", "Post comment"); submit.type = "submit";
        const row = el("div", "plans-inline-row");
        append(row, role, mAgent, mLinear, submit);
        append(f, ta, row);
        f.onsubmit = async (ev) => {
          ev.preventDefault();
          if (!ta.value.trim()) return;
          submit.disabled = true;
          try {
            const res = await shell.api.post("/control/api/plans", {
              action: "add_comment",
              plan_id: planId,
              issue_id: issueId || undefined,
              body_md: ta.value,
              author_role: role.value,
              author: role.value === "agent" ? "agent" : getActiveAuthor(),
            });
            activePlan = res.plan;
            showToast("Comment posted");
            await loadList();
            renderActivePlan();
          } catch (e) { error(e.message); }
          finally { submit.disabled = false; }
        };
        return f;
      }

      async function loadList() {
        const res = await shell.api.get("/control/api/plans");
        if (shell.state.isStale(token)) return;
        plansList = Array.isArray(res.plans) ? res.plans : [];
        renderPlanList();
      }

      async function openPlan(id) {
        loadText(mainPane);
        try {
          const res = await shell.api.get("/control/api/plans/" + encodeURIComponent(id));
          if (shell.state.isStale(token)) return;
          activePlan = res.plan;
          activePlanId = res.plan.id;
          renderPlanList();
          renderActivePlan();
        } catch (e) {
          if (!shell.state.isStale(token)) empty(mainPane, "Plan unavailable", e.message);
        }
      }

      async function boot() {
        loadText(listHost);
        renderEmptyMain();
        // Check optional @linear connection honestly without failing if unconfigured
        shell.api.get("/control/api/integrations").then((d) => {
          if (shell.state.isStale(token)) return;
          const st = ((d || {}).linear || {}).status || {};
          linearConnected = !!st.credential_usable;
          linearBadge.textContent = linearConnected ? "@linear connected" : "Local only · @linear optional";
          linearBadge.className = "pill " + (linearConnected ? "good" : "neutral");
        }).catch(() => {});
        try {
          await loadList();
          if (plansList.length) await openPlan(plansList[0].id);
        } catch (e) {
          if (!shell.state.isStale(token)) {
            listHost.replaceChildren();
            empty(mainPane, "Plans unavailable", e.message);
          }
        }
      }
      boot();
    },
  });
})();
