#!/usr/bin/env bash
# Runs on a RunPod "PyTorch 2.8.0" pod (torch 2.8 matches See-through's pin, so torch is not reinstalled).
# Installs See-through once into a venv that reuses the system torch, then decomposes every image
# in ~/st_in at each requested resolution.
# Output: ~/st_out/r<RES>/<image>/... with a layered PSD per image.
#
# usage (on the pod): bash runpod_run.sh 1280 2048
set -euo pipefail
RESOLUTIONS=("${@:-1280}")
REPO=~/see-through
VENV=~/st-venv

[ -d "$REPO" ] || git clone --depth 1 https://github.com/shitagaki-lab/see-through "$REPO"
cd "$REPO"
if [ ! -f "$VENV/.installed" ]; then
	# Ubuntu 24.04 python is externally managed (PEP 668): install into a venv, inheriting the
	# image's CUDA torch via system site-packages instead of downloading it again.
	python3 -m venv --system-site-packages "$VENV"
	"$VENV/bin/python" -c "import torch; assert torch.__version__.startswith('2.8'), torch.__version__"
	"$VENV/bin/pip" install -q -r requirements.txt
	ln -sf common/assets assets
	touch "$VENV/.installed"
fi
PY="$VENV/bin/python"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

for res in "${RESOLUTIONS[@]}"; do
	start=$(date +%s)
	"$PY" inference/scripts/inference_psd.py --srcp ~/st_in --save_dir ~/st_out/r"$res" \
		--resolution "$res" --save_to_psd --tblr_split --disable_progressbar
	echo "resolution $res done in $(( $(date +%s) - start ))s"
done
find ~/st_out -name '*.psd' -exec ls -la {} +
