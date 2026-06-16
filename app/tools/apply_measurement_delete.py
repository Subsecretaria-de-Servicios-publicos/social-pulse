from __future__ import annotations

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


def patch_service() -> None:
    text = read(SERVICE)
    if "def delete_measurement_run(" in text:
        print("OK - delete_measurement_run ya existe en media_measurement_service.py")
        return

    addition = r'''


def delete_measurement_run(db: Session, run_id: int) -> bool:
    """Elimina una medición completa y sus datos asociados.

    La eliminación es física porque las mediciones son relevamientos operativos
    que pueden cargarse por error. Las entradas y publicaciones destacadas se
    eliminan por cascada ORM/DB.
    """
    run = db.get(MediaMeasurementRun, run_id)
    if not run:
        return False
    db.delete(run)
    db.commit()
    return True
'''
    write(SERVICE, text.rstrip() + addition + "\n")
    print("OK - agregada función delete_measurement_run")


def patch_router() -> None:
    text = read(ROUTER)

    if "delete_measurement_run," not in text:
        marker = "    create_measurement_run,\n"
        if marker in text:
            text = text.replace(marker, marker + "    delete_measurement_run,\n", 1)
        else:
            raise RuntimeError("No pude insertar delete_measurement_run en el import del router.")

    if "def measurement_delete(" not in text:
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
        marker = "\n\n@router.get(\"/{run_id}\", response_class=HTMLResponse)"
        if marker in text:
            text = text.replace(marker, route + marker, 1)
        else:
            raise RuntimeError("No pude insertar la ruta POST /{run_id}/delete en el router.")
    else:
        print("OK - ruta measurement_delete ya existe en admin_media_measurements.py")

    write(ROUTER, text)
    print("OK - router admin_media_measurements.py actualizado")


def patch_template() -> None:
    text = read(TEMPLATE)
    if "/delete" in text and "Eliminar" in text:
        print("OK - botón eliminar ya existe en media_measurements_index.html")
        return

    delete_form = r'''
                {% if current_user and current_user.can_operate %}
                  <form method="post" action="/admin/media/measurements/{{ run.id }}/delete" class="inline-delete-form" onsubmit="return confirm('¿Eliminar esta medición? Se eliminarán también sus filas de carga y publicaciones destacadas. Esta acción no se puede deshacer.');">
                    <button type="submit" class="btn btn-sm btn-danger">Eliminar</button>
                  </form>
                {% endif %}'''

    candidates = [
        '<a class="btn btn-sm btn-ghost" href="/admin/media/measurements/{{ run.id }}/ranking">Ranking</a>',
        '<a class="btn btn-sm btn-soft" href="/admin/media/measurements/{{ run.id }}/ranking">Ranking</a>',
        '<a class="btn btn-sm btn-secondary" href="/admin/media/measurements/{{ run.id }}/ranking">Ranking</a>',
    ]
    for candidate in candidates:
        if candidate in text:
            text = text.replace(candidate, candidate + "\n" + delete_form, 1)
            write(TEMPLATE, text)
            print("OK - agregado botón Eliminar en media_measurements_index.html")
            return

    # Fallback: insert before closing action-buttons div if possible
    marker = '</div>\n            </td>'
    idx = text.find(marker)
    if idx != -1:
        text = text[:idx] + delete_form + "\n              " + text[idx:]
        write(TEMPLATE, text)
        print("OK - agregado botón Eliminar por fallback en media_measurements_index.html")
        return

    raise RuntimeError("No pude ubicar la botonera de acciones en media_measurements_index.html.")


def main() -> None:
    patch_service()
    patch_router()
    patch_template()
    print("OK - ajuste eliminar mediciones aplicado")


if __name__ == "__main__":
    main()
