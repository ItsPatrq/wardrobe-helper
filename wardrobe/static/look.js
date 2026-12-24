// The look page: which offers are shown, and moving between the photos of one post.
(function () {
  "use strict";

  function stored(key, fallback) {
    try { return JSON.parse(localStorage.getItem(key)) || fallback; } catch (e) { return fallback; }
  }
  function store(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* private window */ }
  }

  // ---- "Open all alternatives": remembered ----
  var toggle = document.getElementById("show-alternatives");
  if (toggle) {
    var sections = document.querySelectorAll("details.alternatives");
    var saved = stored("show-alternatives", null);
    if (saved) sections.forEach(function (d) { d.open = true; });
    toggle.checked = Array.prototype.every.call(sections, function (d) { return d.open; });
    toggle.addEventListener("change", function () {
      document.querySelectorAll("details.alternatives").forEach(function (d) { d.open = toggle.checked; });
      store("show-alternatives", toggle.checked ? 1 : 0);
    });
  }

  // ---- Offer filters: hide offers not in the owner's size, not price-checked… ----
  var bar = document.querySelector(".offer-filters");
  var tests = {
    size: function (o) { return o.dataset.size === "yes"; },
    verified: function (o) { return o.dataset.verified === "yes"; },
    deal: function (o) { return o.dataset.deal === "yes"; },
    "second-hand": function (o) { return o.dataset.match === "second-hand"; }
  };
  var active = stored("offer-filters", []);

  function apply() {
    bar.querySelectorAll("[data-filter]").forEach(function (button) {
      var on = active.indexOf(button.dataset.filter) >= 0;
      button.setAttribute("aria-pressed", on);
      button.classList.toggle("active", on);
    });
    document.querySelectorAll(".offer-wrap").forEach(function (offer) {
      offer.hidden = !active.every(function (name) { return tests[name](offer); });
    });
    document.querySelectorAll(".piece").forEach(function (piece) {
      var some = piece.querySelector(".offer-wrap"), visible = piece.querySelector(".offer-wrap:not([hidden])");
      piece.querySelector(".filtered-note").hidden = !(some && !visible);
    });
  }
  if (bar) {
    bar.addEventListener("click", function (event) {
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
