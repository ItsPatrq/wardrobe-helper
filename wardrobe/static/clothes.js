// Adding many clothes: photos go up one by one, so a bad one never loses the rest; then
// every change on the check page is saved at once and AI answers appear as they come.
(function () {
  "use strict";

  // ---- Step 1 and 2: choose and upload ----
  var form = document.getElementById("import");
  if (form) {
    var input = form.querySelector("input[type=file]"), grid = document.querySelector(".upload-grid");
    var status = document.getElementById("upload-status"), go = document.getElementById("upload-go");
    var queue = [], sending = 0, tiles = [], leaving = false, cut = 0;

    input.addEventListener("change", function () {
      var files = Array.from(input.files), room = +form.dataset.max - tiles.length;
      cut = Math.max(0, files.length - room);
      files.slice(0, Math.max(0, room)).forEach(function (file) { add(file); });
      input.value = "";
      document.getElementById("uploads").hidden = false;
      next();
    });

    function add(file) {
      var li = document.createElement("li"), image = document.createElement("img");
      image.alt = file.name;
      image.src = URL.createObjectURL(file);
      image.onerror = function () { image.remove(); };
      li.appendChild(image);
      var tile = { file: file, li: li, state: "waiting", anyway: false };
      tiles.push(tile);
      queue.push(tile);
      grid.appendChild(li);
      show(tile, "waiting");
    }

    function show(tile, state, text, actions) {
      tile.state = state;
      tile.li.className = state;
      var old = tile.li.querySelector(".tile-state");
      if (old) old.remove();
      var box = document.createElement("div");
      box.className = "tile-state";
      if (state === "waiting") box.innerHTML = '<span class="spinner"></span><span class="visually-hidden">Uploading</span>';
      else {
        var line = document.createElement("span");
        line.textContent = state === "done" ? "✓" : text;
        box.appendChild(line);
      }
      (actions || []).forEach(function (action) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "secondary small";
        button.textContent = action[0];
        button.setAttribute("aria-label", action[0] + ": " + tile.file.name);
        button.addEventListener("click", action[1]);
        box.appendChild(button);
      });
      tile.li.appendChild(box);
    }

    function again(tile, anyway) {
      return function () {
        tile.anyway = anyway || tile.anyway;
        show(tile, "waiting");
        queue.push(tile);
        next();
      };
    }
    function remove(tile) {
      return function () {
        tiles.splice(tiles.indexOf(tile), 1);
        tile.li.remove();
        next();
      };
    }

    function next() {
      while (sending < 2 && queue.length) send(queue.shift());
      var done = tiles.filter(function (t) { return t.state === "done"; }).length;
      var busy = sending || queue.length, problems = tiles.length - done;
      status.textContent = (busy ? "Uploading " + Math.min(done + 1, tiles.length) + " of " + tiles.length
        : done + " of " + tiles.length + " uploaded") + (cut ? ". " + cut + " more did not fit: add them in a second go." : "");
      go.hidden = Boolean(busy) || !done;
      go.textContent = "Go on with " + done + (done === 1 ? " photo" : " photos");
      if (!busy && done && !problems && !cut) finish();
    }

    function send(tile) {
      sending += 1;
      var data = new FormData();
      data.append("photo", tile.file);
      if (tile.anyway) data.append("anyway", "true");
      fetch(form.action + "/photo", { method: "POST", body: data }).then(function (r) {
        if (r.ok) return show(tile, "done");
        if (r.status !== 400 && r.status !== 409) throw new Error(r.status);
        return r.json().then(function (answer) {
          if (r.status === 409) show(tile, "problem", "Already added", [["Add anyway", again(tile, true)], ["Remove", remove(tile)]]);
          else show(tile, "problem", answer.problem, [["Remove", remove(tile)]]);
        });
      }).catch(function () {
        show(tile, "problem", "Did not upload", [["Try again", again(tile)], ["Remove", remove(tile)]]);
      }).then(function () {
        sending -= 1;
        next();
      });
    }

    function finish() { // the AI starts, and the check page opens
      if (leaving) return;
      leaving = true;
      var start = document.createElement("form");
      start.method = "post";
      start.action = form.action + "/recognise";
      document.body.appendChild(start);
      start.submit();
    }
    go.addEventListener("click", finish);
    window.addEventListener("beforeunload", function (event) {
      if (!leaving && (sending || queue.length)) event.preventDefault();
    });
    window.addEventListener("pageshow", function (event) { if (event.persisted) location.reload(); });
  }

  // ---- Step 3: check ----
  var check = document.getElementById("check");
  if (!check) return;

  function field(row, name) { return row.querySelector('[data-field="' + name + '"]'); }
  function count() {
    var rows = Array.from(check.querySelectorAll(".draft")), ready = 0;
    rows.forEach(function (row) {
      var kind = field(row, "category").value, name = field(row, "name").value.trim();
      var needs = row.querySelector("[data-needs]");
      needs.hidden = Boolean(kind && name) || "waiting" in row.dataset;
      needs.textContent = kind ? "Needs a name" : name ? "Needs a kind" : "Needs a kind and a name";
      if (kind && name && row.querySelector("[name=draft]").checked) ready += 1;
    });
    check.querySelector("[data-ready]").textContent = ready;
    check.querySelector("[data-add]").disabled = !ready;
    check.querySelector("[data-left]").hidden = ready === rows.length;
    document.querySelector("h1").textContent = "Check " + rows.length + " new item" + (rows.length === 1 ? "" : "s");
  }

  check.addEventListener("input", count);
  check.addEventListener("change", function (event) {
    var input = event.target, row = input.closest(".draft");
    if (!input.dataset.field) return count();
    row.querySelector("[name=draft]").checked = true; // looked at by the owner
    count();
    var data = new FormData();
    data.append(input.name, input.value);
    fetch("/wardrobe/import/save", { method: "POST", body: data }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (saved) {
      var id = input.name.split("-")[1], size = field(row, "size");
      if (input.dataset.field === "category" && saved[id] && document.activeElement !== size) size.value = saved[id].size;
    }).catch(function () { window.toast({ text: "Not saved: the app did not answer. Is it still running?" }); });
  });
  check.addEventListener("keydown", function (event) { // Enter goes to the next field, it adds nothing yet
    if (event.key !== "Enter" || !event.target.matches("input[data-field]")) return;
    event.preventDefault();
    var fields = Array.from(check.querySelectorAll("[data-field]")).filter(function (el) { return el.offsetParent; });
    var next = fields[fields.indexOf(event.target) + 1];
    if (next) next.focus();
    else event.target.blur();
  });
  check.addEventListener("click", function (event) {
    var button = event.target.closest("[data-remove]");
    if (!button) return;
    event.preventDefault();
    if (!confirm("Remove this photo? It is deleted.")) return;
    fetch(button.formAction, { method: "POST" }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      button.closest(".draft").remove();
      if (check.querySelector(".draft")) count();
      else location.reload();
    }).catch(function () { window.toast({ text: "Not removed: the app did not answer." }); });
  });

  // While the AI looks: its answers replace the rows nobody is typing in.
  function look() {
    if (!document.querySelector("[data-working]")) return;
    fetch(location.pathname).then(function (r) { return r.ok ? r.text() : ""; }).then(function (html) {
      var page = new DOMParser().parseFromString(html, "text/html");
      check.querySelectorAll(".draft[data-waiting]").forEach(function (row) {
        var fresh = page.getElementById(row.id);
        if (!fresh || "waiting" in fresh.dataset || row.contains(document.activeElement)) return;
        row.replaceWith(document.adoptNode(fresh));
      });
      var state = page.getElementById("import-state");
      if (state) document.getElementById("import-state").replaceWith(document.adoptNode(state));
      count();
    }).catch(function () {}).then(function () { setTimeout(look, 3000); });
  }
  setTimeout(look, 2000);
  document.addEventListener("focusout", function () { setTimeout(refocus, 200); });
  function refocus() { // a row skipped while being typed in, once the job has ended
    if (document.querySelector("[data-working]") || !check.querySelector(".draft[data-waiting]")) return;
    if (!check.contains(document.activeElement)) location.reload();
  }
  count();
})();
