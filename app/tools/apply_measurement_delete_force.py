from __future__ import annotations

import re
from pathlib import Path

ROOT = Path.cwd()
SERVICE = ROOT / "app" / "services" / "media_measurement_service.py"
ROUTER = ROOT / "app" / "routers" / "admin_media_measurements.py"
TEMPLATE = ROOT / "app" / "templates" / "admin" / "media_measurements_index.html"


def read(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"No existe: {path}")
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def patch_service() -> None:
    text = read(SERVICE)
    if "def delete_measurement_run(" not in text:
        text = text.rstrip() + r'''


def delete_measurement_run(db: Session, run_id: int) -> bool:
    """Elimina una medición por período y sus datos asociados."""
    run = db.get(MediaMeasurementRun, run_id)
    if not run:
        return False
    db.delete(run)
    db.commit()
    return True
''' + "\n"
        write(SERVICE, text)
        print("OK - servicio: agregada función delete_measurement_run")
    else:
        print("OK - servicio: delete_measurement_run ya existe")


def patch_router() -> None:
    text = read(ROUTER)

    # Asegura import de función.
    if "delete_measurement_run" not in text.split("\n\n", 1)[0] and "delete_measurement_run," not in text:
        # Insertar dentro del import multilineal desde media_measurement_service, si existe.
        text_new = re.sub(
            r"(from app\.services\.media_measurement_service import \(\s*)",
            r"\1\n    delete_measurement_run,",
            text,
            count=1,
        )
        if text_new == text:
            # Fallback: agregar al lado de create_measurement_run si existe.
            text_new = text.replace("create_measurement_run,", "create_measurement_run,\n    delete_measurement_run,", 1)
        text = text_new

    if "@router.post(\"/{run_id}/delete\")" not in text and "def measurement_delete(" not in text:
        route = r'''

@router.post("/{run_id}/delete")
def measurement_delete(
    run_id: int,
    db: Session = Depends(get_db),
    user=Depends(require_roles("ADMIN")),
):
    delete_measurement_run(db, run_id)
    return RedirectResponse("/admin/media/measurements", status_code=303)
'''
        # Insertar antes de la ruta dinámica GET /{run_id} para evitar conflictos.
        marker_patterns = [
            '\n\n@router.get("/{run_id}", response_class=HTMLResponse)',
            '\n\n@router.get("/{run_id}")',
        ]
        inserted = False
        for marker in marker_patterns:
            if marker in text:
                text = text.replace(marker, route + marker, 1)
                inserted = True
                break
        if not inserted:
            text = text.rstrip() + route + "\n"
        print("OK - router: agregada ruta POST /{run_id}/delete")
    else:
        print("OK - router: ruta delete ya existe")

    write(ROUTER, text)


def delete_form_html() -> str:
    return r'''
                  <form method="post" action="/admin/media/measurements/{{ run.id }}/delete" class="inline-delete-form measurement-delete-form" onsubmit="return confirm('¿Eliminar esta medición? Se eliminarán también sus filas de carga y publicaciones destacadas. Esta acción no se puede deshacer.');">
                    <button type="submit" class="btn btn-sm btn-danger">Eliminar</button>
                  </form>'''


def patch_template() -> None:
    text = read(TEMPLATE)

    # Limpia botones anteriores incompletos o duplicados para evitar ensuciar la vista.
    text = re.sub(
        r'\s*<form[^>]+action="/admin/media/measurements/\{\{ run\.id \}\}/delete"[\s\S]*?</form>',
        '',
        text,
        flags=re.MULTILINE,
    )

    form = delete_form_html()

    # Inserta inmediatamente después del link Ranking, sea cual sea la clase del botón.
    pattern = r'(<a\s+[^>]*href="/admin/media/measurements/\{\{\s*run\.id\s*\}\}/ranking"[^>]*>\s*Ranking\s*</a>)'
    text_new, count = re.subn(pattern, r'\1\n' + form, text, count=1)

    if count == 0:
        # Fallback: buscar contenedor de acciones y agregar al final.
        pattern2 = r'(<div[^>]+class="[^"]*(?:table-actions|action-buttons)[^"]*"[^>]*>[\s\S]*?</div>)'
        def repl(match: re.Match) -> str:
            block = match.group(1)
            if "/delete" in block:
                return block
            return block.replace("</div>", form + "\n              </div>", 1)
        text_new, count = re.subn(pattern2, repl, text, count=1)

    if count == 0:
        raise RuntimeError("No pude ubicar el botón Ranking ni el contenedor de acciones en media_measurements_index.html")

    write(TEMPLATE, text_new)
    print("OK - template: botón Eliminar agregado junto a Cargar datos / Ranking")


def main() -> None:
    patch_service()
    patch_router()
    patch_template()
    print("OK - eliminación de mediciones aplicada de forma forzada")


if __name__ == "__main__":
    main()
