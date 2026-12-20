# Robot finder

Finds the other five robots in a match video for Scope2429 Web, so the replay's field shows their team numbers and movement. It is a program
of its own, started from `scope2429_web/docker-compose.yml`, and publishes nothing itself.

On a match's page, **Find the other robots** leaves a request. This program answers with a file of positions, which the website checks like an
upload. The button is only there while this program is running.

## Why it is separate

It runs Team 3128's models from [manta-vision](https://huggingface.co/escouting3128/manta-vision), which are AGPL-3.0. The website contains none of
that code and never loads the models: the two programs only share the folder `<data>/robots_jobs`. The models are downloaded on first use,
pinned to one version and checked by SHA-256. They are not in this repository.

## Starting it

The website goes first: it makes the folder the two share.

```bash
docker compose up -d --build
docker compose --profile robots up -d --build
docker compose --profile robots logs -f robots
```

The log says `robot finder ready, on the cpu` (or `gpu`). To stop it: `docker compose --profile robots stop robots`.

With an NVIDIA GPU (driver and NVIDIA Container Toolkit on the server):

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile robots up -d --build
```

If the GPU cannot be used, it says so in the log and works on the CPU.

| Setting (`scope2429_web/.env`) | Default | |
|---|---|---|
| `ROBOTS_CPUS` | 3 | CPU cores it may use; the live sites go first when both want them |
| `ROBOTS_MEM` | 3g | memory limit. A match needed 1 GB without the models |

## What it needs from a match

- A match start in the robot log, the six teams on The Blue Alliance (`TBA_AUTH_KEY`), and a video: the uploaded clip, else the YouTube link.
- The broadcast's usual wide camera. Its position is worked out from the field's AprilTags. Where they are too small to read (SoCal Showdown),
  it starts from a camera kept in `camera_refs/`. Adding one for another such event takes a person once: see `--points` and `--save-ref` in
  `helpers/camera.py`.
- Each kept camera is a `.json` and a `.jpg`. **The `.jpg` is never committed** (`.gitignore`): it is a picture from the event's broadcast, so it
  shows people and is someone else's video. `tools/sync_scope2429.py` copies it here from FRC2429_2026's working folder and `tools/pack.sh`
  takes it to the server. Without it that camera is skipped, and matches from such an event may fail.

## Files from others

`2026-rebuilt-welded_json` (where the field's AprilTags are) is WPILib's, under the BSD licence in [`WPILIB_LICENSE.md`](WPILIB_LICENSE.md).

## Changing it

`helpers/`, `camera_refs/` and the tag layout are copies from FRC2429_2026 (`tools/sync_scope2429.py`): change them there. Only `worker.py`,
`Dockerfile`, `requirements.txt` and the tests belong here.

```bash
../scope2429_web/.venv/Scripts/python -m pytest tests -q
```
