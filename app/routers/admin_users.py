from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.templating import Jinja2Templates

from app.config import settings
from app.db import get_db
from app.deps import require_roles
from app.models.user import User
from app.security import hash_password

router = APIRouter(
    prefix="/admin/users",
    tags=["admin-users"],
    dependencies=[Depends(require_roles("ADMIN"))],
)
templates = Jinja2Templates(directory="app/templates")

VALID_ROLES = ["ADMIN", "ANALISTA", "LECTOR"]


def ctx(request: Request, **kwargs):
    base = {
        "request": request,
        "admin_title": settings.admin_title,
        "current_user": getattr(request.state, "current_user", None),
        "valid_roles": VALID_ROLES,
    }
    base.update(kwargs)
    return base


@router.get("", response_class=HTMLResponse)
def users_page(request: Request, db: Session = Depends(get_db)):
    users = db.scalars(select(User).order_by(User.id.asc())).all()
    return templates.TemplateResponse(
        request,
        "admin/users.html",
        ctx(request, users=users),
    )


@router.get("/new", response_class=HTMLResponse)
def user_new_page(request: Request):
    return templates.TemplateResponse(
        request,
        "admin/user_form.html",
        ctx(request, user=None, action="create", error=None),
    )


@router.post("/new")
def user_create_action(
    request: Request,
    email: str = Form(...),
    full_name: str = Form(...),
    role: str = Form(...),
    password: str = Form(...),
    is_active: str | None = Form(None),
    must_change_password: str | None = Form(None),
    db: Session = Depends(get_db),
):
    email_clean = (email or "").strip().lower()
    role_clean = (role or "").strip().upper()

    if role_clean not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Rol inválido.")

    exists = db.scalar(select(User).where(User.email == email_clean))
    if exists:
        return templates.TemplateResponse(
            request,
            "admin/user_form.html",
            ctx(
                request,
                user=None,
                action="create",
                error="Ya existe un usuario con ese email.",
                form={
                    "email": email_clean,
                    "full_name": full_name,
                    "role": role_clean,
                    "is_active": is_active,
                    "must_change_password": must_change_password,
                },
            ),
            status_code=400,
        )

    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "admin/user_form.html",
            ctx(request, user=None, action="create", error=str(exc)),
            status_code=400,
        )

    user = User(
        email=email_clean,
        full_name=(full_name or "").strip(),
        role=role_clean,
        password_hash=password_hash,
        is_active=is_active == "on",
        must_change_password=must_change_password == "on",
    )
    db.add(user)
    db.commit()

    return RedirectResponse("/admin/users", status_code=303)


@router.get("/{user_id}/edit", response_class=HTMLResponse)
def user_edit_page(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    return templates.TemplateResponse(
        request,
        "admin/user_form.html",
        ctx(request, user=user, action="edit", error=None),
    )


@router.post("/{user_id}/edit")
def user_update_action(
    user_id: int,
    email: str = Form(...),
    full_name: str = Form(...),
    role: str = Form(...),
    password: str = Form(""),
    is_active: str | None = Form(None),
    must_change_password: str | None = Form(None),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    email_clean = (email or "").strip().lower()
    role_clean = (role or "").strip().upper()

    if role_clean not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Rol inválido.")

    existing = db.scalar(select(User).where(User.email == email_clean, User.id != user_id))
    if existing:
        raise HTTPException(status_code=400, detail="Ya existe un usuario con ese email.")

    user.email = email_clean
    user.full_name = (full_name or "").strip()
    user.role = role_clean
    user.is_active = is_active == "on"
    user.must_change_password = must_change_password == "on"

    if password.strip():
        user.password_hash = hash_password(password.strip())
        user.must_change_password = True

    db.commit()

    return RedirectResponse("/admin/users", status_code=303)
