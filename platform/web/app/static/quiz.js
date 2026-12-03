// Questionnaire chronométré (docs/specs.md §5.5) : compte à rebours indicatif et sauvegarde automatique.
// Le serveur fait foi : l'échéance vient de lui, et l'écart d'horloge du poste est compensé (data-now).
// Sans JavaScript, le formulaire fonctionne quand même (boutons « Enregistrer » et « Valider »).
(function () {
  "use strict";
  var form = document.getElementById("quiz");
  if (!form) return;
  var countdown = form.querySelector("[data-countdown]");
  var status = form.querySelector("[data-save-status]");
  var deadline = Date.parse(form.getAttribute("data-deadline"));
  var skew = Date.parse(form.getAttribute("data-now")) - Date.now();   // horloge serveur - horloge locale
  var saveUrl = form.getAttribute("data-save");
  var token = form.querySelector("input[name=csrf_token]").value;
  var timer = null, saving = false, dirty = false, finished = false;

  function now() { return Date.now() + skew; }

  function tick() {
    var left = Math.max(0, Math.round((deadline - now()) / 1000));
    countdown.textContent = Math.floor(left / 60) + ":" + ("0" + (left % 60)).slice(-2);
    if (left <= 30) countdown.className = "alert";
    if (left === 0 && !finished) {
      finished = true;
      save();                                  // dernière sauvegarde, dans la marge de grâce du serveur
      status.textContent = "temps écoulé : validation…";
      setTimeout(function () { window.location.reload(); }, 7000);   // grâce serveur (5 s) + marge
    }
  }

  function save() {
    if (saving) { dirty = true; return; }
    saving = true;
    dirty = false;
    var body = new URLSearchParams(new FormData(form));
    fetch(saveUrl, {
      method: "POST", credentials: "same-origin", body: body,
      headers: { "Accept": "application/json", "X-CSRF-Token": token }
    }).then(function (r) {
      if (r.status === 409 || r.status === 404) { window.location.reload(); return; }
      if (!r.ok) throw new Error(r.status);
      status.textContent = "enregistré à " + new Date().toLocaleTimeString();
    }).catch(function () {
      status.textContent = "enregistrement impossible : vérifiez la connexion";
    }).then(function () {
      saving = false;
      if (dirty) save();
    });
  }

  form.addEventListener("change", save);
  form.addEventListener("input", function (e) {           // flags : on attend une pause dans la frappe
    if (e.target.tagName !== "INPUT" || e.target.type !== "text") return;
    clearTimeout(timer);
    timer = setTimeout(save, 800);
  });
  form.querySelectorAll("[data-confirm]").forEach(function (b) {
    b.addEventListener("click", function (e) {
      if (!window.confirm(b.getAttribute("data-confirm"))) e.preventDefault();
    });
  });
  tick();
  setInterval(tick, 1000);
})();
