# Social Pulse AI

Sistema MVP en Python + FastAPI + PostgreSQL para registrar links de publicaciones sociales, importar comentarios, analizar sentimiento/temas con IA o heurística local, y generar un tablero/informe.

## 1. Crear entorno

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

En Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

## 2. Levantar PostgreSQL

```bash
docker compose up -d
```

## 3. Ejecutar

```bash
uvicorn app.main:app --reload
```

Abrir:

```text
http://127.0.0.1:8000/admin
```

## 4. Importar comentarios

Entrar al detalle de una publicación y pegar JSON con este formato:

```json
[
  {"author_name":"Juan Perez", "comment_text":"Excelente gestión", "like_count":2},
  {"author_name":"Maria Gomez", "comment_text":"Falta resolver el norte", "like_count":1}
]
```

## 5. IA

Si `OPENAI_API_KEY` está vacío, el sistema usa una clasificación heurística local. Si cargás la API key, intentará usar OpenAI para clasificar comentarios.
