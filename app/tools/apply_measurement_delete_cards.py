from __future__ import annotations

import re
from pathlib import Path

ROOT = Path.cwd()
SERVICE = ROOT / "app" / "services" / "media_measurement_service.py"
ROUTER = ROOT / "app" / "routers" / "admin_media_measurements.py"
TEMPLATE_SRC = ROOT / "app" / "templates" / "admin" / "media_measurements_index.html"
PATCH_TEMPLATE = Path(__file__).resolve().parents[1] / "app" / "templates" / "admin" / "media_measurements_index.html"


def read(path: Path) -> str:
    if not path.exists():
        raise FileNotFoundError(f"No existe: {path}")
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def patch_service() -> None:
    text = read(SERVICE)
    if "def delete_measurement_run(" in text:
        print("OK - servicio: delete_measurement_run ya existe")
        return
    text = text.rstrip() + '''\n\n\ndef delete_measurement_run(db: Session, run_id: int) -> bool:\n    """Elimina una medición por período y sus datos asociados."""\n    run = db.get(MediaMeasurementRun, run_id)\n    if not run:\n        return False\n    db.delete(run)\n    db.commit()\n    return True\n'''
    write(SERVICE, text)
    print("OK - servicio: agregada función delete_measurement_run")


def patch_router_import(text: str) -> str:
    if "delete_measurement_run" in text:
        return text
    text_new = re.sub(
        r"(from app\.services\.media_measurement_service import \(\s*)",
        r"\1\n    delete_measurement_run,",
        text,
        count=1,
    )
    if text_new != text:
        return text_new
    return text.replace("create_measurement_run,", "create_measurement_run,\n    delete_measurement_run,", 1)


def patch_router() -> None:
    text = read(ROUTER)
    text = patch_router_import(text)

    if "def measurement_delete(" not in text:
        route = '''\n\n@router.post("/{run_id}/delete")\ndef measurement_delete(\n    run_id: int,\n    db: Session = Depends(get_db),\n    user=Depends(require_roles("ADMIN")),\n):\n    delete_measurement_run(db, run_id)\n    return RedirectResponse("/admin/media/measurements", status_code=303)\n'''
        # Debe ir antes de @router.get("/{run_id}") para no chocar con rutas dinámicas.
        marker = '\n\n@router.get("/{run_id}", response_class=HTMLResponse)'
        if marker in text:
            text = text.replace(marker, route + marker, 1)
        else:
            text = text.rstrip() + route + "\n"
        print("OK - router: agregada ruta POST /{run_id}/delete")
    else:
        print("OK - router: ruta delete ya existe")

    write(ROUTER, text)


def patch_template() -> None:
    template = read(PATCH_TEMPLATE)
    write(TEMPLATE_SRC, template)
    print("OK - template: media_measurements_index.html reemplazado por vista de tarjetas con Eliminar visible")


def main() -> None:
    patch_service()
    patch_router()
    patch_template()
    print("OK - ajuste aplicado")


if __name__ == "__main__":
    main()
