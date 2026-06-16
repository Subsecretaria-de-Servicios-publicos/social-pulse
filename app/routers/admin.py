import math
from datetime import datetime, time
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload
from starlette.templating import Jinja2Templates

from app.config import settings
from app.db import get_db
from app.deps import require_current_user, require_roles

from app.models.analysis_result import CommentAnalysis
from app.models.global_report import GlobalReport
from app.models.manual_analysis import BatchReport
from app.models.report import PostReport
from app.models.social_comment import SocialComment
from app.models.social_post import SocialPost

from app.services.analysis_service import analyze_post_comments, build_report
from app.services.global_report_service import (
    build_all_posts_global_report,
    get_global_report,
)
from app.services.import_service import import_comments_from_json_text
from app.services.manual_analysis_service import (
    add_manual_post_to_batch,
    build_global_batch_report,
    create_batch,
    delete_batch,
    get_batch,
    get_batch_posts,
    get_batch_reports,
    list_batches,
    process_batch,
    update_batch,
)
from app.services.pdf_report_service import (
    build_global_report_pdf,
    build_post_report_pdf,
)
from app.services.political_dashboard_service import get_political_dashboard_data
from app.services.post_service import create_post, get_post


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_current_user)])
templates = Jinja2Templates(directory="app/templates")


def ctx(request: Request, **kwargs):
    base = {
        "request": request,
        "admin_title": settings.admin_title,
        "current_user": getattr(request.state, "current_user", None),
    }
    base.update(kwargs)
    return base


# ============================================================
# Dashboard político
# ============================================================

@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
def dashboard_page(
    request: Request,
    db: Session = Depends(get_db),
):
    dashboard = get_political_dashboard_data(db)

    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        ctx(
            request,
            dashboard=dashboard,
        ),
    )


# ============================================================
# Publicaciones analizadas + filtros + paginación
# ============================================================

@router.get("/posts", response_class=HTMLResponse)
def posts_page(
    request: Request,
    page: int = Query(1, ge=1),
    reports_page: int = Query(1, ge=1),

    platform: str = Query(""),
    analysis_status: str = Query(""),
    q: str = Query(""),
    date_from: str = Query(""),
    date_to: str = Query(""),

    report_q: str = Query(""),
    report_date_from: str = Query(""),
    report_date_to: str = Query(""),

    db: Session = Depends(get_db),
):
    per_page = 10
    reports_per_page = 10

    posts_query = db.query(SocialPost)

    platform_clean = (platform or "").strip().lower()
    analysis_status_clean = (analysis_status or "").strip().lower()
    q_clean = (q or "").strip()
    date_from_clean = (date_from or "").strip()
    date_to_clean = (date_to or "").strip()

    if platform_clean:
        posts_query = posts_query.filter(SocialPost.platform == platform_clean)

    if analysis_status_clean:
        posts_query = posts_query.filter(
            SocialPost.analysis_status == analysis_status_clean
        )

    if q_clean:
        like_q = f"%{q_clean}%"
        posts_query = posts_query.filter(
            or_(
                SocialPost.url.ilike(like_q),
                SocialPost.author_name.ilike(like_q),
                SocialPost.post_text.ilike(like_q),
            )
        )

    if date_from_clean:
        try:
            start_dt = datetime.combine(
                datetime.strptime(date_from_clean, "%Y-%m-%d").date(),
                time.min,
            )
            posts_query = posts_query.filter(SocialPost.created_at >= start_dt)
        except ValueError:
            pass

    if date_to_clean:
        try:
            end_dt = datetime.combine(
                datetime.strptime(date_to_clean, "%Y-%m-%d").date(),
                time.max,
            )
            posts_query = posts_query.filter(SocialPost.created_at <= end_dt)
        except ValueError:
            pass

    total_posts = posts_query.count()
    posts_pages = max(math.ceil(total_posts / per_page), 1)
    page = min(page, posts_pages)

    posts = (
        posts_query
        .order_by(SocialPost.id.desc())
        .offset((page - 1) * per_page)
        .limit(per_page)
        .all()
    )

    report_q_clean = (report_q or "").strip()
    report_date_from_clean = (report_date_from or "").strip()
    report_date_to_clean = (report_date_to or "").strip()

    global_reports_query = db.query(GlobalReport)
    batch_reports_query = db.query(BatchReport)

    if report_q_clean:
        like_report_q = f"%{report_q_clean}%"
        global_reports_query = global_reports_query.filter(
            GlobalReport.title.ilike(like_report_q)
        )
        batch_reports_query = batch_reports_query.filter(
            BatchReport.title.ilike(like_report_q)
        )

    if report_date_from_clean:
        try:
            report_start_dt = datetime.combine(
                datetime.strptime(report_date_from_clean, "%Y-%m-%d").date(),
                time.min,
            )
            global_reports_query = global_reports_query.filter(
                GlobalReport.created_at >= report_start_dt
            )
            batch_reports_query = batch_reports_query.filter(
                BatchReport.created_at >= report_start_dt
            )
        except ValueError:
            pass

    if report_date_to_clean:
        try:
            report_end_dt = datetime.combine(
                datetime.strptime(report_date_to_clean, "%Y-%m-%d").date(),
                time.max,
            )
            global_reports_query = global_reports_query.filter(
                GlobalReport.created_at <= report_end_dt
            )
            batch_reports_query = batch_reports_query.filter(
                BatchReport.created_at <= report_end_dt
            )
        except ValueError:
            pass

    global_report_rows = [
        SimpleNamespace(
            id=item.id,
            title=item.title,
            created_at=item.created_at,
            report_type="global",
            type_label="General",
            batch_id=None,
        )
        for item in global_reports_query.all()
    ]

    batch_report_rows = [
        SimpleNamespace(
            id=item.id,
            title=item.title,
            created_at=item.created_at,
            report_type="batch",
            type_label="Lista",
            batch_id=item.batch_id,
        )
        for item in batch_reports_query.all()
    ]

    all_global_reports = sorted(
        global_report_rows + batch_report_rows,
        key=lambda item: (item.created_at or datetime.min, item.id),
        reverse=True,
    )

    total_global_reports = len(all_global_reports)
    global_reports_pages = max(
        math.ceil(total_global_reports / reports_per_page),
        1,
    )
    reports_page = min(reports_page, global_reports_pages)

    start_index = (reports_page - 1) * reports_per_page
    end_index = start_index + reports_per_page
    global_reports = all_global_reports[start_index:end_index]

    posts_query_string = (
        f"platform={platform_clean}"
        f"&analysis_status={analysis_status_clean}"
        f"&q={q_clean}"
        f"&date_from={date_from_clean}"
        f"&date_to={date_to_clean}"
        f"&report_q={report_q_clean}"
        f"&report_date_from={report_date_from_clean}"
        f"&report_date_to={report_date_to_clean}"
    )

    return templates.TemplateResponse(
        request,
        "admin/posts.html",
        ctx(
            request,
            posts=posts,
            global_reports=global_reports,
            page=page,
            posts_pages=posts_pages,
            reports_page=reports_page,
            global_reports_pages=global_reports_pages,
            total_posts=total_posts,
            total_global_reports=total_global_reports,

            platform=platform_clean,
            analysis_status=analysis_status_clean,
            q=q_clean,
            date_from=date_from_clean,
            date_to=date_to_clean,

            report_q=report_q_clean,
            report_date_from=report_date_from_clean,
            report_date_to=report_date_to_clean,

            posts_query_string=posts_query_string,
        ),
    )


@router.post("/posts")
def create_post_action(
    url: str = Form(...),
    post_text: str | None = Form(None),
    author_name: str | None = Form(None),
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    post = create_post(
        db,
        url=url,
        post_text=post_text,
        author_name=author_name,
    )

    return RedirectResponse(
        url=f"/admin/posts/{post.id}",
        status_code=303,
    )


@router.get("/posts/{post_id}", response_class=HTMLResponse)
def post_detail_page(
    post_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    post = get_post(db, post_id)

    if not post:
        raise HTTPException(status_code=404, detail="Publicación no encontrada.")

    comments = db.scalars(
        select(SocialComment)
        .options(
            joinedload(SocialComment.user),
            joinedload(SocialComment.analysis),
        )
        .where(SocialComment.post_id == post_id)
        .order_by(SocialComment.created_at.desc())
    ).all()

    reports = db.scalars(
        select(PostReport)
        .where(PostReport.post_id == post_id)
        .order_by(PostReport.created_at.desc())
    ).all()

    sentiment_counts = {
        "positive": 0,
        "negative": 0,
        "neutral": 0,
        "pending": 0,
    }

    for comment in comments:
        if comment.analysis:
            sentiment = comment.analysis.sentiment or "neutral"
            sentiment_counts[sentiment] = sentiment_counts.get(sentiment, 0) + 1
        else:
            sentiment_counts["pending"] += 1

    return templates.TemplateResponse(
        request,
        "admin/post_detail.html",
        ctx(
            request,
            post=post,
            comments=comments,
            reports=reports,
            sentiment_counts=sentiment_counts,
        ),
    )


@router.get("/posts/{post_id}/edit", response_class=HTMLResponse)
def post_edit_page(
    post_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    post = db.get(SocialPost, post_id)

    if not post:
        raise HTTPException(status_code=404, detail="Publicación no encontrada.")

    return templates.TemplateResponse(
        request,
        "admin/post_edit.html",
        ctx(
            request,
            post=post,
        ),
    )


@router.post("/posts/{post_id}/edit")
def post_update_action(
    post_id: int,
    platform: str = Form(...),
    url: str = Form(...),
    author_name: str = Form(""),
    post_text: str = Form(""),
    like_count: int = Form(0),
    love_count: int = Form(0),
    care_count: int = Form(0),
    haha_count: int = Form(0),
    wow_count: int = Form(0),
    sad_count: int = Form(0),
    angry_count: int = Form(0),
    dislike_count: int = Form(0),
    share_count: int = Form(0),
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    post = db.get(SocialPost, post_id)

    if not post:
        raise HTTPException(status_code=404, detail="Publicación no encontrada.")

    post.platform = (platform or "").strip().lower()
    post.url = (url or "").strip()
    post.author_name = (author_name or "").strip() or None
    post.post_text = (post_text or "").strip() or None

    raw = post.raw_data or {}

    reaction_summary = {
        "like": int(like_count or 0),
        "love": int(love_count or 0),
        "care": int(care_count or 0),
        "haha": int(haha_count or 0),
        "wow": int(wow_count or 0),
        "sad": int(sad_count or 0),
        "angry": int(angry_count or 0),
        "dislike": int(dislike_count or 0),
        "share": int(share_count or 0),
    }

    reaction_summary["total"] = sum(reaction_summary.values())

    raw["reaction_summary"] = reaction_summary

    post.raw_data = raw
    post.analysis_status = "pending"

    db.commit()

    return RedirectResponse(
        url=f"/admin/posts/{post.id}",
        status_code=303,
    )


@router.post("/posts/{post_id}/import-comments")
def import_comments_action(
    post_id: int,
    json_text: str = Form(...),
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    import_comments_from_json_text(db, post_id, json_text)

    return RedirectResponse(
        url=f"/admin/posts/{post_id}",
        status_code=303,
    )


@router.post("/posts/{post_id}/analyze")
def analyze_action(
    post_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    analyze_post_comments(db, post_id)

    return RedirectResponse(
        url=f"/admin/posts/{post_id}",
        status_code=303,
    )


@router.post("/posts/{post_id}/build-report")
def report_action(
    post_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    report = build_report(db, post_id)

    return RedirectResponse(
        url=f"/admin/reports/{report.id}",
        status_code=303,
    )


# ============================================================
# Informes por publicación
# ============================================================

@router.get("/reports/{report_id}", response_class=HTMLResponse)
def report_detail_page(
    report_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    report = db.get(PostReport, report_id)

    if not report:
        raise HTTPException(status_code=404, detail="Informe no encontrado.")

    post = db.get(SocialPost, report.post_id)

    return templates.TemplateResponse(
        request,
        "admin/report_detail.html",
        ctx(
            request,
            report=report,
            post=post,
        ),
    )


@router.get("/reports/{report_id}/pdf")
def report_pdf_action(
    report_id: int,
    db: Session = Depends(get_db),
):
    report = db.get(PostReport, report_id)

    if not report:
        raise HTTPException(status_code=404, detail="Informe no encontrado.")

    pdf_bytes = build_post_report_pdf(report)
    filename = f"informe_analisis_politico_{report.id}.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.post("/reports/{report_id}/delete")
def post_report_delete_action(
    report_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    report = db.get(PostReport, report_id)

    if not report:
        raise HTTPException(status_code=404, detail="Informe no encontrado.")

    post_id = report.post_id

    db.delete(report)
    db.commit()

    return RedirectResponse(
        url=f"/admin/posts/{post_id}",
        status_code=303,
    )


# ============================================================
# Informe global de todas las publicaciones
# ============================================================

@router.post("/posts/global-report")
def posts_global_report_action(
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    report = build_all_posts_global_report(db)

    return RedirectResponse(
        url=f"/admin/global-reports/{report.id}",
        status_code=303,
    )


@router.get("/global-reports/{report_id}", response_class=HTMLResponse)
def global_report_detail_page(
    report_id: int,
    request: Request,
    db: Session = Depends(get_db),
    report_type_query: str | None = Query(None, alias="type"),
):
    report_type = "batch" if report_type_query == "batch" else "global"

    if report_type == "batch":
        report = db.get(BatchReport, report_id)
    else:
        report = get_global_report(db, report_id)

    if not report and report_type != "batch":
        report = db.get(BatchReport, report_id)
        report_type = "batch"
    elif not report and report_type == "batch":
        report = get_global_report(db, report_id)
        report_type = "global"

    if not report:
        raise HTTPException(status_code=404, detail="Informe global no encontrado.")

    return templates.TemplateResponse(
        request,
        "admin/global_report_detail.html",
        ctx(
            request,
            report=report,
            report_type=report_type,
        ),
    )


@router.get("/global-reports/{report_id}/pdf")
def global_report_pdf_action(
    report_id: int,
    db: Session = Depends(get_db),
    report_type_query: str | None = Query(None, alias="type"),
):
    report_type = "batch" if report_type_query == "batch" else "global"

    if report_type == "batch":
        report = db.get(BatchReport, report_id)
    else:
        report = db.get(GlobalReport, report_id)

    if not report and report_type != "batch":
        report = db.get(BatchReport, report_id)
        report_type = "batch"
    elif not report and report_type == "batch":
        report = db.get(GlobalReport, report_id)
        report_type = "global"

    if not report:
        raise HTTPException(status_code=404, detail="Informe global no encontrado.")

    pdf_bytes = build_global_report_pdf(report)
    filename_prefix = "informe_lista_social_pulse" if report_type == "batch" else "informe_global_social_pulse"
    filename = f"{filename_prefix}_{report.id}.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.post("/global-reports/{report_id}/delete")
def global_report_delete_action(
    report_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
    report_type_query: str | None = Query(None, alias="type"),
):
    report_type = "batch" if report_type_query == "batch" else "global"

    if report_type == "batch":
        report = db.get(BatchReport, report_id)
    else:
        report = db.get(GlobalReport, report_id)

    if not report:
        raise HTTPException(status_code=404, detail="Informe global no encontrado.")

    db.delete(report)
    db.commit()

    return RedirectResponse(
        url="/admin/posts",
        status_code=303,
    )


# ============================================================
# Análisis manual / listas
# ============================================================

@router.get("/manual-analysis", response_class=HTMLResponse)
def manual_analysis_page(
    request: Request,
    db: Session = Depends(get_db),
):
    batches = list_batches(db)

    return templates.TemplateResponse(
        request,
        "admin/manual_analysis.html",
        ctx(
            request,
            batches=batches,
        ),
    )


@router.post("/manual-analysis")
def manual_analysis_create_action(
    title: str = Form(...),
    description: str = Form(""),
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        batch = create_batch(
            db=db,
            title=title,
            description=description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(
        url=f"/admin/manual-analysis/{batch.id}",
        status_code=303,
    )


@router.get("/manual-analysis/{batch_id}", response_class=HTMLResponse)
def manual_analysis_detail_page(
    batch_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    batch = get_batch(db, batch_id)

    if not batch:
        raise HTTPException(status_code=404, detail="Lista no encontrada.")

    posts = get_batch_posts(db, batch_id)
    reports = get_batch_reports(db, batch_id)

    return templates.TemplateResponse(
        request,
        "admin/manual_analysis_detail.html",
        ctx(
            request,
            batch=batch,
            posts=posts,
            reports=reports,
        ),
    )


@router.post("/manual-analysis/{batch_id}/add-post")
def manual_analysis_add_post_action(
    batch_id: int,
    platform: str = Form(...),
    url: str = Form(...),
    publication_title: str = Form(...),
    comments_text: str = Form(""),
    like_count: int = Form(0),
    love_count: int = Form(0),
    care_count: int = Form(0),
    haha_count: int = Form(0),
    wow_count: int = Form(0),
    sad_count: int = Form(0),
    angry_count: int = Form(0),
    dislike_count: int = Form(0),
    share_count: int = Form(0),
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        add_manual_post_to_batch(
            db=db,
            batch_id=batch_id,
            platform=platform,
            url=url,
            publication_title=publication_title,
            comments_text=comments_text,
            like_count=like_count,
            love_count=love_count,
            care_count=care_count,
            haha_count=haha_count,
            wow_count=wow_count,
            sad_count=sad_count,
            angry_count=angry_count,
            dislike_count=dislike_count,
            share_count=share_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(
        url=f"/admin/manual-analysis/{batch_id}",
        status_code=303,
    )


@router.post("/manual-analysis/{batch_id}/process")
def manual_analysis_process_action(
    batch_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        process_batch(db, batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(
        url=f"/admin/manual-analysis/{batch_id}",
        status_code=303,
    )


@router.post("/manual-analysis/{batch_id}/build-report")
def manual_analysis_report_action(
    batch_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        report = build_global_batch_report(db, batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(
        url=f"/admin/global-reports/{report.id}?type=batch",
        status_code=303,
    )


@router.get("/manual-analysis/{batch_id}/edit", response_class=HTMLResponse)
def manual_analysis_edit_page(
    batch_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    batch = get_batch(db, batch_id)

    if not batch:
        raise HTTPException(status_code=404, detail="Lista no encontrada.")

    return templates.TemplateResponse(
        request,
        "admin/manual_analysis_edit.html",
        ctx(
            request,
            batch=batch,
        ),
    )


@router.post("/manual-analysis/{batch_id}/edit")
def manual_analysis_update_action(
    batch_id: int,
    title: str = Form(...),
    description: str = Form(""),
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        update_batch(
            db=db,
            batch_id=batch_id,
            title=title,
            description=description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return RedirectResponse(
        url="/admin/manual-analysis",
        status_code=303,
    )


@router.post("/manual-analysis/{batch_id}/delete")
def manual_analysis_delete_action(
    batch_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_roles("ADMIN", "ANALISTA")),
):
    try:
        delete_batch(db, batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    return RedirectResponse(
        url="/admin/manual-analysis",
        status_code=303,
    )