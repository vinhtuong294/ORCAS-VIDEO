FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

ARG REQUIREMENTS_FILE=requirements.txt
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r "${REQUIREMENTS_FILE}"

COPY . .

EXPOSE 8000

CMD ["sh", "-c", "python bootstrap_db.py && exec uvicorn app:app --host 0.0.0.0 --port 8000"]
