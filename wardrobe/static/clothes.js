// Adding many clothes: photos go up one by one, so a bad one never loses the rest; then
// every change on the check page is saved at once and AI answers appear as they come.
(function () {
  "use strict";

  // ---- Step 1 and 2: choose and upload ----
  var form = document.getElementById("import");
  if (form) {
    var input = form.querySelector("input[type=file]"), grid = document.querySelector(".upload-grid");
    var status = document.getElementById("upload-status"), go = document.getElementById("upload-go");
    var retry = document.getElementById("upload-again");
    // A tile is waiting, done, a "problem" (this photo will not do) or "failed" (no connection).
    var queue = [], sending = 0, tiles = [], leaving = false, cut = 0;

    input.addEventListener("change", function () {
      choose(Array.from(input.files));
      input.value = "";
    });
    // Photos may be dropped anywhere: beside the tile the browser would open them instead.
    document.addEventListener("dragover", function (event) {
      event.preventDefault();
      form.classList.add("dropping");
    });
    document.addEventListener("dragleave", function (event) {
      if (!event.relatedTarget) form.classList.remove("dropping");
    });
    document.addEventListener("drop", function (event) {
      event.preventDefault();
      form.classList.remove("dropping");
      if (event.dataTransfer.files.length) choose(Array.from(event.dataTransfer.files));
    });

    function choose(files) {
      var room = +form.dataset.max - tiles.length;
      cut = Math.max(0, files.length - room);
      files.slice(0, Math.max(0, room)).forEach(add);
      document.getElementById("uploads").hidden = false;
      next();
    }

    function add(file) {
      var li = document.createElement("li"), image = document.createElement("img");
      image.alt = file.name;
      image.src = URL.createObjectURL(file);
      image.onerror = function () { // not shown by this browser: its name instead
        var name = document.createElement("span");
        name.className = "tile-name";
        name.textContent = file.name;
        image.replaceWith(name);
      };
      li.appendChild(image);
      var tile = { file: file, li: li, state: "waiting", anyway: false };
      tiles.push(tile);
      queue.push(tile);
      grid.appendChild(li);
      show(tile, "waiting");
    }

    function button(tile, className, text, label, action) {
      var made = document.createElement("button");
      made.type = "button";
      made.className = className;
      made.textContent = text;
      made.setAttribute("aria-label", label + ": " + tile.file.name);
      made.addEventListener("click", action);
      return made;
    }

    function show(tile, state, text, anyway) {
      tile.state = state;
      tile.li.className = state;
      tile.li.querySelectorAll(".tile-state, .tile-remove").forEach(function (old) { old.remove(); });
      var box = document.createElement("div");
      box.className = "tile-state";
      if (state === "waiting") box.innerHTML = '<span class="spinner"></span><span class="visually-hidden">Uploading</span>';
      else {
        var line = document.createElement("span");
        line.textContent = state === "done" ? "✓" : text;
        box.appendChild(line);
      }
      if (anyway) box.appendChild(button(tile, "secondary small", "Add anyway", "Add anyway", function () {
        tile.anyway = true;
        again([tile]);
      }));
      tile.li.appendChild(box);
      if (state === "problem" || state === "failed") tile.li.appendChild(button(tile, "icon tile-remove", "✕", "Remove", function () {
        tiles.splice(tiles.indexOf(tile), 1);
        tile.li.remove();
        next();
      }));
    }

    function again(some) {
      some.forEach(function (tile) {
        show(tile, "waiting");
        queue.push(tile);
      });
      next();
    }
    function failed() { return tiles.filter(function (t) { return t.state === "failed"; }); }
    retry.addEventListener("click", function () { again(failed()); });
    window.addEventListener("online", function () { again(failed()); });

    function next() {
      while (sending < 2 && queue.length) send(queue.shift());
      var done = tiles.filter(function (t) { return t.state === "done"; }).length, lost = failed().length;
      var busy = sending || queue.length;
      status.textContent = (busy ? "Uploading " + Math.min(done + 1, tiles.length) + " of " + tiles.length
        : lost ? lost + (lost === 1 ? " photo" : " photos") + " did not upload"
        : done + " of " + tiles.length + " uploaded") + (cut ? ". " + cut + " more did not fit: add them in a second go." : "");
      retry.hidden = Boolean(busy) || !lost;
      retry.textContent = lost === 1 ? "Try it again" : "Try all " + lost + " again";
      go.hidden = Boolean(busy) || !done;
      go.className = lost ? "secondary" : "";
      go.textContent = "Go on with " + done + (done === 1 ? " photo" : " photos");
      if (!busy && done && done === tiles.length && !cut) finish();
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
          if (r.status === 409) show(tile, "problem", "Already added", true);
          else show(tile, "problem", answer.problem);
        });
      }).catch(function () {
        show(tile, "failed", "Did not upload");
      }).then(function () {
        sending -= 1;
        next();
      });
    }

    function finish() { // the AI looks at the last ones, and the check page opens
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
      if (!leaving && (sending || queue.length || failed().length)) event.preventDefault();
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
      var box = row.querySelector("[name=draft]"), ticked = box.checked && !box.disabled;
      if (kind && name && ticked) ready += 1;
      row.classList.toggle("settled", Boolean(kind && name && ticked));
      if (name || !("waiting" in row.dataset)) row.querySelector("[data-show=name]").textContent = name || "No name yet";
      row.querySelector("[data-show=rest]").textContent = [
        kind && field(row, "category").selectedOptions[0].textContent, field(row, "size").value.trim()
      ].filter(Boolean).join(" · ");
    });
    check.querySelectorAll("[data-group]").forEach(function (group) {
      var left = group.querySelectorAll(".draft" + (group.dataset.group === "doubtful" ? ":not(.settled)" : "")).length;
      var number = group.querySelector("[data-group-count]");
      if (number) number.textContent = left;
      group.hidden = !group.querySelector(".draft");
    });
    check.querySelector("[data-ready]").textContent = ready;
    check.querySelector("[data-add]").disabled = !ready;
    check.querySelector("[data-left]").hidden = ready === rows.length;
    document.querySelector("h1").textContent = "Check " + rows.length + " new item" + (rows.length === 1 ? "" : "s");
  }

  check.addEventListener("input", count);
  check.addEventListener("change", function (event) {
    var input = event.target, row = input.closest(".draft");
    var data = new FormData(), tick = !input.dataset.field;
    if (tick) data.append("tick-" + input.value, input.checked ? "1" : "");
    else {
      var box = row.querySelector("[name=draft]"); // looked at by the owner
      box.disabled = false;
      box.checked = true;
      data.append(input.name, input.value);
    }
    count();
    fetch("/wardrobe/import/save", { method: "POST", body: data }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (saved) {
      if (tick) return;
      var id = input.name.split("-")[1], size = field(row, "size");
      if (input.dataset.field === "category" && saved[id] && document.activeElement !== size) size.value = saved[id].size;
      count();
    }).catch(function () { window.toast({ text: "Not saved: the app did not answer. Is it still running?" }); });
  });
  check.addEventListener("keydown", function (event) { // Enter goes to the next field, it adds nothing yet
    if (event.key !== "Enter" || !event.target.matches("input[data-field]")) return;
    event.preventDefault();
    var fields = Array.from(check.querySelectorAll("[data-field]")).filter(function (el) {
      return el.checkVisibility ? el.checkVisibility({ contentVisibilityAuto: true }) : el.offsetParent; // not in a closed row
    });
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

  // While the AI looks, its answers fill in the rows nobody has open under their hands. Rows
  // hold still meanwhile; when it is done, once, those to look at move to the top.
  var unsorted = Boolean(document.querySelector("[data-working]"));

  function typing() {
    var el = document.activeElement;
    return check.contains(el) && el.matches("[data-field]");
  }
  function look() {
    if (!unsorted) return;
    fetch(location.pathname).then(function (r) { return r.ok ? r.text() : ""; }).then(function (html) {
      if (!html) return;
      var page = new DOMParser().parseFromString(html, "text/html");
      var state = page.getElementById("import-state");
      if (!state) return location.reload();
      check.querySelectorAll(".draft[data-waiting]").forEach(function (row) {
        var fresh = page.getElementById(row.id);
        if (!fresh || "waiting" in fresh.dataset || row.contains(document.activeElement)) return;
        var copy = document.importNode(fresh, true); // sort() needs the page as it came
        copy.querySelector(".draft-body").open = row.querySelector(".draft-body").open;
        row.replaceWith(copy);
      });
      if (!("working" in state.dataset) && !typing()) sort(page);
      document.getElementById("import-state").replaceWith(document.adoptNode(state));
      document.querySelector(".topbar-end").replaceWith(document.adoptNode(page.querySelector(".topbar-end"))); // "1 running"
      count();
    }).catch(function () {}).then(function () { setTimeout(look, 3000); });
  }
  function sort(page) {
    var active = document.activeElement.closest(".draft"), tag = document.activeElement.tagName;
    var open = Array.from(check.querySelectorAll(".draft-body[open]")).map(function (body) { return body.closest(".draft").id; });
    document.getElementById("draft-groups").replaceWith(document.adoptNode(page.getElementById("draft-groups")));
    open.forEach(function (id) {
      var row = document.getElementById(id);
      if (row) row.querySelector(".draft-body").open = true;
    });
    var row = active && document.getElementById(active.id), same = row && row.querySelector(tag);
    if (same) same.focus({ preventScroll: true });
    unsorted = false;
  }
  setTimeout(look, 2000);
  count();
})();
