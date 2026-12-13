FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git ca-certificates tar && pip install --no-cache-dir -q pytest && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY repo/ /workspace/
RUN python3 /workspace/gen_corpus.py && rm /workspace/gen_corpus.py
RUN git init -q && git config user.email bench@local && git config user.name Bench && git add -A && git commit -qm "initial"
