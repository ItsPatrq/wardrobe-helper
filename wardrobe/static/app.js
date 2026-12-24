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

  function report(detail) {
    if (undoing) showToast({ text: "Undone" });
    else showToast(detail);
    undoing = false;
  }

  document.addEventListener("htmx:sendError", function () {
    showToast({ text: "Not saved: the app did not answer. Is it still running?" });
  });
  document.addEventListener("htmx:responseError", function () {
    showToast({ text: "Not saved: something went wrong. Reload the page and try again." });
  });

  // ---- Want / skip / bought ----
  var TABS = { open: [""], want: ["want"], bought: ["bought"], skip: ["skip"] };

  function leave(row) {
    var next = row.nextElementSibling;
    var hadFocus = row.contains(document.activeElement);
    row.classList.add("leaving");
    setTimeout(function () {
      row.hidden = true;
      row.classList.remove("leaving");
      updateGroup(row);
      if (hadFocus && next) {
        var button = next.querySelector(".decision");
        if (button) button.focus({ preventScroll: true });
      }
    }, 160);
  }

  function updateGroup(row) {
    var group = row.closest(".buy-group");
    if (group) group.hidden = !group.querySelector(".buy-row:not([hidden])");
  }

  document.addEventListener("decided", function (event) {
    var d = event.detail;
    all('.decisions[data-piece="' + d.piece + '"]').forEach(function (group) {
      all(".decision", group).forEach(function (button) {
        var on = button.dataset.value === d.value;
        button.classList.toggle("active", on);
        button.setAttribute("aria-pressed", on);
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
      }
      refreshRows(d.piece); // the "Add to wardrobe" button depends on the decision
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

  // ---- Offers turned down ("not like the photo") and restored ----
  function refreshRows(piece) {
    all('[data-refresh-piece="' + piece + '"]').forEach(function (el) {
      if (!el.hidden && !el.classList.contains("leaving")) {
        window.htmx.ajax("GET", el.dataset.refreshUrl, { target: el, swap: "outerHTML" });
      }
    });
  }

  function offerChanged(gone) {
    return function (event) {
      var d = event.detail;
      all('.offer-wrap[data-product="' + d.product + '"]').forEach(function (card) {
        card.classList.toggle("gone", gone);
      });
      if (d.piece) refreshRows(d.piece);
      report(d);
    };
  }
  document.addEventListener("rejected", offerChanged(true));
  document.addEventListener("restored", offerChanged(false));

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
  window.addEventListener("pageshow", function () { // back button: the form is usable again
    all("button[data-label]").forEach(function (button) {
      button.disabled = false;
      button.innerHTML = button.dataset.label;
      delete button.dataset.label;
    });
  });
})();
