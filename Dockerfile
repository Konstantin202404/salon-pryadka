FROM python:3.12-slim

WORKDIR /app

COPY service.py server.py run_container.py ./
COPY web ./web

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

EXPOSE 8797

CMD ["python", "run_container.py", "8797"]
