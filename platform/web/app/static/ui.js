// Cadre des pages : index repliable, comptes à rebours des instances, messages masquables. Sans dépendance.
// Tout fonctionne sans JavaScript (index déplié, heure de fin affichée en UTC) ; ce script n'ajoute que du confort.
(function () {
  "use strict";
  var store = {
    get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* navigation privée */ } }
  };

  // ---------------------------------------------------------------- index repliable
  // Ordinateur / tablette : colonne réduite ou dépliée (état mémorisé). Mobile : menu en tiroir, fermé à chaque page.
  var layout = document.querySelector("[data-layout]");
  var toggle = document.querySelector("[data-sidebar-toggle]");
  var mobile = window.matchMedia("(max-width: 699px)");
  function render() {
    if (!layout || !toggle) return;
    if (mobile.matches) {
      var open = layout.classList.contains("menu-open");
      toggle.textContent = open ? "✕" : "☰";
      toggle.title = open ? "Fermer le menu" : "Ouvrir le menu";
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    } else {
      var reduced = layout.classList.contains("collapsed");
      toggle.textContent = reduced ? "»" : "«";
      toggle.title = reduced ? "Déplier l'index" : "Réduire l'index";
      toggle.setAttribute("aria-expanded", reduced ? "false" : "true");
    }
  }
  if (toggle && layout) {
    layout.classList.toggle("collapsed", store.get("atelier.sidebar") === "1");
    render();
    toggle.addEventListener("click", function () {
      if (mobile.matches) {
        layout.classList.toggle("menu-open");
      } else {
        var on = layout.classList.toggle("collapsed");
        store.set("atelier.sidebar", on ? "1" : "0");
      }
      render();
    });
    if (mobile.addEventListener) mobile.addEventListener("change", function () { layout.classList.remove("menu-open"); render(); });
    document.addEventListener("keydown", function (ev) {   // Échap ferme le menu mobile
      if (ev.key === "Escape" && layout.classList.contains("menu-open")) { layout.classList.remove("menu-open"); render(); }
    });
  }

  // Thèmes de l'index : état ouvert / fermé mémorisé par thème.
  document.querySelectorAll("details.side-theme").forEach(function (d) {
    var key = "atelier.theme." + (d.querySelector("summary") || {}).textContent;
    if (store.get(key) === "0" && !d.querySelector(".current")) d.open = false;
    d.addEventListener("toggle", function () { store.set(key, d.open ? "1" : "0"); });
  });

  // ---------------------------------------------------------------- cellules d'un sujet repliables
  // Clic sur la barre de titre (sauf le lien ↗) : seule la barre reste visible. Tout est déplié à l'ouverture de la page ;
  // un lien vers une cellule (#c-…, sommaire) la déplie.
  function setFolded(cell, on) {
    cell.classList.toggle("folded", on);
    var btn = cell.querySelector(".cell-toggle");
    if (btn) btn.setAttribute("aria-expanded", on ? "false" : "true");
  }
  document.querySelectorAll("[data-cell-toggle]").forEach(function (head) {
    head.addEventListener("click", function (ev) {
      if (ev.target.closest("a")) return;
      var cell = head.closest(".cell");
      setFolded(cell, !cell.classList.contains("folded"));
    });
  });
  function revealTarget() {
    var id = decodeURIComponent(location.hash.slice(1));
    var el = id && document.getElementById(id);
    if (el && el.classList.contains("folded")) setFolded(el, false);
  }
  window.addEventListener("hashchange", revealTarget);
  document.querySelectorAll("[data-fold-all]").forEach(function (bar) {
    bar.hidden = false;
    bar.addEventListener("click", function (ev) {
      var b = ev.target.closest("[data-fold]");
      if (!b) return;
      document.querySelectorAll("[data-cell-toggle]").forEach(function (head) {
        setFolded(head.closest(".cell"), b.getAttribute("data-fold") === "1");
      });
    });
  });

  // Formulaires à confirmer (la CSP interdit onsubmit en ligne) : <form data-confirm="Question ?">.
  document.addEventListener("submit", function (ev) {
    var q = ev.target.getAttribute && ev.target.getAttribute("data-confirm");
    if (q && !window.confirm(q)) ev.preventDefault();
  });

  // ---------------------------------------------------------------- notifications
  var dismissed = {};
  (store.get("atelier.dismissed") || "").split(",").forEach(function (id) { if (id) dismissed[id] = 1; });

  function pad(n) { return (n < 10 ? "0" : "") + n; }

  function tick(root) {
    var now = Date.now();
    root.querySelectorAll("[data-expires]").forEach(function (el) {
      var end = Date.parse(el.getAttribute("data-expires"));
      var out = el.querySelector("[data-countdown]");
      if (isNaN(end) || !out) return;
      var left = Math.round((end - now) / 60000);
      var at = new Date(end);
      var hhmm = pad(at.getHours()) + ":" + pad(at.getMinutes());
      el.classList.toggle("warn", left <= 10 && left > 0);
      el.classList.toggle("expired", left <= 0);
      if (left <= 0) out.textContent = "expirée (" + hhmm + ")";
      else if (left < 60) out.textContent = "fin de vie dans " + left + " min (" + hhmm + ")" + (left <= 10 ? " : prolongez-la" : "");
      else out.textContent = "fin de vie à " + hhmm;
    });
  }

  function prepare(root) {
    root.querySelectorAll("[data-notice-id]").forEach(function (el) {
      if (dismissed[el.getAttribute("data-notice-id")]) el.hidden = true;
    });
    root.querySelectorAll("time[data-local-time]").forEach(function (t) {
      var d = new Date(t.getAttribute("datetime"));
      if (!isNaN(d)) t.textContent = pad(d.getHours()) + ":" + pad(d.getMinutes());
    });
    tick(root);
  }

  var panel = document.querySelector(".notices");
  if (panel) {
    panel.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-dismiss]");
      if (!btn) return;
      var box = btn.closest("[data-notice-id]");
      if (!box) return;
      var id = box.getAttribute("data-notice-id");
      box.hidden = true;
      dismissed[id] = 1;
      store.set("atelier.dismissed", Object.keys(dismissed).slice(-50).join(","));
    });
    panel.addEventListener("live:updated", function () { prepare(panel); });
    prepare(panel);
    setInterval(function () { tick(panel); }, 20000);
  }
})();
