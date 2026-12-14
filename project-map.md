# Project Map

> อัปเดตล่าสุด: 2026-12-12

## ภาพรวม

| Path | หน้าที่ | เชื่อมโยงกับ |
| --- | --- | --- |
| `src/studio/interfaces/cli/` | CLI controller: parse/validate input, เรียก use case, format output | application modules |
| `src/studio/interfaces/http/` | HTTP controller แบบ read-only, Studio GET API และส่งไฟล์วิดีโอที่อยู่ใน episode directory | Catalog service |
| `src/studio/modules/projects/` | อ่านและตรวจข้อมูลซีรีส์/ตอน ผ่าน public `ProjectService` | project repository, domain rules |
| `src/studio/modules/production/` | คุม six-stage workflow, hard gates, approval, drift hash, render และ release QA | Projects public service, render repository, media renderer |
| `src/studio/modules/catalog/` | สร้าง read model สำหรับคลังภาพยนตร์และ view model ของ Studio; ขอ ReleasePolicy ก่อนคืนไฟล์ดาวน์โหลด | Projects public service, release policy, catalog repository |
| `src/studio/domain/` | Models, contracts, invariants และกฎ hash แบบ pure | ทุก module ผ่าน shared domain types |
| `src/studio/application/ports.py` | Protocols ของ outbound repositories | modules และ infrastructure adapters |
| `src/studio/infrastructure/` | JSON/filesystem, SQLite, Blender NPR และ FFmpeg media adapters | application ports, domain models |
| `src/studio/infrastructure/blender_npr_renderer.py` | เรียก Blender Scene Loader, ตรวจ asset/runtime, encode frame sequence และ delegate finalization ให้ FFmpeg | `MediaRenderer` port, Production service |
| `src/studio/infrastructure/blender/` | Scene Loader, camera presets และ pinned runtime profile สำหรับ 3D NPR | Blender bundled Python, registered asset files |
| `src/studio/modules/production/workflow.py` | Stage states, gate checks, hashes, approvals, rollback และ release decision | Production, Projects, media renderer |
| `src/studio/bootstrap.py` | Composition root สำหรับผูก interface กับ adapter จริง | ทุก module ในขั้นเริ่มระบบ |
| `schemas/` | JSON Schema ของ story, timeline, scene, manifest, asset/preview state, workflow state, VLM reviews และ QA report | stage validators, ไฟล์ใน `projects/` |
| `ui/pages/` | หน้า Library และ Studio สำหรับ presentation/navigation/local view state | `ui/services/` |
| `ui/services/catalog-api.js` | API repository กลางสำหรับ Library/Studio และ error normalization | HTTP catalog API |
| `ui/theme/` | Semantic design tokens และ responsive styles | ทุกหน้า UI |
| `ui/index.html` | App shell และ entry point | static HTTP adapter |
| `studio-workspace-spec.md` | สเปก UX/UI, page flow และ acceptance criteria ของเมนู Studio | frontend-design, ux-ui-design, frontend-architecture |
| `api-contract/studio/README.md` | สัญญา read-only HTTP API ของพื้นที่ Studio | HTTP controller, Catalog service, UI API client |
| `projects/<series>/` | source of truth ที่ผู้สร้างแก้ผ่าน IDE | validation, rendering |
| `library/defaults/` | คลังมาตรฐานกลาง (`defaults://`): animations (CC0), emotion/micro-behavior profiles, environment presets | `scene_loader.py`, `catalog`, `projects/` |
| `src/studio/domain/behavior_engine.py` | Pure-domain Human Behavior Engine (แยก Intent/Emotion ออกจาก Animation Runtime) | `production`, `scene_loader` |
| `src/studio/infrastructure/thai_neural_tts.py` | Thai Neural TTS (`edge-tts` ความเร็วธรรมชาติ 1.0x + fallback) | `bootstrap.py`, `SpeechSynthesizer` |
| `ui/components/vrm-inspector.js` | Interactive 3D WebGL VRM Inspector (`Three.js` + `@pixiv/three-vrm`) สำหรับทดสอบอารมณ์, ท่าทาง, สีหน้า, Micro-behavior | `ui/pages/studio.js` |
| `skills/` | ทักษะ 12 ด้าน: 7 Pipeline skills + 5 Film skills (`film-director`, `cinematographer`, `sound-designer`, `vfx-supervisor`, `film-critic`) | runtime ไม่โหลดสกิลเหล่านี้ |

## จุดเริ่มต้นและข้อมูล

- `studio.py` เป็น entry point แบบบาง เรียก CLI controller เท่านั้น
- `projects/last-train/series.json` ถือ canon และ style ของซีรีส์
- `episodes/<episode-id>/story_spec.json` ถือบทและรายการซีน
- `timeline.json` ถือเวลาที่อิงเฟรมจำนวนเต็ม
- `scenes/<scene-id>.json` ถือกล้อง แสง blocking และ asset references
- `build/` เป็น output ที่สร้างใหม่ได้ ไม่ใช่ source of truth
- `projects/catalog.sqlite3` เป็น read model ที่สร้างใหม่จาก episode JSON ได้

