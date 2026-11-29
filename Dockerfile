# API only: no Streamlit, PDF or Office libraries, so the image stays small and builds fast.
FROM python:3.12-slim
WORKDIR /app
COPY requirements-api.txt .
RUN pip install --no-cache-dir -r requirements-api.txt
COPY engine.py db.py main.py ./
COPY static ./static
RUN useradd --create-home app && mkdir -p /data && chown app /data
USER app
ENV INDAS_DB=/data/indas.db PYTHONUNBUFFERED=1
# Render sets PORT; 8000 is the local default
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8000}"]
