FROM python@sha256:1475c4f5b6bcb7d35e57661d6f5d7429ec4041275633c15f2b49350ac898276d

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/declassify
COPY requirements-runtime-lock.txt ./
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-runtime-lock.txt \
    && groupadd --gid 10001 declassify \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin declassify
COPY app ./app
COPY data/guidance ./data/guidance
COPY data/demo_documents ./data/demo_documents
COPY data/evaluation_cases.json ./data/evaluation_cases.json
COPY data/current_corpus_acceptance_cases.json ./data/current_corpus_acceptance_cases.json
COPY data/ai_disposition_reviews.json ./data/ai_disposition_reviews.json
COPY scripts ./scripts
COPY deploy ./deploy
COPY requirements.txt requirements-dev.txt requirements-lock.txt pyproject.toml ./
RUN python scripts/verify_artifacts.py record --kind source --root /opt/declassify \
      --label "Operator-reviewed application image build; digest must be recorded independently" \
      --output /opt/declassify/deploy/source-manifest.json \
    && chmod 0444 /opt/declassify/deploy/source-manifest.json
USER 10001:10001
ENTRYPOINT ["python", "deploy/app_entrypoint.py"]
CMD ["serve"]
