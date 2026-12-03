# Runpod Serverless worker for See-through (https://github.com/shitagaki-lab/see-through);
# handler: serverless/seethrough/handler.py. Built by .github/workflows/seethrough-worker.yml and
# published as a public image on ghcr.io (Runpod's own GitHub builder failed before docker build).
#   docker build --platform linux/amd64 .
#
# No weights in the image (it is public): the ~10 GB LayerDiff model comes from Runpod's cached-model
# feature (endpoint Model = layerdifforg/seethroughv0.0.2_layerdiff3d; free, download not billed) and
# the ~3 GB Marigold depth model downloads at worker cold start.
FROM pytorch/pytorch:2.8.0-cuda12.8-cudnn9-runtime

ENV DEBIAN_FRONTEND=noninteractive PIP_NO_CACHE_DIR=1 PYTHONUNBUFFERED=1
RUN apt-get update \
	&& apt-get install -y --no-install-recommends git libgl1 libglib2.0-0 \
	&& rm -rf /var/lib/apt/lists/*

# Pinned to the commit the 2026-12-03 pod run used. torch 2.8.0+cu128 comes from the base image,
# which is exactly what requirements.txt expects.
ARG SEETHROUGH_REF=fc4440db7c076518e313f378e28b1504e9886a95
RUN git clone https://github.com/shitagaki-lab/see-through /see-through \
	&& cd /see-through && git checkout "$SEETHROUGH_REF" \
	&& pip install -r requirements.txt runpod==1.9.1 psd-tools==1.14.2 \
	&& ln -sf common/assets assets \
	&& python -c "import torch; assert torch.__version__.startswith('2.8'), torch.__version__"

COPY scripts/seethrough/export_layers.py serverless/seethrough/handler.py /app/
CMD ["python", "-u", "/app/handler.py"]
