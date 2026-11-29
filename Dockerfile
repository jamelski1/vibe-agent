# Hosted Vibe Agent (`vibe serve`). Configure with environment variables; see README.md.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY vibeagent ./vibeagent
COPY metaharness ./metaharness
RUN pip install --no-cache-dir ".[hosted]"
RUN useradd --create-home vibe && mkdir /data
ENV VIBE_HOSTED_DATA=/data
EXPOSE 8080
# A mounted disk arrives owned by root, so hand /data to the unprivileged user at start, then drop to it.
CMD ["sh", "-c", "chown -R vibe /data && exec su vibe -s /bin/sh -c 'exec python -m vibeagent serve'"]
