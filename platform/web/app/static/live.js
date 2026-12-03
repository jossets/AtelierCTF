// Mise à jour en direct (docs/specs.md §8). Aucune dépendance, aucun CDN.
// <div data-live-fragment="URL du fragment HTML" data-live-stream="URL du flux SSE"> : à chaque signal « update »,
// le fragment est rechargé (avec la session de l'utilisateur) et remplace le contenu du bloc.
// Le flux ne transporte aucune donnée ; le fragment est rendu par le serveur avec échappement HTML.
(function () {
  "use strict";
  var status = document.querySelector("[data-live-status]");  // un seul indicateur par page (classement, tableau de bord)

  function setStatus(text, on) {
    if (!status) return;
    status.textContent = text;
    status.className = "live-status " + (on ? "on" : "off");
  }

  document.querySelectorAll("[data-live-stream]").forEach(function (box) {
    // data-live-quiet : bloc secondaire (panneau de notifications) qui ne touche pas à l'indicateur de la page.
    var quiet = box.hasAttribute("data-live-quiet");
    function st(text, on) { if (!quiet) setStatus(text, on); }
    var fragmentUrl = box.getAttribute("data-live-fragment");
    var busy = false, again = false, pendingWhileHidden = false;

    function refresh() {
      if (document.hidden) { pendingWhileHidden = true; return; }
      if (busy) { again = true; return; }
      busy = true;
      fetch(fragmentUrl, { credentials: "same-origin", headers: { "Accept": "text/html" } })
        .then(function (r) {
          if (!r.ok) throw new Error(r.status);
          return r.text();
        })
        .then(function (html) {
          box.innerHTML = html;
          box.dispatchEvent(new CustomEvent("live:updated"));
          st("en direct · " + new Date().toLocaleTimeString(), true);
        })
        .catch(function () { st("mise à jour impossible : rechargez la page", false); })
        .then(function () {
          busy = false;
          if (again) { again = false; refresh(); }
        });
    }

    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && pendingWhileHidden) { pendingWhileHidden = false; refresh(); }
    });

    var es = new EventSource(box.getAttribute("data-live-stream"));
    es.onopen = function () { st("en direct", true); };
    // data-live-jitter (ms) : étale les rechargements quand un même signal touche des centaines de pages (message diffusé).
    var jitter = parseInt(box.getAttribute("data-live-jitter") || "0", 10);
    es.addEventListener("update", function () {
      if (jitter > 0) setTimeout(refresh, Math.random() * jitter); else refresh();
    });
    es.addEventListener("close", function () {
      es.close();
      st("connexion fermée : rechargez la page", false);
    });
    es.onerror = function () {
      if (es.readyState === EventSource.CLOSED) st("connexion perdue : rechargez la page", false);
      else st("reconnexion…", false);
    };
  });
})();
