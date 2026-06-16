from __future__ import annotations

import re
from pathlib import Path

ROOT = Path.cwd()
SERVICE = ROOT / "app" / "services" / "media_measurement_service.py"
ROUTER = ROOT / "app" / "routers" / "admin_media_measurements.py"
TEMPLATE = ROOT / "app" / "templates" / "admin" / "media_measurements_index.html"


def read(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"No existe el archivo requerido: {path}")
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def ensure_service_delete() -> None:
    text = read(SERVICE)
    if "def delete_measurement_run(" in text:
        print("OK - servicio: delete_measurement_run ya existe")
        return

    addition = '''\n\n\ndef delete_measurement_run(db: Session, run_id: int) -> bool:\n    """Elimina una medición por período y sus datos asociados."""\n    run = db.get(MediaMeasurementRun, run_id)\n    if not run:\n        return False\n    db.delete(run)\n    db.commit()\n    return True\n'''
    write(SERVICE, text.rstrip() + addition)
    print("OK - servicio: agregada función delete_measurement_run")


def ensure_router_import(text: str) -> str:
    if "delete_measurement_run" in text:
        return text

    # Caso habitual: import multilínea con paréntesis.
    m = re.search(r"from app\.services\.media_measurement_service import \((.*?)\)", text, re.S)
    if m:
        body = m.group(1)
        replacement = "from app.services.media_measurement_service import (" + body
        if not body.endswith("\n"):
            replacement += "\n"
        replacement += "    delete_measurement_run,\n)"
        return text[:m.start()] + replacement + text[m.end():]

    # Caso import simple.
    marker = "from app.services.media_measurement_service import "
    if marker in text:
        return text.replace(marker, marker + "delete_measurement_run, ", 1)

    raise RuntimeError("No pude ubicar el import de media_measurement_service en admin_media_measurements.py")


def build_routes() -> str:
    return '''\n\n@router.post("/{run_id}/delete")\ndef measurement_delete(\n    run_id: int,\n    db: Session = Depends(get_db),\n    user=Depends(require_roles("ADMIN")),\n):\n    delete_measurement_run(db, run_id)\n    return RedirectResponse("/admin/media/measurements", status_code=303)\n\n\n@router.get("/{run_id}/delete")\ndef measurement_delete_get_fallback(\n    run_id: int,\n    db: Session = Depends(get_db),\n    user=Depends(require_roles("ADMIN")),\n):\n    # Fallback para templates anteriores que tenían Eliminar como enlace GET.\n    # El template nuevo usa POST, pero esta ruta evita el error 404.\n    delete_measurement_run(db, run_id)\n    return RedirectResponse("/admin/media/measurements", status_code=303)\n'''


def ensure_router_delete_routes() -> None:
    text = read(ROUTER)
    text = ensure_router_import(text)

    has_post = '@router.post("/{run_id}/delete")' in text or "@router.post('/{run_id}/delete')" in text
    has_get = '@router.get("/{run_id}/delete")' in text or "@router.get('/{run_id}/delete')" in text

    if not has_post and not has_get:
        routes = build_routes()
        # Insertar antes del detalle dinámico si existe.
        dynamic_markers = [
            '\n\n@router.get("/{run_id}", response_class=HTMLResponse)',
            "\n\n@router.get('/{run_id}', response_class=HTMLResponse)",
            '\n\n@router.get("/{run_id}")',
            "\n\n@router.get('/{run_id}')",
        ]
        for marker in dynamic_markers:
            if marker in text:
                text = text.replace(marker, routes + marker, 1)
                break
        else:
            text = text.rstrip() + routes + "\n"
        print("OK - router: agregadas rutas GET y POST /{run_id}/delete")

    elif has_post and not has_get:
        get_route = '''\n\n@router.get("/{run_id}/delete")\ndef measurement_delete_get_fallback(\n    run_id: int,\n    db: Session = Depends(get_db),\n    user=Depends(require_roles("ADMIN")),\n):\n    # Fallback para templates anteriores que tenían Eliminar como enlace GET.\n    delete_measurement_run(db, run_id)\n    return RedirectResponse("/admin/media/measurements", status_code=303)\n'''
        post_idx = text.find('@router.post("/{run_id}/delete")')
        next_route = text.find("\n\n@router.", post_idx + 1)
        if next_route != -1:
            text = text[:next_route] + get_route + text[next_route:]
        else:
            text = text.rstrip() + get_route + "\n"
        print("OK - router: agregada ruta GET fallback /{run_id}/delete")

    elif has_get and not has_post:
        post_route = '''\n\n@router.post("/{run_id}/delete")\ndef measurement_delete(\n    run_id: int,\n    db: Session = Depends(get_db),\n    user=Depends(require_roles("ADMIN")),\n):\n    delete_measurement_run(db, run_id)\n    return RedirectResponse("/admin/media/measurements", status_code=303)\n'''
        get_idx = text.find('@router.get("/{run_id}/delete")')
        text = text[:get_idx] + post_route + text[get_idx:]
        print("OK - router: agregada ruta POST /{run_id}/delete")
    else:
        print("OK - router: ya existen rutas GET y POST de eliminación")

    write(ROUTER, text)


def normalize_template_delete_buttons() -> None:
    if not TEMPLATE.exists():
        print("AVISO - no existe media_measurements_index.html; no se actualiza template")
        return
    text = read(TEMPLATE)

    # Reemplaza enlaces GET de eliminación por formulario POST.
    pattern = re.compile(
        r'<a([^>]*?)href=["\']\/admin\/media\/measurements\/\{\{\s*run\.id\s*\}\}\/delete["\']([^>]*)>\s*Eliminar\s*<\/a>',
        re.I | re.S,
    )
    post_form = (
        '<form method="post" action="/admin/media/measurements/{{ run.id }}/delete" '
        'class="inline-delete-form" '
        'onsubmit="return confirm(\'¿Eliminar esta medición? Se eliminarán sus filas de carga y publicaciones destacadas. Esta acción no se puede deshacer.\');">\n'
        '              <button type="submit" class="btn btn-sm danger btn-danger">Eliminar</button>\n'
        '            </form>'
    )
    text2, count = pattern.subn(post_form, text)
    if count:
        text = text2
        print(f"OK - template: reemplazados {count} enlaces GET por formularios POST")

    # Si no hay botón eliminar, insertarlo después del enlace Ranking.
    if "/delete" not in text and "Ranking" in text:
        ranking_pattern = re.compile(
            r'(<a[^>]+href=["\']\/admin\/media\/measurements\/\{\{\s*run\.id\s*\}\}\/ranking["\'][^>]*>\s*Ranking\s*<\/a>)',
            re.I | re.S,
        )
        text2, count = ranking_pattern.subn(r"\1\n            " + post_form, text, count=1)
        if count:
            text = text2
            print("OK - template: insertado botón Eliminar junto a Ranking")
        else:
            print("AVISO - template: no pude ubicar enlace Ranking para insertar Eliminar")

    write(TEMPLATE, text)


def main() -> None:
    ensure_service_delete()
    ensure_router_delete_routes()
    normalize_template_delete_buttons()
    print("OK - fix eliminación de mediciones aplicado")


if __name__ == "__main__":
    main()
