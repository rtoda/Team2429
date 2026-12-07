# Training the bumper detector

The colour-based finder in `follow.py` finds robots only about a third of the time (dark bumpers, robots buried in fuel or side by
side). A detector trained on real broadcast frames fixes that. It learns **bumpers**, in two classes, `red` and `blue`, because the
bumper is what the rest of the pipeline needs: its bottom edge is where the robot touches the carpet, and its number names the robot.

## 1. Pre-labels (done on the laptop)

`prelabel.py` took 20 frames from each of 24 Championship qualification matches (Daly, Archimedes, Newton, Hopper divisions), the
wide top camera of the split screen, and boxed the bumpers it was sure of: robots followed for at least 2 s that really moved. It
misses robots and splits some bumpers in two, so **people must check every image**.

`dataset.zip`: `images/*.jpg`, `labels/*.txt` (YOLO format, class 0 = red, 1 = blue), `classes.txt`, and `preview/` with the boxes
drawn.

## 2. Correct the boxes (people, about 1–2 hours for two students)

Roboflow (free, works in a browser, including on a Chromebook):

1. roboflow.com → new project → **Object Detection**, name it `frc-bumpers`.
2. Upload: drag in the whole unzipped `dataset` folder (`images/`, `labels/`, `data.yaml`; leave out `preview/`). Roboflow pairs
   each image with its label file and shows the boxes. If the images arrive without boxes, the labels were not recognised: check
   that `data.yaml` went up with them.
3. In **Annotate**, for each image:
   - **add** a box on every bumper that has none (dark red, half hidden behind a hub, under fuel);
   - **delete** boxes that are not bumpers (field parts, people at the near edge);
   - **join** a bumper that has two boxes into one;
   - box only the **bumper** (the padded band at the bottom of the robot), tight, all of its visible length, front and side together;
   - a robot with no visible bumper gets no box.
4. **Generate** a version: split 80 / 20 train / valid, no preprocessing or augmentation (the training does its own).
5. **Export** → format **YOLOv11** → download zip.

A free Roboflow workspace is public. These are frames from public broadcasts, so that is fine.

## 3. Train on the NAS GPU

Check the GPU first (the host needs the NVIDIA drivers installed):

```bash
nvidia-smi
sudo docker run --rm --gpus all ubuntu nvidia-smi      # the GPU from inside a container
```

Both should list the card. Then, from the laptop (Git Bash, in `gui/scout2429_web/worker/training`):

```bash
scp frc-bumpers.yolov11.zip train.sh <user>@<server>:/tmp/
```

On the NAS:

```bash
sudo mkdir -p /path/to/scout/train && cd /path/to/scout/train
sudo unzip -o /tmp/frc-bumpers.yolov11.zip -d robots && sudo cp /tmp/train.sh .
sudo sh train.sh robots
```

It pulls the `ultralytics/ultralytics` image (about 6 GB, once), then trains for 120 epochs: about an hour on a mid-range card. The
result is `/path/to/scout/train/runs/bumpers/weights/best.pt`. Copy it back:

```bash
scp <user>@<server>:/path/to/scout/train/runs/bumpers/weights/best.pt .
```

**Is it good enough?** The last lines print `mAP50` for `red` and `blue`. Above about 0.85 is good. Below about 0.7: label more images,
especially the kinds it misses. `runs/bumpers/val_batch0_pred.jpg` shows its boxes on the validation images.

## 4. Use it

`follow.py --weights best.pt ...` uses the detector instead of the colour finder (same following and bumper reading). Running it on
the NAS GPU is also much faster than the laptop's 30 minutes per match.

## Limits

- Trained only on the Championship split-screen wide camera. A regional's broadcast (one full-frame camera, other angle, other
  lighting) needs some of its own frames added, and a different crop (`Y0`, `Y1`) in `follow.py`.
- Bumpers change every season. Re-label for a new game.
