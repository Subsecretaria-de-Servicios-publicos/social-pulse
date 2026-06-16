# Bloque Informe general + informes por plataforma

Este bloque mejora los informes PDF de mediciones por período.

## Qué agrega

1. El PDF general conserva el informe consolidado y agrega una sección nueva: **Informe separado por plataformas**.
2. La pantalla de ranking incorpora botones para descargar informes individuales:
   - PDF Facebook
   - PDF Instagram
   - PDF TikTok
   - PDF Web
3. Nuevas rutas:
   - `/admin/media/measurements/{run_id}/report.pdf`
   - `/admin/media/measurements/{run_id}/report-platform/FACEBOOK.pdf`
   - `/admin/media/measurements/{run_id}/report-platform/INSTAGRAM.pdf`
   - `/admin/media/measurements/{run_id}/report-platform/TIKTOK.pdf`
   - `/admin/media/measurements/{run_id}/report-platform/WEB.pdf`

## Aplicación

```bash
cd ~/Documentos/social_pulse_ai
source .venv/bin/activate

mkdir -p backups_reportes
fecha=$(date +"%Y%m%d_%H%M%S")

cp app/services/media_measurement_pdf_service.py "backups_reportes/media_measurement_pdf_service_antes_plataformas_$fecha.py"
cp app/routers/admin_media_measurements.py "backups_reportes/admin_media_measurements_antes_plataformas_$fecha.py"
cp app/templates/admin/media_measurement_ranking.html "backups_reportes/media_measurement_ranking_antes_plataformas_$fecha.html"
cp app/static/admin/admin.css "backups_reportes/admin_antes_plataformas_$fecha.css"

tar -xzf social_pulse_ai_informe_general_y_plataformas_patch.tar.gz
cat app_static_admin_append_report_platforms.css >> app/static/admin/admin.css

python -m compileall app
uvicorn app.main:app --reload
```

## Validación

Entrar a:

```text
/admin/media/measurements/1/ranking
```

Probar:

```text
PDF general + plataformas
PDF Facebook
PDF Instagram
PDF TikTok
PDF Web
```

El PDF general debe tener:

1. Resumen ejecutivo.
2. Ranking general consolidado.
3. Sección separada por plataformas.
4. Publicaciones destacadas.
5. Nota metodológica.

Los PDF por plataforma deben mostrar solo los medios con datos de esa plataforma.
