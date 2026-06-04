FROM python:3.11-slim

WORKDIR /app

# Install system dependencies required for postgres client, build tools, etc.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Copy and install python dependencies first for caching layers
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download spaCy language models for multilingual PII NER scanning
# (using lightweight 'sm' models for faster image build and startup, swap to 'lg' in prod if required)
RUN python -m spacy download de_core_news_sm
RUN python -m spacy download en_core_web_sm

# Copy the rest of the backend code
COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
