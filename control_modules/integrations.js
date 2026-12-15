"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, pill, note, empty, fieldLabel, loadText, showToast, error, date, short } = shell.ui;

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
      const linearPanel = panel("Linear integration", "DPAPI-backed gateway connection. Credentials are never exposed in the UI.", "LINEAR");
      const issuesPanel = panel("Live Linear explorer", "Query projects and issues directly through the local BirdEye Linear gateway.", "LIVE QUERY");
      const servicesPanel = panel("Local connected services", "FreeLLMAPI, Browser Relay, and GitHub CLI live status.", "SERVICES");
      append(host, linearPanel.outer, issuesPanel.outer, servicesPanel.outer);
      loadText(linearPanel.body); loadText(servicesPanel.body);

      shell.api.get("/control/api/integrations").then((data) => {
        if (shell.state.isStale(token)) return;
        const lin = data.linear || {};
        const st = lin.status || {};
        let policyRev = lin.policy_revision || "";

        // 1. Linear status & policy form
        linearPanel.body.replaceChildren();
        linearPanel.body.append(row(
          "Linear DPAPI connection",
          "Scope: " + (st.connection_scope || "owner") + " · Auth: " + (st.authentication || "Windows DPAPI") + " · Policy: " + (lin.policy_path || ""),
          st.credential_usable ? "CONNECTED" : (st.credential_stored ? "KEY UNREADABLE" : "NOT CONFIGURED"),
          st.credential_usable ? "good" : "warn", "shield"
        ));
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
