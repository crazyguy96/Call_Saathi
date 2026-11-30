FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CALLSAATHI_HOSTED_SPEECH=1 \
    CALLSAATHI_DB_PATH=/data/callsaathi.sqlite3

WORKDIR /app
COPY requirements.txt .
RUN apt-get update \
    && apt-get install --no-install-recommends -y espeak-ng gosu \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir -r requirements.txt \
    && install -d -m 0700 -o 10001 -g 10001 /data \
    && install -m 0600 -o 10001 -g 10001 /dev/null /data/.callsaathi

COPY api.py assistant.py audio.py check_live.py deadlines.py demo.py llm_client.py multilingual.py post_call.py receptionist.py storage.py twilio_bridge.py ./
COPY demo_assets/hinglish.wav ./demo_assets/hinglish.wav

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=2).close()"]
ENTRYPOINT ["/bin/sh", "-ec", "if [ \"$(id -u)\" = 0 ]; then install -d -m 0700 -o 10001 -g 10001 /data; exec gosu 10001:10001 \"$@\"; fi; exec \"$@\"", "--"]
CMD ["python", "-m", "uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
