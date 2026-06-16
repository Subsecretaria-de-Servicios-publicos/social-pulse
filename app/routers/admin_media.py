import os
import tempfile

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session, joinedload
from starlette.templating import Jinja2Templates

from app.config import settings
from app.db import get_db
from app.deps import require_current_user, require_roles
from app.models.media import MediaMetricsSnapshot, MediaOutlet, MediaWebsiteSnapshot
from app.services.media_service import (
    calculate_influence_scores,
    create_media_outlet,
    deactivate_media_outlet,
    get_latest_ranking,
    get_media_dashboard,
    get_media_outlet,
    import_media_excel,
    list_media_outlets,
    save_manual_metrics,
    social_account_urls,
    update_media_outlet,
)
from app.services.media_website_service import analyze_and_store_website

router = APIRouter(
    prefix="/admin/media",
    tags=["admin-media"],
    dependencies=[Depends(require_current_user)],
)
templates = Jinja2Templates(directory="app/templates")


def ctx(request: Request, **kwargs):
    base = {
        "request": request,
        "admin_title": settings.admin_title,
        "current_user": getattr(request.state, "current_user", None),
    }
    base.update(kwargs)
    return base


@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def media_index(
    request: Request,
    q: str = Query(""),
    locality: str = Query(""),
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    dashboard = get_media_dashboard(db)
    listing = list_media_outlets(db, q=q, locality=locality, page=page, per_page=20)
    return templates.TemplateResponse(
        request,
        "admin/media_index.html",
        ctx(
            request,
            dashboard=dashboard,
            listing=listing,
            q=q,
            locality=locality,
        ),
    )


@router.get("/import", response_class=HTMLResponse)
def media_import_page(
    request: Request,
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    return templates.TemplateResponse(
        request,
        "admin/media_import.html",
        ctx(request, result=None, error=None),
    )


@router.post("/import", response_class=HTMLResponse)
async def media_import_action(
    request: Request,
    excel_file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    filename = excel_file.filename or ""
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        return templates.TemplateResponse(
            request,
            "admin/media_import.html",
            ctx(request, result=None, error="El archivo debe ser .xlsx o .xlsm."),
            status_code=400,
        )

    suffix = os.path.splitext(filename)[1] or ".xlsx"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await excel_file.read())
        tmp_path = tmp.name

    try:
        result = import_media_excel(db, tmp_path)
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "admin/media_import.html",
            ctx(request, result=None, error=str(exc)),
            status_code=400,
        )
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    return templates.TemplateResponse(
        request,
        "admin/media_import.html",
        ctx(request, result=result.as_dict(), error=None),
    )



@router.get("/new", response_class=HTMLResponse)
def media_new_page(
    request: Request,
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    return templates.TemplateResponse(
        request,
        "admin/media_form.html",
        ctx(
            request,
            mode="new",
            outlet=None,
            account_urls={"FACEBOOK": "", "INSTAGRAM": "", "TIKTOK": ""},
            error=None,
        ),
    )


@router.post("/new", response_class=HTMLResponse)
def media_new_action(
    request: Request,
    name: str = Form(...),
    locality: str = Form(""),
    website_url: str = Form(""),
    facebook_url: str = Form(""),
    instagram_url: str = Form(""),
    tiktok_url: str = Form(""),
    notes: str = Form(""),
    is_active: str = Form("1"),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        outlet = create_media_outlet(
            db,
            name=name,
            locality=locality,
            website_url=website_url,
            facebook_url=facebook_url,
            instagram_url=instagram_url,
            tiktok_url=tiktok_url,
            notes=notes,
            is_active=is_active == "1",
        )
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "admin/media_form.html",
            ctx(
                request,
                mode="new",
                outlet={"name": name, "locality": locality, "website_url": website_url, "notes": notes, "is_active": is_active == "1"},
                account_urls={"FACEBOOK": facebook_url, "INSTAGRAM": instagram_url, "TIKTOK": tiktok_url},
                error=str(exc),
            ),
            status_code=400,
        )
    return RedirectResponse(f"/admin/media/{outlet.id}", status_code=303)


@router.get("/{outlet_id}/edit", response_class=HTMLResponse)
def media_edit_page(
    outlet_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    outlet = get_media_outlet(db, outlet_id)
    if not outlet:
        return RedirectResponse("/admin/media", status_code=303)
    return templates.TemplateResponse(
        request,
        "admin/media_form.html",
        ctx(request, mode="edit", outlet=outlet, account_urls=social_account_urls(outlet), error=None),
    )


@router.post("/{outlet_id}/edit", response_class=HTMLResponse)
def media_edit_action(
    outlet_id: int,
    request: Request,
    name: str = Form(...),
    locality: str = Form(""),
    website_url: str = Form(""),
    facebook_url: str = Form(""),
    instagram_url: str = Form(""),
    tiktok_url: str = Form(""),
    notes: str = Form(""),
    is_active: str = Form("1"),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    outlet = get_media_outlet(db, outlet_id)
    if not outlet:
        return RedirectResponse("/admin/media", status_code=303)
    try:
        outlet = update_media_outlet(
            db,
            outlet_id,
            name=name,
            locality=locality,
            website_url=website_url,
            facebook_url=facebook_url,
            instagram_url=instagram_url,
            tiktok_url=tiktok_url,
            notes=notes,
            is_active=is_active == "1",
        )
    except ValueError as exc:
        outlet.name = name
        outlet.locality = locality
        outlet.website_url = website_url
        outlet.notes = notes
        outlet.is_active = is_active == "1"
        return templates.TemplateResponse(
            request,
            "admin/media_form.html",
            ctx(
                request,
                mode="edit",
                outlet=outlet,
                account_urls={"FACEBOOK": facebook_url, "INSTAGRAM": instagram_url, "TIKTOK": tiktok_url},
                error=str(exc),
            ),
            status_code=400,
        )
    return RedirectResponse(f"/admin/media/{outlet.id}", status_code=303)


@router.post("/{outlet_id}/delete")
def media_delete_action(
    outlet_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    deactivate_media_outlet(db, outlet_id)
    calculate_influence_scores(db)
    return RedirectResponse("/admin/media", status_code=303)


@router.get("/ranking", response_class=HTMLResponse)
def media_ranking_page(
    request: Request,
    db: Session = Depends(get_db),
):
    ranking = get_latest_ranking(db, limit=100)
    return templates.TemplateResponse(
        request,
        "admin/media_ranking.html",
        ctx(request, ranking=ranking),
    )


@router.post("/ranking/recalculate")
def media_ranking_recalculate(
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    calculate_influence_scores(db)
    return RedirectResponse("/admin/media/ranking", status_code=303)




@router.post("/{outlet_id}/website/analyze")
def media_website_analyze_action(
    outlet_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    analyze_and_store_website(db, outlet_id)
    return RedirectResponse(f"/admin/media/{outlet_id}", status_code=303)


@router.get("/{outlet_id}", response_class=HTMLResponse)
def media_detail_page(
    outlet_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    outlet = (
        db.query(MediaOutlet)
        .options(
            joinedload(MediaOutlet.social_accounts),
            joinedload(MediaOutlet.contacts),
        )
        .filter(MediaOutlet.id == outlet_id)
        .first()
    )
    if not outlet:
        return RedirectResponse("/admin/media", status_code=303)

    metrics = (
        db.query(MediaMetricsSnapshot)
        .filter(MediaMetricsSnapshot.media_outlet_id == outlet_id)
        .order_by(MediaMetricsSnapshot.collected_at.desc())
        .limit(30)
        .all()
    )
    scores = list(outlet.influence_scores)
    scores.sort(key=lambda s: s.calculated_at, reverse=True)
    website_snapshots = (
        db.query(MediaWebsiteSnapshot)
        .filter(MediaWebsiteSnapshot.media_outlet_id == outlet_id)
        .order_by(MediaWebsiteSnapshot.checked_at.desc())
        .limit(10)
        .all()
    )
    latest_website_snapshot = website_snapshots[0] if website_snapshots else None

    return templates.TemplateResponse(
        request,
        "admin/media_detail.html",
        ctx(
            request,
            outlet=outlet,
            metrics=metrics,
            scores=scores[:10],
            website_snapshots=website_snapshots,
            latest_website_snapshot=latest_website_snapshot,
        ),
    )


@router.post("/{outlet_id}/metrics")
def media_metrics_action(
    outlet_id: int,
    platform: str = Form(...),
    followers_count: int = Form(0),
    posts_count: int = Form(0),
    likes_count: int = Form(0),
    comments_count: int = Form(0),
    shares_count: int = Form(0),
    views_count: int = Form(0),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    save_manual_metrics(
        db=db,
        outlet_id=outlet_id,
        platform=platform,
        followers_count=followers_count,
        posts_count=posts_count,
        likes_count=likes_count,
        comments_count=comments_count,
        shares_count=shares_count,
        views_count=views_count,
    )
    calculate_influence_scores(db)
    return RedirectResponse(f"/admin/media/{outlet_id}", status_code=303)
