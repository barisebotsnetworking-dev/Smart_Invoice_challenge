// Review page. State comes from the JSON script tag, then from each /api/validate response.
// Extracted text is only ever written with textContent or .value, never innerHTML.
(function () {
  "use strict";

  var S = JSON.parse(document.getElementById("state").textContent);
  var TEXT = [["vendor_name", "Vendor name"], ["vendor_tax_id", "Vendor tax ID"], ["invoice_number", "Invoice number"],
  ["po_number", "PO number"]];
  var DATES = [["invoice_date", "Invoice date (YYYY-MM-DD)"], ["due_date", "Due date (YYYY-MM-DD)"]];
  var MONEY = [["subtotal", "Subtotal"], ["tax_amount", "Tax"], ["discount_amount", "Discount"],
  ["total_amount", "Total"]];
  var GROUNDED = ["vendor_name", "invoice_number", "invoice_date", "total_amount"];
  var GROUND_TEXT = {
    verified: ["Verified in PDF text layer", "bg-success"],
    not_found: ["Not found in text layer", "bg-warning text-dark"],
    not_verifiable: ["Not text-verifiable (scan/photo)", "bg-secondary"],
    empty: ["Nothing to verify", "bg-light text-dark"]
  };
  var GROUND_TIP = "For the local engine the PDF text layer is the same text the parser read, so this check only catches parser bugs. It is independent only for the optional Gemini engine.";
  var BANNER = {
    GREEN: ["verdict-green", "Safe to approve"], AMBER: ["verdict-amber", "Needs a human look"],
    RED: ["verdict-red", "Do not pay: critical hold"]
  };

  var acked = new Set();
  var timers = {};
  var chain = Promise.resolve();
  var $ = function (id) { return document.getElementById(id); };

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function idFor(key) { return "f-" + key.replace(/\./g, "-"); }

  // ------------------------------------------------------------ build
  function buildPages() {
    var box = $("pages");
    if (!S.page_urls.length) { box.appendChild(el("p", "text-muted", "Preview unavailable")); return; }
    S.page_urls.forEach(function (u, i) {
      var img = el("img", "page-img");
      img.src = u;
      img.alt = "Page " + (i + 1) + " of the uploaded invoice";
      img.addEventListener("error", function () { img.replaceWith(el("p", "text-muted", "Preview unavailable")); });
      box.appendChild(img);
    });
  }

  function fieldRow(key, label, kind) {
    var row = el("div", "mb-2");
    var lab = el("label", "form-label mb-0", label);
    lab.htmlFor = idFor(key);
    var inp = el("input", "form-control form-control-sm");
    inp.id = idFor(key);
    inp.dataset.key = key;
    inp.dataset.kind = kind;
    inp.autocomplete = "off";
    if (kind === "currency") inp.maxLength = 3;
    inp.addEventListener("input", function () { schedule(key); });
    inp.addEventListener("change", function () { schedule(key, 0); });
    row.appendChild(lab);
    if (GROUNDED.indexOf(key) >= 0) {
      var b = el("span", "badge ms-2 grounding");
      b.id = "g-" + key;
      b.title = GROUND_TIP;
      lab.appendChild(b);
    }
    row.appendChild(inp);
    var hint = el("div", "form-text");
    hint.id = "h-" + key;
    row.appendChild(hint);
    if (key === "total_amount") {
      var cand = el("div", "mt-1");
      cand.id = "cand-total";
      row.appendChild(cand);
    }
    return row;
  }

  function buildFields() {
    var box = $("fields");
    var cat = el("div", "mb-2");
    var catLab = el("label", "form-label mb-0", "Document type");
    catLab.htmlFor = idFor("document_category");
    var sel = el("select", "form-select form-select-sm");
    sel.id = idFor("document_category");
    [["invoice", "Invoice"], ["credit_note", "Credit note"], ["statement_or_other", "Statement or other (not an invoice)"]]
      .forEach(function (o) { var op = el("option", null, o[1]); op.value = o[0]; sel.appendChild(op); });
    sel.addEventListener("change", function () { schedule("document_category", 0); });
    cat.appendChild(catLab);
    cat.appendChild(sel);
    var lbl = el("div", "form-text");
    lbl.id = "h-document_category";
    cat.appendChild(lbl);
    box.appendChild(cat);
    TEXT.forEach(function (f) { box.appendChild(fieldRow(f[0], f[1], "text")); });
    DATES.forEach(function (f) { box.appendChild(fieldRow(f[0], f[1], "date")); });
    box.appendChild(fieldRow("currency", "Currency (3 letters)", "currency"));
    MONEY.forEach(function (f) { box.appendChild(fieldRow(f[0], f[1], "money")); });
  }

  // ------------------------------------------------------------ read / write values
  function valueOf(key, kind) {
    var f = S.values[key];
    if (kind === "currency") return S.values.currency || "";
    if (kind === "money") return (f && f.normalized) || "";
    return (f && f.value) || "";
  }

  function editFor(key) {
    var e = $(idFor(key));
    if (key === "document_category") return e.value;
    if (key === "has_handwritten_notes") return e.checked;
    if (key === "currency") return e.value.trim().toUpperCase();
    if (key === "line_items") return collectLines();
    var kind = e.dataset.kind;
    if (kind === "money") return { normalized: e.value.trim() };
    return { value: e.value };
  }

  function schedule(key, delay) {
    clearTimeout(timers[key]);
    timers[key] = setTimeout(function () {
      var e = {};
      e[key] = editFor(key);
      send(e);
    }, delay === undefined ? 400 : delay);
  }

  // ------------------------------------------------------------ line items
  function lineInput(i, k, v, cls) {
    var inp = el("input", "form-control form-control-sm " + (cls || ""));
    inp.value = v || "";
    inp.dataset.k = k;
    inp.setAttribute("aria-label", k.replace(/_/g, " ") + " row " + (i + 1));
    inp.addEventListener("input", function () { schedule("line_items"); });
    inp.addEventListener("change", function () { schedule("line_items", 0); });
    return inp;
  }

  function buildLines() {
    var tb = document.querySelector("#lines tbody");
    tb.textContent = "";
    (S.values.line_items || []).forEach(function (li, i) {
      var tr = el("tr");
      tr.id = idFor("line_items." + i);
      [["description", li.description], ["quantity", li.quantity], ["unit_price", li.unit_price],
      ["line_total_normalized", li.line_total_normalized]].forEach(function (p) {
        var td = el("td");
        td.appendChild(lineInput(i, p[0], p[1], p[0] === "description" ? "" : "text-end"));
        tr.appendChild(td);
      });
      var td = el("td");
      var del = el("button", "btn btn-outline-secondary btn-sm", "x");
      del.type = "button";
      del.setAttribute("aria-label", "Remove row " + (i + 1));
      del.addEventListener("click", function () { tr.remove(); schedule("line_items", 0); });
      td.appendChild(del);
      tr.appendChild(td);
      if (li.readability === "uncertain") tr.title = "Read with low certainty";
      tb.appendChild(tr);
    });
  }

  function collectLines() {
    return Array.prototype.map.call(document.querySelectorAll("#lines tbody tr"), function (tr) {
      var o = {};
      tr.querySelectorAll("input").forEach(function (inp) {
        var v = inp.value.trim();
        o[inp.dataset.k] = inp.dataset.k === "description" ? v : (v === "" ? null : v);
      });
      return o;
    });
  }

  function updateLines() {
    var rows = document.querySelectorAll("#lines tbody tr");
    var items = S.values.line_items || [];
    if (rows.length !== items.length) { buildLines(); return; }
    rows.forEach(function (tr, i) {
      tr.querySelectorAll("input").forEach(function (inp) {
        if (document.activeElement !== inp) inp.value = items[i][inp.dataset.k] || "";
      });
      tr.title = items[i].readability === "uncertain" ? "Read with low certainty" : "";
    });
  }

  // ------------------------------------------------------------ render from state
  function render() {
    var b = BANNER[S.verdict];
    var v = $("verdict");
    v.className = "verdict-banner mb-2 " + b[0];
    v.textContent = S.verdict + ": " + b[1];
    var sm = el("small", null, S.status_label + (S.status !== "pending" ? " (" + S.status + ")" : ""));
    v.appendChild(sm);

    var meta = $("meta");
    meta.textContent = "";
    meta.appendChild(document.createTextNode("Reader: " + (S.engine || "unknown") + ". Source: " + S.source_kind + ". "));
    if (S.recorded_label) meta.appendChild(el("span", "badge bg-info text-dark me-1", S.recorded_label));
    if (S.as_of) meta.appendChild(document.createTextNode("Evaluated as of " + S.as_of + " (recorded sample). "));
    if (S.fallback) meta.appendChild(el("span", "badge bg-warning text-dark", "Entered by hand"));

    // drop acknowledgements for issues that no longer exist
    var ids = new Set(S.issues.map(function (i) { return i.id; }));
    acked.forEach(function (id) { if (!ids.has(id)) acked.delete(id); });
    renderIssues();

    var all = TEXT.concat(DATES).concat([["currency"]]).concat(MONEY);
    all.forEach(function (f) {
      var key = f[0], e = $(idFor(key));
      var kind = e.dataset.kind;
      if (document.activeElement !== e) e.value = valueOf(key, kind);
      var hint = $("h-" + key);
      var fv = S.values[key];
      var parts = [];
      if (fv && typeof fv === "object") {
        if (fv.raw_text && fv.raw_text !== (fv.value || fv.normalized)) parts.push("Printed: " + fv.raw_text);
        if (fv.readability === "uncertain") parts.push("Read with low certainty. Check the original.");
        if (fv.readability === "missing") parts.push("Not found on the document.");
      }
      if (S.edited.indexOf(key) >= 0) parts.push("Edited by the clerk.");
      hint.textContent = parts.join(" ");
      var g = $("g-" + key);
      if (g) {
        var t = GROUND_TEXT[S.grounding[key]] || GROUND_TEXT.empty;
        g.textContent = t[0];
        g.className = "badge ms-2 grounding " + t[1];
      }
    });
    var cat = $(idFor("document_category"));
    if (document.activeElement !== cat) cat.value = S.values.document_category;
    $("h-document_category").textContent = "Read as: " + (S.values.document_type_label || "unlabelled document");
    var hw = $("f-has_handwritten_notes");
    hw.checked = !!S.values.has_handwritten_notes;

    renderCandidates();
    updateLines();
    highlight();
    renderDecision();
  }

  function renderCandidates() {
    var box = $("cand-total");
    box.textContent = "";
    var competing = S.issues.some(function (i) { return i.code === "TOTAL_COMPETING"; });
    if (!competing) return;
    box.appendChild(el("div", "small fw-semibold", "Several totals were found. Pick the amount to pay, or confirm the one shown:"));
    var seen = {};
    ((S.candidates && S.candidates.total_amount) || []).forEach(function (c) {
      var n = c.normalized || c.raw_text;
      if (!c.normalized || seen[n]) return;
      seen[n] = true;
      var btn = el("button", "btn btn-outline-secondary btn-sm me-1 mb-1",
        "Use " + (c.raw_text || c.normalized) + (c.label ? " (" + c.label + ")" : ""));
      btn.type = "button";
      btn.disabled = S.status !== "pending";
      btn.addEventListener("click", function () { send({ total_amount: { normalized: c.normalized } }); });
      box.appendChild(btn);
    });
    var cur = S.values.total_amount && S.values.total_amount.normalized;
    if (cur) {
      var ok = el("button", "btn btn-outline-primary btn-sm mb-1", "Confirm " + cur + " as the total");
      ok.type = "button";
      ok.disabled = S.status !== "pending";
      ok.addEventListener("click", function () { send({ total_amount: { normalized: cur, confirmed: true } }); });
      box.appendChild(ok);
    }
  }

  function renderIssues() {
    var ul = $("issues");
    ul.textContent = "";
    if (!S.issues.length) { ul.appendChild(el("li", "text-success", "No issues found.")); return; }
    S.issues.forEach(function (i) {
      var li = el("li", "issue issue-" + i.severity);
      var cb = el("input", "form-check-input me-2");
      cb.type = "checkbox";
      cb.id = "ack-" + i.id.replace(/[^a-zA-Z0-9]/g, "_");
      cb.checked = acked.has(i.id);
      cb.disabled = S.status !== "pending";
      cb.setAttribute("aria-label", "I have checked this: " + i.message);
      cb.addEventListener("change", function () {
        if (cb.checked) acked.add(i.id); else acked.delete(i.id);
        send({});
      });
      var msg = el("span", "msg", i.message);
      msg.addEventListener("click", function () { focusField(i.field); });
      li.appendChild(cb);
      li.appendChild(msg);
      li.appendChild(el("div", "small text-muted ms-4", "I have checked this (" + i.field.replace(/_/g, " ") + ")"));
      var matches = (i.detail && i.detail.matches) || [];
      matches.forEach(function (m) {
        li.appendChild(el("div", "small ms-4", m.reason + ": " + [m.vendor_name, m.invoice_number, m.invoice_date,
        m.total_amount, m.status].filter(Boolean).join(", ")));
      });
      ul.appendChild(li);
    });
  }

  function highlight() {
    document.querySelectorAll(".hl-red,.hl-amber").forEach(function (e) { e.classList.remove("hl-red", "hl-amber"); });
    S.issues.forEach(function (i) {
      if (i.field === "document") return;
      var e = $(idFor(i.field));
      if (!e) return;
      if (i.severity === "red") { e.classList.remove("hl-amber"); e.classList.add("hl-red"); }
      else if (!e.classList.contains("hl-red")) e.classList.add("hl-amber");
    });
  }

  function focusField(field) {
    var target = field === "document" ? $("verdict") : $(idFor(field));
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    target.classList.add("flash");
    setTimeout(function () { target.classList.remove("flash"); }, 1300);
    if (target.focus && field !== "document") target.focus({ preventScroll: true });
  }

  // ------------------------------------------------------------ decision
  function noteLen() { return $("override").value.trim().length; }

  function renderDecision() {
    var pending = S.status === "pending";
    $("override-box").classList.toggle("d-none", !S.approve.needs_override_note);
    var ok = pending && S.approve.allowed && $("reviewer").value.trim().length >= 1 &&
      (!S.approve.needs_override_note || (noteLen() >= 10 && noteLen() <= 500));
    $("approve-btn").disabled = !ok;
    if (!pending) lock();
  }

  function lock() {
    document.querySelectorAll("#fields input, #fields select, #fields button, #lines input, #lines button, #add-line, #f-has_handwritten_notes, #reviewer, #override, #approve-btn, #reject-btn")
      .forEach(function (e) { e.disabled = true; });
  }

  function showAlert(msg) {
    var a = $("alert");
    a.textContent = msg;
    a.classList.remove("d-none");
  }

  // ------------------------------------------------------------ network (calls are serialised)
  function send(edits) {
    chain = chain.then(function () { return doValidate(edits); }).catch(function () { });
    return chain;
  }

  function doValidate(edits) {
    var body = {
      invoice_id: S.id, edits: edits || {}, acknowledged: Array.from(acked),
      override_note: $("override").value
    };
    return fetch("/api/validate", {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body)
    })
      .then(function (r) { return r.json().then(function (j) { return [r.status, j]; }); })
      .then(function (p) {
        var status = p[0], j = p[1];
        document.querySelectorAll(".is-invalid").forEach(function (e) { e.classList.remove("is-invalid"); });
        if (status === 200) { $("alert").classList.add("d-none"); S = j; render(); return; }
        var fields = (j.error && j.error.fields) || {};
        var keys = Object.keys(fields);
        if (status === 422 && keys.length) {
          keys.forEach(function (k) {
            var e = $(idFor(k.indexOf("line_items") === 0 ? "line_items." + (k.split(".")[1] || "0") : k));
            if (e) e.classList.add("is-invalid");
          });
          showAlert(keys.map(function (k) { return fields[k]; }).join(" "));
          return;
        }
        showAlert((j.error && j.error.message) || "The server rejected the request.");
      })
      .catch(function () { showAlert("Could not reach the server. Your last change was not saved."); });
  }

  function post(url, body) {
    return fetch(url, {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    })
      .then(function (r) { return r.json().then(function (j) { return [r.status, j]; }); });
  }

  $("approve-btn").addEventListener("click", function () {
    $("approve-btn").disabled = true;
    chain.then(function () {
      return post("/api/invoices/" + S.id + "/approve",
        { reviewer_name: $("reviewer").value, acknowledged: Array.from(acked), override_note: $("override").value });
    }).then(function (p) {
      var status = p[0], j = p[1];
      if (status === 200) {
        S.status = "approved";
        var a = $("audit");
        a.classList.remove("d-none");
        a.textContent = "Approved by " + $("reviewer").value.trim() + " at " + j.approved_at + " with verdict " +
          j.verdict + ". The audit record is saved. ";
        var link = el("a", null, "Export JSON");
        link.href = j.export_url;
        a.appendChild(link);
        lock();
        return;
      }
      var d = (j.error && j.error.detail) || {};
      if (d.unacked) {
        d.unacked.forEach(function (id) {
          var c = $("ack-" + id.replace(/[^a-zA-Z0-9]/g, "_"));
          if (c) c.classList.add("is-invalid");
        });
      }
      showAlert((j.error && j.error.message) || "Approval failed.");
      renderDecision();
    }).catch(function () { showAlert("Could not reach the server."); renderDecision(); });
  });

  $("reject-btn").addEventListener("click", function () {
    if (!window.confirm("Reject this invoice? A rejected invoice no longer blocks duplicate checks.")) return;
    post("/api/invoices/" + S.id + "/reject", { reviewer_name: $("reviewer").value, reason: "" }).then(function (p) {
      if (p[0] === 200) {
        S.status = "rejected";
        var a = $("audit");
        a.className = "alert alert-secondary mt-3";
        a.textContent = "Rejected.";
        lock();
      } else {
        showAlert((p[1].error && p[1].error.message) || "Rejection failed.");
      }
    }).catch(function () { showAlert("Could not reach the server."); });
  });

  $("reviewer").addEventListener("input", renderDecision);
  $("override").addEventListener("input", function () {  // the note only refreshes the approve block
    renderDecision();
    clearTimeout(timers.__note);
    timers.__note = setTimeout(function () { send({}); }, 400);
  });
  $("f-has_handwritten_notes").addEventListener("change", function () { schedule("has_handwritten_notes", 0); });
  $("add-line").addEventListener("click", function () {
    S.values.line_items = collectLines().concat([{
      description: "New item", quantity: null, unit_price: null,
      line_total_normalized: null
    }]);
    buildLines();
    schedule("line_items", 0);
  });

  buildPages();
  buildFields();
  buildLines();
  render();
})();
