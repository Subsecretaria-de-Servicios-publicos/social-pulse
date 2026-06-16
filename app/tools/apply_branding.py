from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = ROOT

# If script is copied into project/tools, parent is project.
if PROJECT_ROOT.name == "tools":
    PROJECT_ROOT = PROJECT_ROOT.parent

APP_NAME = "Radar Político Digital"
APP_SUBTITLE = "Medios, publicaciones e influencia"
APP_INITIALS = "RP"

TEXT_EXTENSIONS = {
    ".py", ".html", ".css", ".js", ".txt", ".md", ".json", ".env", ".example"
}

REPLACEMENTS = {
    "Social Pulse AI": APP_NAME,
    "social pulse AI": APP_NAME,
    "Social pulse AI": APP_NAME,
    "social_pulse_ai": "radar_politico_digital",
    "social pulse ai": APP_NAME,
    "Análisis digital": APP_SUBTITLE,
    "Analisis digital": APP_SUBTITLE,
}

SKIP_DIRS = {
    ".venv", "venv", "__pycache__", ".git", ".pytest_cache", "backups", "backups_ui", "backups_visual", "backups_db"
}

changed = []

for path in PROJECT_ROOT.rglob("*"):
    if path.is_dir():
        continue
    if any(part in SKIP_DIRS for part in path.parts):
        continue
    if path.suffix.lower() not in TEXT_EXTENSIONS:
        continue
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        continue
    original = text
    for old, new in REPLACEMENTS.items():
        text = text.replace(old, new)

    # Ajuste específico frecuente en el sidebar/logo.
    text = text.replace(">SP<", f">{APP_INITIALS}<")
    text = text.replace(" SP ", f" {APP_INITIALS} ")

    if text != original:
        path.write_text(text, encoding="utf-8")
        changed.append(str(path.relative_to(PROJECT_ROOT)))

print("OK - marca actualizada")
print(f"Nombre: {APP_NAME}")
print(f"Subtítulo: {APP_SUBTITLE}")
print(f"Iniciales: {APP_INITIALS}")
print("Archivos modificados:")
for item in changed:
    print(" -", item)
