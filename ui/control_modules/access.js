"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;
  const { el, append, panel, row, note, empty, fieldLabel, loadText, showToast, error, date, confirmInline } = shell.ui;

  function secretBanner(title, secretText, detail) {
    const box = el("div", "config-form");
    box.style.border = "1px solid #dc2626";
    box.style.borderRadius = "8px";
    box.style.padding = "12px 14px";
    box.style.marginBottom = "12px";
    box.style.background = "rgba(220,38,38,0.10)";
    const heading = el("strong", "", title);
    const code = el("code", "", secretText);
    code.style.display = "block";
    code.style.margin = "8px 0";
    code.style.padding = "8px 10px";
    code.style.wordBreak = "break-all";
    const copyBtn = el("button", "secondary-button", "Copy once");
    copyBtn.type = "button";
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(secretText);
        showToast("Copied to clipboard");
      } catch (_e) {
        showToast("Select and copy manually");
      }
    };
    const meta = note(detail || "Shown once only. BirdEye stores only its SHA-256 hash.");
    append(box, heading, code, copyBtn, meta);
    return box;
  }

  shell.registerModule({
    id: "access",
    name: "Access & Devices",
    eyebrow: "AUTH, KEYS & PCS",
    subtitle: "Manage OAuth 2.1 sign-in, legacy Bearer compatibility, per-user API keys, and registered machines.",
    desc: "OAuth, user keys & PC activation",
    glyph: "shield",
    group: "operations",
    order: 30,
    render(ctx) {
      const { host, token } = ctx;
      const revealSlot = el("div");
      const settingsPanel = panel("OAuth & Access Enforcement", "Control authentication mode, OAuth endpoints, owner consent passphrase, and legacy Bearer compatibility.", "AUTHENTICATION");
      const oauthPanel = panel("Pending OAuth Approvals & Clients", "Approve or deny incoming OAuth client authorization requests and revoke issued tokens.", "OAUTH 2.1");
      const usersPanel = panel("Users", "Create users with roles (owner, member, readonly) and scopes.", "USERS");
      const profilesPanel = panel("Named User Profiles (<user_name>.config)", "Manage per-user preferences stored outside Git. Installation security policies always override user preferences.", "USER PROFILES");
      const keysPanel = panel("Per-User API Keys", "Generate scoped Bearer keys per user. Only SHA-256 hashes are persisted.", "API KEYS");
      const pcsPanel = panel("Registered PCs & Activation", "Register machines, generate one-time activation codes, activate/suspend/revoke PCs, and issue device keys.", "DEVICES / PCS");
      append(host, revealSlot, settingsPanel.outer, oauthPanel.outer, usersPanel.outer, profilesPanel.outer, keysPanel.outer, pcsPanel.outer);
      [settingsPanel, oauthPanel, usersPanel, profilesPanel, keysPanel, pcsPanel].forEach((p) => loadText(p.body));

      function showOnce(title, value, detail) {
        revealSlot.replaceChildren(secretBanner(title, value, detail));
        revealSlot.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }

      async function load() {
        try {
          const data = await shell.api.get("/control/api/access");
          if (shell.state.isStale(token)) return;
          const s = data.settings || {};
          const ep = data.endpoints || {};
          const users = data.users || [];
          const keys = data.api_keys || [];
          const pcs = data.pcs || [];
          const oauth = data.oauth || { clients: [], pending_approvals: [], active_access_token_count: 0 };

          // 1. Settings + Legacy Bearer + Owner Passphrase
          settingsPanel.body.replaceChildren();
          settingsPanel.body.append(row(
            "Current auth enforcement",
            "Issuer: " + (s.issuer_url || "") + " · MCP: " + (ep.mcp || ""),
            (s.enforcement_mode || "optional").toUpperCase(),
            s.enforcement_mode === "enforced" ? "good" : "warn",
            "shield"
          ));
          settingsPanel.body.append(note(
            "OAuth Discovery: " + (ep.oauth_metadata || "") +
            " · Protected Resource: " + (ep.protected_resource || "") +
            " · Device Activate: " + (ep.device_activate || "")
          ));

          const cfgForm = el("form", "config-form");
          const modeSel = el("select", "field");
          [
            ["optional", "optional — verify supplied tokens, allow unauthenticated local loopback"],
            ["enforced", "enforced — require valid OAuth, User Key, PC Key, or Legacy Bearer on /mcp"],
            ["loopback-only", "loopback-only — no Bearer required unless BIRDEYE_HTTP_TOKEN is set"],
          ].forEach(([val, lbl]) => {
            const opt = el("option", "", lbl);
            opt.value = val;
            if (s.enforcement_mode === val) opt.selected = true;
            modeSel.append(opt);
          });
          const issuerIn = el("input", "field");
          issuerIn.type = "url";
          issuerIn.required = true;
          issuerIn.value = s.issuer_url || "http://127.0.0.1:8766";
          issuerIn.placeholder = "https://birdeye.example.com";

          const oauthChk = el("input"); oauthChk.type = "checkbox"; oauthChk.checked = s.oauth_enabled !== false;
          const dcrChk = el("input"); dcrChk.type = "checkbox"; dcrChk.checked = s.allow_dcr !== false;
          const legacyChk = el("input"); legacyChk.type = "checkbox"; legacyChk.checked = s.allow_legacy_bearer !== false;

          const saveBtn = el("button", "primary-button", "Save auth settings");
          saveBtn.type = "submit";
          const flagsRow = el("div", "form-actions");
          const mkChk = (box, text) => { const l = el("label"); l.style.display = "inline-flex"; l.style.gap = "6px"; l.style.alignItems = "center"; l.append(box, document.createTextNode(text)); return l; };
          append(flagsRow, mkChk(oauthChk, "Enable OAuth 2.1"), mkChk(dcrChk, "Allow Dynamic Client Registration"), mkChk(legacyChk, "Allow Legacy Bearer tokens"));
          append(cfgForm, fieldLabel("Enforcement mode", modeSel), fieldLabel("OAuth Issuer URL (public Oracle URL or loopback)", issuerIn), flagsRow, el("div", "form-actions"));
          cfgForm.lastChild.append(saveBtn);
          cfgForm.onsubmit = async (ev) => {
            ev.preventDefault(); saveBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/access", {
                action: "update_settings",
                settings: {
                  enforcement_mode: modeSel.value,
                  issuer_url: issuerIn.value.trim(),
                  oauth_enabled: oauthChk.checked,
                  allow_dcr: dcrChk.checked,
                  allow_legacy_bearer: legacyChk.checked,
                },
              });
              showToast("Auth settings saved (restart service if Issuer URL changed)");
              load();
            } catch (e) { error(e.message); }
            finally { saveBtn.disabled = false; }
          };
          settingsPanel.body.append(cfgForm);

          // Owner passphrase form
          const passForm = el("form", "config-form");
          const passUserSel = el("select", "field");
          users.forEach((u) => {
            const opt = el("option", "", u.username + " (" + u.role + ")" + (u.has_passphrase ? " · passphrase set" : " · not set"));
            opt.value = u.user_id;
            passUserSel.append(opt);
          });
          const passIn = el("input", "field");
          passIn.type = "password";
          passIn.minLength = 8;
          passIn.required = true;
          passIn.placeholder = "New consent passphrase (min 8 chars)";
          const passBtn = el("button", "secondary-button", "Set OAuth consent passphrase");
          passBtn.type = "submit";
          append(passForm, fieldLabel("User for OAuth consent passphrase", passUserSel), fieldLabel("Passphrase", passIn), el("div", "form-actions"));
          passForm.lastChild.append(passBtn);
          passForm.onsubmit = async (ev) => {
            ev.preventDefault(); passBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/access", { action: "set_passphrase", user_id: passUserSel.value, passphrase: passIn.value });
              passIn.value = "";
              showToast("Passphrase updated (stored as salted PBKDF2 hash)");
              load();
            } catch (e) { error(e.message); }
            finally { passBtn.disabled = false; }
          };
          settingsPanel.body.append(passForm);

          // Legacy Bearer tokens list + add form
          const legList = s.legacy_tokens || [];
          for (const lt of legList) {
            const line = row(
              "Legacy Bearer: " + (lt.label || lt.id),
              "Prefix: " + (lt.prefix || "") + " · sha256:" + (lt.sha256_prefix || "") + " · Added " + date(lt.added_at),
              s.allow_legacy_bearer ? "ACTIVE" : "DISABLED",
              s.allow_legacy_bearer ? "good" : "neutral",
              "shield"
            );
            const rmBtn = el("button", "secondary-button", "Remove");
            rmBtn.type = "button";
            rmBtn.onclick = () => {
              const doRemove = async () => {
                rmBtn.disabled = true; error("");
                try {
                  await shell.api.post("/control/api/access", { action: "remove_legacy_token", id: lt.id });
                  showToast("Legacy token hash removed");
                  load();
                } catch (e) { error(e.message); }
                finally { rmBtn.disabled = false; }
              };
              if (confirmInline) confirmInline(rmBtn, "Confirm remove", doRemove); else doRemove();
            };
            line.append(rmBtn);
            settingsPanel.body.append(line);
          }
          const legForm = el("form", "config-form");
          const legLabel = el("input", "field"); legLabel.type = "text"; legLabel.placeholder = "Label (e.g. pre-migration-profile)"; legLabel.value = "legacy-profile";
          const legTok = el("input", "field"); legTok.type = "password"; legTok.required = true; legTok.placeholder = "Paste legacy Bearer token (stored as SHA-256 hash only)";
          const legBtn = el("button", "secondary-button", "Add legacy Bearer hash"); legBtn.type = "submit";
          append(legForm, fieldLabel("Legacy token label", legLabel), fieldLabel("Legacy Bearer token", legTok), el("div", "form-actions"));
          legForm.lastChild.append(legBtn);
          legForm.onsubmit = async (ev) => {
            ev.preventDefault(); legBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/access", { action: "add_legacy_token", label: legLabel.value.trim(), token: legTok.value.trim() });
              legTok.value = "";
              showToast("Legacy Bearer SHA-256 hash saved");
              load();
            } catch (e) { error(e.message); }
            finally { legBtn.disabled = false; }
          };
          settingsPanel.body.append(legForm);

          // 2. OAuth Pending Approvals & Clients
          oauthPanel.body.replaceChildren();
          oauthPanel.body.append(row(
            "Active OAuth access tokens",
            "Registered OAuth clients: " + (oauth.clients || []).length + " · Pending approvals: " + (oauth.pending_approvals || []).length,
            String(oauth.active_access_token_count || 0) + " ACTIVE",
            "neutral",
            "shield"
          ));
          for (const p of (oauth.pending_approvals || [])) {
            const line = row(
              "Pending: " + p.client_id,
              "Redirect: " + p.redirect_uri + " · Scopes: " + (p.scopes || []).join(", ") + " · Expires in " + p.expires_in_seconds + "s",
              "PENDING", "warn", "shield"
            );
            const appBtn = el("button", "primary-button", "Approve"); appBtn.type = "button";
            appBtn.onclick = async () => {
              appBtn.disabled = true;
              try {
                const res = await shell.api.post("/control/api/access", { action: "approve_oauth", request_id: p.request_id, user_id: "owner" });
                showOnce("OAuth Approved — Redirect URL", res.redirect_url, "If approving from Control Center instead of the consent page, open this redirect URL in the client browser.");
                load();
              } catch (e) { error(e.message); } finally { appBtn.disabled = false; }
            };
            const denBtn = el("button", "secondary-button", "Deny"); denBtn.type = "button";
            denBtn.onclick = async () => {
              denBtn.disabled = true;
              try {
                await shell.api.post("/control/api/access", { action: "deny_oauth", request_id: p.request_id });
                showToast("OAuth request denied");
                load();
              } catch (e) { error(e.message); } finally { denBtn.disabled = false; }
            };
            line.append(appBtn, denBtn);
            oauthPanel.body.append(line);
          }
          for (const c of (oauth.clients || [])) {
            const line = row(
              c.client_name + " (" + c.client_id + ")",
              "Redirects: " + (c.redirect_uris || []).join(", "),
              "REGISTERED", "good", "connections"
            );
            const revBtn = el("button", "secondary-button", "Revoke tokens"); revBtn.type = "button";
            revBtn.onclick = () => {
              const doRevoke = async () => {
                revBtn.disabled = true;
                try {
                  const res = await shell.api.post("/control/api/access", { action: "revoke_oauth_client", client_id: c.client_id, delete_client: false });
                  showToast("Revoked " + res.revoked_tokens + " tokens");
                  load();
                } catch (e) { error(e.message); } finally { revBtn.disabled = false; }
              };
              if (confirmInline) confirmInline(revBtn, "Confirm revoke", doRevoke); else doRevoke();
            };
            line.append(revBtn);
            oauthPanel.body.append(line);
          }
          if (!(oauth.clients || []).length && !(oauth.pending_approvals || []).length) {
            oauthPanel.body.append(note("No OAuth clients registered yet. Point ChatGPT, Claude, or Google MCP client at " + (ep.mcp || "") + " to start OAuth 2.1 + PKCE."));
          }
          const oauthClientForm = el("form", "config-form");
          const ocId = el("input", "field"); ocId.required = true; ocId.placeholder = "Client ID (e.g. Bariar)";
          const ocName = el("input", "field"); ocName.placeholder = "Display name (e.g. Gemini Custom MCP)";
          const ocUri = el("input", "field"); ocUri.required = true; ocUri.placeholder = "Redirect URI(s), comma-separated";
          const ocScope = el("input", "field"); ocScope.value = "birdeye mcp:tools mcp:read mcp:write";
          const ocMethod = el("select", "field");
          [["none", "none (PKCE public client)"], ["client_secret_post", "client_secret_post"], ["client_secret_basic", "client_secret_basic"]].forEach(([v, l]) => {
            const o = el("option", "", l); o.value = v; ocMethod.append(o);
          });
          const ocSecret = el("input", "field"); ocSecret.type = "password"; ocSecret.placeholder = "Optional client_secret (leave blank for PKCE public client)";
          const ocBtn = el("button", "secondary-button", "Register / update static OAuth client"); ocBtn.type = "submit";
          append(
            oauthClientForm,
            fieldLabel("Static OAuth Client ID", ocId),
            fieldLabel("Client name", ocName),
            fieldLabel("Allowed redirect URI(s)", ocUri),
            fieldLabel("Allowed scopes", ocScope),
            fieldLabel("Token endpoint auth method", ocMethod),
            fieldLabel("Client secret (optional)", ocSecret),
            el("div", "form-actions")
          );
          oauthClientForm.lastChild.append(ocBtn);
          oauthClientForm.onsubmit = async (ev) => {
            ev.preventDefault(); ocBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/access", {
                action: "register_oauth_client",
                client_id: ocId.value.trim(),
                client_name: ocName.value.trim() || ocId.value.trim(),
                redirect_uris: ocUri.value.trim(),
                scope: ocScope.value.trim(),
                token_endpoint_auth_method: ocMethod.value,
                client_secret: ocSecret.value.trim() || null,
              });
              showToast("Static OAuth client saved: " + ocId.value.trim());
              load();
            } catch (e) { error(e.message); } finally { ocBtn.disabled = false; }
          };
          oauthPanel.body.append(oauthClientForm);

          // 3. Users
          usersPanel.body.replaceChildren();
          for (const u of users) {
            const line = row(
              u.display_name + " (@" + u.username + ")",
              "Role: " + u.role + " · Keys: " + u.active_key_count + " · PCs: " + u.active_pc_count + " · Scopes: " + (u.scopes || []).join(", "),
              u.status.toUpperCase(), u.status === "active" ? "good" : "warn", "shield"
            );
            if (u.role !== "owner") {
              const toggleBtn = el("button", "secondary-button", u.status === "active" ? "Disable" : "Enable");
              toggleBtn.type = "button";
              toggleBtn.onclick = async () => {
                toggleBtn.disabled = true;
                try {
                  await shell.api.post("/control/api/access", { action: "set_user_status", user_id: u.user_id, status: u.status === "active" ? "disabled" : "active" });
                  showToast("User status updated");
                  load();
                } catch (e) { error(e.message); } finally { toggleBtn.disabled = false; }
              };
              line.append(toggleBtn);
            }
            usersPanel.body.append(line);
          }
          const userForm = el("form", "config-form");
          const uName = el("input", "field"); uName.required = true; uName.placeholder = "username (e.g. alex)";
          const uDisp = el("input", "field"); uDisp.placeholder = "Display name";
          const uRole = el("select", "field");
          ["member", "readonly", "owner"].forEach((r) => { const o = el("option", "", r); o.value = r; uRole.append(o); });
          const uPass = el("input", "field"); uPass.type = "password"; uPass.placeholder = "Optional consent passphrase (min 8 chars)";
          const uBtn = el("button", "primary-button", "Create user"); uBtn.type = "submit";
          append(userForm, fieldLabel("Username", uName), fieldLabel("Display name", uDisp), fieldLabel("Role", uRole), fieldLabel("Initial passphrase (optional)", uPass), el("div", "form-actions"));
          userForm.lastChild.append(uBtn);
          userForm.onsubmit = async (ev) => {
            ev.preventDefault(); uBtn.disabled = true; error("");
            try {
              await shell.api.post("/control/api/access", {
                action: "create_user",
                username: uName.value.trim(),
                display_name: uDisp.value.trim() || uName.value.trim(),
                role: uRole.value,
                passphrase: uPass.value || null,
              });
              showToast("User created");
              load();
            } catch (e) { error(e.message); } finally { uBtn.disabled = false; }
          };
          usersPanel.body.append(userForm);

          // 4. API Keys
          keysPanel.body.replaceChildren();
          const keyForm = el("form", "config-form");
          const kUser = el("select", "field");
          users.filter((u) => u.status === "active").forEach((u) => {
            const o = el("option", "", u.username + " (" + u.role + ")"); o.value = u.user_id; kUser.append(o);
          });
          const kLabel = el("input", "field"); kLabel.required = true; kLabel.placeholder = "Key label (e.g. laptop-cli)";
          const kDays = el("input", "field"); kDays.type = "number"; kDays.min = "0"; kDays.max = "3650"; kDays.placeholder = "Expiry days (0 = no expiry)";
          const kBtn = el("button", "primary-button", "Generate API key"); kBtn.type = "submit";
          append(keyForm, fieldLabel("User", kUser), fieldLabel("Key label", kLabel), fieldLabel("Expiry (days, optional)", kDays), el("div", "form-actions"));
          keyForm.lastChild.append(kBtn);
          keyForm.onsubmit = async (ev) => {
            ev.preventDefault(); kBtn.disabled = true; error("");
            try {
              const res = await shell.api.post("/control/api/access", {
                action: "create_key",
                user_id: kUser.value,
                label: kLabel.value.trim(),
                expires_days: kDays.value ? Number(kDays.value) : null,
              });
              showOnce("New API Key (" + res.label + ")", res.api_key, "Use as Authorization: Bearer <key>. Shown once only.");
              showToast("API key generated");
              load();
            } catch (e) { error(e.message); } finally { kBtn.disabled = false; }
          };
          keysPanel.body.append(keyForm);

          for (const k of keys) {
            const line = row(
              k.label + " (" + k.key_prefix + ")",
              "User: " + k.username + " · Type: " + k.key_type + (k.pc_id ? (" · PC: " + k.pc_id) : "") + " · Last used: " + (k.last_used_at ? date(k.last_used_at) : "never"),
              k.status.toUpperCase(), k.status === "active" ? "good" : "neutral", "shield"
            );
            if (k.status === "active") {
              const rotBtn = el("button", "secondary-button", "Rotate"); rotBtn.type = "button";
              rotBtn.onclick = async () => {
                rotBtn.disabled = true;
                try {
                  const res = await shell.api.post("/control/api/access", { action: "rotate_key", key_id: k.key_id });
                  showOnce("Rotated API Key (" + res.label + ")", res.api_key, "Previous key was immediately revoked.");
                  load();
                } catch (e) { error(e.message); } finally { rotBtn.disabled = false; }
              };
              const revBtn = el("button", "secondary-button", "Revoke"); revBtn.type = "button";
              revBtn.onclick = () => {
                const doRevoke = async () => {
                  revBtn.disabled = true;
                  try {
                    await shell.api.post("/control/api/access", { action: "revoke_key", key_id: k.key_id });
                    showToast("Key revoked");
                    load();
                  } catch (e) { error(e.message); } finally { revBtn.disabled = false; }
                };
                if (confirmInline) confirmInline(revBtn, "Confirm revoke", doRevoke); else doRevoke();
              };
              line.append(rotBtn, revBtn);
            }
            keysPanel.body.append(line);
          }

          // 5. PCs Registration & Activation
          pcsPanel.body.replaceChildren();
          const pcForm = el("form", "config-form");
          const pcId = el("input", "field"); pcId.required = true; pcId.placeholder = "PC ID (e.g. studio-pc)";
          const pcName = el("input", "field"); pcName.required = true; pcName.placeholder = "Display name (e.g. Studio Workstation)";
          const pcHost = el("input", "field"); pcHost.required = true; pcHost.placeholder = "Expected hostname (e.g. STUDIO-PC)";
          const pcOs = el("select", "field");
          ["Windows", "Linux", "macOS"].forEach((o) => { const opt = el("option", "", o); opt.value = o; pcOs.append(opt); });
          const activeUsers = users.filter((u) => u.status === "active");
          const pcOwner = el("select", "field");
          if (!activeUsers.length) {
            const placeholder = el("option", "", "Create an active user first");
            placeholder.value = "";
            pcOwner.append(placeholder);
            pcOwner.disabled = true;
          } else {
            activeUsers.forEach((u) => {
              const o = el("option", "", u.username + " (" + u.role + ")"); o.value = u.user_id; pcOwner.append(o);
            });
          }
          const pcSshUser = el("input", "field"); pcSshUser.placeholder = "Optional SSH username";
          const pcWs = el("input", "field"); pcWs.placeholder = "Optional default workspace path";
          const autoAct = el("input"); autoAct.type = "checkbox";
          const syncCfg = el("input"); syncCfg.type = "checkbox"; syncCfg.checked = true;
          const pcBtn = el("button", "primary-button", "Register PC"); pcBtn.type = "submit";
          if (!activeUsers.length) pcBtn.disabled = true;
          const pcChecks = el("div", "form-actions");
          append(pcChecks, mkChk(autoAct, "Activate immediately & issue device key"), mkChk(syncCfg, "Sync machine entry to config.json"));
          append(
            pcForm,
            fieldLabel("PC ID", pcId),
            fieldLabel("Display name", pcName),
            fieldLabel("Hostname", pcHost),
            fieldLabel("OS", pcOs),
            fieldLabel("Owner user", pcOwner),
            fieldLabel("SSH user (optional)", pcSshUser),
            fieldLabel("Default workspace (optional)", pcWs),
            pcChecks,
            el("div", "form-actions")
          );
          pcForm.lastChild.append(pcBtn);
          if (!activeUsers.length) {
            pcForm.append(note("Add at least one active user above before registering a PC."));
          }
          pcForm.onsubmit = async (ev) => {
            ev.preventDefault(); pcBtn.disabled = true; error("");
            try {
              const res = await shell.api.post("/control/api/access", {
                action: "register_pc",
                pc_id: pcId.value.trim(),
                name: pcName.value.trim(),
                hostname: pcHost.value.trim(),
                os: pcOs.value,
                owner_user_id: pcOwner.value,
                ssh_user: pcSshUser.value.trim() || null,
                default_workspace: pcWs.value.trim() || null,
                auto_activate: autoAct.checked,
                sync_config: syncCfg.checked,
              });
              if (res.device_key) {
                showOnce("PC Activated — Device Key (" + res.pc_id + ")", res.device_key, "Configure this Bearer key on " + res.hostname + ". Shown once only.");
              } else {
                showOnce("PC Registered — One-Time Activation Code (" + res.pc_id + ")", res.activation_code, "POST { pc_id, activation_code, hostname } to " + (ep.device_activate || "/oauth/device/activate") + " or click Activate below.");
              }
              showToast("PC registered: " + res.pc_id);
              load();
            } catch (e) { error(e.message); } finally { pcBtn.disabled = false; }
          };
          pcsPanel.body.append(pcForm);

          if (!pcs.length) {
            pcsPanel.body.append(note("No PCs registered in Access & Devices yet. Register a PC above to generate an activation code or device key."));
          }
          for (const p of pcs) {
            const tone = p.status === "active" ? "good" : (p.status === "pending" ? "warn" : "neutral");
            const line = row(
              p.name + " (" + p.pc_id + " · " + p.hostname + ")",
              "OS: " + p.os + " · Owner: " + p.owner_username +
              (p.active_key ? (" · Key: " + p.active_key.key_prefix) : " · No active device key") +
              (p.activated_at ? (" · Activated " + date(p.activated_at)) : ""),
              p.status.toUpperCase(), tone, "connections"
            );
            if (p.status === "pending" || p.status === "suspended") {
              const actBtn = el("button", "primary-button", "Activate"); actBtn.type = "button";
              actBtn.onclick = async () => {
                actBtn.disabled = true;
                try {
                  const res = await shell.api.post("/control/api/access", { action: "activate_pc", pc_id: p.pc_id, issue_device_key: true });
                  showOnce("PC Activated — Device Key (" + p.pc_id + ")", res.device_key, "Bearer credential for " + p.hostname + ". Shown once only.");
                  load();
                } catch (e) { error(e.message); } finally { actBtn.disabled = false; }
              };
              line.append(actBtn);
            }
            if (p.status !== "revoked") {
              const codeBtn = el("button", "secondary-button", "New code"); codeBtn.type = "button";
              codeBtn.onclick = async () => {
                codeBtn.disabled = true;
                try {
                  const res = await shell.api.post("/control/api/access", { action: "regenerate_pc_code", pc_id: p.pc_id });
                  showOnce("Activation Code (" + p.pc_id + ")", res.activation_code, "Valid 24h at " + (ep.device_activate || "/oauth/device/activate"));
                  load();
                } catch (e) { error(e.message); } finally { codeBtn.disabled = false; }
              };
              line.append(codeBtn);
            }
            if (p.status === "active") {
              const suspBtn = el("button", "secondary-button", "Suspend"); suspBtn.type = "button";
              suspBtn.onclick = async () => {
                suspBtn.disabled = true;
                try {
                  await shell.api.post("/control/api/access", { action: "set_pc_status", pc_id: p.pc_id, status: "suspended" });
                  showToast("PC suspended (device key blocked immediately)");
                  load();
                } catch (e) { error(e.message); } finally { suspBtn.disabled = false; }
              };
              line.append(suspBtn);
            }
            if (p.status !== "revoked") {
              const revBtn = el("button", "secondary-button", "Revoke"); revBtn.type = "button";
              revBtn.onclick = () => {
                const doRevoke = async () => {
                  revBtn.disabled = true;
                  try {
                    await shell.api.post("/control/api/access", { action: "set_pc_status", pc_id: p.pc_id, status: "revoked" });
                    showToast("PC revoked & device keys invalidated");
                    load();
                  } catch (e) { error(e.message); } finally { revBtn.disabled = false; }
                };
                if (confirmInline) confirmInline(revBtn, "Confirm revoke", doRevoke); else doRevoke();
              };
              line.append(revBtn);
            }
            pcsPanel.body.append(line);
          }
        } catch (e) {
          if (!shell.state.isStale(token)) {
            empty(settingsPanel.body, "Access & Devices unavailable", e.message);
            const retryRow = el("div", "panel-error-actions");
            const retryBtn = el("button", "secondary-button", "Retry");
            retryBtn.type = "button";
            retryBtn.onclick = () => {
              [settingsPanel, oauthPanel, usersPanel, keysPanel, pcsPanel].forEach((p) => loadText(p.body));
              load();
            };
            retryRow.append(retryBtn);
            settingsPanel.body.append(retryRow);
            [oauthPanel, usersPanel, keysPanel, pcsPanel].forEach((p) => {
              empty(p.body, "Could not load section", e.message);
            });
          }
        }
      }
      async function loadProfiles(selectedUser) {
        try {
          const qs = selectedUser ? ("?user=" + encodeURIComponent(selectedUser)) : "";
          const pdata = await shell.api.get("/control/api/user-profiles" + qs);
          if (shell.state.isStale(token)) return;
          profilesPanel.body.replaceChildren();
          const names = pdata.profiles || [];
          const active = pdata.profile || {};
          const picker = el("select", "field");
          const newOpt = el("option", "", "-- Create / select profile --");
          newOpt.value = "";
          picker.append(newOpt);
          names.forEach((n) => {
            const opt = el("option", "", n + ".config");
            opt.value = n;
            if (selectedUser && selectedUser === n) opt.selected = true;
            picker.append(opt);
          });
          picker.onchange = () => { if (picker.value) loadProfiles(picker.value); };

          const form = el("form", "config-form");
          const uidIn = el("input", "field"); uidIn.required = true; uidIn.placeholder = "alice"; uidIn.value = active.user_id || selectedUser || "";
          const dnIn = el("input", "field"); dnIn.placeholder = "Display Name"; dnIn.value = active.display_name || "";
          const wsIn = el("input", "field"); wsIn.placeholder = "main"; wsIn.value = active.preferred_workspace || "";
          const mIn = el("input", "field"); mIn.placeholder = "main"; mIn.value = active.preferred_machine || "";
          const themeSel = el("select", "field");
          ["dark", "light", "system"].forEach((t) => {
            const o = el("option", "", t); o.value = t;
            if ((active.ui_preferences && active.ui_preferences.theme) === t) o.selected = true;
            themeSel.append(o);
          });
          const saveBtn = el("button", "primary-button", "Save Profile"); saveBtn.type = "submit";
          append(
            form,
            fieldLabel("Existing profiles (" + names.length + ")", picker),
            fieldLabel("Profile name (<user_name>)", uidIn),
            fieldLabel("Display name", dnIn),
            fieldLabel("Preferred workspace", wsIn),
            fieldLabel("Preferred machine", mIn),
            fieldLabel("UI theme", themeSel),
            el("div", "form-actions")
          );
          form.lastChild.append(saveBtn);
          form.onsubmit = async (ev) => {
            ev.preventDefault(); saveBtn.disabled = true; error("");
            try {
              const uid = uidIn.value.trim();
              const res = await shell.api.post("/control/api/user-profiles", {
                action: "save",
                user_id: uid,
                profile: {
                  display_name: dnIn.value.trim() || uid,
                  preferred_workspace: wsIn.value.trim(),
                  preferred_machine: mIn.value.trim(),
                  ui_preferences: { theme: themeSel.value },
                },
              });
              showToast("Saved " + (res.saved || (uid + ".config")));
              loadProfiles(uid);
            } catch (e) { error(e.message); } finally { saveBtn.disabled = false; }
          };
          profilesPanel.body.append(note("Stored outside Git in: " + (pdata.storage_dir || "<install_root>/config/users")), form);
        } catch (e) {
          if (!shell.state.isStale(token)) empty(profilesPanel.body, "User profiles unavailable", e.message);
        }
      }

      load();
      loadProfiles("");
    },
  });
})();
