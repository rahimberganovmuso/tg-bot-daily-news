FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY bot.py ./

# Sessiya, baza va loglar uchun (compose'da ./data ga ulanadi)
VOLUME ["/app/data"]

CMD ["python", "bot.py", "run"]
