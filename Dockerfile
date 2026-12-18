FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HOST=0.0.0.0 PORT=3000 COOKIE_SECURE=1 DESK_DATA=/data/desk \
    DESK_REQUIRE_WORKER=1 DESK_JOBS=1 DESK_LOGIN_LIMIT=60 \
    OMP_THREAD_LIMIT=1 OPENBLAS_NUM_THREADS=1
WORKDIR /app
# The .dockerignore allowlist keeps private runtime data and tests out of the context.
COPY . .
# One installation layer keeps the build usable on small VFS-based builders.
# A proxied builder can mount its CA bundle without adding it to the image.
RUN --mount=type=secret,id=build_ca \
    if [ -f /run/secrets/build_ca ]; then export PIP_CERT=/run/secrets/build_ca; fi \
    && apt-get update && apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd libgl1 libglib2.0-0 libgomp1 tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 desk && useradd --uid 10001 --gid desk --no-create-home --home-dir /data/desk --shell /usr/sbin/nologin desk \
    && chmod -R a+rX /app \
    && python -m pip install --no-compile --no-cache-dir --disable-pip-version-check -r requirements.txt \
    && python -m pip check \
    && python -c "import cv2, pymupdf, onnxruntime, rapidocr_onnxruntime, sqlite3; sqlite3.connect(':memory:').execute('CREATE VIRTUAL TABLE t USING fts5(body)')" \
    && tesseract --list-langs | grep -qx eng && tesseract --list-langs | grep -qx osd
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=6s --start-period=25s --retries=3 \
    CMD python -c "import http.client,os; c=http.client.HTTPConnection('127.0.0.1',int(os.environ['PORT']),timeout=4); c.request('GET','/healthz'); exit(c.getresponse().status!=200)"
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-I", "/app/container_init.py"]
CMD ["python", "run.py"]
