FROM python:3.13-alpine
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY app.py model.py ./
COPY web/ ./web/
CMD ["python", "app.py"]
