/* CzęściRadar – vanilla JS: språk, søk/autofullfør, merkefilter, deltype-filter og sortering */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
  };

  /* ---------------- språk PL / EN ---------------- */
  var lang = "pl";
  function applyLang(l) {
    lang = l === "en" ? "en" : "pl";
    document.documentElement.setAttribute("data-lang", lang);
    document.documentElement.lang = lang;
    $$("[data-set-lang]").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.setLang === lang)); });
    $$("[data-ph-pl]").forEach(function (el) { el.placeholder = el.getAttribute("data-ph-" + lang); });
    $$("option[data-pl]").forEach(function (o) { o.textContent = o.getAttribute("data-" + lang); });
    /* HTML inneholder kun polsk tekst; engelsk ligger i data-t-en og byttes inn ved behov */
    $$("[data-t-en]").forEach(function (el) {
      if (el._pl === undefined) el._pl = el.innerHTML;
      el.innerHTML = lang === "en" ? el.getAttribute("data-t-en") : el._pl;
    });
    store.set("lang", lang);
  }
  $$("[data-set-lang]").forEach(function (b) { b.addEventListener("click", function () { applyLang(b.dataset.setLang); }); });
  var qsLang = new URLSearchParams(location.search).get("lang");
  applyLang(qsLang || store.get("lang") || "pl");

  /* ---------------- skjema: foreslå manglende modell ---------------- */
  function bindSuggest(form) {
    var msg = $(".suggest-msg", form), btn = $(".suggest-btn", form), busy = false;
    var T = {
      pl: { wait: "Wysyłam…", fail: "Nie udało się wysłać zgłoszenia. Spróbuj ponownie za chwilę.", net: "Brak połączenia. Spróbuj ponownie.", exists: "Ten model już jest na stronie: ", open: "otwórz stronę", model: "Wpisz dokładną nazwę modelu (2–60 znaków)." },
      en: { wait: "Sending…", fail: "Could not send your suggestion. Please try again shortly.", net: "No connection. Please try again.", exists: "This model is already on the site: ", open: "open its page", model: "Enter the exact model name (2–60 characters)." }
    };
    function show(text, err, href, linkText) {
      msg.textContent = text;
      if (href) { msg.appendChild(document.createElement("br")); var a = document.createElement("a"); a.href = href; a.textContent = linkText; msg.appendChild(a); }
      msg.classList.toggle("is-error", !!err); msg.hidden = false;
    }
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      if (busy) return;
      var data = { brand: form.brand.value, model: form.model.value.trim(), email: form.email.value.trim(), website: form.website.value };
      if (data.model.length < 2 || data.model.length > 60) { show(T[lang].model, true); form.model.focus(); return; }
      busy = true; btn.disabled = true; show(T[lang].wait, false);
      fetch("/api/suggest-model", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
        .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
        .then(function (res) {
          var j = res.j || {};
          if (res.ok && j.status === "exists" && j.url) { show(T[lang].exists, false, j.url, T[lang].open); return; }
          if (res.ok) { show(j.message_pl && lang === "pl" ? j.message_pl : (j.message_en || j.message_pl), false); form.reset(); return; }
          show((lang === "pl" ? j.message_pl : j.message_en) || T[lang].fail, true);
        })
        .catch(function () { show(T[lang].net, true); })
        .then(function () { busy = false; btn.disabled = false; });
    });
  }
  $$(".suggest-form").forEach(bindSuggest);
  /* søkeboksen "ingen treff" gjenbruker skjemaet nederst (kun ett skjema i HTML) */
  function mountNoResultsForm() {
    var slot = $("#nr-slot"), src = $("#zglos-model .suggest-box");
    if (!slot || !src || slot.firstChild) return;
    var box = src.cloneNode(true);
    $$("[id]", box).forEach(function (el) { el.id = el.id.replace(/^bt-/, "nr-"); });
    $$("label[for]", box).forEach(function (l) { l.htmlFor = l.htmlFor.replace(/^bt-/, "nr-"); });
    slot.appendChild(box);
    bindSuggest($(".suggest-form", box));
  }

  /* ---------------- forsiden: søk + merkefilter ---------------- */
  var grid = $("#model-grid");
  if (grid) initHome();
  function norm(s) { return (s || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/ł/g, "l").replace(/[^a-z0-9]+/g, ""); }

  function initHome() {
    var data = JSON.parse($("#models-data").textContent);
    data.forEach(function (m) { m.key = norm(m.brand + " " + m.name); m.nameKey = norm(m.name); });
    var input = $("#q"), list = $("#suggest"), cards = $$(".model-card", grid);
    var count = $("#result-count"), none = $("#no-results"), reset = $("#reset-filters");
    var brand = null, active = -1, shown = [];

    function match(q) {
      var toks = q.toLowerCase().split(/\s+/).map(norm).filter(Boolean);
      if (!toks.length) return [];
      return data.filter(function (m) { return toks.every(function (t) { return m.key.indexOf(t) > -1; }); })
        .sort(function (a, b) {
          var sa = a.nameKey.indexOf(norm(toks[0])) === 0 ? 0 : 1, sb = b.nameKey.indexOf(norm(toks[0])) === 0 ? 0 : 1;
          return sa - sb || b.pop - a.pop;
        });
    }
    function esc(s) { return s.replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
    function hl(text, q) {
      var out = esc(text), toks = q.split(/\s+/).filter(Boolean);
      toks.forEach(function (t) {
        var re = new RegExp("(" + t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "ig");
        out = out.replace(re, function (m) { return m.indexOf("<") > -1 ? m : "<mark>" + m + "</mark>"; });
      });
      return out;
    }
    function render() {
      var q = input.value.trim();
      shown = q ? match(q).slice(0, 7) : [];
      active = shown.length ? 0 : -1;
      if (!q) { list.hidden = true; input.setAttribute("aria-expanded", "false"); return; }
      if (!shown.length) {
        list.innerHTML = '<li class="s-none">' + (lang === "en" ? "No match – try “S8” or “L20”." : "Brak wyników – spróbuj „S8” lub „L20”.") + "</li>";
      } else {
        list.innerHTML = shown.map(function (m, i) {
          return '<li role="option" id="opt' + i + '" data-i="' + i + '" aria-selected="' + (i === 0) + '">' +
            '<svg class="dot robot-svg" viewBox="0 0 120 120" style="--accent:' + m.accent + '"><use href="#robot-' + m.brandSlug + '"/></svg>' +
            '<span class="s-name">' + hl(m.brand + " " + m.name, q) + '</span><span class="s-meta">' + m.year + " →</span></li>";
        }).join("");
      }
      list.hidden = false; input.setAttribute("aria-expanded", "true");
    }
    function mark() {
      $$("li[role=option]", list).forEach(function (li, i) { li.setAttribute("aria-selected", String(i === active)); });
      if (active > -1) input.setAttribute("aria-activedescendant", "opt" + active);
    }
    function go(m) { if (m) location.href = "/model/" + m.slug + "/"; }

    function filterGrid() {
      var q = input.value.trim(), toks = q.toLowerCase().split(/\s+/).map(norm).filter(Boolean), n = 0;
      var byslug = {}; data.forEach(function (m) { byslug[m.slug] = m; });
      cards.forEach(function (c) {
        var m = byslug[c.getAttribute("href").split("/")[2]];
        var ok = (!brand || c.dataset.brand === brand) && toks.every(function (t) { return m.key.indexOf(t) > -1; });
        c.hidden = !ok; if (ok) n++;
      });
      none.hidden = n > 0;
      if (!none.hidden) mountNoResultsForm();
      var sm = $("#nr-model"); if (!none.hidden && sm && !sm.value && input.value.trim()) sm.value = input.value.trim().slice(0, 60);
      var filtered = !!(brand || q);
      reset.hidden = !filtered;
      count.textContent = lang === "en" ? n + " of " + cards.length + " models" : n + " z " + cards.length + " modeli";
      $$(".brand-card").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.brand === brand)); });
    }

    input.addEventListener("input", function () { render(); filterGrid(); });
    input.addEventListener("focus", function () { if (input.value.trim()) render(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" && shown.length) { e.preventDefault(); active = (active + 1) % shown.length; mark(); }
      else if (e.key === "ArrowUp" && shown.length) { e.preventDefault(); active = (active - 1 + shown.length) % shown.length; mark(); }
      else if (e.key === "Enter") { e.preventDefault(); if (shown[active]) go(shown[active]); }
      else if (e.key === "Escape") { list.hidden = true; input.setAttribute("aria-expanded", "false"); }
    });
    list.addEventListener("mousedown", function (e) {
      var li = e.target.closest("li[data-i]"); if (li) { e.preventDefault(); go(shown[+li.dataset.i]); }
    });
    document.addEventListener("click", function (e) { if (!e.target.closest(".search")) list.hidden = true; });

    $$("[data-q]").forEach(function (b) {
      b.addEventListener("click", function () { input.value = b.dataset.q; input.focus(); render(); filterGrid(); });
    });
    $$(".brand-card").forEach(function (b) {
      b.addEventListener("click", function () { brand = brand === b.dataset.brand ? null : b.dataset.brand; filterGrid(); });
    });
    $$("[data-brand-link]").forEach(function (a) {
      a.addEventListener("click", function () { brand = a.dataset.brandLink; filterGrid(); });
    });
    reset.addEventListener("click", function () { brand = null; input.value = ""; render(); filterGrid(); });
    $$("[data-set-lang]").forEach(function (b) { b.addEventListener("click", filterGrid); });
    filterGrid();
  }

  /* ---------------- modellside: filtr + sortering ---------------- */
  var sections = $$(".part-section");
  if (sections.length) initModel();
  function initModel() {
    var cat = "all", onlyOrig = false, sortKey = "unit-asc";
    var sortSel = $("#sort"), origBox = $("#only-original"), none = $("#no-offers");
    function cmp(a, b) {
      var f = sortKey === "total-asc" ? "total" : "unit", d = parseFloat(a.dataset[f]) - parseFloat(b.dataset[f]);
      return sortKey === "unit-desc" ? -d : d;
    }
    function apply() {
      var visible = 0;
      sections.forEach(function (s) {
        var ul = $(".offers", s), rows = $$(".offer", ul);
        rows.sort(cmp).forEach(function (r) { ul.appendChild(r); });
        var n = 0;
        rows.forEach(function (r) { var ok = !onlyOrig || r.dataset.kind === "original"; r.hidden = !ok; if (ok) n++; });
        s.hidden = !(n > 0 && (cat === "all" || s.dataset.cat === cat));
        if (!s.hidden) visible++;
      });
      none.hidden = visible > 0;
      $$("[data-filter]").forEach(function (c) {
        var on = c.dataset.filter === cat; c.classList.toggle("is-on", on); c.setAttribute("aria-pressed", String(on));
      });
    }
    $$("[data-filter]").forEach(function (c) { c.addEventListener("click", function () { cat = c.dataset.filter; apply(); }); });
    sortSel.addEventListener("change", function () { sortKey = sortSel.value; apply(); });
    origBox.addEventListener("change", function () { onlyOrig = origBox.checked; apply(); });
    var h = location.hash.slice(1);
    if (h) { var t = document.getElementById(h); if (t) setTimeout(function () { t.scrollIntoView(); }, 50); }
    apply();
  }
})();
