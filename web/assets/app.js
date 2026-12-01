/* Auto-Reporter web app. No build step; plain DOM APIs, text set with textContent only. */
(function () {
  "use strict";

  var state = { me: null, setup: null };
  var appEl = document.getElementById("app");
  var toastEl = document.getElementById("toast");
  var toastTimer = null;

  // ---------------------------------------------------------------- helpers

  function h(tag, attrs) {
    var el = document.createElement(tag);
    var children = Array.prototype.slice.call(arguments, 2);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "class") el.className = value;
        else if (key === "text") el.textContent = value;
        else if (key.indexOf("on") === 0) el.addEventListener(key.slice(2), value);
        else if (value === true) el.setAttribute(key, "");
        else el.setAttribute(key, String(value));
      });
    }
    children.forEach(function append(child) {
      if (child === null || child === undefined || child === false) return;
      if (Array.isArray(child)) child.forEach(append);
      else el.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return el;
  }

  // replaceChildren() would render null as the text "null"; skip empty slots.
  function set(el) {
    var kids = Array.prototype.slice.call(arguments, 1).filter(function (k) { return k !== null && k !== undefined && k !== false && k !== ""; });
    el.replaceChildren.apply(el, [].concat.apply([], kids));
  }

  function toast(message, isError) {
    toastEl.textContent = message;
    toastEl.className = "toast" + (isError ? " error" : "");
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.hidden = true; }, isError ? 6000 : 3000);
  }

  function alertBox(kind, message) {
    return h("div", { class: "alert alert-" + kind, role: kind === "error" ? "alert" : "status", text: message });
  }

  function formatDate(iso) {
    if (!iso) return "";
    // The API returns naive UTC timestamps.
    var date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
    return isNaN(date) ? iso : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }

  function errorMessage(body, status) {
    if (body && typeof body.detail === "string") return body.detail;
    if (body && Array.isArray(body.detail) && body.detail.length) {
      return body.detail.map(function (d) { return (d.msg || "").replace(/^Value error, /, ""); }).join(". ");
    }
    if (status === 0) return "Can't reach the server. Check your connection and try again.";
    return "Something went wrong (" + status + "). Try again.";
  }

  function api(method, path, body) {
    var headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (method !== "GET" && state.me) headers["X-CSRF-Token"] = state.me.csrf_token;
    return fetch("/api/v1" + path, {
      method: method,
      headers: headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body)
    }).catch(function () {
      throw { status: 0, message: errorMessage(null, 0) };
    }).then(function (response) {
      return response.json().catch(function () { return null; }).then(function (data) {
        if (response.status === 401 && path !== "/account/login") {
          state.me = null;
          renderAuth("signin", "Your session ended. Sign in again.");
          throw { status: 401, message: "Signed out" };
        }
        if (!response.ok) throw { status: response.status, message: errorMessage(data, response.status) };
        return data;
      });
    });
  }

  function busy(button, label) {
    var original = button.textContent;
    button.disabled = true;
    button.textContent = label;
    return function () { button.disabled = false; button.textContent = original; };
  }

  // ------------------------------------------------------------------ auth

  function renderAuth(mode, notice) {
    var errorSlot = h("div");
    var signup = mode === "signup";

    function field(id, label, type, extra) {
      return h("div", { class: "field" },
        h("label", { for: id, text: label }),
        h("input", Object.assign({ id: id, name: id, type: type, required: true }, extra || {})));
    }

    var form = h("form", { novalidate: true },
      signup ? field("name", "Your name", "text", { autocomplete: "name", maxlength: 120 }) : null,
      signup ? field("org", "Team or company name", "text", { autocomplete: "organization", maxlength: 120 }) : null,
      field("email", "Work email", "email", { autocomplete: "email" }),
      field("password", "Password", "password", {
        autocomplete: signup ? "new-password" : "current-password",
        minlength: signup ? 10 : null
      }),
      signup ? h("p", { class: "hint", text: "At least 10 characters." }) : null,
      h("div", { class: "field" }),
      h("button", { class: "primary", type: "submit", style: "width:100%", text: signup ? "Create account" : "Sign in" })
    );

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      errorSlot.textContent = "";
      var get = function (id) { return form.querySelector("#" + id).value; };
      var payload = signup
        ? { name: get("name"), organization_name: get("org"), email: get("email"), password: get("password") }
        : { email: get("email"), password: get("password") };
      var done = busy(form.querySelector("button[type=submit]"), signup ? "Creating account…" : "Signing in…");
      api("POST", signup ? "/account/signup" : "/account/login", payload)
        .then(function (me) {
          state.me = me;
          location.hash = signup ? "#/setup" : (location.hash && location.hash !== "#/" ? location.hash : "#/reports");
          route();
        })
        .catch(function (err) { done(); errorSlot.appendChild(alertBox("error", err.message)); });
    });

    var tabs = h("div", { class: "tabs", role: "tablist" },
      h("button", { type: "button", role: "tab", "aria-selected": String(!signup), text: "Sign in", onclick: function () { renderAuth("signin"); } }),
      h("button", { type: "button", role: "tab", "aria-selected": String(signup), text: "Create account", onclick: function () { renderAuth("signup"); } })
    );

    set(appEl, 
      h("div", { class: "auth" },
        h("div", { class: "auth-card" },
          h("div", { class: "brand" }, h("div", { class: "logo", "aria-hidden": "true", text: "A" }), h("h1", { text: "Auto-Reporter" })),
          h("div", { class: "card" },
            h("p", { class: "muted small", style: "margin-bottom:16px", text: "Turn your team's Slack conversations into status reports you can check and share." }),
            tabs,
            notice ? alertBox("warn", notice) : null,
            errorSlot,
            form)))
    );
    var first = form.querySelector("input");
    if (first) first.focus();
  }

  function signOut() {
    api("POST", "/account/logout").catch(function () {}).then(function () {
      state.me = null;
      location.hash = "";
      renderAuth("signin");
    });
  }

  // ----------------------------------------------------------------- shell

  var NAV = [
    { hash: "#/reports", label: "Reports" },
    { hash: "#/new", label: "New report" },
    { hash: "#/setup", label: "Setup" }
  ];

  function shell(active, content) {
    var nav = h("nav", { "aria-label": "Main" }, NAV.map(function (item) {
      return h("a", { href: item.hash, "aria-current": item.hash === active ? "page" : null, text: item.label });
    }));
    set(appEl, 
      h("header", { class: "topbar" },
        h("div", { class: "topbar-inner" },
          h("div", { class: "brand" }, h("div", { class: "logo", "aria-hidden": "true", text: "A" }),
            h("div", null, h("strong", { text: "Auto-Reporter" }), h("div", { class: "org", text: state.me.organization.name }))),
          nav,
          h("div", { class: "user" },
            h("span", { class: "muted", text: state.me.account.email }),
            h("button", { type: "button", class: "ghost", text: "Sign out", onclick: signOut })))),
      h("main", null, content)
    );
    var heading = appEl.querySelector("main h1");
    if (heading) { heading.setAttribute("tabindex", "-1"); heading.focus({ preventScroll: true }); }
  }

  function pageHead(title, subtitle, action) {
    return h("div", { class: "page-head" },
      h("div", null, h("h1", { text: title }), subtitle ? h("p", { class: "muted", text: subtitle }) : null),
      action || null);
  }

  // ----------------------------------------------------------------- setup

  function renderSetup() {
    var body = h("div", null, h("p", { class: "muted", text: "Loading your setup…" }));
    shell("#/setup", [pageHead("Set up Auto-Reporter", "Four steps to your first report from Slack."), body]);

    var params = new URLSearchParams(location.hash.split("?")[1] || "");
    var notice = params.get("slack") === "connected" ? alertBox("ok", "Slack is connected.") : null;

    api("GET", "/account/setup").then(function (setup) {
      state.setup = setup;
      var connected = setup.slack_connected;
      var picked = setup.channels_selected.length > 0;
      var synced = setup.messages_synced > 0;
      var reported = setup.reports > 0;

      function step(n, title, status, children) {
        return h("li", { class: "step " + status },
          h("div", { class: "badge", "aria-hidden": "true", text: status === "done" ? "✓" : String(n) }),
          h("div", { class: "step-body" },
            h("h2", null, title, status === "done" ? h("span", { class: "sr-only", text: " (done)" }) : null),
            children));
      }

      var connectChildren;
      if (connected) {
        connectChildren = h("p", { class: "muted", text: "Connected to " + (setup.workspace_name || "your Slack workspace") + "." });
      } else if (!setup.slack_app_configured) {
        connectChildren = [
          h("p", { class: "muted", text: "Your administrator needs to add the Slack app credentials to the server before you can connect." }),
          h("p", { class: "hint", text: "Set SLACK_CLIENT_ID, SLACK_CLIENT_SECRET, SLACK_REDIRECT_URI and TOKEN_ENCRYPTION_KEY. Until then you can still paste a conversation under New report." })
        ];
      } else {
        connectChildren = [
          h("p", { class: "muted", text: "Allow Auto-Reporter to read the channels you choose and post reports. You can disconnect at any time." }),
          h("a", { class: "button primary", href: "/api/v1/auth/slack/install", text: "Connect Slack" })
        ];
      }

      var channelArea = h("div");
      var syncArea = h("div");

      var steps = h("ol", { class: "steps" },
        step(1, "Connect your Slack workspace", connected ? "done" : "current", connectChildren),
        step(2, "Choose channels to report on", !connected ? "locked" : (picked ? "done" : "current"), channelArea),
        step(3, "Bring in recent messages", !picked ? "locked" : (synced ? "done" : "current"), syncArea),
        step(4, "Create your first report", !synced ? "locked" : (reported ? "done" : "current"),
          synced ? h("a", { class: "button" + (reported ? "" : " primary"), href: "#/new", text: reported ? "Create another report" : "Create a report" })
            : h("p", { class: "muted", text: "Available once messages are synced." }))
      );

      if (connected) renderChannelPicker(channelArea, setup);
      else channelArea.appendChild(h("p", { class: "muted", text: "Available once Slack is connected." }));

      if (picked) {
        var summary = h("p", { class: "muted", text: synced
          ? setup.messages_synced + " messages synced from " + setup.channels_selected.map(function (c) { return "#" + c.name; }).join(", ") + "."
          : "Nothing synced yet." });
        var syncButton = h("button", { type: "button", class: synced ? "" : "primary", text: synced ? "Sync again" : "Sync now" });
        syncButton.addEventListener("click", function () {
          var done = busy(syncButton, "Syncing…");
          api("POST", "/sync/start").then(function (result) {
            var failed = result.results.filter(function (r) { return r.status !== "completed"; });
            if (failed.length) toast("Couldn't sync #" + failed[0].channel_name + ": " + (failed[0].error || "unknown error"), true);
            else toast("Synced " + result.results.reduce(function (n, r) { return n + (r.new_messages || 0); }, 0) + " new messages.");
            renderSetup();
          }).catch(function (err) { done(); toast(err.message, true); });
        });
        syncArea.append(summary, syncButton);
      } else {
        syncArea.appendChild(h("p", { class: "muted", text: "Available once you choose channels." }));
      }

      set(body, notice, h("div", { class: "card" }, steps),
        h("p", { class: "hint", style: "margin-top:14px", text: "Prefer not to connect Slack yet? You can paste a conversation under New report." }));
    }).catch(function (err) { if (err.status !== 401) set(body, alertBox("error", err.message)); });
  }

  function renderChannelPicker(container, setup) {
    set(container, h("p", { class: "muted", text: "Loading channels from Slack…" }));
    api("GET", "/slack/channels").then(function (data) {
      if (!data.channels.length) {
        set(container, h("p", { class: "muted", text: "No channels found. Check that the Slack app is installed in your workspace." }));
        return;
      }
      var list = h("div", { class: "channel-list", role: "group", "aria-label": "Channels" }, data.channels.map(function (c) {
        return h("label", null,
          h("input", { type: "checkbox", value: c.id, checked: c.is_selected }),
          (c.is_private ? "🔒 " : "#") + c.name);
      }));
      var save = h("button", { type: "button", class: setup.channels_selected.length ? "" : "primary", text: "Save channels" });
      save.addEventListener("click", function () {
        var ids = Array.prototype.map.call(list.querySelectorAll("input:checked"), function (i) { return Number(i.value); });
        if (!ids.length) { toast("Choose at least one channel.", true); return; }
        var done = busy(save, "Saving…");
        api("POST", "/slack/channels/select", { channel_ids: ids }).then(function (result) {
          if (result.join_errors.length) toast("Saved, but couldn't join #" + result.join_errors[0].channel + " (" + result.join_errors[0].error + ").", true);
          else toast("Channels saved.");
          renderSetup();
        }).catch(function (err) { done(); toast(err.message, true); });
      });
      set(container, list,
        h("p", { class: "hint", text: "Public channels are joined automatically. For private channels, type /invite @Auto-Reporter in Slack first." }),
        save);
    }).catch(function (err) { if (err.status !== 401) set(container, alertBox("error", err.message)); });
  }

  // -------------------------------------------------------------- new report

  function parsePasted(text) {
    return text.split(/\r?\n/).map(function (line) { return line.trim(); }).filter(Boolean).map(function (line) {
      var match = line.match(/^@?([\w.\- ]{1,40}?)\s*:\s+(.+)$/);
      return match ? { user: match[1].trim(), text: match[2] } : { user: null, text: line };
    });
  }

  function periodToggle(name) {
    return h("div", { class: "row", role: "radiogroup", "aria-label": "Period" },
      h("label", { class: "row", style: "font-weight:450" }, h("input", { type: "radio", name: name, value: "daily", checked: true }), "Last 24 hours"),
      h("label", { class: "row", style: "font-weight:450" }, h("input", { type: "radio", name: name, value: "weekly" }), "Last 7 days"));
  }

  function renderNew() {
    var channelCard = h("div", { class: "card stack" }, h("h2", { text: "From a Slack channel" }), h("p", { class: "muted", text: "Loading…" }));
    var pasteError = h("div");
    var textarea = h("textarea", { id: "paste", placeholder: "alice: We're blocked on the staging certificate.\nsam: I'll renew it today.\nalice: Decision: we ship on Thursday." });
    var title = h("input", { id: "paste-title", type: "text", maxlength: 200, placeholder: "e.g. Launch sync, 3 March" });
    var pasteButton = h("button", { type: "button", class: "primary", text: "Create report" });

    pasteButton.addEventListener("click", function () {
      pasteError.textContent = "";
      var messages = parsePasted(textarea.value);
      if (!messages.length) { pasteError.appendChild(alertBox("error", "Paste at least one message.")); return; }
      if (messages.length > 500) { pasteError.appendChild(alertBox("error", "Paste at most 500 messages at a time.")); return; }
      var done = busy(pasteButton, "Creating…");
      var type = document.querySelector("input[name=paste-period]:checked").value;
      api("POST", "/reports/from-text", { messages: messages, report_type: type, title: title.value.trim() || null })
        .then(function (data) { location.hash = "#/reports/" + data.report_id; })
        .catch(function (err) { done(); pasteError.appendChild(alertBox("error", err.message)); });
    });

    var pasteCard = h("div", { class: "card stack" },
      h("h2", { text: "Paste a conversation" }),
      h("p", { class: "muted", text: "Copy messages from Slack, email or meeting notes. Put one message per line, as name: message." }),
      pasteError,
      h("div", null, h("label", { for: "paste-title", text: "Title (optional)" }), title),
      h("div", null, h("label", { for: "paste", text: "Messages" }), textarea),
      periodToggle("paste-period"),
      h("div", null, pasteButton));

    shell("#/new", [pageHead("New report", "Each item links back to the message it came from, so you can check it."),
      h("div", { class: "cols" }, channelCard, pasteCard)]);

    api("GET", "/account/setup").then(function (setup) {
      if (!setup.channels_selected.length) {
        set(channelCard, h("h2", { text: "From a Slack channel" }),
          h("p", { class: "muted", text: setup.slack_connected ? "Choose which channels to report on first." : "Connect Slack to report on your channels automatically." }),
          h("a", { class: "button primary", href: "#/setup", text: "Go to setup" }));
        return;
      }
      var select = h("select", { id: "channel" }, setup.channels_selected.map(function (c) { return h("option", { value: c.id, text: "#" + c.name }); }));
      var err = h("div");
      var go = h("button", { type: "button", class: "primary", text: "Create report" });
      go.addEventListener("click", function () {
        err.textContent = "";
        var type = document.querySelector("input[name=channel-period]:checked").value;
        var done = busy(go, "Creating…");
        api("POST", "/sync/start?channel_id=" + encodeURIComponent(select.value))
          .then(function () { return api("POST", "/reports/" + type + "?regenerate=true&channel_id=" + encodeURIComponent(select.value)); })
          .then(function (data) { location.hash = "#/reports/" + data.report_id; })
          .catch(function (e) { done(); err.appendChild(alertBox("error", e.message)); });
      });
      set(channelCard, h("h2", { text: "From a Slack channel" }),
        h("p", { class: "muted", text: "Pulls the latest messages from Slack, then builds the report." }),
        err,
        h("div", null, h("label", { for: "channel", text: "Channel" }), select),
        periodToggle("channel-period"),
        h("div", null, go));
    }).catch(function (e) { if (e.status !== 401) channelCard.appendChild(alertBox("error", e.message)); });
  }

  // ---------------------------------------------------------------- reports

  function renderReports() {
    var body = h("div", { class: "card" }, h("p", { class: "muted", text: "Loading reports…" }));
    shell("#/reports", [pageHead("Reports", null, h("a", { class: "button primary", href: "#/new", text: "New report" })), body]);

    api("GET", "/reports?limit=100").then(function (data) {
      if (!data.reports.length) {
        set(body, h("div", { class: "empty" },
          h("h2", { text: "No reports yet" }),
          h("p", { text: "Connect Slack and choose a channel, or paste a conversation to get started." }),
          h("div", { class: "row", style: "justify-content:center" },
            h("a", { class: "button primary", href: "#/setup", text: "Set up Slack" }),
            h("a", { class: "button", href: "#/new", text: "Paste a conversation" }))));
        return;
      }
      set(body, h("table", null,
        h("thead", null, h("tr", null, h("th", { text: "Report" }), h("th", { text: "Period" }), h("th", { text: "Items" }), h("th", { text: "Created" }))),
        h("tbody", null, data.reports.map(function (r) {
          var counts = (r.report_data && r.report_data.counts) || {};
          var total = Object.keys(counts).reduce(function (n, k) { return n + counts[k]; }, 0);
          return h("tr", null,
            h("td", null, h("a", { href: "#/reports/" + r.id, text: r.title || "Report" }), h("div", { class: "muted small", text: r.executive_summary || "" })),
            h("td", null, h("span", { class: "pill", text: r.report_type === "weekly" ? "7 days" : "24 hours" })),
            h("td", { text: String(total) }),
            h("td", { class: "muted small", text: formatDate(r.generated_at) }));
        }))));
    }).catch(function (err) { if (err.status !== 401) set(body, alertBox("error", err.message)); });
  }

  var CATEGORIES = [
    ["blocker", "Blockers"], ["action_item", "Action items"], ["decision", "Decisions"],
    ["bug", "Bugs"], ["feature_request", "Feature requests"]
  ];

  function renderReport(id) {
    var body = h("div", null, h("p", { class: "muted", text: "Loading report…" }));
    shell("#/reports", body);
    var data = null;
    var editingId = null;

    function itemPath(item) { return "/reports/" + id + "/items/" + item.id; }

    function patch(item, changes) {
      return api("PATCH", itemPath(item), changes).then(function (res) { Object.assign(item, res.item); })
        .catch(function (err) { if (err.status !== 401) { toast(err.message, true); load(); } });
    }

    function confidence(value) {
      if (typeof value !== "number") return null;
      var pct = Math.round(Math.max(0, Math.min(1, value)) * 100);
      var meaning = data.report.report_data && data.report.report_data.mode === "ai" ? "as reported by the model" : "how strong the wording cue was, not a probability";
      return h("span", { class: "conf", title: pct + "% confidence: " + meaning },
        h("span", { class: "bar", "aria-hidden": "true" }, h("span", { style: "width:" + pct + "%" })), pct + "%");
    }

    function itemRow(item, list) {
      var row = h("div", { class: "item" + (item.done ? " done" : "") + (item.status === "flagged" ? " flagged" : "") });
      var check = h("input", { type: "checkbox", checked: item.done, "aria-label": "Done: " + item.description });
      check.addEventListener("change", function () { item.done = check.checked; draw(); patch(item, { done: item.done }); });

      var main = h("div", { class: "item-main" });
      if (editingId === item.id) {
        var input = h("textarea", { "aria-label": "Edit item", style: "min-height:80px" });
        input.value = item.description;
        main.append(input, h("div", { class: "actions" },
          h("button", { type: "button", class: "primary", text: "Save", onclick: function () {
            var text = input.value.trim();
            if (!text) { toast("The item can't be empty.", true); return; }
            item.description = text; editingId = null; draw(); patch(item, { description: text });
          } }),
          h("button", { type: "button", text: "Cancel", onclick: function () { editingId = null; draw(); } })));
        setTimeout(function () { input.focus(); }, 0);
      } else {
        var source = (item.source_references || [])[0];
        main.append(
          h("div", { class: "desc", text: item.description }),
          h("div", { class: "meta" },
            item.assignee ? h("span", { text: "Owner: " + item.assignee }) : null,
            confidence(item.confidence),
            item.status === "flagged" ? h("span", { text: "Marked as wrong" }) : null),
          source && source.quote ? h("div", { class: "quote" },
            h("strong", { text: (source.speaker || "Someone") + ": " }), source.quote) : null,
          h("div", { class: "actions" },
            h("button", { type: "button", text: "Edit", onclick: function () { editingId = item.id; draw(); } }),
            h("button", { type: "button", text: "Move up", "aria-label": "Move up", onclick: function () { move(item, list, -1); } }),
            h("button", { type: "button", text: "Move down", "aria-label": "Move down", onclick: function () { move(item, list, 1); } }),
            h("button", { type: "button", text: item.status === "flagged" ? "Marked wrong" : "Wrong?", disabled: item.status === "flagged", onclick: function () {
              api("POST", itemPath(item) + "/correction", { verdict: "wrong" }).then(function () {
                item.status = "flagged"; draw(); toast("Thanks. This helps improve the reports.");
              }).catch(function (err) { if (err.status !== 401) toast(err.message, true); });
            } }),
            h("button", { type: "button", class: "danger", text: "Delete", onclick: function () {
              data.items.splice(data.items.indexOf(item), 1); draw();
              api("DELETE", itemPath(item)).catch(function (err) { if (err.status !== 401) { toast(err.message, true); load(); } });
            } })));
      }
      row.append(h("div", { class: "item-top" }, check, main));
      return row;
    }

    function move(item, group, direction) {
      var at = group.indexOf(item);
      var target = group[at + direction];
      if (!target) return;
      var a = data.items.indexOf(item), b = data.items.indexOf(target);
      data.items[a] = target; data.items[b] = item;
      draw();
      Promise.all(data.items.map(function (entry, position) {
        if (entry.position === position) return null;
        entry.position = position;
        return api("PATCH", itemPath(entry), { position: position });
      })).catch(function (err) { if (err.status !== 401) { toast(err.message, true); load(); } });
    }

    function exportDialog(format) {
      api("GET", "/reports/" + id + "/export?format=" + format).then(function (res) {
        var text = h("textarea", { readonly: true, "aria-label": "Exported report" });
        text.value = res.content;
        var dialog = h("dialog", { "aria-label": "Export" },
          h("div", { class: "dialog-head" }, h("h2", { text: "Export" }), h("span", { class: "spacer" }),
            h("button", { type: "button", text: "Copy", onclick: function () {
              (navigator.clipboard ? navigator.clipboard.writeText(res.content) : Promise.reject())
                .then(function () { toast("Copied."); }, function () { text.select(); toast("Press Ctrl+C (Cmd+C) to copy."); });
            } }),
            h("button", { type: "button", text: "Download", onclick: function () {
              var link = h("a", { href: URL.createObjectURL(new Blob([res.content], { type: "text/plain" })), download: res.filename });
              document.body.appendChild(link); link.click(); link.remove();
            } }),
            h("button", { type: "button", text: "Close", onclick: function () { dialog.close(); } })),
          text);
        dialog.addEventListener("close", function () { dialog.remove(); });
        document.body.appendChild(dialog);
        dialog.showModal();
      }).catch(function (err) { if (err.status !== 401) toast(err.message, true); });
    }

    function sendControls() {
      var wrap = h("div", { class: "row" });
      api("GET", "/account/setup").then(function (setup) {
        if (!setup.channels_selected.length) {
          wrap.append(h("span", { class: "muted small", text: "Connect Slack to post reports to a channel." }));
          return;
        }
        var select = h("select", { "aria-label": "Slack channel", style: "width:auto" }, setup.channels_selected.map(function (c) {
          return h("option", { value: c.id, selected: data.report.channel_id === c.id, text: "#" + c.name });
        }));
        var send = h("button", { type: "button", text: "Post to Slack" });
        send.addEventListener("click", function () {
          var done = busy(send, "Posting…");
          api("POST", "/slack/post", { report_id: Number(id), channel_id: Number(select.value) })
            .then(function (res) { done(); toast("Posted to #" + res.channel + "."); })
            .catch(function (err) { done(); if (err.status !== 401) toast(err.message, true); });
        });
        wrap.append(select, send);
      }).catch(function () {});
      return wrap;
    }

    function draw() {
      var report = data.report;
      var meta = report.report_data || {};
      var groups = CATEGORIES.map(function (pair) {
        var list = data.items.filter(function (i) { return i.category === pair[0]; });
        if (!list.length) return null;
        return h("section", { class: "group" }, h("h3", { text: pair[1] + " (" + list.length + ")" }),
          list.map(function (item) { return itemRow(item, list); }));
      }).filter(Boolean);

      var provenance = meta.mode === "ai"
        ? "Written by " + report.ai_provider + (report.ai_model ? " (" + report.ai_model + ")" : "") + " from " + (meta.message_count || 0) + " messages. Check items against their quotes."
        : "Built with Auto-Reporter's rules from " + (meta.message_count || 0) + " messages. No AI model was used.";

      set(body, 
        h("p", { class: "small" }, h("a", { href: "#/reports", text: "← All reports" })),
        pageHead(report.title || "Report", formatDate(report.generated_at) + " · " + (report.report_type === "weekly" ? "last 7 days" : "last 24 hours")),
        meta.warning ? alertBox("warn", meta.warning) : null,
        h("div", { class: "card" },
          h("p", { text: report.executive_summary || "" }),
          h("p", { class: "muted small", style: "margin-top:6px", text: provenance }),
          groups.length ? groups : h("p", { class: "empty", text: "No blockers, action items, decisions, bugs or feature requests were found." })),
        h("div", { class: "card row" },
          h("strong", { text: "Share" }),
          h("button", { type: "button", text: "Markdown", onclick: function () { exportDialog("markdown"); } }),
          h("button", { type: "button", text: "Slack text", onclick: function () { exportDialog("slack"); } }),
          h("button", { type: "button", text: "Email", onclick: function () { exportDialog("email"); } }),
          h("span", { class: "spacer" }),
          sendControls(),
          h("button", { type: "button", class: "danger", text: "Delete report", onclick: function () {
            if (!window.confirm("Delete this report? This can't be undone.")) return;
            api("DELETE", "/reports/" + id).then(function () { toast("Report deleted."); location.hash = "#/reports"; })
              .catch(function (err) { if (err.status !== 401) toast(err.message, true); });
          } }))
      );
    }

    function load() {
      api("GET", "/reports/" + encodeURIComponent(id)).then(function (res) { data = res; draw(); })
        .catch(function (err) {
          if (err.status === 401) return;
          set(body, alertBox("error", err.status === 404 ? "This report doesn't exist or isn't in your organization." : err.message),
            h("a", { class: "button", href: "#/reports", text: "Back to reports" }));
        });
    }
    load();
  }

  // ----------------------------------------------------------------- router

  function route() {
    if (!state.me) return;
    var path = location.hash.replace(/^#/, "").split("?")[0] || "/";
    var match = path.match(/^\/reports\/(\d+)$/);
    if (match) return renderReport(match[1]);
    if (path === "/setup") return renderSetup();
    if (path === "/new") return renderNew();
    if (path === "/reports") return renderReports();
    // Default: new customers land on setup, returning ones on their reports.
    api("GET", "/account/setup").then(function (setup) {
      location.replace(setup.reports || setup.channels_selected.length ? "#/reports" : "#/setup");
    }).catch(function () {});
  }

  window.addEventListener("hashchange", route);

  // Slack OAuth returns to /ui/?slack=connected; carry that into the setup screen.
  if (new URLSearchParams(location.search).get("slack") === "connected") {
    history.replaceState(null, "", "/ui/#/setup?slack=connected");
  }

  fetch("/api/v1/account/me", { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (response) { return response.ok ? response.json() : null; })
    .catch(function () { return null; })
    .then(function (me) {
      if (!me) { renderAuth("signin"); return; }
      state.me = me;
      route();
    });
})();
