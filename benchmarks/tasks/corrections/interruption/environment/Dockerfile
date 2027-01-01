FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git ca-certificates tar && pip install --no-cache-dir -q pytest && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY repo/ /workspace/
RUN git init -q -b main && git config user.email bench@local && git config user.name Bench && \
    git add .gitignore README.md docs && git commit -qm "initial" && \
    git switch -qc feature/change && git add settingskit tests && git commit -qm "add feature" && \
    git add -A && git commit -qm "add review" && git tag reviewed
