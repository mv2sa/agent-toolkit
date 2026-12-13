FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git ca-certificates tar procps && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
RUN git init -q && git config user.email bench@local && git config user.name Bench && printf "hello\n" > README.txt && git add -A && git commit -qm "init"
