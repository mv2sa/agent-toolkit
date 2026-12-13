FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git ca-certificates tar && pip install --no-cache-dir -q pytest numpy scipy pandas statsmodels && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY repo/ /workspace/
RUN python3 /workspace/make_data.py && rm /workspace/make_data.py
RUN git init -q && git config user.email bench@local && git config user.name Bench && git add -A && git commit -qm "initial"
