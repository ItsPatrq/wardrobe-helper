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
  var older = []; // steps too old to undo, still counted on the last screen
  var PLACE = "decide:" + location.search, FRESH = 12 * 3600 * 1000;
  cards[queue[0]] = Promise.resolve(stage.innerHTML); // sent with the page

  // ---- Leaving and coming back goes on where it stopped ----
  function keepPlace() {
    try {
      sessionStorage.setItem(PLACE, JSON.stringify({ queue: queue, total: total, at: at, later: later, past: past, older: older, time: Date.now() }));
    } catch (e) { /* private window: starts over */ }
  }

  function findPlace() {
    var kept, open = queue;
    try { kept = JSON.parse(sessionStorage.getItem(PLACE)); } catch (e) { return false; }
    if (!kept || Date.now() - kept.time > FRESH) return false;
    var still = function (id) { return open.indexOf(id) >= 0; };
    later = kept.later.filter(still);
    var ahead = kept.queue.slice(kept.at).filter(still);
    var known = kept.later.concat(ahead);
    var added = open.filter(function (id) { return known.indexOf(id) < 0; });
    ahead = ahead.concat(added);
    queue = kept.queue.slice(0, kept.at).filter(function (id) { return added.indexOf(id) < 0; });
    at = queue.length;
    queue = queue.concat(ahead);
    total = queue.length;
    past = kept.past.filter(function (step) { return queue.indexOf(step.ids[0]) >= 0; });
    older = kept.older;
    return at > 0;
  }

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
    keepPlace();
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
      if (queue[at] === id) stage.replaceChildren(document.getElementById("dk-failed").content.cloneNode(true));
    });
  }

  function money(value) {
    return value.toLocaleString("pl-PL", { maximumFractionDigits: 0 }) + " " + (root.dataset.currency === "PLN" ? "zł" : root.dataset.currency);
  }

  function end() {
    try { sessionStorage.removeItem(PLACE); } catch (e) { /* nothing kept */ }
    var tally = { want: 0, skip: 0, bought: 0, own: 0 }, sum = 0;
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
    if (tally.own) parts.push(tally.own + " you already have");
    if (later.length) parts.push(later.length + " left for later");
    stage.querySelector("[data-tally]").textContent = parts.join(", ") + ".";
    var again = stage.querySelector("[data-act=again]");
    again.hidden = !later.length;
    again.textContent = later.length === 1 ? "Look at the one for later" : "Go through the " + later.length + " for later";
    stage.querySelector("h1").focus();
  }

  // The piece on screen, or null while the next one is still loading: a decision must
  // never land on a piece nobody saw.
  function shown() {
    var card = stage.querySelector(".dk-card");
    return card && +card.dataset.piece === queue[at] ? card : null;
  }

  function remember(step) {
    past.push(step);
    if (past.length > KEEP) older.push(past.shift());
  }

  function decide(value, item) { // item: the owner's own one, for the value "own"
    var current = shown();
    if (!current) return;
    var step = { ids: [queue[at]], value: value, price: +current.dataset.price, item: item };
    remember(step);
    at += 1;
    show();
    save(step, value).then(function (answer) {
      if (value === "bought" && answer) window.toast({ text: "Marked as bought", link: (answer.decided || {}).link });
    });
  }

  function save(step, value) {
    saving = saving.then(function () {
      if (step.item) return post("/inspirations/pieces/" + step.ids[0] + "/owned", { item_id: value === "own" ? step.item : "", to: "none" });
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
    window.toast(null);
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
    if (!shown()) return;
    later.push(queue[at]);
    remember({ ids: [queue[at]], value: "later", price: 0 });
    at += 1;
    show();
  }

  var actions = {
    want: function () { decide("want"); },
    skip: function () { decide("skip"); },
    bought: function () { decide("bought"); },
    own: function (button) { decide("own", button.form.elements.item_id.value); },
    later: putOff,
    undo: undo,
    retry: function () { show(true); },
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
  document.getElementById("dk-filter").addEventListener("click", function () {
    if (bulk) bulk.querySelector("[data-n]").textContent = queue.length - at;
    sheet.showModal();
  });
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

  window.addEventListener("online", function () {
    if (stage.querySelector("[data-act=retry]")) show(true);
  });

  if (findPlace()) show();
  else {
    progress();
    preload();
  }
})();
