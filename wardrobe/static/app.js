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
  function showToast(detail) {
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
        undoing = true;
        window.htmx.ajax("POST", detail.undo.url, { values: detail.undo.values, swap: "none" });
      });
      toast.appendChild(undo);
    }
    toast.hidden = false;
    countDown();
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
    var button = row && row.querySelector('.decision[data-value="' + value + '"]');
    if (button) button.focus();
  }

  function leave(row) {
    if (row.hidden) return;
    var next = rowsAfter(row)[0];
    var focus = pressed && pressed.keyboard ? pressed.value : null;
    row.classList.add("leaving");
    setTimeout(function () {
      row.hidden = true;
      row.classList.remove("leaving");
      updateGroup(row);
      if (focus) focusDecision(next, focus);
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
    if (row) {
      var tab = TABS[row.closest("[data-show]").dataset.show];
      if (tab && tab.indexOf(d.value) < 0) leave(row);
      else {
        row.hidden = false;
        updateGroup(row);
        refresh([row]); // the "Add to wardrobe" button depends on the decision
      }
    }
    if (d.summary) {
      all("[data-count]").forEach(function (el) {
        el.textContent = d.summary.counts[el.dataset.count];
      });
      all("[data-want-total]").forEach(function (el) { el.textContent = d.summary.want_total; });
      all("[data-want-ready]").forEach(function (el) { el.textContent = d.summary.want_ready; });
      all("[data-want-check]").forEach(function (el) {
        el.textContent = d.summary.counts.want - d.summary.want_ready;
      });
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
    var focused = el.contains(document.activeElement) && document.activeElement.dataset.value;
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
    window.htmx.process(fresh);
    if (focused) focusDecision(fresh, focused);
  }

  // ---- Offers turned down ("not like the photo") and restored ----
  function offersChanged(event) {
    var d = event.detail;
    refresh(all('[data-refresh-piece="' + d.piece + '"], [data-refresh-offers]'));
    report(d);
  }
  document.addEventListener("rejected", offersChanged);
  document.addEventListener("restored", offersChanged);

  // ---- Photos open large; on a phone, a buy list row unfolds ----
  var zoom = document.getElementById("zoom");
  document.addEventListener("click", function (event) {
    var link = event.target.closest("[data-zoom]");
    if (link && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      zoom.querySelector("img").src = link.href;
      zoom.showModal();
      return;
    }
    if (zoom.open && event.target.closest("#zoom")) zoom.close();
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
    if (event.defaultPrevented || event.target.method !== "post") return;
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
    if (event.defaultPrevented || !form.dataset.busy) return;
    var button = event.submitter || form.querySelector("button");
    setTimeout(function () { // after the browser has read the form
      button.dataset.label = button.innerHTML;
      button.disabled = true;
      button.innerHTML = '<span class="spinner"></span>';
      button.appendChild(document.createTextNode(form.dataset.busy));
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
