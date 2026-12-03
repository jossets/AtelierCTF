"""Éditeur web des challenges (docs/specs.md §5.1) : modification, diff, export du patch, annulation.

Réservé aux enseignants. Toute écriture passe par ``editor`` (liste blanche de fichiers, validation, copie de l'original)
puis l'index des challenges est mis à jour tout de suite. La plateforme ne fait jamais de commit : le patch est
appliqué à la main sur le dépôt (``git apply``).
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import editor
from .auth import require_teacher
from .challenges import sync_challenges
from .config import Settings
from .deps import get_app_settings, get_db
from .models import Challenge, ChallengeSet, User
from .routes_auth import render

router = APIRouter(prefix="/teacher/challs", dependencies=[Depends(require_teacher)])

NOTICES = {
    "saved": "Fichier enregistré.",
    "same": "Aucun changement.",
    "reverted": "Modifications annulées.",
}


def _fail(request: Request, user: User, exc: editor.EditError) -> Response:
    return render(request, "message.html", status=exc.status, user=user, title="Action impossible", message=exc.message)


def _entry(challs: Path, rel: str, state: dict[str, str]) -> dict:
    return {"path": rel, "name": rel.rsplit("/", 1)[-1], "exists": (challs / rel).is_file(), "state": state.get(rel)}


def _files(challs: Path, rel_dir: str, main: str, state: dict[str, str]) -> list[dict]:
    names = [main, "README.fr.md", "README.en.md"]
    d = challs / rel_dir
    if d.is_dir():
        names += sorted(p.name for p in d.glob("README.*.md") if editor.README_RE.match(p.name))
    seen: list[str] = []
    for n in names:
        if n not in seen:
            seen.append(n)
    return [_entry(challs, f"{rel_dir}/{n}", state) for n in seen]


@router.get("")
def home(request: Request, ok: str | None = None, user: User = Depends(require_teacher), db: Session = Depends(get_db),
         settings: Settings = Depends(get_app_settings)) -> Response:
    state = {c.path: c.state for c in editor.changes(settings.challs_dir, settings.edits_dir)}
    sets = []
    for s in db.scalars(select(ChallengeSet).where(ChallengeSet.active.is_(True)).order_by(ChallengeSet.theme, ChallengeSet.id)):
        chs = db.scalars(select(Challenge).where(Challenge.set_id == s.id, Challenge.active.is_(True))
                         .order_by(Challenge.position, Challenge.id)).all()
        sets.append({
            "set": s, "files": _files(settings.challs_dir, s.path, "set.yml", state),
            "challenges": [{"ch": c, "files": _files(settings.challs_dir, c.path, "challenge.yml", state),
                            "modified": any(p.startswith(c.path + "/") for p in state)} for c in chs],
            "modified": any(p.startswith(s.path + "/") for p in state),
        })
    return render(request, "teacher_challs.html", user=user, notice=NOTICES.get(ok or ""), sets=sets,
                  modified=len(state))


def _edit_page(request: Request, user: User, settings: Settings, rel: str, *, text: str | None = None,
               digest: str | None = None, error: str | None = None, status: int = 200,
               notice: str | None = None) -> Response:
    current, cur_digest = editor.read_text(settings.challs_dir, rel)
    return render(request, "teacher_edit.html", status=status, user=user, path=rel,
                  text=current if text is None else text, digest=digest or cur_digest, error=error, notice=notice,
                  scope=rel.rsplit("/", 1)[0], is_new=cur_digest == "absent",
                  state={c.path: c.state for c in editor.changes(settings.challs_dir, settings.edits_dir)}.get(rel))


@router.get("/edit")
def edit(request: Request, path: str, ok: str | None = None, user: User = Depends(require_teacher),
         settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        rel = editor.clean_path(path, settings.challs_dir)
        return _edit_page(request, user, settings, rel, notice=NOTICES.get(ok or ""))
    except editor.EditError as exc:
        return _fail(request, user, exc)


@router.post("/save")
def save(request: Request, path: str = Form(...), content: str = Form(""), base: str = Form(""),
         user: User = Depends(require_teacher), db: Session = Depends(get_db),
         settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        rel = editor.clean_path(path, settings.challs_dir)
    except editor.EditError as exc:
        return _fail(request, user, exc)
    try:
        changed = editor.save(settings.challs_dir, settings.edits_dir, rel, content, base)
    except editor.EditError as exc:
        # Conflit : on garde le texte saisi, avec l'empreinte actuelle (le prochain envoi écrasera en connaissance de cause).
        return _edit_page(request, user, settings, rel, text=content, error=exc.message, status=exc.status,
                          digest=editor.read_text(settings.challs_dir, rel)[1] if exc.status == 409 else base)
    sync_challenges(db, settings.challs_dir)
    return RedirectResponse(f"/teacher/challs/edit?path={quote(rel)}&ok={'saved' if changed else 'same'}", status_code=303)


def _scope(scope: str) -> str:
    return editor.clean_scope(scope)


@router.get("/diff")
def diff(request: Request, scope: str = "", user: User = Depends(require_teacher),
         settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        scope = _scope(scope)
    except editor.EditError as exc:
        return _fail(request, user, exc)
    return render(request, "teacher_diff.html", user=user, scope=scope,
                  files=editor.changes(settings.challs_dir, settings.edits_dir, scope),
                  patch=editor.diff(settings.challs_dir, settings.edits_dir, scope))


@router.get("/patch")
def patch(request: Request, scope: str = "", user: User = Depends(require_teacher),
          settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        scope = _scope(scope)
    except editor.EditError as exc:
        return _fail(request, user, exc)
    body = editor.diff(settings.challs_dir, settings.edits_dir, scope)
    name = "atelierctf-" + (scope.replace("/", "-") or "tout") + ".patch"
    return Response(body, media_type="text/x-diff; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/revert")
def revert(request: Request, scope: str = Form(""), user: User = Depends(require_teacher),
           db: Session = Depends(get_db), settings: Settings = Depends(get_app_settings)) -> Response:
    try:
        scope = _scope(scope)
        editor.revert(settings.challs_dir, settings.edits_dir, scope)
    except editor.EditError as exc:
        return _fail(request, user, exc)
    sync_challenges(db, settings.challs_dir)
    return RedirectResponse("/teacher/challs?ok=reverted", status_code=303)
