"use strict";
const $ = (s) => document.querySelector(s),
  $$ = (s) => Array.from(document.querySelectorAll(s));
const { page, client, doc, role } = document.body.dataset,
  base = "/api/c/" + client,
  root = "/c/" + client;
const csrf = $("meta[name=csrf]").content;
const paths = {
  lock: "M5 10h14v11H5z M8 10V7a4 4 0 018 0v3M12 14v3",
  files: "M7 3h9l4 4v11H7zM15 3v5h5M3 7v14h12M10 12h6",
  users: "M3 20v-2a6 5 0 0112 0v2M5 7a4 4 0 108 0a4 4 0 10-8 0M16 4a4 4 0 010 7m2 3q4 1 3 6",
  building: "M4 21V4h11v17m0-12h5v12M2 21h20M8 8h3m-3 4h3m-3 4h3",
  receipt: "M5 3h14v18l-4-2-3 2-3-2-4 2zM9 8h6m-6 4h6",
  chat: "M5 4h14a2 2 0 012 2v10a2 2 0 01-2 2H9l-6 3V6a2 2 0 012-2zM8 9h8m-8 4h5",
  eye: "M2 12Q12 -3 22 12Q12 27 2 12M9 12a3 3 0 106 0a3 3 0 10-6 0",
  up: "M12 20V4m-7 7 7-7 7 7",
  down: "M6 9l6 6 6-6",
  right: "M4 12h16m-7-7 7 7-7 7",
  diagonal: "M5 19 19 5M8 5h11v11",
  logout: "M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
  menu: "M3 6h18M3 12h18M3 18h18",
  upload: "M4 15v5h16v-5M12 16V3m-6 6 6-6 6 6",
  plus: "M5 12h14M12 5v14",
  close: "M5 5l14 14M19 5 5 19",
  search: "M3 10a7 7 0 1014 0 7 7 0 10-14 0m12 5 6 6",
};
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}
function icon(k) {
  const n = el("i");
  n.innerHTML =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' +
    paths[k] +
    '"/></svg>';
  return n;
}
$$("i[data-icon]").forEach((n) => n.replaceWith(icon(n.dataset.icon)));
function button(t, fn, cls = "btn") {
  const n = el("button", cls, t);
  n.type = "button";
  n.onclick = fn;
  return n;
}
function link(t, url, cls = "link") {
  const n = el("a", cls, t);
  n.href = url;
  return n;
}
function notice(text) {
  const n = $("#toast");
  n.textContent = text;
  n.hidden = false;
  clearTimeout(notice.id);
  notice.id = setTimeout(() => (n.hidden = true), 5000);
}
async function api(path, data) {
  const form = data instanceof FormData;
  const response = await fetch(
    path,
    data
      ? {
          method: "POST",
          headers: { "x-csrf": csrf, ...(form ? {} : { "Content-Type": "application/json" }) },
          body: form ? data : JSON.stringify(data),
        }
      : {},
  );
  if (response.status === 401 && page !== "login") {
    location.replace("/login");
    throw Error("Your session has expired.");
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Error(
      typeof body.detail === "string" ? body.detail : "Unable to complete this request. Check the input.",
    );
  return body;
}
function login() {
  const form = $("#login"),
    pass = form.elements.password;
  let create = false;
  $("#reveal").onclick = (e) => {
    pass.type = pass.type === "text" ? "password" : "text";
    e.currentTarget.title = pass.type === "text" ? "Hide password" : "Show password";
    e.currentTarget.setAttribute("aria-label", e.currentTarget.title);
  };
  $("#signup").onclick = () => {
    create = !create;
    $("#firmLabel").hidden = form.elements.firm.disabled = !create;
    form.elements.firm.required = create;
    $("#greeting").textContent = create ? "Create your practice" : "Welcome back";
    $("#subhead").textContent = create
      ? "Start a private workspace for yourself or your team."
      : "Sign in to your practice workspace.";
    $("#submit").replaceChildren(create ? "Create practice" : "Sign in", icon("right"));
    pass.autocomplete = create ? "new-password" : "current-password";
    pass.placeholder = create ? "At least 10 characters" : "Enter your password";
    $(".switch span").textContent = create ? "Already registered?" : "New to Practice Desk?";
    $("#signup").textContent = create ? "Sign in" : "Create a practice";
    $("#error").textContent = "";
  };
  form.onsubmit = async (e) => {
    e.preventDefault();
    $("#submit").disabled = true;
    try {
      await api("/auth", Object.fromEntries(new FormData(form)));
      location.replace("/");
    } catch (err) {
      $("#error").textContent = err.message;
      $("#submit").disabled = false;
    }
  };
}
function modal(title) {
  const box = $("#dialog");
  $("#dialogTitle").textContent = title;
  const n = $("#content");
  n.replaceChildren();
  if (!box.open) box.showModal();
  return n;
}
function formDialog(title, submit, action) {
  const form = el("form"),
    error = el("div", "error"),
    ok = el("button", "primary wide", submit);
  form.append(error, ok);
  modal(title).append(form);
  form.onsubmit = async (e) => {
    e.preventDefault();
    ok.disabled = true;
    try {
      await action(form);
    } catch (err) {
      error.textContent = err.message;
      ok.disabled = false;
    }
  };
  return (label, field) => {
    const n = el("label", "", label);
    n.append(field);
    form.insertBefore(n, error);
  };
}
function input(name, type = "text") {
  const n = el("input");
  n.type = type;
  n.name = name;
  n.required = true;
  n.maxLength = type === "email" ? 230 : 80;
  return n;
}
const clientNames = () => Array.from($("#client").options).filter((x) => x.value);
async function manage() {
  const roster = $("#roster");
  if (!roster) return;
  function edit(u) {
    const field = formDialog(
      u ? "Edit access" : "Add a member",
      u ? "Save access" : "Create account",
      async (form) => {
        const data = new FormData(form),
          v = Object.fromEntries(data);
        v.clients = data.getAll("clients");
        const res = await api("/api/people" + (u ? "/" + u.id : ""), v);
        if (u) $("#dialog").close();
        else {
          const content = modal("Account created");
          content.append(
            el(
              "p",
              "",
              "Share these credentials privately with " + v.email + ". The password will only be shown once.",
            ),
            el("code", "", res.password),
          );
        }
        await manage();
      },
    );
    if (!u) {
      field("Email address", input("email", "email"));
      const select = el("select");
      select.name = "role";
      select.add(new Option("Accountant", "accountant"));
      select.add(new Option("Client", "client"));
      field("Role", select);
    } else field(u.email, el("small", "", u.role));
    const checks = el("div", "checks");
    for (const opt of clientNames()) {
      const n = el("label"),
        check = input("clients", "checkbox");
      check.required = false;
      check.value = opt.value;
      check.checked = !!u?.clients.includes(opt.value);
      n.append(check, opt.text);
      checks.append(n);
    }
    if (!checks.childElementCount) checks.textContent = "Create a client to assign access.";
    field("Assigned workspaces", checks);
  }
  $("#addPerson").onclick = () => edit();
  const members = await api("/api/people");
  roster.replaceChildren();
  for (const u of members) {
    const n = el("div", "member"),
      desc = el("div");
    desc.append(
      el("b", "", u.email),
      el(
        "p",
        "",
        u.role === "admin"
          ? "All clients"
          : clientNames()
              .filter((opt) => u.clients.includes(opt.value))
              .map((o) => o.text)
              .join(", ") || "Unassigned",
      ),
    );
    n.append(desc, el("span", "pill", u.role));
    if (u.role !== "admin") n.append(button("Edit access", () => edit(u)));
    roster.append(n);
  }
}
let documents = [],
  snapshot = "",
  polling = false;
function status(d) {
  return el("span", "state " + d.state, d.state);
}
function files() {
  const target = $("#docs");
  if (!target) return;
  const filter = ($("#filter")?.value || "").toLowerCase();
  target.replaceChildren();
  for (const d of documents.filter((d) => d.name.toLowerCase().includes(filter))) {
    const n = el("div", "file"),
      details = el("div", "fileinfo");
    const title =
      d.state === "Ready" && role !== "client"
        ? link(d.name, root + "/view/" + d.id, "filetitle")
        : el("b", "filetitle", d.name);
    title.title = d.name;
    const info = el("small");
    if (d.state === "Ready")
      info.textContent =
        d.pages +
        (d.pages === 1 ? " page" : " pages") +
        (d.warnings ? " · " + d.warnings + " review flags" : "");
    else info.textContent = d.stage + " · attempt " + d.attempts + " of 3" + (d.error ? " · " + d.error : "");
    details.append(title, info);
    const format = el("span", "format " + d.format, d.format.toUpperCase());
    n.append(format, details, status(d));
    if (d.state === "Failed" && role !== "client")
      n.append(
        button("Retry", async () => {
          try {
            await api(base + "/d/" + d.id + "/retry", {});
            await refresh();
          } catch (e) {
            notice(e.message);
          }
        }),
      );
    if (page === "documents" && d.state === "Ready" && role !== "client")
      n.append(link("Inspect", root + "/view/" + d.id, "btn"));
    target.append(n);
  }
  if (!target.childElementCount)
    target.append(
      el("p", "empty", filter ? "No matching files." : "No files yet. Upload a document to begin."),
    );
}
async function refresh() {
  if (polling) return;
  polling = true;
  try {
    const r = await api(base),
      stamp = JSON.stringify(r);
    if (snapshot === stamp) return;
    snapshot = stamp;
    documents = r.documents;
    files();
    $("#count").textContent = documents.length;
    const ready = documents.filter((d) => d.state === "Ready"),
      pending = documents.length - ready.length;
    $("#coverage").textContent = pending
      ? ready.length + " of " + documents.length + " files searchable · Other files are excluded"
      : page === "chat"
        ? "Only ready documents in this workspace are searched."
        : ready.length +
          " ready · " +
          documents.filter((d) => d.format === "pdf").length +
          " of 50 PDF spaces used";
    if (page === "chat") {
      const scope = $("#scope"),
        old = scope.value;
      scope.replaceChildren(new Option("All ready documents (" + ready.length + ")", ""));
      ready.forEach((d) => scope.add(new Option(d.name, d.id)));
      scope.value = old;
      $(".send").disabled = !ready.length || asking;
      $("#suggestions").hidden = !ready.length;
      $("#first").hidden = !!ready.length;
      $("#hint").textContent = ready.length
        ? "Get answers with quotes and page references."
        : documents.length
          ? "Your ready documents will appear here."
          : "Upload your first document to ask a question.";
    }
  } catch (e) {
    if (e.message.startsWith("Unavailable")) location.replace("/");
    else notice(e.message);
  } finally {
    polling = false;
  }
}
function uploads() {
  const open = () => {
    const n = modal("Upload files"),
      picker = el("input"),
      list = el("div", "queue");
    picker.type = "file";
    picker.multiple = true;
    picker.accept = ".pdf,.jpeg,.jpg,.png";
    picker.id = "picker";
    picker.setAttribute("aria-label", "Choose files");
    n.append(
      el(
        "p",
        "",
        "Add to " +
          $("#client").selectedOptions[0].text +
          " · PDF, PNG or JPEG. Each file can be up to 24 MiB.",
      ),
      picker,
      list,
    );
    picker.onchange = () => send(Array.from(picker.files), list);
    return list;
  };
  async function send(arr, n) {
    for (const f of arr) {
      const row = el("p", "", f.name + " — uploading…");
      n.prepend(row);
      const data = new FormData();
      data.set("file", f);
      try {
        if (f.size > 24 * 1024 ** 2) throw Error("Over the 24 MiB limit.");
        const res = await api(base + "/upload", data);
        row.textContent = f.name + " — " + (res.duplicate ? "Already uploaded" : res.state);
        await refresh();
      } catch (e) {
        row.className = "error";
        row.textContent = f.name + " — " + e.message;
      }
    }
  }
  $$(".upload").forEach((n) => (n.onclick = open));
  document.ondragover = (e) => e.preventDefault();
  document.ondrop = (e) => {
    e.preventDefault();
    if (e.dataTransfer.files.length) send([...e.dataTransfer.files], open());
  };
}
function cite(q) {
  const { document: id, page: p, line } = q.source;
  const item = el("details", "quote"),
    summary = el("summary", "", q.heading);
  const go =
    role === "client"
      ? button(
          q.name + " · p. " + p,
          () => {
            const im = el("img", "evidence");
            im.alt = "Original page " + p;
            im.src = base + "/d/" + id + "/page/" + p;
            modal(q.name + " · p. " + p).append(im);
          },
          "citation",
        )
      : link(q.name + " · p. " + p, root + "/view/" + id + "?page=" + p + "&line=" + line, "citation");
  item.append(summary, el("blockquote", "", q.quote), el("small", "", q.context));
  return [go, item];
}
function message(q, r) {
  const msg = el("div", "msg");
  msg.append(el("div", "question", q));
  const answer = el("div", "answer"),
    by = el("div", "by", "Practice Desk");
  by.append(el("small", "pill", "Cache " + r.cache));
  answer.append(by);
  for (const note of r.notes || []) answer.append(el("p", "missing", note));
  for (const part of r.parts) {
    const n = el("div", "claim");
    n.append(el("div", "claimtext", part.answer));
    let sources = n;
    if (part.evidence.length > 2) {
      sources = el("details", "sources");
      const pages = [...new Set(part.evidence.map((q) => q.source.page))].sort((a, b) => a - b);
      const where = pages.length === 1 ? "Page " : "Pages ";
      sources.append(el("summary", "", where + pages.join(", ") + " · " + part.evidence.length + " supporting quotes"));
      n.append(sources);
    }
    for (const quote of part.evidence) sources.append(...cite(quote));
    answer.append(n);
  }
  if (r.fallback)
    answer.append(el("p", "missing", (r.missing.length ? r.missing.join(", ") + " — " : "") + r.fallback));
  msg.append(answer);
  $("#stream").append(msg);
}
let asking = false,
  thread = "main",
  epoch = 0;
async function historyFor(name, render = true) {
  const ticket = ++epoch,
    scope = $("#scope").value;
  thread = name;
  if (render) {
    $$(".msg").forEach((n) => n.remove());
    $(".starter").hidden = false;
    $("#threads").replaceChildren();
    $("textarea").value = "";
    asking = false;
    $(".send").disabled = !documents.some((d) => d.state === "Ready");
  }
  try {
    const r = await api(base + "/history?thread=" + encodeURIComponent(name) + "&scope=" + scope);
    if (ticket !== epoch) return;
    if (render) {
      $(".starter").hidden = !!r.messages.length;
      for (const m of r.messages) message(m.query, m.result);
      $("#stream").scrollTop = $("#stream").scrollHeight;
    }
    const list = $("#threads");
    list.replaceChildren();
    for (const t of r.threads) {
      const btn = button(t.query, () => historyFor(t.thread), name === t.thread ? "current" : "");
      btn.title = t.query;
      list.append(btn);
    }
    if (!r.threads.length) list.append(el("small", "", "No conversations yet"));
  } catch (e) {
    notice(e.message);
  }
}
function chat() {
  $("#scope").onchange = () => historyFor("main");
  $("#newchat").onclick = () => historyFor(crypto.randomUUID());
  const ask = $("#ask"),
    box = $("textarea");
  $$(".suggest").forEach(
    (n) =>
      (n.onclick = () => {
        box.value = n.textContent;
        box.focus();
      }),
  );
  box.onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      ask.requestSubmit();
    }
  };
  ask.onsubmit = async (e) => {
    e.preventDefault();
    const query = box.value.trim(),
      stream = $("#stream");
    if (asking || !query || $(".send").disabled) return;
    const ticket = ++epoch,
      scope = $("#scope").value;
    asking = true;
    $(".send").disabled = true;
    box.value = "";
    $(".starter").hidden = true;
    const waiting = el("div", "msg waiting", "Searching ready documents…");
    stream.append(waiting);
    stream.scrollTop = stream.scrollHeight;
    try {
      const r = await api(base + "/ask", { scope, query, thread });
      if (ticket !== epoch) return;
      waiting.remove();
      message(query, r);
      $(".msg:last-child").scrollIntoView({ block: "start" });
      asking = false;
      $(".send").disabled = false;
      historyFor(thread, false);
    } catch (err) {
      if (ticket !== epoch) return;
      notice(err.message);
      waiting.remove();
      box.value = query;
      asking = false;
      $(".send").disabled = false;
      $(".starter").hidden = !!$(".msg");
    }
  };
  historyFor(thread);
}

async function inspect() {
  const prefix = base + "/d/" + doc;
  const d = await api(prefix + "/json"),
    select = $("#pagenum"),
    params = new URLSearchParams(location.search);
  let current = Number(params.get("page")) || 1,
    tab = "summary";
  if (current < 1 || current > d.pages.length || !Number.isInteger(current)) current = 1;
  $("#filename").textContent = d.name;
  d.pages.forEach((p) => select.add(new Option("Page " + p.number + " of " + d.pages.length, p.number)));
  function go(n, line) {
    current = n;
    select.value = n;
    $("#prev").disabled = n === 1;
    $("#next").disabled = n === d.pages.length;
    $("#preview").src = prefix + "/page/" + n;
    const rect = $("#highlight rect"),
      box = d.pages[n - 1].lines[line - 1]?.source.box;
    rect.setAttribute("width", 0);
    if (box) {
      const [x, y, r, b] = box;
      for (const [attr, v] of Object.entries({ x, y, width: r - x, height: b - y }))
        rect.setAttribute(attr, v);
      const focus = () => rect.scrollIntoView({ block: "center", inline: "nearest" });
      if ($("#preview").complete) requestAnimationFrame(focus);
      else $("#preview").onload = focus;
    } else {
      $("#preview").onload = null;
      $("#canvas").scrollTop = 0;
    }
    history.replaceState(null, "", "?page=" + n + (line ? "&line=" + line : ""));
    if (tab === "text") details();
  }
  $("#prev").onclick = () => go(current - 1);
  $("#next").onclick = () => go(current + 1);
  select.onchange = () => go(Number(select.value));
  $("#zoom").onclick = (e) =>
    (e.target.textContent = $("#sheet").classList.toggle("zoomed") ? "Fit width" : "Zoom in");
  const out = $("#results");
  function locate(src, text = "p. " + src.page) {
    const n = button(text, () => go(src.page, src.line), "locate");
    n.title = src.anchor;
    return n;
  }
  function field(k, value, source) {
    const row = el("div", "field");
    row.append(el("span", "", k.replaceAll("_", " ")), el("b", "", value ?? "—"));
    if (source) row.append(locate(source));
    out.append(row);
  }
  function details() {
    out.replaceChildren();
    $$("[data-tab]").forEach((n) => n.classList.toggle("selected", n.dataset.tab === tab));
    if (tab === "summary") {
      out.append(el("h4", "", d.kind + " · " + d.pages.length + " pages"));
      for (const [k, v] of Object.entries(d.fields)) field(k, v?.value, v?.source);
      for (const c of d.charges) field(c.label, c.value, c.source);
      const r = d.reconciliation;
      if (r) {
        out.append(el("h4", "", "Reconciliation · " + r.status));
        field("Sum of rows", r.rows_sum);
        field("With adjustments", r.computed);
        field("Printed less computed", r.difference);
      }
      if (d.warnings.length)
        out.append(
          button(
            "Review " + d.warnings.length + " flags",
            () => {
              tab = "review";
              details();
            },
            "flag",
          ),
        );
      if (d.tables.length)
        out.append(
          button(
            "Inspect tables (" + d.tables.reduce((n, t) => n + t.rows.length, 0) + " rows)",
            () => {
              tab = "tables";
              details();
            },
            "btn wide",
          ),
        );
      out.append(
        button(
          "Read page text",
          () => {
            tab = "text";
            details();
          },
          "link",
        ),
      );
    } else if (tab === "text") {
      out.append(el("h4", "", "Page " + current + " · Transcription"));
      for (const line of d.pages[current - 1].lines) out.append(locate(line.source, line.text));
    } else if (tab === "tables") {
      if (!d.tables.length) out.append(el("p", "", "No structured tables found."));
      for (const t of d.tables) {
        out.append(el("h4", "", t.type + " · page " + t.source.page + " · " + t.rows.length + " rows"));
        const wrap = el("div", "tablebox"),
          table = el("table"),
          head = el("tr");
        for (const v of ["Source", ...t.headers]) head.append(el("th", "", v));
        table.append(head);
        for (const row of t.rows) {
          const tr = el("tr"),
            td = el("td");
          td.append(locate(row.source));
          tr.append(td);
          for (const value of row.raw) tr.append(el("td", "", value));
          table.append(tr);
        }
        wrap.append(table);
        out.append(wrap);
      }
    } else {
      if (!d.warnings.length) out.append(el("p", "", "No review flags."));
      for (const w of d.warnings) {
        const n = el("div", "warning"),
          img = el("img");
        img.loading = "lazy";
        img.alt = "Source crop";
        img.src = prefix + "/page/" + w.source.page + "?crop=" + w.source.line;
        n.append(locate(w.source), el("b", "", w.message), el("p", "", w.source.anchor), img);
        out.append(n);
      }
    }
  }
  $$("[data-tab]").forEach(
    (n) =>
      (n.onclick = () => {
        tab = n.dataset.tab;
        details();
      }),
  );
  go(current, Number(params.get("line")));
  details();
}
async function init() {
  if (page === "login") {
    login();
    return;
  }
  $("#logout").onclick = async () => {
    await api("/logout", {});
    location.replace("/login");
  };
  $("#close").onclick = () => $("#dialog").close();
  $("#menu").onclick = () => $("#sidebar").classList.toggle("open");
  $("#client").onchange = (e) => {
    if (e.target.value) {
      epoch++;
      location.assign("/c/" + e.target.value);
    }
  };
  const create = () =>
    formDialog("Create a client", "Create workspace", async (f) => {
      const r = await api("/api/clients", { name: f.elements.name.value });
      location.assign("/c/" + r.id);
    })("Client name", input("name"));
  if ($("#newClient")) $("#newClient").onclick = create;
  if ($("#firstClient")) $("#firstClient").onclick = create;
  if (page === "people") {
    await manage();
    return;
  }
  if (page === "view") {
    await inspect();
    return;
  }
  uploads();
  if ($("#filter")) $("#filter").oninput = files;
  await refresh();
  setInterval(refresh, 2500);
  if (page === "chat") chat();
}
window.addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
init().catch((e) => notice(e.message));
