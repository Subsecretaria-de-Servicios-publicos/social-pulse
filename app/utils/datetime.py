from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.config import settings


def _get_app_zone() -> ZoneInfo:
    try:
        return ZoneInfo(settings.app_timezone)
    except ZoneInfoNotFoundError:
        return ZoneInfo("America/Argentina/Buenos_Aires")


def to_app_timezone(value):
    """Convierte fechas de base de datos a la zona horaria configurada para mostrar en UI/PDF."""
    if not value:
        return value

    if not isinstance(value, datetime):
        return value

    # PostgreSQL suele devolver timestamptz como aware UTC.
    # Si llega naive, se interpreta como UTC para evitar mostrar hora de servidor.
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(_get_app_zone())


def format_app_datetime(value, fmt: str = "%d/%m/%Y %H:%M") -> str:
    if not value:
        return "-"

    try:
        local_value = to_app_timezone(value)
        if isinstance(local_value, datetime):
            return local_value.strftime(fmt)
        return str(local_value)
    except Exception:
        return str(value)
