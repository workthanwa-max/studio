# Studio

Code-driven animation studio for episodic stories. The repository is the source of truth for story, timeline, scene code, and assets; SQLite is a rebuildable catalog for browsing episodes and render outputs. See [architecture.md](architecture.md) for enforced layer/domain boundaries and [project-map.md](project-map.md) for the directory guide.

## MVP scope

- Validate versioned story and timeline JSON before rendering.
- Keep stable IDs for series, episodes, characters, environments, scenes, and dialogue.
- Track scene dependencies and content hashes so changed scenes can be identified.
- Preview and render scenes independently, then assemble a final episode.
- Keep the viewer/catalog separate from authoring; edit project files in an IDE.

The implementation includes a layered Python CLI, read-only Studio viewer, and a Blender 3D NPR renderer adapter. The shared Blender Scene Loader builds perspective environments, two-step toon shading, outlines, lighting, fog, camera presets, and compositing; humanoid models and retargeted animation clips are supplied as registered assets. FFmpeg encodes scene MP4s, assembles episodes, and handles release QA. There is no 2D renderer fallback.

## Quick start

Requires Python 3.11+, FFmpeg/ffprobe, jsonschema, Blender 4.5 LTS, and the VRM Add-on for Blender when importing `.vrm` files. Set `BLENDER_BIN` if Blender is not on `PATH`.

```bash
cd /home/se-sskru/Thanwa/studio
python3 -m pip install -r requirements.txt
python3 studio.py validate projects/last-train/episodes/ep-001
python3 studio.py plan projects/last-train/episodes/ep-001
python3 studio.py movie status projects/last-train/episodes/ep-001
python3 studio.py movie verify projects/last-train/episodes/ep-001 --stage 0
python3 studio.py movie approve projects/last-train/episodes/ep-001 --stage 0
python3 studio.py catalog projects/last-train/episodes/ep-001
python3 studio.py catalog projects/last-train/episodes/ep-002
python3 -m src.studio.interfaces.http.server --port 8765
```

รันคำสั่งจากโฟลเดอร์โปรเจ็กต์ `/home/se-sskru/Thanwa/studio` เพราะ CLI โหลด source JSON และ SQLite catalog โดยอิง current working directory.

เปิด viewer ที่ `http://127.0.0.1:8765` เพื่อใช้ **คลังภาพยนตร์** ดูตอน/ดาวน์โหลดวิดีโอที่มี และเมนู **สตูดิโอ** เปิดดูโปรเจ็กต์ เนื้อเรื่อง เสียงและเวลา โมเดล ฉาก และ timeline (เป็น read-only และใช้ธีมสว่าง)

เส้นทาง Studio อยู่ใน query string (`?view=studio&project=last-train&area=timeline&episode=ep-001`) จึงเปิดลิงก์ตรงและใช้ Back/Forward ได้ รายการเสียง/โมเดล/ฉากแสดงตาม source files ที่มี; UI ระบุไฟล์ที่ยังไม่มีโดยไม่สร้าง waveform หรือ preview ปลอม

`movie` controls a six-stage, fail-closed pipeline. Every command takes an episode directory. A stage can run only when its predecessor is `PASSED`; failed gates save their error and allow at most three attempts before rollback is required. `project_state.json` stores approvals, stage status, input hashes and the next allowed command. `movie check-drift` marks the changed stage and every downstream stage `STALE` when its input hash changes. `movie rollback --to N` invalidates stage N and later stages.

The six stages are: 0 plan/schema plus human approval; 1 real WAV timing lock; 2 registered humanoid models, animation clips, dependencies, licenses and asset review; 3 validated 3D shot data through the shared Blender Scene Loader; 4 first/middle/last rendered keyframes, a schema-checked visual review and human approval; 5 full render, audio mux, ffprobe and ebur128 release QA. Stage 3 no longer creates a Python renderer per scene. Previews use a 640×360 output override; production renders use the timeline resolution. Review all rendered keyframes and record the matching hashes before approval.

An isolated one-shot test is available with `python3 studio.py npr-shot projects/last-train/render-tests/platform-night/shot.json`. Its exact character and animation inputs are listed in [`REQUIRED_ASSETS.md`](projects/last-train/render-tests/platform-night/REQUIRED_ASSETS.md). It renders only the test shot and does not approve or render a full episode.

For example, once each prerequisite has been created and verified:

```bash
python3 studio.py movie verify projects/last-train/episodes/ep-001 --stage 1
python3 studio.py movie verify projects/last-train/episodes/ep-001 --stage 2
python3 studio.py movie verify projects/last-train/episodes/ep-001 --stage 3
python3 studio.py movie preview projects/last-train/episodes/ep-001
python3 studio.py movie verify projects/last-train/episodes/ep-001 --stage 4
python3 studio.py movie approve projects/last-train/episodes/ep-001 --stage 4
python3 studio.py movie render projects/last-train/episodes/ep-001
python3 studio.py movie mux projects/last-train/episodes/ep-001
python3 studio.py movie verify projects/last-train/episodes/ep-001 --stage 5
```

`movie render --scene scene-001` rerenders only the specified approved scene; repeat `--scene` to select more. `render-episode` remains an alias for rendering every scene, but it also requires Stage 4 human approval. Rendered scene files and state writes are staged under `build/.tmp/` before commit. `movie mux` checks each scene MP4's dimensions, FPS, duration, render-state hash and artifact path; it then aligns WAV dialogue events to timeline frames, normalizes to about -14 LUFS, checks true peak at or below -1 dBTP, and writes `build/qa_report.json`. Stage 5 must verify before the Catalog exposes any download.

The example episodes still need dialogue WAVs and registered source assets before their workflow gates can pass. The isolated test shot likewise waits for the model and three animation files listed in `REQUIRED_ASSETS.md`. Run `movie status` for episode state; the gates do not invent missing media or approvals.

## Project layout

```text
projects/<series-id>/
  series.json
  assets/manifest.json
  episodes/<episode-id>/
    episode.json
    story_spec.json
    timeline.json
    scenes/<scene-id>.json
    build/                 # generated; ignored by git
```

Application code is under `src/studio/`: inbound controllers, domain modules, framework-independent rules, outbound repository ports, and filesystem/SQLite adapters. Large source media and rendered outputs should be stored outside Git (object storage or a mounted media directory); commit compact manifests and stable references instead.

## Editing and rerendering

1. Edit story/timeline/scene data in the IDE.
2. Run `movie status` to see the current stage and next command.
3. Run `movie next` to execute only the next READY deterministic gate; it stops at human approval.
4. Add the real WAVs, licensed humanoid model/animation files, manifest entries, and hash-bound visual review as each stage requires them.
5. Render approved scenes, mux audio, then verify the release report.

Input hashes include only the scene inputs, shared render settings, and referenced asset manifest entries. Changes to shared FPS/resolution invalidate all scenes; changing a scene's own content does not invalidate unrelated scenes.

## NPR renderer runtime

Blender 4.5 LTS with Cycles CPU is the pinned rendering profile. The host-side adapter stays behind the `MediaRenderer` port; Blender's bundled Python executes the shared Scene Loader, and FFmpeg encodes its image sequence. Missing Blender, models, or animation clips stop the render with an actionable error; there is no Pillow, pixel-art, or SVG fallback.

## Next milestones

1. Validate the Scene Loader with supplied humanoid assets, then refine reusable 3D environment and shot data.
2. Add audio asset references, TTS adapter, and alignment output; lock durations in integer frames.
3. Add audio mixing and subtitle styling to final assembly.
4. Persist render jobs/artifact metadata in SQLite.
5. Extend registered 3D asset dependency declarations, then parallel workers if render volume needs them.
