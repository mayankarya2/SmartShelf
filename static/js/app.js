/* SmartShelf front-end behaviour. No inline scripts anywhere, so a strict Content-Security-Policy works. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var csrf = function () { var i = $("input[name=csrf_token]"); return i ? i.value : ""; };

  // ---- theme toggle
  $$("[data-theme-toggle]").forEach(function (b) {
    b.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      try { localStorage.setItem("ss-theme", next); } catch (e) {}
    });
  });

  // ---- toasts
  $$(".toast").forEach(function (t) {
    var close = function () { t.remove(); };
    $(".toast-x", t).addEventListener("click", close);
    if (!t.classList.contains("t-error") && !t.classList.contains("t-warning")) setTimeout(close, 6500);
  });

  // ---- dropdown menus
  $$("[data-menu]").forEach(function (btn) {
    var pop = btn.parentElement.querySelector(".menu-pop");
    btn.addEventListener("click", function (e) { e.stopPropagation(); pop.hidden = !pop.hidden; });
  });
  document.addEventListener("click", function (e) {
    $$(".menu-pop").forEach(function (p) { if (!p.parentElement.contains(e.target)) p.hidden = true; });
    $$("details.dropdown[open]").forEach(function (d) { if (!d.contains(e.target)) d.removeAttribute("open"); });
    $$(".suggest").forEach(function (s) { if (!s.parentElement.contains(e.target)) s.hidden = true; });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { $$(".menu-pop,.suggest").forEach(function (p) { p.hidden = true; }); }
  });

  // ---- confirm before dangerous actions
  document.addEventListener("submit", function (e) {
    var b = e.submitter || $("[data-confirm]", e.target);
    if (b && b.dataset && b.dataset.confirm && !window.confirm(b.dataset.confirm)) e.preventDefault();
  });

  // ---- auto-submit filters
  $$("[data-autosubmit]").forEach(function (el) { el.addEventListener("change", function () { el.form.submit(); }); });

  // ---- misc buttons
  $$("[data-print]").forEach(function (b) { b.addEventListener("click", function () { window.print(); }); });
  $$("[data-back]").forEach(function (b) { b.addEventListener("click", function () { history.back(); }); });
  $$("[data-copy]").forEach(function (el) {
    el.addEventListener("click", function () {
      if (navigator.clipboard) navigator.clipboard.writeText(el.dataset.copy).then(function () {
        var old = el.textContent; el.textContent = "Copied"; setTimeout(function () { el.textContent = old; }, 1200);
      });
    });
  });
  $$("[data-side-toggle]").forEach(function (b) {
    b.addEventListener("click", function () { $(".a-shell").classList.toggle("open"); });
  });

  // ---- demo account chips on the login page
  $$("[data-fill-user]").forEach(function (c) {
    c.addEventListener("click", function () {
      $("input[name=username]").value = c.dataset.fillUser;
      $("input[name=password]").value = c.dataset.fillPass;
      var r = $("input[name=portal][value=" + c.dataset.portal + "]"); if (r) r.checked = true;
    });
  });

  // ---- grid / list view
  var grid = $("#books");
  $$("[data-view]").forEach(function (b) {
    b.addEventListener("click", function () {
      if (!grid) return;
      grid.classList.toggle("list", b.dataset.view === "list");
      $$("[data-view]").forEach(function (x) { x.classList.toggle("on", x === b); });
      try { localStorage.setItem("ss-view", b.dataset.view); } catch (e) {}
    });
  });
  try { if (grid && localStorage.getItem("ss-view") === "list") { var lb = $("[data-view=list]"); if (lb) lb.click(); } } catch (e) {}

  // ---- wishlist hearts (no page reload)
  $$(".heart[data-wish]").forEach(function (h) {
    h.addEventListener("click", function (e) {
      e.preventDefault();
      fetch(h.dataset.wish, { method: "POST", headers: { "X-CSRF-Token": csrf(), "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (j) { if ("wished" in j) { h.classList.toggle("on", j.wished); h.setAttribute("aria-pressed", j.wished); } });
    });
  });

  // ---- live search suggestions
  $$("input[data-suggest]").forEach(function (input) {
    var box = input.parentElement.querySelector(".suggest"), timer, idx = -1;
    var render = function (items) {
      box.innerHTML = "";
      if (!items.length) { box.hidden = true; return; }
      items.forEach(function (it) {
        var a = document.createElement("a"); a.href = "/student/book/" + it.id;
        var s = document.createElement("strong"); s.textContent = it.title;
        var m = document.createElement("small"); m.textContent = it.author + " · " + it.category;
        a.appendChild(s); a.appendChild(m); box.appendChild(a);
      });
      idx = -1; box.hidden = false;
    };
    input.addEventListener("input", function () {
      clearTimeout(timer);
      var q = input.value.trim();
      if (q.length < 2) { box.hidden = true; return; }
      timer = setTimeout(function () {
        fetch("/api/search/suggest?q=" + encodeURIComponent(q), { credentials: "same-origin" })
          .then(function (r) { return r.json(); }).then(function (j) { render(j.results || []); }).catch(function () {});
      }, 180);
    });
    input.addEventListener("keydown", function (e) {
      var links = $$("a", box);
      if (!links.length || box.hidden) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        idx = (idx + (e.key === "ArrowDown" ? 1 : -1) + links.length) % links.length;
        links.forEach(function (l, i) { l.classList.toggle("on", i === idx); });
      } else if (e.key === "Enter" && idx >= 0) { e.preventDefault(); location.href = links[idx].href; }
    });
  });

  // ---- remove broken cover images so the generated cover shows
  document.addEventListener("error", function (e) {
    if (e.target.tagName === "IMG" && e.target.closest(".cover")) e.target.remove();
  }, true);
})();
