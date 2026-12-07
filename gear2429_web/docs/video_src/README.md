# Remaking the student tutorial video

`make_video.py` builds `../Gear2429_Student_Tutorial.mp4` (1920x1080, about 3.5 minutes) and its subtitles
(`../Gear2429_Student_Tutorial.srt` for YouTube, `.vtt` for the app's Help page) from a demo copy of the app. Nothing real is
shown: scene 2 opens the team's real Cloudflare sign-in page (gear.frc2429.org, so it needs the internet) and types a made-up student
address, `ana.r@lacanadaengineeringclub.org`, without pressing **Send login code**; the code step is an illustration, and the rest
is the demo app signed in as that student.

- **What it does:** it runs the app with six demo bins, drives it in Chrome at iPhone size (taps marked with a circle), narrates
  each scene with a local text-to-speech voice, and combines it all with ffmpeg.
- **To change the words:** edit the `narr` (spoken) and `bullets` (on screen) of a scene in `SCENES`, then run it again. The
  actions are timed to the narration, so they follow.
- **Needs:** Python with `playwright` (Chrome installed, `python -m playwright install ffmpeg`), `piper-tts`, `imageio-ffmpeg`,
  `pillow`, `httpx`, `uvicorn` and the app's requirements. The voice: `python -m piper.download_voices en_US-ryan-high` in a
  `voices/` folder in the work folder.
- **Work folder:** set `GEAR_VIDEO_WORK` to a folder outside the app (it holds `voices/` and `build/`, about 300 MB with the frames),
  so none of it is packed into a deploy.
- **Run:** `python make_video.py` (or `--only 08_wish` to remake one scene). It writes the MP4, SRT and VTT into `docs/`, where the
  app's Help page (`/guide/tutorial.mp4`) plays them.

## Skill2429's video

`make_skill_video.py` builds `../Skill2429_Student_Tutorial.mp4` (about 2.5 minutes), `.srt` and `.vtt` the same way, with the same
tools and work folder (it imports `make_video.py` and uses its demo server, which also serves `/skills`). Six made-up students
and a mentor are set up first. Skill2429's Help page plays it from `/guide/skill-tutorial.mp4`.

## Make2429's video

`make_make_video.py` builds `../Make2429_Tutorial.mp4` (about 2 minutes), `.srt` and `.vtt` the same way, with the same tools and
work folder (it imports `make_video.py` and uses its demo server, which also serves `/make`). A made-up designer (Ana R), machinist
(Sam T) and mentor, five demo parts and a few requests are set up first; Ana numbers a part, adds its DXF, asks the shop, Sam takes
it, and Ana moves it to rev B. A scene made alone with `--only` gets the parts and requests it needs through the API. Make2429's
**▶ Video** page (in its top row) plays it from `/guide/make-tutorial.mp4`.

The one-page guides are `../src/skill_student_guide.html` and `skill_mentor_guide.html`, printed to PDF with Chrome (Letter,
backgrounds on); check that each is still one page after an edit.
