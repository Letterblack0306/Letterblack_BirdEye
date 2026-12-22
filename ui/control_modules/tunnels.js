"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, pill, note, empty, fieldLabel, loadText, showToast, error, date } = shell.ui;

  shell.registerModule({
    id: "tunnels",
    name: "Tunnels & Access",
    eyebrow: "TUNNELS & ACCESS",
    subtitle: "Inspect registered SSH/tunnel destinations, verify identity, manage the opt-in access lease, and configure local MCP client routing.",
    desc: "Tunnels, identity & lease",
    glyph: "connections",
    group: "operations",
    order: 40,
    render(ctx) {
      const { host, token } = ctx;
      const leasePanel = panel("Opt-in system access lease", "Fail-closed local lease stored in state/access_tunnel.json. Opening sets an explicit expiry.", "ACCESS LEASE");
      const clientPanel = panel("Local MCP client routing", "Manage the BirdEye serverUrl in the local client MCP configuration.", "CLIENT BINDING");
      const targetsPanel = panel("Registered SSH & tunnel destinations", "Destination identity (expected_hostname) is verified before remote forwarding. Use Connections to add/remove targets.", "SSH TARGETS");
      append(host, leasePanel.outer, clientPanel.outer, targetsPanel.outer);
      loadText(leasePanel.body); loadText(clientPanel.body); loadText(targetsPanel.body);

      async function load() {
        try {
          const data = await shell.api.get("/control/api/tunnels");
          if (shell.state.isStale(token)) return;

          // 1. Access lease
          leasePanel.body.replaceChildren();
          const lease = data.access_lease || {};
          leasePanel.body.append(row(
            "System access tunnel",
            lease.open ? ("Expires " + date(lease.expires_at)) : ("Closed · " + (lease.path || "state/access_tunnel.json")),
            lease.status || "CLOSED", lease.open ? "good" : "neutral", "shield"
          ));
          const leaseForm = el("form", "config-form");
          const ttl = el("input", "field"); ttl.type = "number"; ttl.min = "5"; ttl.max = "120"; ttl.value = String(lease.idle_minutes || 30);
          const leaseActions = el("div", "form-actions");
          const openBtn = el("button", "primary-button", "Open access lease"); openBtn.type = "submit";
          const closeBtn = el("button", "secondary-button", "Close access lease"); closeBtn.type = "button";
          const leaseStatus = el("span", "helper-text"); leaseStatus.setAttribute("role", "status");
          append(leaseActions, openBtn, closeBtn, leaseStatus);
          append(leaseForm, fieldLabel("Idle expiry (minutes, 5–120)", ttl), leaseActions);
          leaseForm.onsubmit = async (ev) => {
            ev.preventDefault(); openBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/tunnels", { action: "open_access", idle_minutes: Number(ttl.value) });
              showToast("Access tunnel lease opened"); load();
            } catch (e) { leaseStatus.textContent = e.message; error(e.message); }
            finally { openBtn.disabled = false; }
          };
          closeBtn.onclick = async () => {
            closeBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/tunnels", { action: "close_access" });
              showToast("Access tunnel lease closed"); load();
            } catch (e) { leaseStatus.textContent = e.message; error(e.message); }
            finally { closeBtn.disabled = false; }
          };
          leasePanel.body.append(leaseForm);

          // 2. Client MCP binding
          clientPanel.body.replaceChildren();
          const binding = data.client_binding || {};
          const defaultMcpUrl = data.default_mcp_url || (window.location.origin + "/mcp");
          clientPanel.body.append(row(
            "Local MCP client config",
            (binding.path || "") + " · current: " + (binding.birdeye_url || "unset"),
            binding.exists ? "DETECTED" : "NOT CREATED", binding.exists ? "good" : "neutral", "connections"
          ));
          const bindForm = el("form", "config-form");
          const urlIn = el("input", "field"); urlIn.type = "text"; urlIn.required = true;
          urlIn.value = binding.birdeye_url || defaultMcpUrl;
          urlIn.placeholder = defaultMcpUrl;
          const bindActions = el("div", "form-actions");
          const saveUrlBtn = el("button", "primary-button", "Save client endpoint"); saveUrlBtn.type = "submit";
          const localBtn = el("button", "secondary-button", "Use active endpoint"); localBtn.type = "button";
          const bindStatus = el("span", "helper-text"); bindStatus.setAttribute("role", "status");
          append(bindActions, saveUrlBtn, localBtn, bindStatus);
          append(bindForm, fieldLabel("BirdEye MCP serverUrl", urlIn), bindActions);
          localBtn.onclick = () => { urlIn.value = defaultMcpUrl; };
          bindForm.onsubmit = async (ev) => {
            ev.preventDefault(); saveUrlBtn.disabled = true; error("");
            try {
              const res = await shell.api.post("/control/api/tunnels", { action: "set_client_endpoint", server_url: urlIn.value.trim() });
              bindStatus.textContent = "Saved & verified: " + res.client_binding.birdeye_url;
              showToast(bindStatus.textContent);
              load();
            } catch (e) { bindStatus.textContent = e.message; error(e.message); }
            finally { saveUrlBtn.disabled = false; }
          };
          clientPanel.body.append(bindForm);

          // 3. SSH targets + Local Mini bridge
          targetsPanel.body.replaceChildren();
          const bridge = data.local_mini_bridge || {};
          const bridgeUrl = data.local_mini_bridge_url || "configured local bridge";
          targetsPanel.body.append(row(
            "Local Remote Bridge (" + bridgeUrl.replace(/^https?:\/\//, "").replace(/\/health$/, "") + ")",
            bridge.ok ? "Responding locally" : ("Not responding (" + (bridge.reason || "offline") + ")"),
            bridge.ok ? "ONLINE" : "OFFLINE", bridge.ok ? "good" : "neutral", "connections"
          ));
          const targets = data.ssh_targets || [];
          if (!targets.length) {
            targetsPanel.body.append(note("No SSH tunnel targets are registered in config.json. Open Connections to register a destination with expected_hostname verification."));
          } else {
            for (const t of targets) {
              const line = row(
                t.id + " (" + t.user + "@" + t.host + ":" + t.port + ")",
                "Expected host: " + (t.expected_hostname || "UNSET") + " · Workspace: " + (t.workspace || "") + " · Key: " + (t.identity_exists ? "present (unprobed)" : "missing"),
                t.identity_exists ? "UNPROBED" : "KEY MISSING", t.identity_exists ? "neutral" : "warn", "connections"
              );
              const probeBtn = el("button", "secondary-button", "Probe TCP"); probeBtn.type = "button";
              probeBtn.onclick = async () => {
                probeBtn.disabled = true;
                try {
                  const p = await shell.api.post("/control/api/tunnels", { action: "probe_target", id: t.id });
                  const badge = line.querySelector(".pill, [class*='pill']");
                  if (badge) {
                    badge.textContent = p.reachable ? ("TCP OK · " + p.latency_ms + " ms") : "UNREACHABLE";
                    badge.className = "pill " + (p.reachable ? "good" : "warn");
                  }
                  showToast(p.reachable ? (t.id + " TCP reachable (" + p.latency_ms + " ms)") : (t.id + " unreachable: " + p.error));
                } catch (e) { error(e.message); }
                finally { probeBtn.disabled = false; }
              };
              line.append(probeBtn);
              targetsPanel.body.append(line);
            }
          }
          const manageBtn = el("button", "secondary-button", "Manage SSH connections"); manageBtn.type = "button";
          manageBtn.onclick = () => shell.state.selectView("connections");
          const manageActions = el("div", "form-actions");
          manageActions.append(manageBtn);
          targetsPanel.body.append(manageActions);
        } catch (e) {
          if (!shell.state.isStale(token)) empty(leasePanel.body, "Tunnel state unavailable", e.message);
        }
      }
      load();
    },
  });
})();
