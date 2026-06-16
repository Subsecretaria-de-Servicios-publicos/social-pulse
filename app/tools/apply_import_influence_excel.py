from pathlib import Path

router_path = Path("app/routers/admin_media_measurements.py")
text = router_path.read_text(encoding="utf-8")

# Imports necesarios.
text = text.replace(
    "from fastapi import APIRouter, Depends, Form, Query, Request",
    "from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile",
)
if "import os" not in text.splitlines()[:10]:
    text = "import os\nimport tempfile\n" + text
elif "import tempfile" not in text.splitlines()[:15]:
    text = text.replace("import os\n", "import os\nimport tempfile\n")

if "media_influence_excel_import_service" not in text:
    marker = "from app.services.media_measurement_pdf_service import build_measurement_ranking_pdf, build_report_filename\n"
    insert = marker + "from app.services.media_influence_excel_import_service import import_influence_workbook\n"
    text = text.replace(marker, insert)

routes = r'''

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
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await excel_file.read())
        tmp_path = tmp.name

    try:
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
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    return RedirectResponse(f"/admin/media/measurements/{result.run_id}/ranking", status_code=303)
'''

if '@router.get("/import-influence"' not in text:
    marker = "\n\n@router.get(\"/{run_id}\", response_class=HTMLResponse)\n"
    if marker not in text:
        raise SystemExit("No se encontró el punto de inserción antes de /{run_id}.")
    text = text.replace(marker, routes + marker)

router_path.write_text(text, encoding="utf-8")

# Agregar botón en índice de mediciones.
template_path = Path("app/templates/admin/media_measurements_index.html")
tpl = template_path.read_text(encoding="utf-8")
button = '      <a class="btn secondary" href="/admin/media/measurements/import-influence">Importar Excel de influencia</a>\n'
if "import-influence" not in tpl:
    target = '      <a class="btn" href="/admin/media/measurements/new">Nueva medición</a>\n'
    if target in tpl:
        tpl = tpl.replace(target, target + button)
    else:
        target = '<a class="btn secondary" href="/admin/media">Volver a medios</a>'
        tpl = tpl.replace(target, button + '    ' + target)
    template_path.write_text(tpl, encoding="utf-8")

print("OK - Importador de Excel de influencia aplicado.")
