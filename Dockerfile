# Hosted Vibe Agent (`vibe serve`). Configure with environment variables; see README.md.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY vibeagent ./vibeagent
COPY metaharness ./metaharness
RUN pip install --no-cache-dir .
RUN useradd --create-home vibe && mkdir /data && chown vibe /data
USER vibe
ENV VIBE_HOSTED_DATA=/data PORT=8080
EXPOSE 8080
CMD ["vibe", "serve"]
