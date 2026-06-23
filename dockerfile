FROM mcr.microsoft.com/playwright/python:v1.45.0-jammy

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN playwright install chromium

COPY gmaps_scraper.py .

ENTRYPOINT ["python", "gmaps_scraper.py"]
CMD ["--query", "Restaurants in Mumbai", "--headless", "true"]