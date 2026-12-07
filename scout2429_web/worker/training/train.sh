#!/bin/sh
# Train the bumper detector on the NAS GPU.  Run on the NAS from the folder that holds the corrected dataset (see README.md):
#
#   sh train.sh robots            # robots/ = the Roboflow "YOLOv11" export, unzipped
#
# It takes about an hour: run it detached so closing the browser's Shell page does not stop it, and watch the log:
#   sudo sh -c 'IMGSZ=1920 nohup sh train.sh robots > train.log 2>&1 &'  ;  tail -f train.log
#
# Writes runs/bumpers*/weights/best.pt.  IMGSZ=1920 sees small far-side bumpers better if the GPU has >= 12 GB.
set -e
DATA=${1:-robots}
IMGSZ=${IMGSZ:-1280}
EPOCHS=${EPOCHS:-120}
BATCH=${BATCH:-8}
WORKERS=${WORKERS:-2}     # image-loading processes; 8 at imgsz 1920 ran the NAS out of RAM (ZFS keeps much of it)
HERE=$(pwd)

# Roboflow's data.yaml points at ../train/images, which breaks inside the container: write one with absolute paths.
# The class names (and their order: Roboflow sorts them, so 0 = blue) are copied from Roboflow's own data.yaml.
VAL=valid; [ -d "$DATA/valid" ] || VAL=val
cat > "$DATA/data_nas.yaml" <<EOF
path: /work/$DATA
train: train/images
val: $VAL/images
EOF
grep -E '^(nc|names):' "$DATA/data.yaml" >> "$DATA/data_nas.yaml"
cat "$DATA/data_nas.yaml"

docker run --rm --gpus all --ipc=host -v "$HERE":/work -w /work ultralytics/ultralytics:latest \
  yolo detect train data=/work/$DATA/data_nas.yaml model=yolo11s.pt imgsz=$IMGSZ epochs=$EPOCHS batch=$BATCH workers=$WORKERS \
       exist_ok=True rect=True mosaic=0.5 fliplr=0.5 project=/work/runs name=bumpers
