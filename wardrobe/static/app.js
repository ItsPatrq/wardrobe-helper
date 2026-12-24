// Behaviour shared by every page. Everything still works without it: forms then submit
// normally and the page reloads.
(function () {
  "use strict";

  function all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  // ---- Toast: what just happened, with a way back ----
  var toast = document.getElementById("toast");
  var hideTimer;

  function hideToast() {
    clearTimeout(hideTimer);
    toast.hidden = true;
  }

  function holdToast() {
    clearTimeout(hideTimer);
  }

  function countDown() {
    clearTimeout(hideTimer);
    hideTimer = setTimeout(hideToast, 6000);
  }

  // detail: {text, link: {label, href}, undo: {url, values}}
  function showToast(detail) { // null: take it away
    if (!detail) return hideToast();
    toast.textContent = "";
    var text = document.createElement("span");
    text.className = "toast-text";
    text.textContent = detail.text;
    toast.appendChild(text);
    if (detail.link) {
      var link = document.createElement("a");
      link.className = "toast-action";
      link.href = detail.link.href;
      link.textContent = detail.link.label;
      toast.appendChild(link);
    }
    if (detail.undo) {
      var undo = document.createElement("button");
      undo.type = "button";
      undo.className = "toast-action";
      undo.textContent = "Undo";
      undo.addEventListener("click", function () {
        hideToast();
        if (detail.undo.run) return detail.undo.run();
        if (detail.undo.page) return post(detail.undo.url, detail.undo.values);
        undoing = true;
        window.htmx.ajax("POST", detail.undo.url, { values: detail.undo.values, swap: "none" });
      });
      toast.appendChild(undo);
    }
    toast.hidden = false;
    countDown();
  }

  function post(url, values) { // as a form would: the page that answers is shown
    var form = document.createElement("form");
    form.method = "post";
    form.action = url;
    Object.keys(values).forEach(function (name) {
      var field = document.createElement("input");
      field.type = "hidden";
      field.name = name;
      field.value = values[name];
      form.appendChild(field);
    });
    document.body.appendChild(form);
    form.submit();
  }

  // What the page before this one did. Reloading does not say it again.
  var flash = document.querySelector("[data-flash]");
  if (flash) {
    flash.remove();
    history.replaceState(history.state, "", location.pathname);
    setTimeout(function () { showToast(JSON.parse(flash.dataset.flash)); });
  }

  var undoing = false; // the next event reports an undo: no "undo the undo" toast
  toast.addEventListener("mouseenter", holdToast);
  toast.addEventListener("focusin", holdToast);
  toast.addEventListener("mouseleave", countDown);
  toast.addEventListener("focusout", countDown);

  window.toast = showToast;

  function report(detail) {
    if (undoing) showToast({ text: "Undone" });
    else showToast(detail);
    undoing = false;
  }

  function notSaved(text) {
    return function () {
      undoing = false;
      all(".decision.saving").forEach(function (button) { button.classList.remove("saving"); });
      showToast({ text: text });
    };
  }
  document.addEventListener("htmx:sendError", notSaved("Not saved: the app did not answer. Is it still running?"));
  document.addEventListener("htmx:responseError", notSaved("Not saved: something went wrong. Reload the page and try again."));

  // ---- Want / skip / bought ----
  var TABS = { open: [""], want: ["want"], bought: ["bought"], skip: ["skip"] };
  var pressed = null; // the decision button last used: where keyboard focus goes on from

  document.addEventListener("htmx:beforeRequest", function (event) {
    var button = event.target.querySelector && event.target.querySelector(".decision");
    if (!button) return;
    button.classList.add("saving");
    pressed = { value: button.dataset.value, keyboard: button.matches(":focus-visible") };
  });

  function rowsAfter(row) {
    var rows = all(".buy-row:not([hidden]):not(.leaving)");
    return rows.filter(function (other) {
      return row.compareDocumentPosition(other) & Node.DOCUMENT_POSITION_FOLLOWING;
    });
  }

  function focusDecision(row, value) {
    if (!row) return;
    // No such button any more: a link, never another decision that a second Enter would press.
    var next = row.querySelector('.decision[data-value="' + value + '"]') || row.querySelector("a.button");
    if (next) next.focus();
  }

  // A row is gone: a second Enter must not decide the next piece of a shopping list too.
  function focusAfter(row, next, value) {
    var link = value === "bought" && !toast.hidden && toast.querySelector("a.toast-action"); // "Add to wardrobe"
    var name = next && next.querySelector(".buy-name a");
    if (!link && !next) name = document.querySelector(".chip.active"); // the list is empty now
    if (link) link.focus();
    else if (value === "bought" || row.matches(".shop-row")) { if (name) name.focus(); }
    else if (next) focusDecision(next, value);
    else if (name) name.focus();
  }

  function leave(row) {
    if (row.hidden) return;
    var next = rowsAfter(row)[0] || all(".buy-row:not([hidden]):not(.leaving)").filter(function (other) { return other !== row; }).pop();
    var focus = pressed && pressed.keyboard ? pressed.value : null;
    row.classList.add("leaving");
    setTimeout(function () {
      row.hidden = true;
      row.classList.remove("leaving");
      updateGroup(row);
      if (focus) focusAfter(row, next, focus);
      refresh(all("[data-refresh-head]")); // how many are left in this shop, for how much
    }, 160);
  }

  function updateGroup(row) {
    var group = row.closest(".buy-group");
    if (group) group.hidden = !group.querySelector(".buy-row:not([hidden])");
    var empty = document.querySelector("[data-empty]");
    if (empty) empty.hidden = Boolean(document.querySelector(".buy-row:not([hidden]), .buy-next"));
  }

  document.addEventListener("decided", function (event) {
    var d = event.detail;
    all('.decisions[data-piece="' + d.piece + '"]').forEach(function (group) {
      all(".decision", group).forEach(function (button) {
        var on = button.dataset.value === d.value;
        button.classList.remove("saving");
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", on);
        button.form.elements.to.value = on ? "none" : button.dataset.value;
      });
      var row = group.closest("[data-decided]");
      if (row) row.dataset.decided = d.value || "none";
    });
    var row = document.getElementById("buy-" + d.piece);
    if (!row) refresh(all("[data-refresh-head]")); // "Decide these 4"
    else {
      var tab = TABS[row.closest("[data-show]").dataset.show];
      if (tab && tab.indexOf(d.value) < 0) leave(row);
      else {
        row.hidden = false;
        updateGroup(row);
        refresh([row].concat(all("[data-refresh-head]"))); // the "Add to wardrobe" button depends on the decision
      }
    }
    if (d.summary) {
      all("[data-count]").forEach(function (el) {
        el.textContent = d.summary.counts[el.dataset.count];
      });
      all("[data-want-total]").forEach(function (el) { el.textContent = d.summary.want_total; });
      all("[data-want-ready]").forEach(function (el) { el.textContent = d.summary.want_ready; });
      all("[data-want-check]").forEach(function (el) { el.textContent = d.summary.want_check; });
      all("[data-want-count]").forEach(function (el) { el.textContent = d.summary.want; });
    }
    report(d);
  });

  // ---- Parts of a page fetched again, keeping what was open, scrolled and focused ----
  // A part comes from its own address (data-refresh-url) or else from this same page.
  function refresh(parts) {
    var byUrl = {};
    parts.forEach(function (el) {
      if (el.hidden || el.classList.contains("leaving")) return;
      var url = el.dataset.refreshUrl || location.pathname + location.search;
      (byUrl[url] = byUrl[url] || []).push(el.id);
    });
    Object.keys(byUrl).forEach(function (url) {
      fetch(url, { headers: { "HX-Request": "true" } }).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.text();
      }).then(function (html) {
        var holder = document.createElement("template");
        holder.innerHTML = html;
        byUrl[url].forEach(function (id) {
          var el = document.getElementById(id), fresh = holder.content.getElementById(id);
          if (el && fresh) replace(el, fresh);
        });
        document.dispatchEvent(new CustomEvent("refreshed"));
      }).catch(function () {});
    });
  }

  function replace(el, fresh) {
    var active = el.contains(document.activeElement) ? document.activeElement : null;
    var focused = active && active.dataset.value, keyboard = active && active.matches(":focus-visible");
    var before = {};
    all("details", el).forEach(function (d) { (before[d.className] = before[d.className] || []).push(d.open); });
    var scrolled = all(".offers", el).map(function (o) { return o.scrollLeft; });
    if (el.classList.contains("open")) fresh.classList.add("open");
    el.replaceWith(fresh);
    all("details", fresh).forEach(function (d) {
      var was = (before[d.className] || []).shift();
      if (was !== undefined) d.open = was;
    });
    all(".offers", fresh).forEach(function (o, i) { o.scrollLeft = scrolled[i] || 0; });
    var group = fresh.closest("[data-group-shop]");
    if (group && fresh.dataset.shop && fresh.dataset.shop !== group.dataset.group) {
      fresh.querySelector("[data-shop-name]").textContent = "now at " + fresh.dataset.shop;
    }
    window.htmx.process(fresh);
    if (focused) focusDecision(fresh, focused);
    else if (active) { // its button is gone: on to what the piece says now
      var on = fresh.querySelector(".decisions a, .summary-name a, .buy-name a");
      if (on) on.focus({ preventScroll: !keyboard });
    }
  }

  // ---- Offers turned down ("not like the photo") and restored ----
  function offersChanged(event) {
    var d = event.detail;
    refresh(all('[data-refresh-piece="' + d.piece + '"], [data-refresh-offers]'));
    report(d);
  }
  document.addEventListener("rejected", offersChanged);
  document.addEventListener("restored", offersChanged);
  document.addEventListener("owned", function (event) { // "I have this": also one fewer to decide
    refresh(all("[data-refresh-head]"));
    offersChanged(event);
  });

  // ---- Photos open large; on a phone, a buy list row unfolds ----
  var zoom = document.getElementById("zoom");
  // ---- The piece meant, outlined in a photo ----
  // ``box``: "left,top,right,bottom" as fractions of the photo; ``dim`` darkens the rest.
  window.drawOutline = function (svg, box, dim) {
    var view = svg.viewBox.baseVal, side = box.split(",").map(Number);
    var x = side[0] * view.width, y = side[1] * view.height;
    var w = side[2] * view.width - x, h = side[3] * view.height - y, r = Math.min(w, h) * 0.08;
    function add(name, values) {
      var shape = document.createElementNS("http://www.w3.org/2000/svg", name);
      Object.keys(values).forEach(function (key) { shape.setAttribute(key, values[key]); });
      svg.appendChild(shape);
    }
    svg.replaceChildren();
    if (dim) add("path", { class: "ring-dim", "fill-rule": "evenodd", d: "M0 0H" + view.width + "V" + view.height + "H0ZM" + x + " " + y + "h" + w + "v" + h + "h" + -w + "Z" });
    ["ring-out", "ring"].forEach(function (name) { add("rect", { class: name, x: x, y: y, width: w, height: h, rx: r }); });
  };

  function showLarge(url, box) {
    var holder = zoom.querySelector(".zoom-photo"), img = holder.querySelector("img");
    var old = holder.querySelector("svg");
    if (old) old.remove();
    img.onload = function () {
      if (!box) return;
      var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      svg.setAttribute("viewBox", "0 0 " + img.naturalWidth + " " + img.naturalHeight);
      svg.setAttribute("aria-hidden", "true");
      window.drawOutline(svg, box, true);
      holder.appendChild(svg);
    };
    img.src = "";
    img.src = url;
    zoom.showModal();
  }

  document.addEventListener("click", function (event) {
    var link = event.target.closest("[data-zoom]");
    if (link && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      showLarge(link.href, link.dataset.box);
      return;
    }
    if (zoom.open && event.target.closest("#zoom")) {
      var ring = zoom.querySelector("svg"); // the first tap on the photo takes the outline off
      if (ring && event.target.closest(".zoom-photo")) ring.remove();
      else zoom.close();
    }
    var more = event.target.closest(".buy-toggle");
    if (more) {
      var open = more.closest(".buy-row").classList.toggle("open");
      more.setAttribute("aria-expanded", open);
      more.textContent = open ? "Less" : "More";
    }
  });

  // ---- Find it yourself: picking a name points every search link at it ----
  document.addEventListener("click", function (event) {
    var term = event.target.closest("[data-term]");
    if (!term) return;
    event.preventDefault();
    var panel = term.closest(".manual");
    all("[data-term]", panel).forEach(function (other) { other.classList.toggle("active", other === term); });
    all("a[data-template]", panel).forEach(function (link) {
      link.href = link.dataset.template.replace("{query}", encodeURIComponent(term.dataset.term).replace(/%20/g, "+"));
    });
  });

  // ---- Buy list: coming back shows the same rows, at the same place ----
  // Rows load as one scrolls, so the address remembers how far, the history entry where.
  document.addEventListener("click", function (event) {
    var link = event.target.closest("a[href]");
    if (event.defaultPrevented || !link || link.target || location.pathname !== "/buy") return;
    var rows = all(".buy-row:not([hidden])").filter(function (row) { return row.getBoundingClientRect().bottom > 80; });
    var row = link.closest(".buy-row") || rows[0];
    if (!row) return;
    var from = rows.indexOf(row);
    var url = new URL(location.href);
    url.searchParams.set("upto", row.id.replace("buy-", ""));
    history.replaceState({
      rows: rows.slice(from, from + 5).map(function (r) { return r.id; }), // it may be gone by then
      top: row.getBoundingClientRect().top
    }, "", url);
  });
  if (history.state && history.state.rows) {
    history.scrollRestoration = "manual";
    var back = history.state.rows.map(function (id) { return document.getElementById(id); }).find(Boolean);
    if (back) scrollTo(0, back.getBoundingClientRect().top + scrollY - history.state.top);
  }

  // ---- A button that replaces text one has edited asks first ----
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-replaces]");
    var field = button && document.getElementById(button.dataset.replaces);
    if (field && field.value !== field.defaultValue && !confirm("Replace the text you wrote?")) event.preventDefault();
  });

  // ---- Forms with a save bar: it appears with the first change, and leaving asks ----
  all(".save-bar").forEach(function (bar) {
    var form = bar.closest("form"), note = bar.querySelector("[data-unsaved]"), changed = false;
    if (!note) return;
    if ("whenChanged" in bar.dataset) bar.hidden = true;
    form.addEventListener("input", function () {
      changed = true;
      bar.hidden = note.hidden = false;
    });
    form.addEventListener("submit", function () { changed = false; });
    window.addEventListener("beforeunload", function (event) { if (changed) event.preventDefault(); });
  });

  // ---- A button that needs a field, or asks one more thing in a dialog ----
  document.addEventListener("click", function (event) {
    var needs = event.target.closest("[data-needs]"), field = needs && needs.form && needs.form.elements[needs.dataset.needs];
    if (field && !(parseFloat(field.value) > 0)) {
      event.preventDefault();
      field.setCustomValidity(needs.dataset.needsText);
      field.reportValidity();
      field.addEventListener("input", function () { field.setCustomValidity(""); }, { once: true });
    }
    var asks = event.target.closest("[data-dialog]");
    if (asks) {
      event.preventDefault();
      document.getElementById(asks.dataset.dialog).showModal();
    }
    if (event.target.closest("dialog [data-close]")) event.target.closest("dialog").close();
  });

  // ---- An item's small photo is shown up to three times its size ----
  all(".item-hero img").forEach(function (image) {
    function fit() {
      if (!image.naturalWidth) return;
      if (image.naturalWidth < 400) image.style.width = image.naturalWidth * 3 + "px";
      document.querySelector(".better-photo").hidden = Math.max(image.naturalWidth, image.naturalHeight) >= 150;
    }
    if (image.complete) fit();
    else image.addEventListener("load", fit);
  });

  // ---- Copy buttons ----
  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy]");
    if (!button) return;
    navigator.clipboard.writeText(document.getElementById(button.dataset.copy).value).then(function () {
      button.dataset.was = button.dataset.was || button.textContent;
      button.textContent = "Copied";
      setTimeout(function () { button.textContent = button.dataset.was; }, 2000);
    }, function () { showToast({ text: "The browser did not allow copying. Select the text instead." }); });
  });

  // ---- Adding clothes: the photo is shown, the usual size filled in ----
  all("input[data-preview]").forEach(function (input) {
    input.addEventListener("change", function () {
      var photo = input.parentNode.querySelector("img");
      if (!input.files[0]) return;
      photo.src = URL.createObjectURL(input.files[0]);
      photo.hidden = false;
      input.parentNode.querySelector("span").textContent = "Change photo";
    });
  });
  all("[data-sizes]").forEach(function (kinds) {
    var sizes = JSON.parse(kinds.dataset.sizes), size = kinds.closest("form").elements.size, filled = "";
    kinds.addEventListener("change", function (event) {
      if (size.value !== filled) return; // typed by the owner
      size.value = filled = sizes[event.target.value] || "";
    });
  });
  all("[data-invalid]").forEach(function (input) {
    input.addEventListener("invalid", function () { input.setCustomValidity(input.dataset.invalid); });
    input.addEventListener("change", function () {
      all('[name="' + input.name + '"]', input.form).forEach(function (other) { other.setCustomValidity(""); });
    });
  });

  // ---- Picking clothes: the picks stay in view, with what is missing ----
  var NEEDED = { top: "top", bottom: "trousers", shoes: "shoes" };
  all("[data-picks]").forEach(function (bar) {
    var form = bar.closest("form"), row = bar.querySelector("[data-picked]"), note = bar.querySelector("[data-missing]");
    function update() {
      var picked = all('input[name="item_id"]:checked', form).map(function (box) { return box.closest(".pick"); });
      row.replaceChildren.apply(row, picked.map(function (pick) {
        return pick.querySelector(".pick-photo").cloneNode(true);
      }));
      var has = picked.map(function (pick) { return pick.dataset.category; });
      if (has.indexOf("outerwear") >= 0) has.push("top");
      var missing = Object.keys(NEEDED).filter(function (c) { return has.indexOf(c) < 0; }).map(function (c) { return NEEDED[c]; });
      note.textContent = !picked.length ? "Pick what goes together" : missing.length ? "No " + missing.join(", no ") + " yet" : "Complete outfit";
    }
    form.addEventListener("change", update);
    update();
  });

  // ---- A menu opened near the edge of the screen is brought into view ----
  document.addEventListener("toggle", function (event) {
    if (!event.target.matches("details.split-more[open]")) return;
    var menu = event.target.querySelector(".menu");
    menu.style.left = "";
    var box = menu.getBoundingClientRect(), over = box.right + 8 - document.documentElement.clientWidth;
    if (over > 0) menu.style.left = menu.offsetLeft - Math.min(over, box.left - 8) + "px";
    menu.scrollIntoView({ block: "nearest" });
  }, true);

  // ---- Menus close on a click elsewhere and on Escape ----
  var MENUS = "details.nav-more[open], details.split-more[open]";
  document.addEventListener("click", function (event) {
    all(MENUS).forEach(function (menu) {
      if (!menu.contains(event.target)) menu.open = false;
    });
  });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    all(MENUS).forEach(function (menu) {
      menu.open = false;
      menu.querySelector("summary").focus();
    });
    hideToast();
  });

  // ---- A form that reloads the same page keeps the reader where they were ----
  var PLACE = "scroll:" + location.pathname;
  document.addEventListener("submit", function (event) {
    if (event.defaultPrevented || event.target.method !== "post" || "leaves" in event.target.dataset) return;
    try { sessionStorage.setItem(PLACE, scrollY + ":" + Date.now()); } catch (e) {}
  });
  try {
    var place = (sessionStorage.getItem(PLACE) || "").split(":");
    sessionStorage.removeItem(PLACE);
    if (place[1] && Date.now() - place[1] < 60000 && !location.hash) scrollTo(0, +place[0]);
  } catch (e) {}

  // ---- Slow forms say they are working and cannot be sent twice ----
  document.addEventListener("submit", function (event) {
    var form = event.target;
    var button = event.submitter || form.querySelector("button");
    var busy = button && button.dataset.busy || form.dataset.busy;
    if (event.defaultPrevented || !busy) return;
    setTimeout(function () { // after the browser has read the form
      button.dataset.label = button.innerHTML;
      button.disabled = true;
      button.innerHTML = '<span class="spinner"></span>';
      button.appendChild(document.createTextNode(busy));
    }, 0);
  });
  window.addEventListener("pageshow", function (event) { // back button
    if (event.persisted && document.querySelector(".decisions, #decide")) return location.reload();
    all("button[data-label]").forEach(function (button) {
      button.disabled = false;
      button.innerHTML = button.dataset.label;
      delete button.dataset.label;
    });
  });
})();
