# Bloque Medios 2A.1 + 2B

## Objetivo

Este bloque agrega dos mejoras sobre el módulo de mediciones por período:

1. **Ajuste 2A.1**: el ranking por medición oculta por defecto los medios sin datos cargados y permite alternar entre:
   - Solo medios con datos.
   - Mostrar todos.
   - Solo sin datos.

2. **Bloque Medios 2B**: permite cargar publicaciones destacadas por cada fila de medición, con links y métricas de la publicación.

## Rutas nuevas/modificadas

- `/admin/media/measurements/{run_id}/ranking?show=with_data`
- `/admin/media/measurements/{run_id}/ranking?show=all`
- `/admin/media/measurements/{run_id}/ranking?show=pending`
- `/admin/media/measurements/{run_id}/entries/{entry_id}/posts`

## Tabla nueva

Se agrega:

```text
media_measurement_posts
```

Campos principales:

```text
measurement_entry_id
media_outlet_id
platform
post_url
post_title
post_date
topic
sentiment
impact_level
reactions_count
comments_count
shares_count
views_count
notes
created_at
updated_at
```

## Aplicación

Desde la raíz del proyecto:

```bash
cd ~/Documentos/social_pulse_ai
source .venv/bin/activate

tar -xzf social_pulse_ai_bloque_medios_2a_1_y_2b_patch.tar.gz
cat app/static_admin_append_medios_2b.css >> app/static/admin/admin.css

python -m compileall app
uvicorn app.main:app --reload
```

Al iniciar, como el sistema usa `Base.metadata.create_all()`, se debería crear automáticamente la tabla `media_measurement_posts`.

## Validación funcional

1. Entrar a una medición existente:

```text
/admin/media/measurements/1
```

2. En cualquier fila, presionar **Publicaciones**.
3. Cargar un link de publicación destacada.
4. Volver al ranking:

```text
/admin/media/measurements/1/ranking
```

5. Confirmar que por defecto se muestran solo medios con datos.
6. Cambiar el filtro a **Mostrar todos** y confirmar que aparecen los medios con cero.

## Backup posterior

```bash
docker exec -t social_pulse_postgres pg_dump \
  -U social_pulse_user \
  -d social_pulse_db \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  > social_pulse_ai_db_bloque_medios_2b_estable.sql

fecha=$(date +"%Y%m%d_%H%M%S")

tar \
  --exclude=".venv" \
  --exclude="__pycache__" \
  --exclude=".pytest_cache" \
  --exclude="*.pyc" \
  --exclude="backups" \
  --exclude="*.tar.gz" \
  -czf "social_pulse_ai_bloque_medios_2b_estable_$fecha.tar.gz" .
```
