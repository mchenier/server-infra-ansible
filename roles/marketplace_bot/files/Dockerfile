FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot.py .

# Exécuter bot.py en unbuffered mode
CMD ["python3", "-u", "bot.py"]
