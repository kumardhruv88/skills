// AIFORGE docs site: catalogue search and domain filters, copy buttons. No network, no storage.
(function () {
  "use strict";

  // Copy buttons
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest("button.copy");
    if (!btn) return;
    var text = btn.getAttribute("data-copy") || "";
    var done = function (ok) {
      btn.textContent = ok ? "Copied" : "Select";
      setTimeout(function () { btn.textContent = "Copy"; }, 1600);
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
    } else {
      var code = btn.parentNode.querySelector("code");
      if (code) {
        var range = document.createRange();
        range.selectNodeContents(code);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      }
      done(false);
    }
  });

  // Catalogue filtering
  var q = document.getElementById("q");
  if (!q) return;
  var cards = Array.prototype.slice.call(document.querySelectorAll(".card"));
  var groups = Array.prototype.slice.call(document.querySelectorAll(".group"));
  var filters = Array.prototype.slice.call(document.querySelectorAll(".filter"));
  var result = document.getElementById("result");
  var empty = document.getElementById("empty");
  var domain = "";

  function apply() {
    var terms = q.value.toLowerCase().split(/\s+/).filter(Boolean);
    var shown = 0;
    cards.forEach(function (c) {
      var hay = c.getAttribute("data-text");
      var ok = (!domain || c.getAttribute("data-domain") === domain) &&
        terms.every(function (t) { return hay.indexOf(t) !== -1; });
      c.hidden = !ok;
      if (ok) shown++;
    });
    groups.forEach(function (g) {
      g.hidden = !g.querySelector(".card:not([hidden])");
    });
    empty.hidden = shown !== 0;
    result.textContent = (terms.length || domain) ? shown + " of " + cards.length + " skills" : "";
  }

  filters.forEach(function (f) {
    f.addEventListener("click", function () {
      domain = f.getAttribute("data-domain");
      filters.forEach(function (o) {
        var on = o === f;
        o.classList.toggle("is-on", on);
        o.setAttribute("aria-pressed", on ? "true" : "false");
      });
      apply();
    });
  });
  q.addEventListener("input", apply);

  // Deep link: index.html#d-08-rag selects that domain
  var m = /^#d-(.+)$/.exec(location.hash);
  if (m) {
    var target = filters.filter(function (f) { return f.getAttribute("data-domain") === decodeURIComponent(m[1]); })[0];
    if (target) target.click();
  }
  // "/" focuses search
  document.addEventListener("keydown", function (e) {
    if (e.key === "/" && document.activeElement !== q && !/input|textarea/i.test(document.activeElement.tagName)) {
      e.preventDefault();
      q.focus();
    }
  });
})();
