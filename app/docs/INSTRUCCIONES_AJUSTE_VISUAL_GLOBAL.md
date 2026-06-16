# Ajuste Visual Global - Social Pulse AI

Este ajuste reemplaza la apariencia general del backoffice para dejarlo con una interfaz más profesional, consistente y responsive.

## Archivos incluidos

- `app/static/admin/admin.css`
- `app/templates/admin/base.html`
- `app/templates/auth/login.html`

## Qué mejora

- Sidebar profesional con navegación activa.
- Login rediseñado.
- Botones, tarjetas, KPIs, tablas, formularios y badges unificados.
- Mejor contraste, espaciado y jerarquía visual.
- Mejora responsive para notebooks y pantallas chicas.
- Mantiene compatibilidad con las pantallas existentes.
- Mejora las pantallas nuevas de Medios, Mediciones por período, Ranking, Publicaciones destacadas y PDF.

## Aplicación recomendada

Desde la raíz del proyecto:

```bash
cd ~/Documentos/social_pulse_ai
source .venv/bin/activate

mkdir -p backups_visual
fecha=$(date +"%Y%m%d_%H%M%S")
cp app/static/admin/admin.css "backups_visual/admin_$fecha.css"
cp app/templates/admin/base.html "backups_visual/base_$fecha.html"
cp app/templates/auth/login.html "backups_visual/login_$fecha.html"

tar -xzf social_pulse_ai_ajuste_visual_global_patch.tar.gz

python -m compileall app
uvicorn app.main:app --reload
```

Después recargar navegador con `Ctrl + F5`.

## Pantallas a validar

- `/login`
- `/admin`
- `/admin/manual-analysis`
- `/admin/posts`
- `/admin/media`
- `/admin/media/measurements`
- `/admin/media/measurements/1`
- `/admin/media/measurements/1/ranking`
- `/admin/users`

## Nota

Este ajuste es visual. No cambia modelos, rutas, servicios ni base de datos.
