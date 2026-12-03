// Interface enseignant : « tout cocher » par jeu et confirmation des actions destructrices. Facultatif.
(function () {
  "use strict";
  document.querySelectorAll("[data-check-all]").forEach(function (b) {
    b.addEventListener("click", function (e) {
      e.preventDefault();
      var boxes = b.closest("details").querySelectorAll("input[type=checkbox]");
      var all = Array.prototype.every.call(boxes, function (c) { return c.checked; });
      boxes.forEach(function (c) { c.checked = !all; });
    });
  });
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) {
      if (!window.confirm(f.getAttribute("data-confirm"))) e.preventDefault();
    });
  });
})();
