FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates curl coreutils && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pytest
WORKDIR /workspace
COPY repo/ /workspace/
RUN git init && git config user.email bench@local && git config user.name Bench && git add -A && git commit -m "initial"
