from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.templating import Jinja2Templates

from app.config import settings
from app.db import get_db
from app.deps import require_current_user
from app.models.user import User
from app.security import hash_password, verify_password

router = APIRouter(tags=["auth"])
templates = Jinja2Templates(directory="app/templates")


def _safe_next(next_url: str | None) -> str:
    if not next_url or not next_url.startswith("/") or next_url.startswith("//"):
        return "/admin"
    if next_url.startswith("/login") or next_url.startswith("/logout"):
        return "/admin"
    return next_url


def _ctx(request: Request, **kwargs):
    base = {
        "request": request,
        "admin_title": settings.admin_title,
    }
    base.update(kwargs)
    return base


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/admin"):
    if request.session.get("user_id"):
        return RedirectResponse(_safe_next(next), status_code=303)

    return templates.TemplateResponse(
        request,
        "auth/login.html",
        _ctx(request, next_url=_safe_next(next), error=None),
    )


@router.post("/login")
def login_action(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next_url: str = Form("/admin"),
    db: Session = Depends(get_db),
):
    email_clean = (email or "").strip().lower()
    user = db.scalar(select(User).where(User.email == email_clean))

    if not user or not user.is_active or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(
            request,
            "auth/login.html",
            _ctx(
                request,
                next_url=_safe_next(next_url),
                error="Email o contraseña incorrectos.",
                email=email_clean,
            ),
            status_code=400,
        )

    request.session.clear()
    request.session["user_id"] = user.id
    request.session["user_email"] = user.email
    request.session["user_role"] = user.role

    if user.must_change_password:
        return RedirectResponse("/change-password", status_code=303)

    return RedirectResponse(_safe_next(next_url), status_code=303)


@router.post("/logout")
def logout_action(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@router.get("/change-password", response_class=HTMLResponse)
def change_password_page(
    request: Request,
    user: User = Depends(require_current_user),
):
    return templates.TemplateResponse(
        request,
        "auth/change_password.html",
        _ctx(request, current_user=user, error=None),
    )


@router.post("/change-password")
def change_password_action(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    new_password_confirm: str = Form(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_current_user),
):
    if not verify_password(current_password, user.password_hash):
        return templates.TemplateResponse(
            request,
            "auth/change_password.html",
            _ctx(request, current_user=user, error="La contraseña actual no es correcta."),
            status_code=400,
        )

    if new_password != new_password_confirm:
        return templates.TemplateResponse(
            request,
            "auth/change_password.html",
            _ctx(request, current_user=user, error="La confirmación no coincide."),
            status_code=400,
        )

    try:
        user.password_hash = hash_password(new_password)
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "auth/change_password.html",
            _ctx(request, current_user=user, error=str(exc)),
            status_code=400,
        )

    user.must_change_password = False
    db.commit()

    return RedirectResponse("/admin", status_code=303)
