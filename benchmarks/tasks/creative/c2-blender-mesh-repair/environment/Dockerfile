FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    git ca-certificates tar python3 python3-pip python3-pytest python3-pil python3-numpy \
    blender inkscape librsvg2-bin && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY repo/ /workspace/
RUN blender --background --factory-startup --python /workspace/make_broken_mesh.py && rm /workspace/make_broken_mesh.py
RUN git init -q && git config user.email bench@local && git config user.name Bench && git add -A && git commit -qm "initial"
