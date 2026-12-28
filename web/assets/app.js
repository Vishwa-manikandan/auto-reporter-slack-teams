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
        if (response.status === 401 && path !== "/account/login" && path !== "/account/password/change") {
          state.me = null;
          renderAuth("signin", "Your session ended. Sign in again.");
          throw { status: 401, message: "Signed out" };
        }
        if (response.status === 403 && data && typeof data.detail === "string" && data.detail.indexOf("Confirm your email") === 0 && state.me) {
          state.me.account.email_verified = false;
          renderVerifyGate();
          throw { status: 401, message: data.detail };
        }
        if (!response.ok) throw { status: response.status, message: errorMessage(data, response.status) };
        return data;
      });
    });
  }

  function browserZone() {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || null; } catch (e) { return null; }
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
      signup ? h("p", { class: "hint" }, "By creating an account you agree to the ", h("a", { href: "/terms", text: "terms" }), " and ", h("a", { href: "/privacy", text: "privacy policy" }), ".") : null,
      signup ? null : h("p", { class: "small", style: "text-align:right;margin-top:-6px" }, h("a", { href: "#/forgot", text: "Forgot password?" })),
      h("div", { class: "field" }),
      h("button", { class: "primary", type: "submit", style: "width:100%", text: signup ? "Create account" : "Sign in" })
    );

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      errorSlot.textContent = "";
      var get = function (id) { return form.querySelector("#" + id).value; };
      var payload = signup
        ? { name: get("name"), organization_name: get("org"), email: get("email"), password: get("password"), timezone: browserZone() }
        : { email: get("email"), password: get("password") };
      var done = busy(form.querySelector("button[type=submit]"), signup ? "Creating account…" : "Signing in…");
      api("POST", signup ? "/account/signup" : "/account/login", payload)
        .then(function (me) {
          state.me = me;
          var back = location.hash && !isPublicRoute() && location.hash !== "#/" ? location.hash : "";
          if (signup) back = "#/";
          if (location.hash !== (back || "#/")) location.hash = back || "#/";
          else route();
        })
        .catch(function (err) { done(); errorSlot.appendChild(alertBox("error", err.message)); });
    });

    var tabs = h("div", { class: "tabs", role: "tablist" },
      h("button", { type: "button", role: "tab", "aria-selected": String(!signup), text: "Sign in", onclick: function () { renderAuth("signin"); } }),
      h("button", { type: "button", role: "tab", "aria-selected": String(signup), text: "Create account", onclick: function () { renderAuth("signup"); } })
    );

    authPage(
      h("p", { class: "muted small", style: "margin-bottom:16px", text: "Turn your team's Slack conversations into status reports you can check and share." }),
      tabs,
      notice ? alertBox("warn", notice) : null,
      errorSlot,
      form);
    if (location.hash && isPublicRoute()) history.replaceState(null, "", "/ui/");
    var first = form.querySelector("input");
    if (first) first.focus();
  }

  // A centered card for pages people see before (or without) signing in.
  function authPage() {
    var content = Array.prototype.slice.call(arguments);
    set(appEl,
      h("div", { class: "auth" },
        h("div", { class: "auth-card" },
          h("div", { class: "brand" }, h("div", { class: "logo", "aria-hidden": "true", text: "A" }), h("h1", { text: "Auto-Reporter" })),
          h("div", { class: "card" }, content),
          h("p", { class: "auth-foot small muted" }, h("a", { href: "/", text: "About Auto-Reporter" }), " · ", h("a", { href: "/privacy", text: "Privacy" }), " · ", h("a", { href: "/terms", text: "Terms" })))));
  }

  function passwordField(id, label, autocomplete) {
    return h("div", { class: "field" },
      h("label", { for: id, text: label }),
      h("input", { id: id, name: id, type: "password", required: true, minlength: 10, autocomplete: autocomplete || "new-password" }),
      autocomplete === "current-password" ? null : h("p", { class: "hint", text: "At least 10 characters." }));
  }

  function hashParam(name) {
    return new URLSearchParams(location.hash.split("?")[1] || "").get(name);
  }

  function isPublicRoute() {
    return /^#\/(verify|reset|forgot|invite)(\?|$)/.test(location.hash);
  }

  function signedInHome() {
    return h("a", { class: "button primary", href: "#/", style: "width:100%", text: state.me ? "Continue to Auto-Reporter" : "Sign in" });
  }

  // ------------------------------------------------- emailed links (public)

  function renderVerifyLink() {
    var token = hashParam("token");
    authPage(h("h2", { text: "Confirming your email…" }));
    api("POST", "/account/verify", { token: token || "" }).then(function (res) {
      if (state.me && res.signed_in) state.me.account.email_verified = true;
      authPage(
        h("h2", { text: "Email confirmed" }),
        h("p", { class: "muted", style: "margin:8px 0 16px", text: res.email + " is confirmed." + (res.signed_in || state.me ? "" : " Sign in to continue.") }),
        signedInHome());
    }).catch(function (err) {
      authPage(
        h("h2", { text: "We couldn't confirm your email" }),
        alertBox("error", err.message),
        h("p", { class: "muted small", style: "margin-bottom:16px", text: "Sign in and use \u201cSend a new link\u201d to get a fresh one." }),
        signedInHome());
    });
  }

  function renderForgot() {
    var errorSlot = h("div");
    var form = h("form", { novalidate: true },
      h("div", { class: "field" },
        h("label", { for: "email", text: "Email" }),
        h("input", { id: "email", type: "email", required: true, autocomplete: "email" })),
      h("button", { class: "primary", type: "submit", style: "width:100%", text: "Send reset link" }));
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      errorSlot.textContent = "";
      var email = form.querySelector("#email").value.trim();
      if (!email) { errorSlot.appendChild(alertBox("error", "Enter your email address.")); return; }
      var done = busy(form.querySelector("button"), "Sending…");
      api("POST", "/account/password/forgot", { email: email }).then(function () {
        authPage(
          h("h2", { text: "Check your email" }),
          h("p", { class: "muted", style: "margin:8px 0 16px", text: "If " + email + " has an account, we've sent a link to reset the password. It expires in an hour." }),
          h("a", { class: "button", href: "#/", style: "width:100%", text: "Back to sign in" }));
      }).catch(function (err) { done(); errorSlot.appendChild(alertBox("error", err.message)); });
    });
    authPage(
      h("h2", { text: "Reset your password" }),
      h("p", { class: "muted small", style: "margin:6px 0 16px", text: "Enter the email you sign in with and we'll send you a link." }),
      errorSlot, form,
      h("p", { class: "small", style: "margin-top:14px;text-align:center" }, h("a", { href: "#/", text: "Back to sign in" })));
    form.querySelector("input").focus();
  }

  function renderReset() {
    var token = hashParam("token") || "";
    var errorSlot = h("div");
    var form = h("form", { novalidate: true },
      passwordField("password", "New password"),
      passwordField("confirm", "Type it again"),
      h("button", { class: "primary", type: "submit", style: "width:100%", text: "Save new password" }));
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      errorSlot.textContent = "";
      var password = form.querySelector("#password").value;
      if (password !== form.querySelector("#confirm").value) { errorSlot.appendChild(alertBox("error", "The two passwords don't match.")); return; }
      var done = busy(form.querySelector("button"), "Saving…");
      api("POST", "/account/password/reset", { token: token, password: password }).then(function (res) {
        if (res.signed_in) state.me = res;
        toast("Password changed. You're signed in.");
        location.hash = "#/";
        if (!res.signed_in) renderAuth("signin");
      }).catch(function (err) {
        done();
        errorSlot.appendChild(alertBox("error", err.message));
        if (err.status === 400 || err.status === 410) errorSlot.appendChild(h("p", { class: "small" }, h("a", { href: "#/forgot", text: "Get a new reset link" })));
      });
    });
    authPage(h("h2", { text: "Choose a new password" }),
      h("p", { class: "muted small", style: "margin:6px 0 16px", text: "You'll be signed out everywhere else." }),
      errorSlot, form);
    form.querySelector("input").focus();
  }

  function renderInvite() {
    var token = hashParam("token") || "";
    authPage(h("p", { class: "muted", text: "Loading invitation…" }));
    api("GET", "/account/invites/" + encodeURIComponent(token)).then(function (invite) {
      var intro = h("p", { class: "muted", style: "margin:8px 0 16px",
        text: (invite.invited_by || "Someone") + " invited " + invite.email + " to join " + invite.organization + " as " + (invite.role === "owner" ? "an owner" : "a member") + "." });
      var errorSlot = h("div");

      function accept(payload, button) {
        var done = busy(button, "Joining…");
        api("POST", "/account/invites/accept", Object.assign({ token: token }, payload)).then(function (me) {
          state.me = me;
          toast("Welcome to " + me.organization.name + ".");
          location.hash = "#/reports";
        }).catch(function (err) { done(); errorSlot.appendChild(alertBox("error", err.message)); });
      }

      if (!invite.has_account) {
        var form = h("form", { novalidate: true },
          h("div", { class: "field" }, h("label", { for: "name", text: "Your name" }), h("input", { id: "name", type: "text", required: true, maxlength: 120, autocomplete: "name" })),
          passwordField("password", "Choose a password"),
          h("button", { class: "primary", type: "submit", style: "width:100%", text: "Join " + invite.organization }));
        form.addEventListener("submit", function (event) {
          event.preventDefault();
          errorSlot.textContent = "";
          accept({ name: form.querySelector("#name").value, password: form.querySelector("#password").value }, form.querySelector("button"));
        });
        authPage(h("h2", { text: "Join " + invite.organization }), intro, errorSlot, form);
        form.querySelector("input").focus();
      } else if (invite.signed_in_as === invite.email) {
        var join = h("button", { type: "button", class: "primary", style: "width:100%", text: "Join " + invite.organization });
        join.addEventListener("click", function () { errorSlot.textContent = ""; accept({}, join); });
        authPage(h("h2", { text: "Join " + invite.organization }), intro, errorSlot, join);
      } else {
        authPage(h("h2", { text: "Join " + invite.organization }), intro,
          alertBox("warn", invite.signed_in_as
            ? "You're signed in as " + invite.signed_in_as + ". Sign out, then sign in as " + invite.email + " and open the link again."
            : "You already have an account. Sign in as " + invite.email + ", then open the link from the email again."),
          state.me ? h("button", { type: "button", style: "width:100%", text: "Sign out", onclick: signOut })
            : h("button", { type: "button", class: "primary", style: "width:100%", text: "Sign in", onclick: function () {
              sessionStorageSet("after_signin", location.hash); renderAuth("signin");
            } }));
      }
    }).catch(function (err) {
      authPage(h("h2", { text: "Invitation not available" }), alertBox("error", err.message), signedInHome());
    });
  }

  function sessionStorageSet(key, value) { try { sessionStorage.setItem(key, value); } catch (e) { /* private mode */ } }
  function sessionStorageTake(key) {
    try { var v = sessionStorage.getItem(key); sessionStorage.removeItem(key); return v; } catch (e) { return null; }
  }

  // ------------------------------------------------- confirm your email gate

  function renderVerifyGate() {
    var resend = h("button", { type: "button", class: "primary", style: "width:100%", text: "Send a new link" });
    var status = h("div");
    resend.addEventListener("click", function () {
      var done = busy(resend, "Sending…");
      api("POST", "/account/verify/resend").then(function (res) {
        done();
        if (res.already_verified) { state.me.account.email_verified = true; route(); return; }
        set(status, alertBox("ok", "Sent to " + res.sent_to + ". The newest link is the one that works."));
      }).catch(function (err) { done(); if (err.status !== 401) set(status, alertBox("error", err.message)); });
    });
    var check = h("button", { type: "button", style: "width:100%;margin-top:8px", text: "I've confirmed it" });
    check.addEventListener("click", function () {
      api("GET", "/account/me").then(function (me) {
        state.me = me;
        if (me.account.email_verified) route();
        else set(status, alertBox("warn", "Not confirmed yet. Open the link in the email we sent to " + me.account.email + "."));
      }).catch(function () {});
    });
    authPage(
      h("h2", { text: "Confirm your email" }),
      h("p", { class: "muted", style: "margin:8px 0 16px", text: "We sent a link to " + state.me.account.email + ". Open it to finish setting up. Check your spam folder if you don't see it." }),
      status, resend, check,
      h("p", { class: "small muted", style: "margin-top:16px;text-align:center" }, "Wrong address? ",
        h("button", { type: "button", class: "link", text: "Sign out", onclick: signOut }), " and create the account again."));
  }

  function signOut() {
    api("POST", "/account/logout").catch(function () {}).then(function () {
      state.me = null;
      // Clear the address without a hashchange, which would render the page a second time.
      history.replaceState(null, "", "/ui/");
      renderAuth("signin");
    });
  }

  // ----------------------------------------------------------------- shell

  // ----------------------------------------------------------------- icons

  var SVG_NS = "http://www.w3.org/2000/svg";
  var ICONS = {
    home: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
    reports: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
    plus: "M12 5v14M5 12h14",
    setup: "M9 7V3M15 7V3M7 7h10v4a5 5 0 0 1-10 0zM12 16v5",
    team: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21a7 7 0 0 1 14 0M17 3.5a4 4 0 0 1 0 7.5M22 21a7 7 0 0 0-4.5-6.5",
    out: "M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10",
    search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-4-4",
    arrow: "M7 17L17 7M9 7h8v8",
    right: "M5 12h14M13 6l6 6-6 6",
    sync: "M20 11a8 8 0 0 0-14.5-4.5L4 8M4 4v4h4M4 13a8 8 0 0 0 14.5 4.5L20 16M20 20v-4h-4",
    bolt: "M13 2L4 14h7l-1 8 9-12h-7z",
    check: "M5 12l5 5L20 7",
    hash: "M5 9h14M5 15h14M10 4L8 20M16 4l-2 16",
    lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
    paste: "M9 4h6v3H9zM7 5H5v16h14V5h-2M8 12h8M8 16h5",
    cal: "M4 6h16v15H4zM4 10h16M8 3v4M16 3v4"
  };

  function icon(name, size) {
    var el = document.createElementNS(SVG_NS, "svg");
    el.setAttribute("viewBox", "0 0 24 24");
    el.setAttribute("width", String(size || 18));
    el.setAttribute("height", String(size || 18));
    el.setAttribute("aria-hidden", "true");
    el.setAttribute("class", "icon");
    var path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", ICONS[name]);
    el.appendChild(path);
    return el;
  }

  function initials(name) {
    return (name || "?").trim().split(/\s+/).slice(0, 2).map(function (w) { return w.charAt(0).toUpperCase(); }).join("");
  }

  function firstName() {
    return ((state.me && state.me.account.name) || "").trim().split(/\s+/)[0] || "there";
  }

  // ----------------------------------------------------------------- shell

  var NAV = [
    { hash: "#/", label: "Overview", icon: "home" },
    { hash: "#/reports", label: "Reports", icon: "reports" },
    { hash: "#/new", label: "New report", icon: "plus" },
    { hash: "#/schedules", label: "Schedules", icon: "cal" },
    { hash: "#/setup", label: "Slack setup", icon: "setup" },
    { hash: "#/team", label: "Team", icon: "team" }
  ];

  function orgSwitcher() {
    var orgs = state.me.organizations || [];
    if (orgs.length < 2) return h("div", { class: "org-chip", text: state.me.organization.name });
    var select = h("select", { class: "org-select", "aria-label": "Organization" }, orgs.map(function (o) {
      return h("option", { value: o.id, selected: o.id === state.me.organization.id, text: o.name });
    }));
    select.addEventListener("change", function () {
      api("POST", "/account/switch", { organization_id: Number(select.value) }).then(function (me) {
        state.me = me;
        toast("Switched to " + me.organization.name + ".");
        if (location.hash === "#/reports") route(); else location.hash = "#/reports";
      }).catch(function (err) { if (err.status !== 401) toast(err.message, true); });
    });
    return select;
  }

  function searchBox() {
    var form = h("form", { class: "search", role: "search" },
      icon("search", 16),
      h("label", { for: "global-search", class: "sr-only", text: "Search reports" }),
      h("input", { id: "global-search", type: "search", placeholder: "Search reports…", autocomplete: "off", value: hashParam("q") || "" }),
      h("kbd", { "aria-hidden": "true", text: "/" }));
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var q = form.querySelector("input").value.trim();
      location.hash = q ? "#/reports?q=" + encodeURIComponent(q) : "#/reports";
    });
    return form;
  }

  function shell(active, content) {
    var link = function (item, cls) {
      return h("a", { href: item.hash, class: cls, title: item.label, "aria-label": item.label,
        "aria-current": item.hash === active ? "page" : null }, icon(item.icon, 20), h("span", { class: "nav-label", text: item.label }));
    };
    var sidebar = h("aside", { class: "sidebar" },
      h("a", { href: "#/", class: "mark", "aria-label": "Auto-Reporter home" }, icon("bolt", 20)),
      h("nav", { "aria-label": "Main", class: "side-nav" }, NAV.map(function (item) { return link(item, "side-link"); })),
      h("div", { class: "side-foot" },
        h("button", { type: "button", class: "side-link", title: "Sign out", "aria-label": "Sign out", onclick: signOut }, icon("out", 20)),
        h("a", { href: "#/account", class: "avatar", title: "Your account", "aria-label": "Your account",
          "aria-current": active === "#/account" ? "page" : null, text: initials(state.me.account.name) })));
    var tabbar = h("nav", { class: "tabbar", "aria-label": "Main" }, NAV.map(function (item) { return link(item, "tab-link"); }));
    set(appEl,
      h("div", { class: "frame" },
        sidebar,
        h("div", { class: "frame-main" },
          h("header", { class: "topline" },
            h("div", { class: "topline-left" }, orgSwitcher()),
            searchBox(),
            h("a", { href: "#/account", class: "avatar avatar-sm only-phone", "aria-label": "Your account", text: initials(state.me.account.name) })),
          h("main", null, content))),
      tabbar);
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

    var notice = null;
    if (hashParam("slack") === "connected") notice = alertBox("ok", "Slack is connected. Now choose the channels to report on.");
    else if (hashParam("slack") === "error") notice = alertBox("error", SLACK_ERRORS[hashParam("reason")] || SLACK_ERRORS.slack_error);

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
        connectChildren = [h("p", { class: "muted", text: "Connected to " + (setup.workspace_name || "your Slack workspace") + "." }),
          setup.role === "owner" ? h("button", { type: "button", class: "link small", text: "Disconnect Slack", onclick: function () {
            if (!window.confirm("Disconnect Slack? Reports you already made are kept, but nothing new will sync until you connect again.")) return;
            api("POST", "/auth/workspaces/" + setup.workspace_id + "/disconnect").then(function () { toast("Slack disconnected."); renderSetup(); })
              .catch(function (err) { if (err.status !== 401) toast(err.message, true); });
          } }) : null];
      } else if (!setup.slack_app_configured) {
        connectChildren = [
          h("p", { class: "muted", text: "Your administrator needs to add the Slack app credentials to the server before you can connect." }),
          h("p", { class: "hint", text: "Set SLACK_CLIENT_ID, SLACK_CLIENT_SECRET, SLACK_REDIRECT_URI and TOKEN_ENCRYPTION_KEY. Until then you can still paste a conversation under New report." })
        ];
      } else if (setup.role !== "owner") {
        connectChildren = h("p", { class: "muted", text: "Ask an owner of " + state.me.organization.name + " to connect Slack. You'll be able to choose channels once it's connected." });
      } else {
        connectChildren = [
          h("p", { class: "muted", text: "Allow Auto-Reporter to read the channels you choose and post reports. You'll approve this on Slack's own page, and you can disconnect at any time." }),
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
    shell("#/reports", [pageHead("Reports", hashParam("q") ? "Matching \u201c" + hashParam("q") + "\u201d" : "Every report your team has made, newest first.", h("a", { class: "button primary", href: "#/new", text: "New report" })), body]);

    var q = hashParam("q");
    api("GET", "/reports?limit=100" + (q ? "&q=" + encodeURIComponent(q) : "")).then(function (data) {
      if (!data.reports.length && q) {
        set(body, h("div", { class: "empty" }, h("h2", { text: "No reports match \u201c" + q + "\u201d" }),
          h("a", { class: "button", href: "#/reports", text: "Show all reports" })));
        return;
      }
      if (!data.reports.length) {
        set(body, h("div", { class: "empty" },
          h("h2", { text: "No reports yet" }),
          h("p", { text: "Connect Slack and choose a channel, or paste a conversation to get started." }),
          h("div", { class: "row", style: "justify-content:center" },
            h("a", { class: "button primary", href: "#/setup", text: "Set up Slack" }),
            h("a", { class: "button", href: "#/new", text: "Paste a conversation" }))));
        return;
      }
      set(body, h("table", { class: "report-table" },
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

  // ------------------------------------------------------------------ home

  var CATEGORY_LABEL = { blocker: "Blocker", action_item: "Action item", decision: "Decision", bug: "Bug", feature_request: "Feature request" };

  function greeting() {
    var hour = new Date().getHours();
    return (hour < 12 ? "Good morning, " : hour < 18 ? "Good afternoon, " : "Good evening, ") + firstName();
  }

  function plural(n, one, many) { return n + " " + (n === 1 ? one : (many || one + "s")); }

  function timeAgo(iso) {
    if (!iso) return "";
    var date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : iso + "Z");
    var mins = Math.round((Date.now() - date.getTime()) / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return mins + " min ago";
    var hours = Math.round(mins / 60);
    if (hours < 24) return plural(hours, "hour") + " ago";
    return plural(Math.round(hours / 24), "day") + " ago";
  }

  function ticks() {
    return h("div", { class: "ticks", "aria-hidden": "true" });
  }

  function syncButton(label, cls, after) {
    var button = h("button", { type: "button", class: cls || "", }, icon("sync", 16), h("span", { text: label || "Sync Slack" }));
    button.addEventListener("click", function () {
      var done = busy(button, "Syncing…");
      api("POST", "/sync/start").then(function (result) {
        var failed = result.results.filter(function (r) { return r.status !== "completed"; });
        if (failed.length) toast("Couldn't sync #" + failed[0].channel_name + ": " + (failed[0].error || "unknown error"), true);
        else toast("Synced " + plural(result.results.reduce(function (n, r) { return n + (r.new_messages || 0); }, 0), "new message") + ".");
        (after || route)();
      }).catch(function (err) { done(); if (err.status !== 401) toast(err.message, true); });
    });
    return button;
  }

  function renderHome() {
    var today = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    var grid = h("div", { class: "dash", "aria-busy": "true" },
      h("div", { class: "card span-8 skeleton" }), h("div", { class: "card span-4 skeleton" }),
      h("div", { class: "card span-3 skeleton tall" }), h("div", { class: "card span-3 skeleton tall" }), h("div", { class: "card span-6 skeleton tall" }));
    shell("#/", [h("div", { class: "hello" }, h("p", { class: "muted small", text: today }), h("h1", { class: "display", text: greeting() })), grid]);

    api("GET", "/dashboard").then(function (d) {
      grid.removeAttribute("aria-busy");
      var s = d.stats;
      var connected = d.setup.slack_connected;
      var hasChannels = d.setup.channels_selected > 0;

      // 1. Hero: the state of things in one sentence, with quick actions.
      var headline, sub;
      if (!d.latest_report) {
        headline = connected && hasChannels
          ? "Your channels are connected. Create your first report to see what needs attention."
          : "Let's set up your first report. Connect Slack, or paste a conversation to try it now.";
        sub = null;
      } else {
        var parts = [];
        parts.push(s.open_blockers ? plural(s.open_blockers, "blocker") + (s.open_blockers === 1 ? " needs" : " need") + " attention" : "Nothing is blocked right now");
        parts.push(s.open_action_items ? plural(s.open_action_items, "action item") + " still open" : "every action item is done");
        headline = parts.join(", and ") + ".";
        sub = d.latest_report.summary;
      }
      var channelId = d.latest_report && d.latest_report.channel_id;
      function quick(type, label, ic) {
        var b = h("button", { type: "button", class: "chip" }, icon(ic, 14), h("span", { text: label }));
        b.addEventListener("click", function () {
          if (!channelId && !(d.channels[0])) { location.hash = "#/new"; return; }
          var cid = channelId || d.channels[0].id;
          var done = busy(b, "Creating…");
          api("POST", "/sync/start?channel_id=" + cid)
            .then(function () { return api("POST", "/reports/" + type + "?regenerate=true&channel_id=" + cid); })
            .then(function (res) { location.hash = "#/reports/" + res.report_id; })
            .catch(function (err) { done(); if (err.status !== 401) toast(err.message, true); });
        });
        return b;
      }
      var chips = hasChannels
        ? [quick("daily", "Daily report", "cal"), quick("weekly", "Weekly report", "reports"), h("a", { class: "chip", href: "#/new" }, icon("paste", 14), h("span", { text: "Paste a conversation" }))]
        : [h("a", { class: "chip", href: "#/setup" }, icon("setup", 14), h("span", { text: connected ? "Choose channels" : "Connect Slack" })),
           h("a", { class: "chip", href: "#/new" }, icon("paste", 14), h("span", { text: "Paste a conversation" }))];
      var hero = h("section", { class: "card span-8 hero", "aria-labelledby": "hero-title" },
        h("div", { class: "hero-top" },
          h("div", { class: "who" }, h("div", { class: "orb", "aria-hidden": "true" }, icon("bolt", 16)),
            h("div", null, h("strong", { text: "Auto-Reporter" }),
              h("div", { class: "muted small", text: d.latest_report ? (d.latest_report.title || "Latest report") + " · " + timeAgo(d.latest_report.generated_at) : "Not set up yet" }))),
          hasChannels ? syncButton("Sync Slack", "pill-button") : null),
        h("p", { id: "hero-title", class: "hero-text", text: headline }),
        sub ? h("p", { class: "muted hero-sub", text: sub }) : null,
        h("div", { class: "hero-foot" },
          h("div", { class: "chips" }, chips),
          d.latest_report ? h("a", { class: "read-more", href: "#/reports/" + d.latest_report.id }, h("span", { text: "Open latest report" }), icon("right", 16)) : null));

      // 2. Needs attention: the open blockers.
      var attention = h("section", { class: "card span-4 attention", "aria-labelledby": "att-title" },
        h("div", { class: "card-head" },
          h("h2", { id: "att-title" }, "Needs attention ", s.open_blockers ? h("span", { class: "count", text: String(s.open_blockers) }) : null),
          h("a", { href: "#/reports", class: "muted small", text: "View all" })));
      if (d.attention.length) {
        var first = d.attention[0];
        var resolve = h("button", { type: "button", class: "primary", text: "Mark resolved" });
        resolve.addEventListener("click", function () {
          var done = busy(resolve, "Saving…");
          api("PATCH", "/reports/" + first.report_id + "/items/" + first.id, { done: true })
            .then(function () { toast("Marked resolved."); renderHome(); })
            .catch(function (err) { done(); if (err.status !== 401) toast(err.message, true); });
        });
        var more = s.open_blockers - 1;
        attention.append(
          h("div", { class: "inner" },
            h("div", { class: "inner-title" }, h("span", { class: "dot dot-warn", "aria-hidden": "true" }), h("strong", { text: first.text })),
            h("p", { class: "muted small", text: [first.assignee ? "Owner: " + first.assignee : null, first.report_title].filter(Boolean).join(" · ") }),
            first.quote ? h("p", { class: "quote-chip", text: "\u201c" + first.quote + "\u201d" }) : null,
            h("div", { class: "two-buttons" }, resolve, h("a", { class: "button soft", href: "#/reports/" + first.report_id, text: "Open report" }))),
          h("p", { class: "muted small", style: "margin-top:10px", text: more > 0 ? "+" + plural(more, "more blocker") : "That's the only open blocker." }));
      } else {
        attention.append(h("div", { class: "inner calm" },
          h("div", { class: "inner-title" }, h("span", { class: "dot dot-ok", "aria-hidden": "true" }), h("strong", { text: "No open blockers" })),
          h("p", { class: "muted small", text: d.latest_report ? "Nothing in your current reports is blocking the team." : "Blockers from your reports will show up here." })));
      }

      // 3. Number tiles and Slack activity.
      function tile(kind, label, value, note, href) {
        return h("a", { class: "card span-3 tile tile-" + kind, href: href, "aria-label": label + ": " + value + ". " + note },
          h("div", { class: "tile-top" }, h("span", { class: "tile-label", text: label }), h("span", { class: "tile-arrow" }, icon("arrow", 14))),
          h("div", { class: "tile-value", text: String(value) }),
          h("div", { class: "tile-note" }, h("span", { class: "tile-pill", text: note })),
          ticks());
      }
      var blockerNote = s.open_blockers === 0 ? "All clear" : (s.new_blockers_24h ? "+" + s.new_blockers_24h + " in 24 hours" : "Open");
      var actionTotal = s.open_action_items + s.done_action_items;
      var actionNote = actionTotal ? s.done_action_items + " of " + actionTotal + " done" : "None yet";

      var maxDay = Math.max.apply(null, d.activity.days.map(function (x) { return x.messages; }).concat([1]));
      var todayIso = new Date().toISOString().slice(0, 10);
      var bars = h("div", { class: "bars", role: "img", "aria-label": "Slack messages per day for the last 7 days: " + d.activity.days.map(function (x) { return x.messages; }).join(", ") },
        d.activity.days.map(function (day) {
          var date = new Date(day.date + "T00:00:00Z");
          var isToday = day.date === todayIso;
          return h("div", { class: "bar-col" + (isToday ? " today" : "") },
            isToday ? h("span", { class: "now-chip", text: "Today" }) : h("span", { class: "bar-num", text: day.messages ? String(day.messages) : "" }),
            h("div", { class: "bar-track" }, h("div", { class: "bar-fill", style: "height:" + Math.max(4, Math.round(day.messages / maxDay * 100)) + "%" })),
            h("span", { class: "bar-day", text: date.toLocaleDateString(undefined, { weekday: "short", timeZone: "UTC" }) }),
            day.reports ? h("span", { class: "bar-report", title: plural(day.reports, "report"), text: "●" }) : null);
        }));
      var lastSeen = d.channels.map(function (c) { return c.last_message_at; }).filter(Boolean).sort().pop();
      var activity = h("section", { class: "card span-6 activity", "aria-labelledby": "act-title" },
        h("div", { class: "card-head" },
          h("div", null, h("h2", { id: "act-title", text: "Slack activity" }),
            h("p", { class: "muted small", text: hasChannels ? "Last 7 days · " + plural(d.activity.messages_7d, "message") + " in " + plural(d.setup.channels_selected, "channel") : "Choose channels to see their activity" })),
          h("a", { class: "button pill-button", href: "#/setup", text: "Manage" })),
        bars,
        h("div", { class: "next-row" },
          h("div", { class: "next-badge" }, icon("sync", 16)),
          h("div", { class: "grow" },
            h("strong", { text: hasChannels ? (lastSeen ? "Latest message " + timeAgo(lastSeen) : "Nothing synced yet") : "No channels yet" }),
            h("div", { class: "muted small", text: hasChannels ? "Sync to bring in new messages before you make a report." : "Connect Slack and pick the channels your team talks in." })),
          hasChannels ? syncButton("Sync now", "soft") : h("a", { class: "button soft", href: "#/setup", text: "Set up" })),
        hasChannels ? h("div", { class: "next-row" },
          h("div", { class: "next-badge" }, icon("cal", 16)),
          h("div", { class: "grow" },
            h("strong", { text: d.next_schedule ? "Next report " + formatDate(d.next_schedule.next_run_at) : "No automatic reports yet" }),
            h("div", { class: "muted small", text: d.next_schedule ? "#" + d.next_schedule.channel_name + " · " + d.next_schedule.description : "Have a report made and shared for you every day or week." })),
          h("a", { class: "button soft", href: "#/schedules", text: d.next_schedule ? "Schedules" : "Set one up" })) : null);

      // 4. Open action items and channels.
      var priorityRows = d.priorities.map(function (item) {
        var box = h("input", { type: "checkbox", checked: item.done, "aria-label": "Done: " + item.text });
        box.addEventListener("change", function () {
          api("PATCH", "/reports/" + item.report_id + "/items/" + item.id, { done: box.checked })
            .then(function () { renderHome(); })
            .catch(function (err) { box.checked = !box.checked; if (err.status !== 401) toast(err.message, true); });
        });
        return h("li", { class: "prio" + (item.done ? " done" : "") },
          h("label", { class: "check" }, box, h("span", { class: "check-ui", "aria-hidden": "true" }, icon("check", 12))),
          h("div", { class: "grow" },
            h("div", { class: "prio-text", text: item.text }),
            h("div", { class: "muted small", text: [item.assignee, item.report_title].filter(Boolean).join(" · ") })),
          h("span", { class: "status " + (item.done ? "status-done" : "status-open"), text: item.done ? "Done" : "Open" }),
          h("a", { class: "button soft small-button", href: "#/reports/" + item.report_id, text: "Open" }));
      });
      var priorities = h("section", { class: "card span-7", "aria-labelledby": "prio-title" },
        h("div", { class: "card-head" },
          h("div", null, h("h2", { id: "prio-title", text: "Action items" }),
            h("p", { class: "muted small", text: actionTotal ? s.done_action_items + " of " + actionTotal + " done · from your current reports" : "From your current reports" })),
          h("a", { class: "button pill-button", href: "#/reports", text: "See all" })),
        priorityRows.length ? h("ul", { class: "prio-list" }, priorityRows)
          : h("p", { class: "empty-note", text: d.latest_report ? "No action items in your current reports." : "Action items from your reports will show up here, with who owns them." }));

      var channelCards = d.channels.slice(0, 6).map(function (c) {
        var active = c.messages_7d > 0;
        return h("a", { class: "mini", href: c.latest_report ? "#/reports/" + c.latest_report.id : "#/new" },
          h("div", { class: "mini-top" },
            h("span", { class: "mini-icon", "aria-hidden": "true" }, icon(c.is_private ? "lock" : "hash", 16)),
            h("span", { class: "status " + (active ? "status-live" : "status-quiet"), text: active ? "Active" : "Quiet" })),
          h("strong", { class: "mini-name", text: c.name }),
          h("span", { class: "muted small", text: plural(c.messages_7d, "message") + " this week" }),
          h("span", { class: "muted small", text: c.latest_report ? plural(c.open_items, "open item") + " · " + timeAgo(c.latest_report.generated_at) : "No report yet" }));
      });
      var channels = h("section", { class: "card span-5", "aria-labelledby": "ch-title" },
        h("div", { class: "card-head" },
          h("div", null, h("h2", { id: "ch-title", text: "Channels" }),
            h("p", { class: "muted small", text: hasChannels ? plural(d.setup.channels_selected, "channel") + " reporting" + (d.setup.workspace_name ? " · " + d.setup.workspace_name : "") : "None chosen yet" })),
          h("a", { class: "button pill-button", href: "#/setup", text: hasChannels ? "Edit" : "Set up" })),
        channelCards.length ? h("div", { class: "minis" }, channelCards)
          : h("p", { class: "empty-note", text: connected ? "Choose the channels you want reports on." : "Connect your Slack workspace to choose channels." }));

      set(grid, hero, attention,
        tile("green", "Blockers", s.open_blockers, blockerNote, "#/reports"),
        tile("orange", "Action items", s.open_action_items, actionNote, "#/reports"),
        activity, priorities, channels);
    }).catch(function (err) { if (err.status !== 401) set(grid, h("div", { class: "card span-12" }, alertBox("error", err.message))); });
  }

  // ------------------------------------------------------------------ team

  function renderTeam() {
    var body = h("div", null, h("p", { class: "muted", text: "Loading your team…" }));
    shell("#/team", [pageHead("Team", "Everyone here sees the same Slack connection and reports."), body]);

    api("GET", "/team").then(function (team) {
      var memberRows = team.members.map(function (m) {
        var roleCell;
        if (team.can_manage) {
          var roleSelect = h("select", { "aria-label": "Role for " + m.name, style: "width:auto" },
            h("option", { value: "member", selected: m.role === "member", text: "Member" }),
            h("option", { value: "owner", selected: m.role === "owner", text: "Owner" }));
          roleSelect.addEventListener("change", function () {
            api("PATCH", "/team/members/" + m.id, { role: roleSelect.value })
              .then(function () { toast(m.name + " is now " + (roleSelect.value === "owner" ? "an owner." : "a member.")); renderTeam(); })
              .catch(function (err) { if (err.status !== 401) { toast(err.message, true); renderTeam(); } });
          });
          roleCell = roleSelect;
        } else {
          roleCell = h("span", { class: "pill", text: m.role === "owner" ? "Owner" : "Member" });
        }
        return h("tr", null,
          h("td", null, h("div", { text: m.name + (m.is_you ? " (you)" : "") }), h("div", { class: "muted small", text: m.email })),
          h("td", null, roleCell),
          h("td", { style: "text-align:right" }, team.can_manage && !m.is_you ? h("button", { type: "button", class: "danger", text: "Remove", onclick: function () {
            if (!window.confirm("Remove " + m.name + " from " + state.me.organization.name + "? They'll be signed out of it right away.")) return;
            api("DELETE", "/team/members/" + m.id).then(function () { toast(m.name + " was removed."); renderTeam(); })
              .catch(function (err) { if (err.status !== 401) toast(err.message, true); });
          } }) : null));
      });

      var members = h("div", { class: "card" }, h("h2", { style: "margin-bottom:8px", text: "Members" }),
        h("table", null, h("thead", null, h("tr", null, h("th", { text: "Person" }), h("th", { text: "Role" }), h("th", null, h("span", { class: "sr-only", text: "Actions" })))), h("tbody", null, memberRows)));

      if (!team.can_manage) {
        set(body, members, h("p", { class: "hint", style: "margin-top:12px", text: "Only owners can invite people or change roles." }));
        return;
      }

      var result = h("div");
      var form = h("form", { class: "row", novalidate: true },
        h("div", { style: "flex:1;min-width:200px" }, h("label", { for: "invite-email", class: "sr-only", text: "Email" }),
          h("input", { id: "invite-email", type: "email", placeholder: "name@company.com", required: true, autocomplete: "off" })),
        h("label", { for: "invite-role", class: "sr-only", text: "Role" }),
        h("select", { id: "invite-role", style: "width:auto" }, h("option", { value: "member", text: "Member" }), h("option", { value: "owner", text: "Owner" })),
        h("button", { type: "submit", class: "primary", text: "Send invite" }));
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        result.textContent = "";
        var email = form.querySelector("#invite-email").value.trim();
        if (!email) { set(result, alertBox("error", "Enter an email address.")); return; }
        var done = busy(form.querySelector("button"), "Sending…");
        api("POST", "/team/invites", { email: email, role: form.querySelector("#invite-role").value }).then(function (res) {
          done();
          form.reset();
          renderInvites();
          if (res.link) {
            var linkInput = h("input", { type: "text", readonly: true, value: res.link, "aria-label": "Invitation link" });
            set(result, alertBox(res.email_sent ? "warn" : "error", res.email_sent
                ? "Email delivery isn't set up on this server, so send " + res.email + " this link yourself. It works once and expires in 7 days."
                : "We couldn't email " + res.email + ". Send them this link yourself. It works once and expires in 7 days."),
              h("div", { class: "row" }, h("div", { style: "flex:1;min-width:200px" }, linkInput),
                h("button", { type: "button", text: "Copy", onclick: function () {
                  navigator.clipboard.writeText(res.link).then(function () { toast("Link copied."); }, function () { linkInput.select(); toast("Press Ctrl+C (Cmd+C) to copy."); });
                } })));
          } else {
            set(result, alertBox("ok", "Invitation sent to " + res.email + "."));
          }
        }).catch(function (err) { done(); if (err.status !== 401) set(result, alertBox("error", err.message)); });
      });

      var invitesArea = h("div");
      function renderInvites() {
        api("GET", "/team").then(function (fresh) {
          if (!fresh.invites.length) { set(invitesArea, h("p", { class: "muted small", text: "No pending invitations." })); return; }
          set(invitesArea, h("table", null, h("tbody", null, fresh.invites.map(function (i) {
            return h("tr", null,
              h("td", null, h("div", { text: i.email }), h("div", { class: "muted small", text: (i.role === "owner" ? "Owner" : "Member") + " · expires " + formatDate(i.expires_at) })),
              h("td", { style: "text-align:right" }, h("button", { type: "button", text: "Cancel", onclick: function () {
                api("DELETE", "/team/invites/" + i.id).then(function () { toast("Invitation cancelled."); renderInvites(); })
                  .catch(function (err) { if (err.status !== 401) toast(err.message, true); });
              } })));
          }))));
        }).catch(function () {});
      }
      renderInvites();

      set(body,
        h("div", { class: "card" }, h("h2", { style: "margin-bottom:4px", text: "Invite people" }),
          h("p", { class: "muted small", style: "margin-bottom:12px", text: "Owners can connect Slack and manage the team. Members can create, edit and share reports." }),
          form, result,
          h("h3", { style: "margin:18px 0 6px", text: "Pending invitations" }), invitesArea),
        members);
    }).catch(function (err) { if (err.status !== 401) set(body, alertBox("error", err.message)); });
  }

  // ------------------------------------------------------------- schedules

  var WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

  function pad2(n) { return (n < 10 ? "0" : "") + n; }

  function scheduleStatus(s) {
    if (!s) return h("p", { class: "muted small", text: "No automatic report for this channel." });
    var parts = [];
    if (s.enabled && s.next_run_at) parts.push(h("span", null, h("strong", { text: "Next: " }), formatDate(s.next_run_at) + " your time"));
    if (s.last_run_at) {
      var label = { ok: "Last report made", skipped: "Last run: nothing new to report", failed: "Last run failed" }[s.last_status] || "Last run";
      parts.push(h("span", { class: s.last_status === "failed" ? "status-failed" : null }, label + " " + formatDate(s.last_run_at)));
    }
    return h("div", { class: "sched-status small" },
      parts.length ? parts : h("span", { class: "muted", text: "Hasn't run yet." }),
      s.last_status === "failed" && s.last_error ? alertBox("error", s.last_error) : null,
      s.last_report_id && s.last_status === "ok" ? h("a", { href: "#/reports/" + s.last_report_id, text: "Open the last report" }) : null);
  }

  function scheduleCard(entry, data, reload) {
    var s = entry.schedule;
    var prefix = "sched-" + entry.channel_id + "-";
    var title = h("div", { class: "row" },
      h("div", { class: "grow" },
        h("h2", { class: "sched-title" }, icon(entry.is_private ? "lock" : "hash", 16), h("span", { text: entry.channel_name })),
        h("p", { class: "muted small", text: s ? s.description + " (" + data.timezone + ")" + (s.enabled ? "" : " · paused") : "Off" })),
      s && s.enabled ? h("span", { class: "pill pill-ok", text: "On" }) : h("span", { class: "pill", text: "Off" }));

    if (!data.can_manage) return h("section", { class: "card sched" }, title, scheduleStatus(s));

    var freq = h("select", { id: prefix + "freq" },
      h("option", { value: "off", selected: !s, text: "Off" }),
      h("option", { value: "daily", selected: s && s.frequency === "daily", text: "Every day" }),
      h("option", { value: "weekly", selected: s && s.frequency === "weekly", text: "Once a week" }));
    var day = h("select", { id: prefix + "day" }, WEEKDAYS.map(function (name, i) {
      return h("option", { value: i, selected: (s ? s.weekday : 0) === i, text: name });
    }));
    var time = h("input", { id: prefix + "time", type: "time", required: true, value: s ? pad2(s.hour) + ":" + pad2(s.minute) : "09:00" });
    var slack = h("input", { id: prefix + "slack", type: "checkbox", checked: s ? s.post_to_slack : true });
    var email = h("input", { id: prefix + "email", type: "checkbox", checked: s ? s.email_team : false });
    var dayField = h("div", { class: "field" }, h("label", { for: prefix + "day", text: "Day" }), day);
    var details = h("div", { class: "sched-details" },
      dayField,
      h("div", { class: "field" }, h("label", { for: prefix + "time", text: "Time (" + data.timezone + ")" }), time),
      h("div", { class: "checks" },
        h("label", { class: "opt" }, slack, " Post it in #" + entry.channel_name),
        h("label", { class: "opt" }, email, " Email it to the team")));
    var status = h("div");
    var saveButton = h("button", { type: "submit", class: "primary", text: "Save" });
    var runButton = s ? h("button", { type: "button", text: "Run now", title: "Make and share a report now. The schedule stays the same." }) : null;
    var form = h("form", { class: "sched-form", novalidate: true },
      h("div", { class: "field" }, h("label", { for: prefix + "freq", text: "Repeat" }), freq),
      details,
      h("div", { class: "row" }, saveButton, runButton));

    function sync() {
      details.hidden = freq.value === "off";
      dayField.hidden = freq.value !== "weekly";
    }
    freq.addEventListener("change", sync);
    sync();

    form.addEventListener("submit", function (event) {
      event.preventDefault();
      status.textContent = "";
      var done = busy(saveButton, "Saving…");
      var request;
      if (freq.value === "off") {
        request = s ? api("DELETE", "/schedules/" + entry.channel_id) : Promise.resolve(null);
      } else {
        var hm = (time.value || "").split(":");
        if (hm.length < 2) { done(); set(status, alertBox("error", "Choose a time.")); return; }
        request = api("PUT", "/schedules/" + entry.channel_id, {
          frequency: freq.value, weekday: Number(day.value), hour: Number(hm[0]), minute: Number(hm[1]),
          post_to_slack: slack.checked, email_team: email.checked, enabled: true
        });
      }
      request.then(function (res) {
        done();
        if (res && res.schedule && !res.schedule.post_to_slack && !res.schedule.email_team) toast("Saved. Reports will be made but not shared; open them under Reports.");
        else toast(freq.value === "off" ? "Automatic report turned off for #" + entry.channel_name + "." : "Saved. " + res.schedule.description + ".");
        reload();
      }).catch(function (err) { done(); if (err.status !== 401) set(status, alertBox("error", err.message)); });
    });

    if (runButton) runButton.addEventListener("click", function () {
      status.textContent = "";
      var done = busy(runButton, "Running…");
      api("POST", "/schedules/" + entry.channel_id + "/run").then(function (res) {
        done();
        var r = res.result || {};
        if (r.status === "ok") toast("Report made" + (r.posted ? " and posted in Slack" : "") + (r.emailed ? ", emailed to " + plural(r.emailed, "person", "people") : "") + ".");
        else if (r.status === "skipped") toast("No new messages since the last report, so nothing was sent.");
        else toast("That run failed. The reason is shown on the card.", true);
        reload();
      }).catch(function (err) { done(); if (err.status !== 401) set(status, alertBox("error", err.message)); });
    });

    return h("section", { class: "card sched" }, title, status, form, scheduleStatus(s));
  }

  function renderSchedules() {
    var body = h("div", { class: "sched-grid" }, h("p", { class: "muted", text: "Loading schedules…" }));
    shell("#/schedules", [pageHead("Automatic reports", "Have a report made from each channel and shared on a regular schedule."), body]);

    function load() {
      api("GET", "/schedules").then(function (data) {
        if (!data.channels.length) {
          set(body, h("div", { class: "card empty-state" },
            h("h2", { text: "No channels yet" }),
            h("p", { class: "muted", text: "Choose the Slack channels you want reports on, then come back to put them on a schedule." }),
            h("a", { class: "button primary", href: "#/setup", text: "Go to Slack setup" })));
          return;
        }
        set(body,
          data.channels.map(function (entry) { return scheduleCard(entry, data, load); }),
          data.can_manage
            ? h("p", { class: "hint span-all", text: "Times use your organization's time zone, " + data.timezone + ". Change it under Settings. Each run syncs the channel first and skips the report when nothing new was said." })
            : h("p", { class: "hint span-all", text: "Only owners can change schedules." }));
      }).catch(function (err) { if (err.status !== 401) set(body, alertBox("error", err.message)); });
    }
    load();
  }

  // --------------------------------------------------------------- account

  function zoneOptions(current) {
    var zones = [];
    try { zones = Intl.supportedValuesOf("timeZone"); } catch (e) { zones = []; }
    if (zones.indexOf("UTC") < 0) zones.unshift("UTC");
    if (current && zones.indexOf(current) < 0) zones.unshift(current);
    return zones.map(function (z) { return h("option", { value: z, selected: z === current, text: z.replace(/_/g, " ") }); });
  }

  function signedOutAfterDelete(message) {
    state.me = null;
    // replaceState doesn't fire hashchange, so the notice isn't overwritten by a re-render.
    history.replaceState(null, "", "/ui/");
    renderAuth("signin", message);
  }

  function organizationSection(me) {
    var owner = me.organization.role === "owner";
    var orgStatus = h("div");
    var orgForm = h("form", { novalidate: true },
      h("div", { class: "field" }, h("label", { for: "org-name", text: "Organization name" }),
        h("input", { id: "org-name", type: "text", maxlength: 120, value: me.organization.name, disabled: !owner })),
      h("div", { class: "field" }, h("label", { for: "org-tz", text: "Time zone" }),
        h("select", { id: "org-tz", disabled: !owner }, zoneOptions(me.organization.timezone || "UTC")),
        h("p", { class: "hint", text: "Automatic reports run on this clock." })),
      owner ? h("button", { type: "submit", text: "Save" }) : h("p", { class: "hint", text: "Only owners can change these." }));
    orgForm.addEventListener("submit", function (event) {
      event.preventDefault();
      orgStatus.textContent = "";
      var done = busy(orgForm.querySelector("button"), "Saving…");
      api("PATCH", "/organization", { name: orgForm.querySelector("#org-name").value, timezone: orgForm.querySelector("#org-tz").value })
        .then(function () { return api("GET", "/account/me"); })
        .then(function (fresh) { done(); state.me = fresh; toast("Organization saved."); renderAccount(); })
        .catch(function (err) { done(); if (err.status !== 401) set(orgStatus, alertBox("error", err.message)); });
    });
    return h("div", { class: "card" }, h("h2", { style: "margin-bottom:12px", text: "Organization" }), orgStatus, orgForm);
  }

  function dataSection(me) {
    var owner = me.organization.role === "owner";
    var cards = [h("div", { class: "card row" },
      h("div", { class: "grow" }, h("strong", { text: "Download your data" }),
        h("p", { class: "muted small", text: owner
          ? "One JSON file with " + me.organization.name + "'s reports, synced messages, channels, schedules and members. Slack tokens are never included."
          : "Ask an owner of " + me.organization.name + " for a copy of its data." })),
      owner ? h("a", { class: "button", href: "/api/v1/organization/export", download: "", text: "Download" }) : null)];

    if (owner) {
      var orgStatus = h("div");
      var orgForm = h("form", { class: "danger-form", novalidate: true },
        h("div", { class: "field" }, h("label", { for: "del-org-name", text: "Type the organization name, " + me.organization.name + ", to confirm" }),
          h("input", { id: "del-org-name", type: "text", autocomplete: "off" })),
        passwordField("del-org-pw", "Your password", "current-password"),
        h("button", { type: "submit", class: "danger", text: "Delete organization" }));
      orgForm.addEventListener("submit", function (event) {
        event.preventDefault();
        orgStatus.textContent = "";
        var done = busy(orgForm.querySelector("button"), "Deleting…");
        api("POST", "/organization/delete", { confirm_name: orgForm.querySelector("#del-org-name").value, password: orgForm.querySelector("#del-org-pw").value })
          .then(function () { signedOutAfterDelete(me.organization.name + " and all its data were deleted."); })
          .catch(function (err) { done(); if (err.status !== 401) set(orgStatus, alertBox("error", err.message)); });
      });
      cards.push(h("details", { class: "card danger-zone" },
        h("summary", null, h("strong", { text: "Delete " + me.organization.name }), h("span", { class: "muted small", text: " Removes every report, message, schedule and member, and disconnects Slack. This can't be undone." })),
        orgStatus, orgForm));
    }

    var acctStatus = h("div");
    var acctForm = h("form", { class: "danger-form", novalidate: true },
      passwordField("del-acct-pw", "Your password", "current-password"),
      h("button", { type: "submit", class: "danger", text: "Delete my account" }));
    acctForm.addEventListener("submit", function (event) {
      event.preventDefault();
      acctStatus.textContent = "";
      var done = busy(acctForm.querySelector("button"), "Deleting…");
      api("POST", "/account/delete", { password: acctForm.querySelector("#del-acct-pw").value })
        .then(function () { signedOutAfterDelete("Your account was deleted."); })
        .catch(function (err) { done(); if (err.status !== 401) set(acctStatus, alertBox("error", err.message)); });
    });
    cards.push(h("details", { class: "card danger-zone" },
      h("summary", null, h("strong", { text: "Delete my account" }), h("span", { class: "muted small", text: " Signs you out everywhere and removes you from every organization. Organizations where you're the only person are deleted too." })),
      acctStatus, acctForm));
    return cards;
  }

  function renderAccount() {
    var me = state.me;
    var nameStatus = h("div");
    var nameForm = h("form", { novalidate: true },
      h("div", { class: "field" }, h("label", { for: "acct-name", text: "Name" }),
        h("input", { id: "acct-name", type: "text", maxlength: 120, value: me.account.name, autocomplete: "name" })),
      h("div", { class: "field" }, h("label", { text: "Email" }),
        h("p", null, me.account.email, " ", h("span", { class: "pill", text: me.account.email_verified ? "Confirmed" : "Not confirmed" }))),
      h("button", { type: "submit", text: "Save" }));
    nameForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var done = busy(nameForm.querySelector("button"), "Saving…");
      api("PATCH", "/account/profile", { name: nameForm.querySelector("#acct-name").value }).then(function (res) {
        done(); state.me = res; toast("Saved."); renderAccount();
      }).catch(function (err) { done(); if (err.status !== 401) set(nameStatus, alertBox("error", err.message)); });
    });

    var pwStatus = h("div");
    var pwForm = h("form", { novalidate: true },
      passwordField("current", "Current password", "current-password"),
      passwordField("next", "New password"),
      h("button", { type: "submit", text: "Change password" }));
    pwForm.addEventListener("submit", function (event) {
      event.preventDefault();
      pwStatus.textContent = "";
      var done = busy(pwForm.querySelector("button"), "Saving…");
      api("POST", "/account/password/change", { current_password: pwForm.querySelector("#current").value, new_password: pwForm.querySelector("#next").value })
        .then(function () { done(); pwForm.reset(); set(pwStatus, alertBox("ok", "Password changed. Other browsers were signed out.")); })
        .catch(function (err) { done(); set(pwStatus, alertBox("error", err.message)); });
    });

    shell("#/account", [pageHead("Settings", "Your account and " + me.organization.name + "."),
      h("div", { class: "cols" },
        h("div", { class: "card" }, h("h2", { style: "margin-bottom:12px", text: "Profile" }), nameStatus, nameForm),
        h("div", { class: "card" }, h("h2", { style: "margin-bottom:12px", text: "Password" }), pwStatus, pwForm)),
      h("div", { class: "cols", style: "margin-top:16px" },
        organizationSection(me),
        h("div", { class: "card row", style: "align-self:start" },
          h("div", { class: "grow" }, h("strong", { text: "Sign out" }), h("p", { class: "muted small", text: "Signed in as " + me.account.email + " in " + me.organization.name + "." })),
          h("button", { type: "button", text: "Sign out of this browser", onclick: signOut }))),
      h("h2", { class: "section-title", text: "Your data" }),
      h("div", { class: "stack" }, dataSection(me))]);
  }

  // ----------------------------------------------------------------- router

  var SLACK_ERRORS = {
    denied: "Slack wasn't connected because the request was cancelled on Slack's page. Try again when you're ready.",
    expired: "That Slack sign-in took too long. Click Connect Slack to try again.",
    invalid_state: "That Slack sign-in link was already used or didn't come from this browser. Click Connect Slack to try again.",
    other_org: "That Slack workspace is already connected to a different Auto-Reporter organization. Disconnect it there first.",
    not_configured: "Slack isn't set up on this server yet. Your administrator needs to add the Slack app credentials.",
    not_allowed: "Only an owner who has confirmed their email can connect Slack.",
    signed_out: "You were signed out while connecting Slack. Sign in and try again.",
    slack_unreachable: "We couldn't reach Slack. Try again in a minute.",
    slack_error: "Slack didn't accept the connection. Try again, and check that the Slack app's redirect URL matches this server."
  };

  function route() {
    var path = location.hash.replace(/^#/, "").split("?")[0] || "/";
    // Links from emails work whether or not this browser is signed in.
    if (path === "/verify") return renderVerifyLink();
    if (path === "/reset") return renderReset();
    if (path === "/forgot") return renderForgot();
    if (path === "/invite") return renderInvite();
    if (!state.me) return renderAuth(path === "/signup" ? "signup" : "signin");
    var resume = sessionStorageTake("after_signin");
    if (resume) { location.hash = resume; return; }
    if (state.me.verification_required && !state.me.account.email_verified) return renderVerifyGate();
    if (path === "/team") return renderTeam();
    if (path === "/schedules") return renderSchedules();
    if (path === "/account") return renderAccount();
    var match = path.match(/^\/reports\/(\d+)$/);
    if (match) return renderReport(match[1]);
    if (path === "/setup") return renderSetup();
    if (path === "/new") return renderNew();
    if (path === "/reports") return renderReports();
    return renderHome();
  }

  window.addEventListener("hashchange", route);
  document.addEventListener("keydown", function (event) {
    var tag = (event.target.tagName || "").toLowerCase();
    if (event.key === "/" && tag !== "input" && tag !== "textarea" && tag !== "select") {
      var box = document.getElementById("global-search");
      if (box) { event.preventDefault(); box.focus(); }
    }
  });

  // Slack OAuth returns to /ui/?slack=connected (or slack=error&reason=...);
  // carry that into the setup screen.
  var query = new URLSearchParams(location.search);
  if (query.get("slack")) {
    var carry = new URLSearchParams({ slack: query.get("slack") });
    if (query.get("reason")) carry.set("reason", query.get("reason"));
    history.replaceState(null, "", "/ui/#/setup?" + carry.toString());
  }

  fetch("/api/v1/account/me", { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (response) { return response.ok ? response.json() : null; })
    .catch(function () { return null; })
    .then(function (me) {
      state.me = me;
      route();
    });
})();
