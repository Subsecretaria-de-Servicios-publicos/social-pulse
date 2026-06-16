import os
import tempfile
from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session
from starlette.templating import Jinja2Templates

from app.config import settings
from app.db import get_db
from app.deps import require_current_user, require_roles
from app.services.media_measurement_pdf_service import build_measurement_ranking_pdf, build_report_filename
from app.services.media_influence_excel_import_service import import_influence_workbook
from app.services.media_measurement_service import (
    IMPACT_LEVELS,
    PLATFORMS,
    SENTIMENTS,
    create_entry_post,
    create_measurement_run,
    delete_measurement_run,
    delete_entry_post,
    finalize_measurement_run,
    get_entry_for_posts,
    get_measurement_progress,
    get_measurement_ranking,
    get_measurement_run,
    list_entry_posts,
    list_localities,
    list_measurement_entries,
    list_measurement_runs,
    parse_iso_date,
    recalculate_measurement_scores,
    update_entries_from_form,
)

router = APIRouter(
    prefix="/admin/media/measurements",
    tags=["admin-media-measurements"],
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
def measurements_index(
    request: Request,
    page: int = Query(1, ge=1),
    db: Session = Depends(get_db),
):
    listing = list_measurement_runs(db, page=page, per_page=20)
    return templates.TemplateResponse(
        request,
        "admin/media_measurements_index.html",
        ctx(request, listing=listing),
    )


@router.get("/new", response_class=HTMLResponse)
def measurement_new_page(
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    return templates.TemplateResponse(
        request,
        "admin/media_measurement_new.html",
        ctx(request, platforms=PLATFORMS, localities=list_localities(db), error=None),
    )


@router.post("/new")
async def measurement_new_action(
    request: Request,
    name: str = Form(...),
    period_start: str = Form(...),
    period_end: str = Form(...),
    locality_filter: str = Form(""),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    form = await request.form()
    platforms = [str(p) for p in form.getlist("platforms")]
    try:
        result = create_measurement_run(
            db,
            name=name,
            period_start=parse_iso_date(period_start, "Fecha desde"),
            period_end=parse_iso_date(period_end, "Fecha hasta"),
            locality_filter=locality_filter,
            platforms=platforms,
            created_by_user_id=getattr(user, "id", None),
        )
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "admin/media_measurement_new.html",
            ctx(
                request,
                platforms=PLATFORMS,
                localities=list_localities(db),
                error=str(exc),
                old={
                    "name": name,
                    "period_start": period_start,
                    "period_end": period_end,
                    "locality_filter": locality_filter,
                    "platforms": platforms,
                },
            ),
            status_code=400,
        )

    return RedirectResponse(f"/admin/media/measurements/{result.run.id}", status_code=303)


@router.get("/import-influence", response_class=HTMLResponse)
def measurement_import_influence_page(
    request: Request,
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    return templates.TemplateResponse(
        request,
        "admin/media_measurement_import_influence.html",
        ctx(request, error=None, old=None),
    )


@router.post("/import-influence", response_class=HTMLResponse)
async def measurement_import_influence_action(
    request: Request,
    name: str = Form(...),
    period_start: str = Form(...),
    period_end: str = Form(...),
    excel_file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    filename = excel_file.filename or ""
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        return templates.TemplateResponse(
            request,
            "admin/media_measurement_import_influence.html",
            ctx(
                request,
                error="El archivo debe ser .xlsx o .xlsm.",
                old={"name": name, "period_start": period_start, "period_end": period_end},
            ),
            status_code=400,
        )

    suffix = os.path.splitext(filename)[1] or ".xlsx"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(await excel_file.read())
            tmp_path = tmp.name

        result = import_influence_workbook(
            db,
            tmp_path,
            name=name,
            period_start=parse_iso_date(period_start, "Fecha desde"),
            period_end=parse_iso_date(period_end, "Fecha hasta"),
            created_by_user_id=getattr(user, "id", None),
        )
    except Exception as exc:
        return templates.TemplateResponse(
            request,
            "admin/media_measurement_import_influence.html",
            ctx(
                request,
                error=str(exc),
                old={"name": name, "period_start": period_start, "period_end": period_end},
            ),
            status_code=400,
        )
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    return RedirectResponse(f"/admin/media/measurements/{result.run_id}/ranking", status_code=303)


@router.get("/{run_id}", response_class=HTMLResponse)
def measurement_detail_page(
    run_id: int,
    request: Request,
    q: str = Query(""),
    platform: str = Query(""),
    completed: str = Query(""),
    db: Session = Depends(get_db),
):
    run = get_measurement_run(db, run_id)
    if not run:
        return RedirectResponse("/admin/media/measurements", status_code=303)
    entries = list_measurement_entries(db, run_id, q=q, platform=platform, completed=completed)
    progress = get_measurement_progress(db, run_id)
    return templates.TemplateResponse(
        request,
        "admin/media_measurement_detail.html",
        ctx(
            request,
            run=run,
            entries=entries,
            progress=progress,
            platforms=PLATFORMS,
            q=q,
            platform=platform,
            completed=completed,
            error=None,
        ),
    )


@router.post("/{run_id}/entries")
async def measurement_save_entries(
    run_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    form = await request.form()
    try:
        update_entries_from_form(db, run_id, form)
    except Exception as exc:
        run = get_measurement_run(db, run_id)
        entries = list_measurement_entries(db, run_id)
        progress = get_measurement_progress(db, run_id)
        return templates.TemplateResponse(
            request,
            "admin/media_measurement_detail.html",
            ctx(
                request,
                run=run,
                entries=entries,
                progress=progress,
                platforms=PLATFORMS,
                q="",
                platform="",
                completed="",
                error=str(exc),
            ),
            status_code=400,
        )

    action = str(form.get("action") or "save")
    if action == "save_ranking":
        return RedirectResponse(f"/admin/media/measurements/{run_id}/ranking", status_code=303)
    return RedirectResponse(f"/admin/media/measurements/{run_id}", status_code=303)


@router.post("/{run_id}/recalculate")
def measurement_recalculate(
    run_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    recalculate_measurement_scores(db, run_id)
    return RedirectResponse(f"/admin/media/measurements/{run_id}/ranking", status_code=303)


@router.post("/{run_id}/finalize")
def measurement_finalize(
    run_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    finalize_measurement_run(db, run_id)
    return RedirectResponse(f"/admin/media/measurements/{run_id}/ranking", status_code=303)


@router.get("/{run_id}/ranking", response_class=HTMLResponse)
def measurement_ranking_page(
    run_id: int,
    request: Request,
    show: str = Query("with_data"),
    db: Session = Depends(get_db),
):
    run = get_measurement_run(db, run_id)
    if not run:
        return RedirectResponse("/admin/media/measurements", status_code=303)
    ranking = get_measurement_ranking(db, run_id, show=show)
    progress = get_measurement_progress(db, run_id)
    return templates.TemplateResponse(
        request,
        "admin/media_measurement_ranking.html",
        ctx(request, run=run, ranking=ranking, progress=progress, show=show),
    )


@router.get("/{run_id}/report.pdf")
def measurement_ranking_pdf(
    run_id: int,
    show: str = Query("with_data"),
    db: Session = Depends(get_db),
):
    run = get_measurement_run(db, run_id)
    if not run:
        return RedirectResponse("/admin/media/measurements", status_code=303)
    ranking = get_measurement_ranking(db, run_id, show=show)
    progress = get_measurement_progress(db, run_id)
    pdf_bytes = build_measurement_ranking_pdf(run, ranking, progress)
    filename = build_report_filename(run)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{run_id}/entries/{entry_id}/posts", response_class=HTMLResponse)
def measurement_entry_posts_page(
    run_id: int,
    entry_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    entry = get_entry_for_posts(db, run_id, entry_id)
    if not entry:
        return RedirectResponse(f"/admin/media/measurements/{run_id}", status_code=303)
    posts = list_entry_posts(db, entry_id)
    return templates.TemplateResponse(
        request,
        "admin/media_measurement_posts.html",
        ctx(
            request,
            run=entry.measurement_run,
            entry=entry,
            posts=posts,
            sentiments=SENTIMENTS,
            impact_levels=IMPACT_LEVELS,
            error=None,
        ),
    )


@router.post("/{run_id}/entries/{entry_id}/posts")
async def measurement_entry_posts_create(
    run_id: int,
    entry_id: int,
    request: Request,
    post_url: str = Form(...),
    post_title: str = Form(""),
    post_date: str = Form(""),
    topic: str = Form(""),
    sentiment: str = Form(""),
    impact_level: str = Form(""),
    reactions_count: str = Form("0"),
    comments_count: str = Form("0"),
    shares_count: str = Form("0"),
    views_count: str = Form("0"),
    notes: str = Form(""),
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    entry = get_entry_for_posts(db, run_id, entry_id)
    if not entry:
        return RedirectResponse(f"/admin/media/measurements/{run_id}", status_code=303)
    try:
        create_entry_post(
            db,
            entry=entry,
            post_url=post_url,
            post_title=post_title,
            post_date=post_date,
            topic=topic,
            sentiment=sentiment,
            impact_level=impact_level,
            reactions_count=reactions_count,
            comments_count=comments_count,
            shares_count=shares_count,
            views_count=views_count,
            notes=notes,
        )
    except Exception as exc:
        posts = list_entry_posts(db, entry_id)
        return templates.TemplateResponse(
            request,
            "admin/media_measurement_posts.html",
            ctx(
                request,
                run=entry.measurement_run,
                entry=entry,
                posts=posts,
                sentiments=SENTIMENTS,
                impact_levels=IMPACT_LEVELS,
                error=str(exc),
                old={
                    "post_url": post_url,
                    "post_title": post_title,
                    "post_date": post_date,
                    "topic": topic,
                    "sentiment": sentiment,
                    "impact_level": impact_level,
                    "reactions_count": reactions_count,
                    "comments_count": comments_count,
                    "shares_count": shares_count,
                    "views_count": views_count,
                    "notes": notes,
                },
            ),
            status_code=400,
        )
    return RedirectResponse(f"/admin/media/measurements/{run_id}/entries/{entry_id}/posts", status_code=303)


@router.post("/{run_id}/entries/{entry_id}/posts/{post_id}/delete")
def measurement_entry_posts_delete(
    run_id: int,
    entry_id: int,
    post_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        delete_entry_post(db, run_id=run_id, entry_id=entry_id, post_id=post_id)
    except Exception:
        pass
    return RedirectResponse(f"/admin/media/measurements/{run_id}/entries/{entry_id}/posts", status_code=303)

@router.post("/{run_id}/delete")
def measurement_delete_action(
    run_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN")),
):
    delete_measurement_run(db, run_id)
    return RedirectResponse("/admin/media/measurements", status_code=303)


@router.get("/{run_id}/delete")
def measurement_delete_get_fallback(
    run_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN")),
):
    delete_measurement_run(db, run_id)
    return RedirectResponse("/admin/media/measurements", status_code=303)

