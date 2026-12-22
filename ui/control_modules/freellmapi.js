"use strict";
(function () {
  const shell = window.BirdEyeShell;
  if (!shell) return;

  const {
    el,
    append,
    panel,
    row,
    pill,
    note,
    empty,
    fieldLabel,
    loadText,
    showToast,
    error,
    date,
  } = shell.ui;

  const MODULE_ID = "freellmapi";
  const STYLE_ID = "birdeye-freellmapi-card-style";

  function ensureStyles() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = [
      ".fllm-tabs{display:flex;flex-wrap:wrap;gap:4px;padding:3px;border:1px solid #262626;border-radius:8px;background:#111111;margin-bottom:14px;width:fit-content}",
      ".fllm-tab{appearance:none;border:0;border-radius:6px;background:transparent;color:#a8a4a3;font:500 12px/1.2 inherit;padding:7px 12px;cursor:pointer;white-space:nowrap;transition:background .15s,color .15s}",
      ".fllm-tab:hover{color:#f2f0ef}",
      ".fllm-tab[aria-selected='true']{background:#262020;color:#f2f0ef}",
      ".fllm-tab:focus-visible{outline:2px solid #dc2626;outline-offset:2px}",
      ".fllm-grid-2{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}",
      ".fllm-pre{margin:0;padding:12px 14px;border:1px solid #262626;border-radius:8px;background:#0e0e0e;color:#cfcbc9;font:12px/1.55 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;white-space:pre-wrap;overflow-wrap:anywhere;max-height:360px;overflow:auto}",
      ".fllm-pre-text{color:#f2f0ef;font:13px/1.6 inherit}",
      ".fllm-toolbar{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px}",
      ".fllm-table-wrap{overflow-x:auto;border:1px solid #262626;border-radius:8px;background:#111111}",
      ".fllm-table{width:100%;border-collapse:collapse;text-align:left;font-size:12.5px}",
      ".fllm-table th{padding:9px 12px;border-bottom:1px solid #262626;color:#807b7a;font-weight:500;white-space:nowrap}",
      ".fllm-table td{padding:8px 12px;border-bottom:1px solid #1e1e1e;color:#f2f0ef;vertical-align:middle}",
      ".fllm-table tr:last-child td{border-bottom:0}",
      ".fllm-table tr:hover td{background:#181818}",
      ".fllm-mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}",
      ".fllm-muted{color:#807b7a}",
      ".fllm-link-btn{appearance:none;border:0;background:none;color:#e56b6b;font:500 12px/1 inherit;cursor:pointer;padding:4px 6px;border-radius:4px}",
      ".fllm-link-btn:hover{color:#f08a8a;text-decoration:underline}",
      ".fllm-link-btn:focus-visible{outline:2px solid #dc2626;outline-offset:2px}",
      ".fllm-warn-box{border:1px solid rgba(217,160,67,.35);background:#19150e;border-radius:8px;padding:12px 14px;display:flex;flex-direction:column;gap:8px}",
      ".fllm-warn-title{color:#e5b869;font-size:12.5px;font-weight:600;margin:0}",
      ".fllm-err-box{border:1px solid rgba(220,38,38,.35);background:#1c1111;color:#f5a3a3;border-radius:8px;padding:10px 12px;font-size:12.5px;margin-top:10px}",
      ".fllm-meta{font-size:12px;color:#a8a4a3;font-variant-numeric:tabular-nums}",
    ].join("\n");
    document.head.append(style);
  }

  async function rawApi(path, opt) {
    const opts = Object.assign(
      {
        method: "GET",
        cache: "no-store",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
      },
      opt || {},
    );
    const res = await fetch(path, opts);
    const raw = await res.text();
    let data = null;
    if (raw) {
      try {
        data = JSON.parse(raw);
      } catch (_) {
        data = { raw };
      }
    }
    if (!res.ok) {
      const msg =
        (data && data.error && (data.error.message || data.error.type || data.error)) ||
        (data && data.message) ||
        "HTTP " + res.status;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    const ct = res.headers.get("content-type") || "";
    if (!ct.includes("application/json") && data && typeof data === "object" && "raw" in data) {
      throw new Error("Endpoint returned non-JSON response (upstream may not be mounted).");
    }
    return data;
  }

  async function copyText(value, btn, defaultLabel) {
    try {
      await navigator.clipboard.writeText(value);
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = value;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.append(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    if (btn) {
      btn.textContent = "Copied";
      window.setTimeout(() => {
        btn.textContent = defaultLabel || "Copy";
      }, 1600);
    }
    showToast("Copied to clipboard");
  }

  function makeBtn(label, className, onClick) {
    const btn = el("button", className, label);
    btn.type = "button";
    btn.onclick = onClick;
    return btn;
  }

  function normalizeProviders(raw) {
    if (!raw || typeof raw !== "object") return [];
    if (Array.isArray(raw)) {
      return raw.map((item, idx) => {
        if (!item || typeof item !== "object") {
          return { name: "Provider " + (idx + 1), configured: undefined, details: String(item) };
        }
        const name = String(item.name || item.id || item.provider || "Provider " + (idx + 1));
        const configured =
          typeof item.configured === "boolean"
            ? item.configured
            : typeof item.available === "boolean"
              ? item.available
              : typeof item.enabled === "boolean"
                ? item.enabled
                : undefined;
        const parts = [];
        if (typeof item.status === "string") parts.push(item.status);
        if (typeof item.reason === "string") parts.push(item.reason);
        if (typeof item.models === "number") parts.push(item.models + " models");
        if (Array.isArray(item.models)) parts.push(item.models.length + " models");
        return { name, configured, details: parts.join(" · ") || "See raw JSON" };
      });
    }
    return Object.entries(raw).map(([key, val]) => {
      if (val && typeof val === "object") {
        const configured =
          typeof val.configured === "boolean"
            ? val.configured
            : typeof val.available === "boolean"
              ? val.available
              : typeof val.enabled === "boolean"
                ? val.enabled
                : undefined;
        const parts = [];
        if (typeof val.status === "string") parts.push(val.status);
        if (typeof val.reason === "string") parts.push(val.reason);
        if (typeof val.models === "number") parts.push(val.models + " models");
        if (Array.isArray(val.models)) parts.push(val.models.length + " models");
        return { name: key, configured, details: parts.join(" · ") || JSON.stringify(val) };
      }
      return { name: key, configured: typeof val === "boolean" ? val : undefined, details: String(val) };
    });
  }

  shell.registerModule({
    id: MODULE_ID,
    name: "Free LLM API",
    eyebrow: "MULTI-PROVIDER GATEWAY",
    subtitle: "Inspect gateway health, manage API tokens, browse models, test fallback routing, and send chat completions inside BirdEye.",
    desc: "Models, tokens & playground",
    glyph: "tools",
    group: "operations",
    order: 55,
    render(ctx) {
      ensureStyles();
      const { host, token } = ctx;

      const statusPanel = panel(
        "Gateway status",
        "Live status via BirdEye's shared server (no extra port started by this card).",
        "STATUS",
      );
      const workspacePanel = panel(
        "Free LLM API workspace",
        "Requests use BirdEye's same-origin routes (/v1/* and /auth/api-token).",
        "CARD",
      );

      append(host, statusPanel.outer, workspacePanel.outer);
      loadText(statusPanel.body);

      const state = {
        tab: "playground",
        models: [],
        modelsLoaded: false,
        modelsError: "",
        selectedModel: "auto",
        modelFilter: "",
        availFilter: "all",
        prompt: "Hello. Reply briefly.",
        maxTokens: 512,
        outputTab: "message",
        chatResponse: null,
        chatElapsed: null,
        chatError: "",
        chatSending: false,
        providersData: null,
        providersMode: "summary",
        providersError: "",
        fallbackResult: null,
        fallbackError: "",
        tokenLabel: "OpenClaw / API client",
        issuedToken: "",
        tokenError: "",
      };

      // ---- 1. Status panel ----
      function refreshStatus() {
        loadText(statusPanel.body);
        shell.api
          .get("/control/api/integrations")
          .then((data) => {
            if (shell.state.isStale(token)) return;
            const llm = (data && data.freellmapi) || {};
            const ok = Boolean(llm.probe && llm.probe.ok);
            const portLabel = llm.port ? "port " + llm.port : "managed upstream";
            const detail = ok
              ? "Responding via BirdEye proxy (" + portLabel + ")."
              : ((llm.probe && llm.probe.reason) || "Not running") +
                " — start or mount the FreeLLMAPI upstream to enable live completions.";
            statusPanel.body.replaceChildren(
              row(
                "FreeLLMAPI gateway",
                detail,
                ok ? "ONLINE" : "OFFLINE",
                ok ? "good" : "warn",
                "tools",
              ),
              el(
                "p",
                "source-foot",
                "Card hosted inside BirdEye Control Center · Observed " + date(data.observed_at),
              ),
            );
          })
          .catch((e) => {
            if (shell.state.isStale(token)) return;
            empty(statusPanel.body, "Gateway status unavailable", e.message);
          });
      }

      // ---- 2. Models loader ----
      async function loadModels(silent) {
        state.modelsError = "";
        try {
          const data = await rawApi("/v1/models");
          if (shell.state.isStale(token)) return;
          const entries = Array.isArray(data && data.data) ? data.data : [];
          state.models = entries;
          state.modelsLoaded = true;
          if (entries.length > 0 && !entries.some((m) => m.id === state.selectedModel)) {
            const autoItem = entries.find((m) => m.id === "auto");
            state.selectedModel = autoItem ? autoItem.id : entries[0].id;
          }
          if (!silent) showToast("Loaded " + entries.length + " model entries");
        } catch (e) {
          if (shell.state.isStale(token)) return;
          state.modelsError = e.message;
          state.modelsLoaded = true;
          if (!silent) error(e.message);
        }
        renderWorkspace();
      }

      // ---- 3. Tab views ----
      const tabsBar = el("div", "fllm-tabs");
      tabsBar.setAttribute("role", "tablist");
      tabsBar.setAttribute("aria-label", "Free LLM API sections");

      const bodyHost = el("div");
      append(workspacePanel.body, tabsBar, bodyHost);

      const TABS = [
        { id: "playground", label: "Playground" },
        { id: "models", label: "Models" },
        { id: "providers", label: "Providers & Fallback" },
        { id: "tokens", label: "API Tokens" },
      ];

      function renderTabs() {
        tabsBar.replaceChildren();
        TABS.forEach((t) => {
          const btn = el("button", "fllm-tab", t.label);
          btn.type = "button";
          btn.setAttribute("role", "tab");
          btn.setAttribute("aria-selected", state.tab === t.id ? "true" : "false");
          btn.onclick = () => {
            state.tab = t.id;
            renderWorkspace();
          };
          tabsBar.append(btn);
        });
      }

      function renderPlayground() {
        const form = el("form", "config-form");
        const grid = el("div", "fllm-grid-2");

        const modelSel = el("select", "field fllm-mono");
        const list = state.models.length ? state.models.slice() : [{ id: "auto", available: true }];
        list.sort((a, b) => {
          if (a.id === "auto") return -1;
          if (b.id === "auto") return 1;
          const aa = a.available === false ? 1 : 0;
          const bb = b.available === false ? 1 : 0;
          if (aa !== bb) return aa - bb;
          return String(a.id).localeCompare(String(b.id));
        });
        list.forEach((m) => {
          const opt = new Option(
            m.id + (m.available === false ? " (not configured)" : ""),
            m.id,
          );
          if (m.id === state.selectedModel) opt.selected = true;
          modelSel.add(opt);
        });
        modelSel.onchange = () => {
          state.selectedModel = modelSel.value;
        };

        const maxIn = el("input", "field fllm-mono");
        maxIn.type = "number";
        maxIn.min = "1";
        maxIn.max = "8192";
        maxIn.value = String(state.maxTokens);
        maxIn.oninput = () => {
          state.maxTokens = Number(maxIn.value) || 512;
        };

        append(
          grid,
          fieldLabel("Model", modelSel),
          fieldLabel("Max tokens", maxIn),
        );

        const promptArea = el("textarea", "field");
        promptArea.rows = 4;
        promptArea.value = state.prompt;
        promptArea.placeholder = "Write a prompt to send to /v1/chat/completions…";
        promptArea.oninput = () => {
          state.prompt = promptArea.value;
        };

        const actions = el("div", "form-actions");
        const sendBtn = el("button", "primary-button", state.chatSending ? "Sending…" : "Send chat request");
        sendBtn.type = "submit";
        sendBtn.disabled = state.chatSending;
        const refreshModelsBtn = makeBtn("Refresh models", "secondary-button", () => loadModels(false));
        const hint = el("span", "helper-text", "Ctrl + Enter to send");
        append(actions, sendBtn, refreshModelsBtn, hint);

        async function submitChat() {
          const content = state.prompt.trim();
          if (!content || state.chatSending) return;
          state.chatSending = true;
          state.chatError = "";
          renderWorkspace();
          const t0 = performance.now();
          try {
            const data = await rawApi("/v1/chat/completions", {
              method: "POST",
              body: JSON.stringify({
                model: state.selectedModel || "auto",
                messages: [{ role: "user", content }],
                max_tokens: Math.max(1, Math.min(8192, Number(state.maxTokens) || 512)),
              }),
            });
            if (shell.state.isStale(token)) return;
            state.chatResponse = data;
            state.chatElapsed = Math.round(performance.now() - t0);
          } catch (e) {
            if (shell.state.isStale(token)) return;
            state.chatError = e.message;
          } finally {
            state.chatSending = false;
            if (!shell.state.isStale(token)) renderWorkspace();
          }
        }

        promptArea.onkeydown = (ev) => {
          if ((ev.metaKey || ev.ctrlKey) && ev.key === "Enter") {
            ev.preventDefault();
            submitChat();
          }
        };

        form.onsubmit = (ev) => {
          ev.preventDefault();
          submitChat();
        };

        append(form, grid, fieldLabel("Message", promptArea), actions);
        bodyHost.append(form);

        if (state.chatError) {
          bodyHost.append(el("div", "fllm-err-box", "Request error: " + state.chatError));
        }

        if (state.modelsError && !state.models.length) {
          bodyHost.append(
            note("Models endpoint unavailable: " + state.modelsError),
          );
        }

        const outWrap = el("div");
        outWrap.style.marginTop = "16px";
        const bar = el("div", "fllm-toolbar");
        const left = el("div");
        const metaParts = [];
        if (state.chatResponse) {
          if (state.chatResponse.model) metaParts.push(state.chatResponse.model);
          if (state.chatResponse.usage && state.chatResponse.usage.total_tokens != null) {
            metaParts.push(state.chatResponse.usage.total_tokens + " tokens");
          }
          if (state.chatElapsed != null) metaParts.push(state.chatElapsed + " ms");
        }
        left.append(
          el("span", "fllm-meta", metaParts.length ? "Response · " + metaParts.join(" · ") : "Response"),
        );

        const right = el("div", "form-actions");
        const msgTab = makeBtn("Message", state.outputTab === "message" ? "primary-button" : "secondary-button", () => {
          state.outputTab = "message";
          renderWorkspace();
        });
        const jsonTab = makeBtn("Raw JSON", state.outputTab === "json" ? "primary-button" : "secondary-button", () => {
          state.outputTab = "json";
          renderWorkspace();
        });
        append(right, msgTab, jsonTab);

        const msgObj =
          state.chatResponse &&
          state.chatResponse.choices &&
          state.chatResponse.choices[0] &&
          state.chatResponse.choices[0].message;
        const textVal = state.chatResponse
          ? typeof (msgObj && msgObj.content) === "string"
            ? msgObj.content
            : JSON.stringify(msgObj || state.chatResponse, null, 2)
          : "";
        const jsonVal = state.chatResponse ? JSON.stringify(state.chatResponse, null, 2) : "";
        const activeVal = state.outputTab === "json" ? jsonVal : textVal;

        if (state.chatResponse) {
          const copyBtn = makeBtn("Copy", "secondary-button", () => copyText(activeVal, copyBtn, "Copy"));
          right.append(copyBtn);
        }
        append(bar, left, right);

        const pre = el(
          "pre",
          "fllm-pre" + (state.outputTab === "message" && state.chatResponse ? " fllm-pre-text" : ""),
          state.chatResponse
            ? activeVal
            : "Send a message above to inspect the response from /v1/chat/completions.",
        );
        append(outWrap, bar, pre);
        bodyHost.append(outWrap);
      }

      function renderModels() {
        const toolbar = el("div", "fllm-toolbar");
        const search = el("input", "field");
        search.type = "search";
        search.placeholder = "Filter by model ID or provider…";
        search.value = state.modelFilter;
        search.style.maxWidth = "320px";
        search.oninput = () => {
          state.modelFilter = search.value;
          drawTable();
        };

        const controls = el("div", "form-actions");
        ["all", "available", "unconfigured"].forEach((key) => {
          const label = key === "all" ? "All" : key === "available" ? "Available" : "Not configured";
          controls.append(
            makeBtn(label, state.availFilter === key ? "primary-button" : "secondary-button", () => {
              state.availFilter = key;
              renderWorkspace();
            }),
          );
        });
        controls.append(makeBtn("Refresh", "secondary-button", () => loadModels(false)));
        append(toolbar, search, controls);
        bodyHost.append(toolbar);

        if (state.modelsError) {
          bodyHost.append(el("div", "fllm-err-box", state.modelsError));
        }

        const tableWrap = el("div", "fllm-table-wrap");
        tableWrap.style.marginTop = "10px";
        bodyHost.append(tableWrap);

        function drawTable() {
          const q = state.modelFilter.trim().toLowerCase();
          const filtered = state.models.filter((m) => {
            if (state.availFilter === "available" && m.available === false) return false;
            if (state.availFilter === "unconfigured" && m.available !== false) return false;
            if (!q) return true;
            return (
              String(m.id || "").toLowerCase().includes(q) ||
              String(m.provider || m.owned_by || "").toLowerCase().includes(q)
            );
          });

          const table = el("table", "fllm-table");
          const thead = el("thead");
          const hr = el("tr");
          ["Model ID", "Provider", "Status", "Action"].forEach((h) => hr.append(el("th", "", h)));
          thead.append(hr);
          const tbody = el("tbody");

          if (!filtered.length) {
            const tr = el("tr");
            const td = el(
              "td",
              "fllm-muted",
              state.models.length
                ? "No models match your filter."
                : "No models returned by /v1/models.",
            );
            td.colSpan = 4;
            td.style.padding = "18px 12px";
            td.style.textAlign = "center";
            tr.append(td);
            tbody.append(tr);
          } else {
            filtered.forEach((m) => {
              const tr = el("tr");
              const idTd = el("td", "fllm-mono", m.id);
              const provTd = el("td", "fllm-muted", m.provider || m.owned_by || "—");
              const isAvail = m.available !== false;
              const statusTd = el("td", isAvail ? "" : "fllm-muted", isAvail ? "Available" : "Not configured");
              const actTd = el("td");
              const useBtn = el("button", "fllm-link-btn", "Use");
              useBtn.type = "button";
              useBtn.onclick = () => {
                state.selectedModel = m.id;
                state.tab = "playground";
                renderWorkspace();
              };
              actTd.append(useBtn);
              append(tr, idTd, provTd, statusTd, actTd);
              tbody.append(tr);
            });
          }

          append(table, thead, tbody);
          tableWrap.replaceChildren(table);
        }

        drawTable();
      }

      function renderProviders() {
        const bar = el("div", "fllm-toolbar");
        const actions = el("div", "form-actions");
        const loadBtn = makeBtn("Provider status", "primary-button", async () => {
          loadBtn.disabled = true;
          state.providersError = "";
          try {
            const data = await rawApi("/v1/providers/status");
            if (shell.state.isStale(token)) return;
            state.providersData = data && data.providers != null ? data.providers : data;
          } catch (e) {
            if (shell.state.isStale(token)) return;
            state.providersError = e.message;
          } finally {
            loadBtn.disabled = false;
            if (!shell.state.isStale(token)) renderWorkspace();
          }
        });
        const testBtn = makeBtn("Test fallback", "secondary-button", async () => {
          testBtn.disabled = true;
          state.fallbackError = "";
          try {
            const data = await rawApi("/v1/fallback/test", { method: "POST", body: "{}" });
            if (shell.state.isStale(token)) return;
            state.fallbackResult = data;
          } catch (e) {
            if (shell.state.isStale(token)) return;
            state.fallbackError = e.message;
          } finally {
            testBtn.disabled = false;
            if (!shell.state.isStale(token)) renderWorkspace();
          }
        });
        append(actions, loadBtn, testBtn);

        const viewSwitch = el("div", "form-actions");
        if (state.providersData != null) {
          viewSwitch.append(
            makeBtn("Summary", state.providersMode === "summary" ? "primary-button" : "secondary-button", () => {
              state.providersMode = "summary";
              renderWorkspace();
            }),
            makeBtn("JSON", state.providersMode === "json" ? "primary-button" : "secondary-button", () => {
              state.providersMode = "json";
              renderWorkspace();
            }),
          );
        }
        append(bar, actions, viewSwitch);
        bodyHost.append(bar);

        if (state.providersError) {
          bodyHost.append(el("div", "fllm-err-box", "Provider status error: " + state.providersError));
        }

        if (state.providersData != null) {
          if (state.providersMode === "json") {
            const jsonText = JSON.stringify(state.providersData, null, 2);
            const copyBtn = makeBtn("Copy JSON", "secondary-button", () => copyText(jsonText, copyBtn, "Copy JSON"));
            const jbar = el("div", "fllm-toolbar");
            append(jbar, el("span", "fllm-meta", "Provider payload"), copyBtn);
            append(bodyHost, jbar, el("pre", "fllm-pre", jsonText));
          } else {
            const rows = normalizeProviders(state.providersData);
            const wrap = el("div", "fllm-table-wrap");
            const table = el("table", "fllm-table");
            const thead = el("thead");
            const hr = el("tr");
            ["Provider", "State", "Details"].forEach((h) => hr.append(el("th", "", h)));
            thead.append(hr);
            const tbody = el("tbody");
            rows.forEach((item) => {
              const tr = el("tr");
              const stateText =
                item.configured === true
                  ? "Configured"
                  : item.configured === false
                    ? "Not configured"
                    : "—";
              append(
                tr,
                el("td", "fllm-mono", item.name),
                el("td", item.configured === false ? "fllm-muted" : "", stateText),
                el("td", "fllm-muted", item.details),
              );
              tbody.append(tr);
            });
            append(table, thead, tbody);
            wrap.append(table);
            bodyHost.append(wrap);
          }
        } else if (!state.providersError) {
          bodyHost.append(note("Click Provider status to query /v1/providers/status."));
        }

        const fbHead = el("div", "fllm-toolbar");
        fbHead.style.marginTop = "16px";
        fbHead.append(el("span", "fllm-meta", "Fallback test result"));
        if (state.fallbackResult != null) {
          const fbJson = JSON.stringify(state.fallbackResult, null, 2);
          const copyFb = makeBtn("Copy JSON", "secondary-button", () => copyText(fbJson, copyFb, "Copy JSON"));
          fbHead.append(copyFb);
        }
        bodyHost.append(fbHead);

        if (state.fallbackError) {
          bodyHost.append(el("div", "fllm-err-box", "Fallback error: " + state.fallbackError));
        }

        bodyHost.append(
          el(
            "pre",
            "fllm-pre",
            state.fallbackResult != null
              ? JSON.stringify(state.fallbackResult, null, 2)
              : "Run Test fallback to inspect the routing response JSON.",
          ),
        );
      }

      function renderTokens() {
        const form = el("form", "config-form");
        const labelIn = el("input", "field");
        labelIn.type = "text";
        labelIn.value = state.tokenLabel;
        labelIn.placeholder = "OpenClaw / API client";
        labelIn.oninput = () => {
          state.tokenLabel = labelIn.value;
        };
        const actions = el("div", "form-actions");
        const genBtn = el("button", "primary-button", "Generate API token");
        genBtn.type = "submit";
        actions.append(genBtn);
        form.onsubmit = async (ev) => {
          ev.preventDefault();
          genBtn.disabled = true;
          state.tokenError = "";
          try {
            const data = await rawApi("/auth/api-token", {
              method: "POST",
              body: JSON.stringify({ label: state.tokenLabel.trim() || "OpenClaw / API client" }),
            });
            if (shell.state.isStale(token)) return;
            if (data && data.token) {
              state.issuedToken = data.token;
              showToast("API token generated");
            } else {
              state.tokenError = "Response did not include a token.";
            }
          } catch (e) {
            if (shell.state.isStale(token)) return;
            state.tokenError = e.message;
          } finally {
            genBtn.disabled = false;
            if (!shell.state.isStale(token)) renderWorkspace();
          }
        };
        append(form, fieldLabel("Token label", labelIn), actions);
        bodyHost.append(form);

        if (state.tokenError) {
          bodyHost.append(el("div", "fllm-err-box", "Token error: " + state.tokenError));
        }

        if (state.issuedToken) {
          const box = el("div", "fllm-warn-box");
          box.style.marginTop = "14px";
          const top = el("div", "fllm-toolbar");
          top.style.marginBottom = "0";
          const btns = el("div", "form-actions");
          const copyBtn = makeBtn("Copy token", "secondary-button", () =>
            copyText(state.issuedToken, copyBtn, "Copy token"),
          );
          const clearBtn = makeBtn("Hide", "secondary-button", () => {
            state.issuedToken = "";
            renderWorkspace();
          });
          append(btns, copyBtn, clearBtn);
          append(top, el("p", "fllm-warn-title", "Copy this token now. It will not be shown again."), btns);
          append(box, top, el("pre", "fllm-pre", state.issuedToken));
          bodyHost.append(box);
        }

        const curl = [
          "curl -sS " + location.origin + "/v1/chat/completions \\",
          '  -H "Authorization: Bearer ' + (state.issuedToken || "YOUR_API_TOKEN") + '" \\',
          '  -H "Content-Type: application/json" \\',
          "  -d '" +
            JSON.stringify(
              {
                model: state.selectedModel || "auto",
                messages: [{ role: "user", content: "Hello. Reply briefly." }],
                max_tokens: 512,
              },
              null,
              2,
            ) +
            "'",
        ].join("\n");

        const curlHead = el("div", "fllm-toolbar");
        curlHead.style.marginTop = "16px";
        const copyCurl = makeBtn("Copy cURL", "secondary-button", () => copyText(curl, copyCurl, "Copy cURL"));
        append(curlHead, el("span", "fllm-meta", "Quick start (cURL)"), copyCurl);
        append(bodyHost, curlHead, el("pre", "fllm-pre", curl));
      }

      function renderWorkspace() {
        renderTabs();
        bodyHost.replaceChildren();
        if (state.tab === "playground") renderPlayground();
        else if (state.tab === "models") renderModels();
        else if (state.tab === "providers") renderProviders();
        else renderTokens();
      }

      refreshStatus();
      renderWorkspace();
      loadModels(true);
    },
  });
})();
