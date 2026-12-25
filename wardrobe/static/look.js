// The look page: which offers are shown, and moving between the photos of one post.
(function () {
  "use strict";

  function stored(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
  }
  function store(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private window */ }
  }

  // ---- Offer filters: hide offers not in the owner's size, not price-checked… ----
  // One choice for every piece that has the chips (few offers are always shown).
  var tests = {
    size: function (o) { return o.dataset.size === "yes"; },
    verified: function (o) { return o.dataset.verified === "yes"; },
    deal: function (o) { return o.dataset.deal === "yes"; },
    "second-hand": function (o) { return o.dataset.match === "second-hand"; }
  };
  var names = { size: "my size", verified: "price checked", deal: "real deals", "second-hand": "second-hand" };
  var active = stored("offer-filters", []);

  function apply() {
    document.querySelectorAll("details.piece").forEach(function (piece) {
      var bar = piece.querySelector(".offer-filters"), label = piece.querySelector("[data-offers]");
      if (!bar) return;
      bar.querySelectorAll("[data-filter]").forEach(function (button) {
        var on = active.indexOf(button.dataset.filter) >= 0;
        button.setAttribute("aria-pressed", on);
        button.classList.toggle("active", on);
      });
      var shown = 0;
      piece.querySelectorAll(".offer-wrap").forEach(function (offer) {
        offer.hidden = !active.every(function (name) { return tests[name](offer); });
        if (!offer.hidden) shown += 1;
      });
      piece.querySelector(".filtered-note").hidden = shown > 0;
      label.textContent = active.length
        ? shown + " of " + label.dataset.offers + " offers · " + active.map(function (n) { return names[n]; }).join(", ")
        : label.dataset.offers + " offers";
    });
  }
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-filter]");
    if (!button) return;
    var place = active.indexOf(button.dataset.filter);
    if (place >= 0) active.splice(place, 1);
    else active.push(button.dataset.filter);
    store("offer-filters", active);
    apply();
  });
  document.addEventListener("refreshed", apply);
  apply();

  // ---- The name or photo of a piece opens and closes it; so does a link to it ----
  function openPiece() {
    var piece = location.hash.indexOf("#piece-") === 0 && document.getElementById(location.hash.slice(1));
    if (!piece) return;
    piece.querySelector("details.piece").open = true;
    piece.scrollIntoView();
  }
  document.addEventListener("click", function (event) {
    var link = event.target.closest(".summary-name a, .summary-photo");
    if (!link || event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    var fold = link.closest("li").querySelector("details.piece");
    fold.open = !fold.open;
  });
  window.addEventListener("hashchange", openPiece);

  // ---- Back from an offer, or reloaded: the same pieces open, at the same place ----
  var place = "look:" + location.pathname;
  function pieceState(fold) {
    return {
      id: fold.closest("li").id,
      strips: Array.from(fold.querySelectorAll(".offers")).map(function (strip) { return strip.scrollLeft; })
    };
  }
  window.addEventListener("pagehide", function () {
    var open = Array.from(document.querySelectorAll("details.piece[open]")).map(pieceState);
    try { sessionStorage.setItem(place, JSON.stringify({ open: open, y: scrollY })); } catch (e) { /* private window */ }
  });
  function restore() {
    var how = performance.getEntriesByType("navigation")[0], was = null;
    if (!how || (how.type !== "back_forward" && how.type !== "reload")) return false;
    try { was = JSON.parse(sessionStorage.getItem(place)); } catch (e) { /* private window */ }
    if (!was) return false;
    document.querySelectorAll("details.piece").forEach(function (fold) { fold.open = false; });
    was.open.forEach(function (state) {
      var piece = document.getElementById(state.id);
      if (!piece) return;
      piece.querySelector("details.piece").open = true;
      piece.querySelectorAll(".offers").forEach(function (strip, i) { strip.scrollLeft = state.strips[i] || 0; });
    });
    history.scrollRestoration = "manual"; // the browser would do it before the pieces are open
    scrollTo(0, was.y);
    return true;
  }
  if (!restore()) openPiece();

  // ---- With a mouse or the keyboard on a piece, the photo beside it shows which one ----
  var ring = document.querySelector(".hero-ring");
  function point(event) {
    var row = event.target.closest(".pieces > li[data-box]");
    if (row) window.drawOutline(ring, row.dataset.box);
    else ring.replaceChildren();
  }
  if (ring && matchMedia("(min-width: 761px)").matches) {
    document.addEventListener("mouseover", point);
    document.addEventListener("focusin", point);
  }

  // ---- Photos of the same post: the current one in view, swipe or arrow keys to move ----
  var current = document.querySelector(".slides .active");
  if (current) {
    var strip = current.parentElement;
    strip.scrollLeft = current.offsetLeft - (strip.clientWidth - current.offsetWidth) / 2;
  }
  var hero = document.querySelector(".look-hero"), from = null;

  function go(url) {
    if (url) location.href = url;
  }
  hero.addEventListener("touchstart", function (event) {
    var t = event.touches[0];
    from = event.touches.length === 1 ? { x: t.clientX, y: t.clientY } : null;
  }, { passive: true });
  hero.addEventListener("touchend", function (event) {
    if (!from) return;
    var t = event.changedTouches[0], dx = t.clientX - from.x, dy = t.clientY - from.y;
    from = null;
    if (Math.abs(dx) > 50 && Math.abs(dx) > 2 * Math.abs(dy)) go(dx < 0 ? hero.dataset.next : hero.dataset.previous);
  });
  document.addEventListener("keydown", function (event) {
    if (event.target.closest("input, select, textarea, .offers, dialog") || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === "ArrowRight") go(hero.dataset.next);
    if (event.key === "ArrowLeft") go(hero.dataset.previous);
  });
})();
