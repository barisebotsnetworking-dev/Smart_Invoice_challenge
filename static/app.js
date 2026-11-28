// Index page behaviour and the cookie check. Extracted text is only ever written with textContent or .value.
(function () {
  "use strict";

  fetch("/api/session", { credentials: "same-origin" })
    .then(function (r) { return r.json(); })
    .then(function (j) {
      if (!j.cookie_ok && document.getElementById("cookie-banner")) {
        // First visit also has no cookie yet; only warn if a second call still has none.
        return fetch("/api/session", { credentials: "same-origin" }).then(function (r2) { return r2.json(); })
          .then(function (j2) { if (!j2.cookie_ok) document.getElementById("cookie-banner").classList.remove("d-none"); });
      }
    })
    .catch(function () {});

  var zone = document.getElementById("drop-zone");
  if (!zone) return;
  var input = document.getElementById("file-input");
  var reading = document.getElementById("reading");
  var errBox = document.getElementById("upload-error");
  var errText = document.getElementById("upload-error-text");
  var busy = false;

  function showError(msg) { errText.textContent = msg; errBox.classList.remove("d-none"); }
  document.getElementById("upload-error-close").addEventListener("click", function () { errBox.classList.add("d-none"); });

  function setBusy(on) {
    busy = on;
    reading.classList.toggle("d-none", !on);
    input.disabled = on;
    document.querySelectorAll(".sample-btn").forEach(function (b) { b.disabled = on; });
  }

  function finish(resp) {
    return resp.json().then(function (j) {
      if (resp.status === 201) { window.location = "/review/" + j.id; return; }
      setBusy(false);
      showError((j.error && j.error.message) || "The server could not read this file.");
    });
  }

  function failed() {
    setBusy(false);
    showError("Could not reach the server. It may be waking up (about a minute on the free host). Try again.");
  }

  function send(url, body) {
    if (busy) return;
    errBox.classList.add("d-none");
    setBusy(true);
    fetch(url, { method: "POST", body: body, credentials: "same-origin" }).then(finish).catch(failed);
  }

  function upload(file) {
    if (!file) return;
    var fd = new FormData();
    fd.append("file", file);
    send("/api/upload", fd);
  }

  input.addEventListener("change", function () { upload(input.files[0]); });
  ["dragenter", "dragover"].forEach(function (ev) {
    zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.add("over"); });
  });
  ["dragleave", "drop"].forEach(function (ev) {
    zone.addEventListener(ev, function (e) { e.preventDefault(); zone.classList.remove("over"); });
  });
  zone.addEventListener("drop", function (e) { upload(e.dataTransfer.files[0]); });

  document.querySelectorAll(".sample-btn").forEach(function (b) {
    b.addEventListener("click", function () { send("/api/samples/" + encodeURIComponent(b.dataset.key), null); });
  });

  document.getElementById("reset-btn").addEventListener("click", function () {
    if (!window.confirm("Delete all invoices in your demo session? The seeded ledger stays.")) return;
    fetch("/api/reset", { method: "POST", credentials: "same-origin" })
      .then(function () { window.location.reload(); }).catch(failed);
  });
})();
