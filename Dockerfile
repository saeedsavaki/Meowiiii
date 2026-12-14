FROM python:3.12-slim

WORKDIR /app

# No build tools needed: all deps are wheels.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY tests/ ./tests/

ENV PYTHONUNBUFFERED=1
EXPOSE 8080

CMD ["python", "-m", "app.main"]
