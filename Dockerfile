# Runpod Serverless worker for See-through (https://github.com/shitagaki-lab/see-through);
# handler: serverless/seethrough/handler.py. Kept at the repo root because Runpod's GitHub builder
# defaults to ./Dockerfile with the root as build context. Rebuilds trigger on a GitHub release.
#   docker build --platform linux/amd64 .
#
# Weights: the ~10 GB LayerDiff model comes from RunPod's cached-model feature (set the endpoint's
# Model field to layerdifforg/seethroughv0.0.2_layerdiff3d: free storage, download not billed).
# An endpoint can cache only one model, so the ~3 GB Marigold depth model is baked in here.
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
	&& pip install -r requirements.txt runpod==2.4.1 psd-tools \
	&& ln -sf common/assets assets \
	&& python -c "import torch; assert torch.__version__.startswith('2.8'), torch.__version__"

RUN python -c "from huggingface_hub import snapshot_download; \
snapshot_download('24yearsold/seethroughv0.0.1_marigold', local_dir='/models/marigold')"

COPY scripts/seethrough/export_layers.py serverless/seethrough/handler.py /app/
CMD ["python", "-u", "/app/handler.py"]
