# Video worker: what the GPU on the NAS can add

Statbotics already measures **how many points** each robot scores (fuel per hub shift, tower). What no public number shows is **how a
robot plays**: does it shoot from its zone, shuttle fuel from the neutral zone, or sit in the opponents' zone on their best scorer? That is
what this worker measures from the match video, so two scouters do not have to watch every robot.

## Pipeline (`analyze.py`)

| Stage | What | Status |
|---|---|---|
| 1. queue | `GET /api/worker/queue`: played matches with a YouTube video and no analysis yet | works |
| 2. download | yt-dlp, 720p, cached in `WORK_DIR/videos` | works (same as scope2429_web) |
| 3. sync | `webcast.clock_starts` from the desktop Scope2429 reads the broadcast clock: t = 0 is auto start | works on the broadcasts tested in Scope2429 |
| 4. detect + track | YOLO + ByteTrack (ultralytics) | **needs a trained model** (`YOLO_WEIGHTS`) |
| 5. identify | RapidOCR reads bumper numbers, voted per track; unreadable tracks are dropped | written, untested on real video |
| 6. field map | homography image → field metres, per event (`WORK_DIR/fields.json`) | **needs a calibration per event** |
| 7. metrics | `zones.metrics(tracks)` → `POST /api/video` | works, unit-tested |

`--tracks file.json` skips stages 2–6 and posts metrics from tracks made any other way. Use it to test the plumbing, or with tracks from
another tool.

## What it measures (`zones.py`)

Fractions of **teleop** time the robot was seen, by field zone (REBUILT: each alliance zone runs from its wall to its hub line):

- `shoot_share`: in its own alliance zone (where fuel goes into its hub) → **offense**
- `feed_share`: in the neutral zone (collecting and passing fuel) → **feed**
- `defense_share`: in the opponents' zone within 1.5 m of an opponent robot → **defense**
- `opp_share`: in the opponents' zone at all
- `speed`: mean speed while moving → **driving**
- `seen`: how much of teleop the robot was tracked. Treat low values with care.

Rows are stored with `source = "video-v1"`. Bump `SOURCE` in `analyze.py` when the analysis changes, so old and new numbers stay apart.

**Check the zone lines** (`ZONE_X`, field size) against the official field drawings before trusting the shares. They are rounded from
the game overview.

## The two things to build before it works on real video

1. **A robot detector.** Label ~300–500 broadcast frames from several 2026 events (Roboflow or CVAT): classes `red` and `blue` (bumper
   colour), boxes around each robot including its bumpers. Train `yolo11s` on the NAS GPU (`yolo train data=robots.yaml model=yolo11s.pt
   imgsz=1280 epochs=100`): an hour or two on a mid-range card. Roboflow Universe has community FRC robot datasets from earlier seasons
   to start from; robots look different every year, so add 2026 frames.
2. **A field calibration per event.** Broadcasts use a fixed wide camera for most of a match. Pick 4+ field landmarks you can see in that
   shot (alliance wall corners, hub bases), note their pixel positions at 1280×720 and their field coordinates, and solve with
   `cv2.findHomography`. Save `{"2026cagle": {"homography": [[...],[...],[...]]}}` in `WORK_DIR/fields.json`. Frames from other cameras
   (close-ups, replays) give tracks that jump off the field. Filtering them by checking that most detections land inside the field is
   the first improvement to make.

## Cheaper wins that need no detector

- Climb per robot: TBA's score breakdown already reports it per robot, and the site reads it when `TBA_AUTH_KEY` is set (team page →
  "Official").
- Scope2429's webcast reader already gets the on-screen alliance score every second. A per-alliance scoring timeline shows which
  alliance scored during which hub shift. It doesn't attribute to robots, but it's free.
