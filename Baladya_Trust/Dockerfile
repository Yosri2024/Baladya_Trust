# Django 6 needs Python 3.12+ (the previous 3.11 base image could not install it).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000 8501 50051
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]
