"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, pill, note, empty, fieldLabel, loadText, showToast, error, date, short, confirmInline } = shell.ui;

  shell.registerModule({
    id: "integrations",
    name: "Integrations",
    eyebrow: "CONNECTED SERVICES",
    subtitle: "Inspect and configure Linear write policy, search live Linear projects & issues, and check FreeLLMAPI, Browser Relay, and GitHub.",
    desc: "Linear & local services",
    glyph: "skills",
    group: "operations",
    order: 50,
    render(ctx) {
      const { host, token } = ctx;
      const linearPanel = panel("Linear integration", "Encrypted local gateway connection. Credentials are never exposed in the UI.", "LINEAR");
      const issuesPanel = panel("Live Linear explorer", "Query projects and issues directly through the local BirdEye Linear gateway.", "LIVE QUERY");
      const servicesPanel = panel("Local connected services", "FreeLLMAPI, Browser Relay, and GitHub CLI live status.", "SERVICES");
      append(host, linearPanel.outer, issuesPanel.outer, servicesPanel.outer);
      loadText(linearPanel.body); loadText(servicesPanel.body);

      shell.api.get("/control/api/integrations").then((data) => {
        if (shell.state.isStale(token)) return;
        const lin = data.linear || {};
        const st = lin.status || {};
        let policyRev = lin.policy_revision || "";

        // 1. Linear status, DPAPI credential & policy form
        linearPanel.body.replaceChildren();
        const statusHost = el("div");
        function renderLinearStatus(nextStatus) {
          const cur = nextStatus || st;
          statusHost.replaceChildren(row(
            "Linear gateway connection",
            "Scope: " + (cur.connection_scope || "owner") + " · Auth: " + (cur.authentication || "unconfigured") + " · Policy: " + (lin.policy_path || ""),
            cur.credential_usable ? "CONNECTED" : (cur.credential_stored ? "KEY UNREADABLE" : "NOT CONFIGURED"),
            cur.credential_usable ? "good" : "warn", "shield"
          ));
        }
        renderLinearStatus(st);
        linearPanel.body.append(statusHost);

        const keyForm = el("form", "config-form");
        const keyIn = el("input", "field"); keyIn.type = "password"; keyIn.autocomplete = "off";
        const authLabel = st.authentication && st.authentication !== "unconfigured" ? st.authentication : "local encrypted credential store";
        keyIn.placeholder = st.credential_stored ? ("Configured via " + authLabel + " · paste new key to replace") : ("Paste Linear API key (stored via " + authLabel + ")");
        const keyActions = el("div", "form-actions");
        const keySaveBtn = el("button", "primary-button", "Save API key"); keySaveBtn.type = "submit";
        const keyClearBtn = el("button", "secondary-button", "Clear key"); keyClearBtn.type = "button";
        keyClearBtn.disabled = !st.credential_stored;
        const keyStatus = el("span", "helper-text"); keyStatus.setAttribute("role", "status");
        append(keyActions, keySaveBtn, keyClearBtn, keyStatus);
        append(keyForm, fieldLabel("Linear API key (stored encrypted locally, never returned)", keyIn), keyActions);
        keyForm.onsubmit = async (ev) => {
          ev.preventDefault();
          const val = keyIn.value.trim();
          if (!val) { keyStatus.textContent = "Enter a Linear API key"; return; }
          keySaveBtn.disabled = true; keyStatus.textContent = "Saving credential…"; error("");
          try {
            const res = await shell.api.post("/control/api/integrations", { action: "set_linear_key", api_key: val });
            keyIn.value = "";
            if (res.status) renderLinearStatus(res.status);
            keyClearBtn.disabled = !(res.status && res.status.credential_stored);
            keyStatus.textContent = res.ok ? (((res.status && res.status.authentication) || "Credential") + " saved & verified") : (res.error || "Key could not be verified");
            showToast(keyStatus.textContent);
          } catch (e) { keyStatus.textContent = e.message; error(e.message); }
          finally { keySaveBtn.disabled = false; }
        };
        keyClearBtn.onclick = () => {
          const doClear = async () => {
            keyClearBtn.disabled = true; keyStatus.textContent = "Clearing stored key…"; error("");
            try {
              const res = await shell.api.post("/control/api/integrations", { action: "clear_linear_key" });
              keyIn.value = "";
              if (res.status) renderLinearStatus(res.status);
              keyClearBtn.disabled = !(res.status && res.status.credential_stored);
              keyStatus.textContent = res.changed ? "Linear API key removed" : "No stored key present";
              showToast(keyStatus.textContent);
            } catch (e) { keyStatus.textContent = e.message; error(e.message); keyClearBtn.disabled = false; }
          };
          if (confirmInline) confirmInline(keyClearBtn, "Confirm clear key", doClear); else doClear();
        };
        linearPanel.body.append(keyForm);

        const form = el("form", "config-form");
        const allowCheck = el("input"); allowCheck.type = "checkbox"; allowCheck.checked = !!(lin.policy && lin.policy.allow_write);
        const allowLabel = el("label", "check-label");
        append(allowLabel, allowCheck, document.createTextNode("Allow Linear issue create/update for the configured team"));
        const teamIn = el("input", "field"); teamIn.type = "text"; teamIn.placeholder = "36-character Linear team UUID";
        teamIn.value = (lin.policy && lin.policy.team_id) || "";
        const actions = el("div", "form-actions");
        const saveBtn = el("button", "primary-button", "Save Linear policy"); saveBtn.type = "submit";
        const valBtn = el("button", "secondary-button", "Validate"); valBtn.type = "button";
        const status = el("span", "helper-text"); status.setAttribute("role", "status");
        append(actions, valBtn, saveBtn, status);
        append(form, allowLabel, fieldLabel("Authorized Linear team ID (UUID)", teamIn), actions);

        valBtn.onclick = async () => {
          status.textContent = "Validating…";
          try {
            await shell.api.post("/control/api/integrations", {
              action: "update_linear_policy", allow_write: allowCheck.checked, team_id: teamIn.value.trim(),
              revision: policyRev, validate_only: true,
            });
            status.textContent = "Policy valid";
            showToast("Linear policy validated");
          } catch (e) { status.textContent = e.message; error(e.message); }
        };
        form.onsubmit = async (ev) => {
          ev.preventDefault(); saveBtn.disabled = true; status.textContent = "Saving…"; error("");
          try {
            const res = await shell.api.post("/control/api/integrations", {
              action: "update_linear_policy", allow_write: allowCheck.checked, team_id: teamIn.value.trim(),
              revision: policyRev,
            });
            policyRev = res.policy_revision || policyRev;
            status.textContent = res.changed ? "Saved & verified in linear-policy.json" : "No changes";
            showToast(status.textContent);
          } catch (e) { status.textContent = e.message; error(e.message); }
          finally { saveBtn.disabled = false; }
        };
        linearPanel.body.append(form);

        // 2. Live Linear explorer
        issuesPanel.body.replaceChildren();
        const searchBar = el("div", "toolbar");
        const queryIn = el("input", "field"); queryIn.type = "search"; queryIn.placeholder = "Search Linear issues (e.g. birdeye, LET-107)…"; queryIn.value = "birdeye";
        const searchBtn = el("button", "primary-button", "Search issues"); searchBtn.type = "button";
        const projBtn = el("button", "secondary-button", "List projects"); projBtn.type = "button";
        append(searchBar, queryIn, searchBtn, projBtn);
        const resultsBox = el("div");
        append(issuesPanel.body, searchBar, resultsBox);

        async function runProjects() {
          loadText(resultsBox);
          try {
            const res = await shell.api.post("/control/api/integrations", { action: "linear_projects", limit: 15 });
            resultsBox.replaceChildren();
            const nodes = ((res.data || {}).projects || {}).nodes || [];
            if (!nodes.length) { empty(resultsBox, "No projects returned", "Linear returned zero projects."); return; }
            for (const p of nodes) {
              const r = row(p.name, short(p.description || p.url || "", 120), "PROJECT", "good", "folder");
              resultsBox.append(r);
            }
          } catch (e) { empty(resultsBox, "Linear projects unavailable", e.message); }
        }
        async function runSearch() {
          const q = queryIn.value.trim();
          if (!q) return;
          loadText(resultsBox);
          try {
            const res = await shell.api.post("/control/api/integrations", { action: "linear_search", query: q, limit: 12 });
            resultsBox.replaceChildren();
            const nodes = ((res.data || {}).searchIssues || {}).nodes || [];
            if (!nodes.length) { empty(resultsBox, "No matching issues", "Try another search query."); return; }
            for (const issue of nodes) {
              const stName = (issue.state && issue.state.name) || "OPEN";
              const projName = (issue.project && issue.project.name) || "No project";
              resultsBox.append(row(issue.identifier + " · " + issue.title, projName, stName, stName === "In Progress" ? "good" : "neutral", "activity"));
            }
          } catch (e) { empty(resultsBox, "Linear search failed", e.message); }
        }
        projBtn.onclick = runProjects;
        searchBtn.onclick = runSearch;
        queryIn.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); runSearch(); } });
        if (st.credential_usable) runProjects();
        else empty(resultsBox, "Linear credential not usable", "Re-store your Linear API key via linear_gateway.py on this Windows account.");

        // 3. Other local services
        servicesPanel.body.replaceChildren();
        const llm = data.freellmapi || {};
        const br = data.browser_relay || {};
        const gh = data.github || {};
        servicesPanel.body.append(
          row("FreeLLMAPI (port " + llm.port + ")", llm.probe && llm.probe.ok ? "Responding on loopback" : (llm.probe && llm.probe.reason) || "Not running", llm.probe && llm.probe.ok ? "ONLINE" : "OFFLINE", llm.probe && llm.probe.ok ? "good" : "neutral", "tools"),
          row("Browser Relay (port " + br.port + ")", br.probe && br.probe.ok ? ("Extension " + (br.probe.client_connected ? "attached" : "not attached")) : (br.probe && br.probe.reason) || "Not running", br.probe && br.probe.ok ? "ONLINE" : "OFFLINE", br.probe && br.probe.ok ? "good" : "neutral", "connections"),
          row("GitHub CLI", gh.birdeye_remote && gh.birdeye_remote.ok ? gh.birdeye_remote.repository : "No GitHub remote detected", gh.cli_available ? "CLI READY" : "CLI MISSING", gh.cli_available ? "good" : "neutral", "git"),
          el("p", "source-foot", "Observed " + date(data.observed_at))
        );
      }).catch((e) => {
        if (!shell.state.isStale(token)) empty(linearPanel.body, "Integrations unavailable", e.message);
      });
    },
  });
})();
