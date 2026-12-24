// Decide mode: one piece per screen. The queue lives here, so the next piece is on screen
// at once while the decision is saved behind it; every decision can be stepped back.
(function () {
  "use strict";
  var root = document.getElementById("decide");
  var stage = document.getElementById("dk-stage");
  var sheet = document.getElementById("dk-sheet");
  var queue = JSON.parse(root.dataset.queue);
  var total = queue.length;
  var at = 0; // place in the queue
  var later = [];
  var past = []; // decisions to step back through: {ids, value, price}
  var cards = {}; // piece id -> promise of its card's HTML
  var saving = Promise.resolve(); // decisions are sent one after another, in order
  var KEEP = 20;

  function post(url, values) {
    var body = new URLSearchParams();
    Object.keys(values || {}).forEach(function (key) {
      [].concat(values[key]).forEach(function (value) { body.append(key, value); });
    });
    return fetch(url, { method: "POST", body: body, headers: { "HX-Request": "true" } }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return JSON.parse(r.headers.get("HX-Trigger") || "{}");
    });
  }

  function card(id, fresh) {
    if (fresh || !cards[id]) {
      cards[id] = fetch("/buy/pieces/" + id + "/card", { headers: { "HX-Request": "true" } }).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.text();
      });
      cards[id].catch(function () { delete cards[id]; });
    }
    return cards[id];
  }

  function preload() {
    queue.slice(at + 1, at + 3).forEach(function (id) {
      card(id).then(function (html) {
        // Parsing the card makes the browser fetch its photos.
        new DOMParser().parseFromString(html, "text/html").querySelectorAll(".dk-photos img").forEach(function (img) {
          var ahead = new Image();
          ahead.referrerPolicy = "no-referrer";
          ahead.src = img.getAttribute("src");
        });
      }).catch(function () {});
    });
  }

  function progress() {
    var done = at >= queue.length;
    root.querySelector(".dk-count").textContent = done ? "" : (at + 1) + " of " + total;
    root.querySelector(".dk-bar i").style.width = (total ? (100 * at) / total : 100) + "%";
    root.querySelector(".dk-undo").hidden = !past.length;
  }

  function show(fresh) {
    progress();
    if (at >= queue.length) return end();
    var id = queue[at];
    card(id, fresh).then(function (html) {
      if (queue[at] !== id) return; // already further
      stage.innerHTML = html;
      var name = document.getElementById("dk-name");
      if (name) name.focus({ preventScroll: true });
      preload();
    }).catch(function () {
      window.toast({ text: "The next piece did not load. Is the app still running?" });
    });
  }

  function money(value) {
    return value.toLocaleString("pl-PL", { maximumFractionDigits: 0 }) + " " + (root.dataset.currency === "PLN" ? "zł" : root.dataset.currency);
  }

  function end() {
    var tally = { want: 0, skip: 0, bought: 0 }, sum = 0;
    past.concat(older).forEach(function (step) {
      if (step.value === "later") return;
      tally[step.value] += step.ids.length;
      if (step.value === "want") sum += step.price;
    });
    stage.innerHTML = "";
    stage.appendChild(document.getElementById("dk-done").content.cloneNode(true));
    var parts = [];
    if (tally.want) parts.push(tally.want + " wanted (" + money(sum) + ")");
    if (tally.skip) parts.push(tally.skip + " skipped");
    if (tally.bought) parts.push(tally.bought + " bought");
    if (later.length) parts.push(later.length + " left for later");
    stage.querySelector("[data-tally]").textContent = parts.join(", ") + ".";
    var again = stage.querySelector("[data-act=again]");
    again.hidden = !later.length;
    again.textContent = later.length === 1 ? "Look at the one for later" : "Go through the " + later.length + " for later";
    stage.querySelector("h1").focus();
  }

  var older = []; // steps too old to undo, still counted on the last screen

  function remember(step) {
    past.push(step);
    if (past.length > KEEP) older.push(past.shift());
  }

  function decide(value) {
    var id = queue[at], shown = stage.querySelector(".dk-card");
    if (!shown || +shown.dataset.piece !== id) return; // the next card is still loading
    var step = { ids: [id], value: value, price: +shown.dataset.price };
    remember(step);
    at += 1;
    show();
    save(step, value).then(function (answer) {
      if (value === "bought" && answer) window.toast({ text: "Marked as bought", link: (answer.decided || {}).link });
    });
  }

  function save(step, value) {
    saving = saving.then(function () {
      return post("/buy/pieces/" + step.ids[0] + "/decision", { to: value });
    }).catch(function () { // bring the piece back rather than lose the decision
      past = past.filter(function (s) { return s !== step; });
      var place = queue.indexOf(step.ids[0]);
      queue.splice(place, 1);
      if (place < at) at -= 1;
      queue.splice(at, 0, step.ids[0]);
      window.toast({ text: "Not saved: the app did not answer. Try again." });
      show();
    });
    return saving;
  }

  function undo() {
    var step = past.pop();
    if (!step) return;
    at = queue.indexOf(step.ids[0]);
    if (step.batch) unskip(step.ids);
    else if (step.value === "later") later = later.filter(function (id) { return id !== step.ids[0]; });
    else save(step, "none");
    show();
  }

  function unskip(ids) {
    post("/buy/decisions", { piece_id: ids, to: "none" }).catch(failed);
  }

  function putOff() {
    if (at >= queue.length) return;
    later.push(queue[at]);
    remember({ ids: [queue[at]], value: "later", price: 0 });
    at += 1;
    show();
  }

  var actions = {
    want: function () { decide("want"); },
    skip: function () { decide("skip"); },
    bought: function () { decide("bought"); },
    later: putOff,
    undo: undo,
    again: function () {
      queue = later; later = []; total = queue.length; at = 0;
      older = older.concat(past); past = [];
      show();
    },
    offers: function (button) {
      var strip = document.getElementById("dk-offers");
      strip.hidden = !strip.hidden;
      button.setAttribute("aria-expanded", !strip.hidden);
      root.classList.toggle("choosing", !strip.hidden);
    },
    choose: function (button) {
      var id = queue[at], form = button.closest("form");
      post(form.action, { product_id: form.elements.product_id.value }).then(function () { show(true); }).catch(failed);
    },
    reject: function (button) {
      post(button.closest("form").action).then(function (answer) {
        show(true);
        var d = answer.rejected;
        window.toast({ text: d.text, undo: d.undo });
      }).catch(failed);
    }
  };

  function failed() {
    window.toast({ text: "Not saved: the app did not answer. Try again." });
  }

  document.addEventListener("restored", function () { show(true); }); // undo of "not like the photo"

  root.addEventListener("click", function (event) {
    var button = event.target.closest("[data-act]");
    if (!button || !actions[button.dataset.act]) return;
    event.preventDefault();
    actions[button.dataset.act](button);
  });

  var KEYS = { s: "skip", w: "want", l: "later", b: "bought", n: "reject", u: "undo", o: "open", m: "offers" };
  document.addEventListener("keydown", function (event) {
    if (event.ctrlKey || event.metaKey || event.altKey || document.querySelector("dialog[open]")) return;
    var act = KEYS[event.key.toLowerCase()];
    var target = act && root.querySelector('[data-act="' + act + '"]:not([hidden])');
    if (!target) return;
    event.preventDefault();
    target.click();
  });

  // ---- Filter sheet ----
  document.getElementById("dk-filter").addEventListener("click", function () { sheet.showModal(); });
  sheet.addEventListener("click", function (event) {
    if (event.target === sheet || event.target.closest("[data-close]")) sheet.close();
  });
  var bulk = document.getElementById("dk-bulk");
  if (bulk) bulk.addEventListener("submit", function (event) {
    var button = bulk.querySelector("button"), ids = queue.slice(at);
    event.preventDefault();
    if (!window.confirm("Skip " + ids.length + " pieces? You can undo it.")) return;
    post(bulk.action, { piece_id: ids, to: "skip" }).then(function () {
      sheet.close();
      at = queue.length;
      remember({ ids: ids, value: "skip", price: 0, batch: true });
      show();
      window.toast({ text: ids.length + " pieces skipped", undo: { run: undo } });
    }).catch(failed);
    button.blur();
  });

  progress();
  preload();
})();
