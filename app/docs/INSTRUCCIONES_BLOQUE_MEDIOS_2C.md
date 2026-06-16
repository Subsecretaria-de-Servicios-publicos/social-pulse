# Bloque Medios 2C - Informe PDF del ranking por período

Este bloque agrega la descarga del informe PDF para una medición por período.

## Rutas nuevas

- `GET /admin/media/measurements/{run_id}/report.pdf`

La ruta genera un PDF con:

1. Encabezado de la medición.
2. Período analizado.
3. Avance de carga.
4. KPIs principales.
5. Resumen ejecutivo.
6. Fórmula del índice.
7. Ranking de influencia digital.
8. Publicaciones destacadas cargadas en el Bloque 2B.
9. Nota metodológica.

## Archivos incluidos

- `app/services/media_measurement_pdf_service.py`
- `app/routers/admin_media_measurements.py`
- `app/templates/admin/media_measurement_ranking.html`
- `docs/INSTRUCCIONES_BLOQUE_MEDIOS_2C.md`

## Aplicación

Desde la raíz del proyecto:

```bash
cd ~/Documentos/social_pulse_ai
source .venv/bin/activate

tar -xzf social_pulse_ai_bloque_medios_2c_patch.tar.gz
python -m compileall app
uvicorn app.main:app --reload
```

## Prueba

1. Entrar a una medición:

```text
/admin/media/measurements/1
```

2. Confirmar que haya datos cargados.
3. Entrar al ranking:

```text
/admin/media/measurements/1/ranking
```

4. Presionar:

```text
Descargar PDF
```

También se puede abrir directamente:

```text
/admin/media/measurements/1/report.pdf
```

## Importante

El PDF usa los datos cargados manualmente en la medición. Si no hay publicaciones destacadas, el informe igual se genera y muestra la aclaración correspondiente.

## Backup recomendado después de validar

```bash
docker exec -t social_pulse_postgres pg_dump \
  -U social_pulse_user \
  -d social_pulse_db \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  > social_pulse_ai_db_bloque_medios_2c_estable.sql
```

```bash
fecha=$(date +"%Y%m%d_%H%M%S")

tar \
  --exclude=".venv" \
  --exclude="__pycache__" \
  --exclude=".pytest_cache" \
  --exclude="*.pyc" \
  --exclude="backups" \
  --exclude="*.tar.gz" \
  -czf "social_pulse_ai_bloque_medios_2c_estable_$fecha.tar.gz" .
```
