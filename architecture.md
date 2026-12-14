# System Architecture — Studio Code-Driven Cinema

> อัปเดตล่าสุด: 2026-12-13

## 1. รูปแบบสถาปัตยกรรม (Architectural Style)

Studio ออกแบบด้วยรูปแบบ **Modular Monolith + Hexagonal Architecture (Ports & Adapters) + CQRS-lite Read Model + Asynchronous PostgreSQL Job Queue** เพื่อแยกขอบเขตทางธุรกิจและโครงสร้างพื้นฐานให้ขาดจากกัน ดูแลง่ายใน process เดียว และสามารถเปลี่ยน engine (TTS, 3D Renderer, Database) ได้โดยไม่กระทบ Business Rules

```text
Git / Project JSON Specs + library/defaults/ (Immutable Base VRM 1.0, Voices, Actions, Atmosphere)
        │
        ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 1. Interfaces / Presentation Layer                                           │
│    • CLI Controller (studio.py)    • HTTP Server (server.py, ETag/304)       │
│    • Static Web UI (Library · Studio · Live Play · Architecture · Workflow)  │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 2. Bounded Application Modules (Use Cases & Orchestration)                   │
│    • Projects (Validation + Isolated Character Factory)                      │
│    • Production & Workflow (6-Stage Hard Gate + SHA-256 Stale + RenderWorker)│
│    • Catalog (Read Model, Compiled IR, Director Audit, Defaults Catalog)     │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ 3. Pure Domain Core & Outbound Ports (Zero Infrastructure Imports)           │
│    • Unified Scene/Shot IR v2 (scene_ir.py)   • Behavior Engine              │
│    • Nolan Director Audit (director_audit.py) • T-Pose Gate (pose_gate.py)   │
│    • Ports: ProjectRepo, RenderRepo, MediaRenderer, SpeechSynthesizer,       │
│             CatalogRepo, ReleasePolicy                                       │
└──────────────────────────────────────┬───────────────────────────────────────┘
                                       ▲ (Dependency Inversion via bootstrap.py)
┌──────────────────────────────────────┴───────────────────────────────────────┐
│ 4. Infrastructure Adapters & External Runtimes                               │
│    • PostgreSQL 16 (Docker :55432) — Timing, Metadata, Stages & render_jobs  │
│    • F5-TTS Thai (Local RTX 4060 Ti GPU) + Edge-TTS Fallback + WAV Lip-Sync  │
│    • Blender 4.5 LTS (EEVEE Next Preview + Cycles/OptiX + .blend Cache)      │
│    • FFmpeg Finalizer (Sidechain Ducking, -14 LUFS QA, SRT Subtitles, LUT)   │
└──────────────────────────────────────────────────────────────────────────────┘
```

**กฎทิศทางการพึ่งพา (Dependency Rule):**
`interfaces → modules/*/service.py → domain / application/ports.py ← infrastructure adapters`
โดยมี `src/studio/bootstrap.py` เป็น **Composition Root** เพียงจุดเดียวที่เลือก Adapter จริงตาม environment

---

## 2. เลเยอร์และความรับผิดชอบ (Layers & Guardrails)

| เลเยอร์ | ไฟล์ / โฟลเดอร์หลัก | ความรับผิดชอบ | ข้อห้าม (Boundary Guardrails) |
| --- | --- | --- | --- |
| **Interfaces** | `interfaces/cli/controller.py`, `interfaces/http/server.py`, `ui/*` | รับคำสั่ง HTTP/CLI, ตรวจรูปแบบ ID/Path containment, แคช 3D asset (`ETag`/`304`), แสดงผล SPA 5 หน้า | ห้ามมี business logic, ห้ามเขียน SQL, ห้ามอ่านไฟล์โปรเจ็กต์ตรงใน UI |
| **Modules (Use Cases)** | `modules/projects/`, `modules/production/`, `modules/catalog/` | ประสานงาน 6-Stage Gate, Character Cloning, Audio-First Timing, Background Render Worker, Read Model | ห้ามรู้จัก HTTP/CLI, ห้ามเขียน SQL ตรง, ห้ามเรียก subprocess renderer เอง |
| **Domain & Ports** | `domain/*.py`, `application/ports.py` | Models, Deterministic Hash, Unified Scene/Shot IR v2, Behavior Engine, Nolan Audit, T-Pose Gate, Protocols | ห้าม import database, filesystem, network หรือ framework ใดๆ |
| **Infrastructure** | `infrastructure/*.py`, `infrastructure/blender/*` | PostgreSQL Catalog & Render Queue, JSON Filesystem, F5-TTS Thai GPU, Edge-TTS, WAV Lip-Sync, Blender 4.5, FFmpeg | ห้ามถือครอง business rules, ห้ามเก็บไฟล์วิดีโอ/เสียง Binary ลง DB |
| **Composition Root** | `src/studio/bootstrap.py` | เลือก PostgreSQL (หรือ SQLite fallback) และ F5-TTS GPU (หรือ Edge-TTS fallback) จุดเดียว | ห้ามมี business logic หรือ state machine |

---

## 3. ขอบเขตโมดูลและความเป็นเจ้าของ (Bounded Modules)

1. **Projects (`modules/projects/`)**:
   - เจ้าของ `series.json`, `episode.json`, `story_spec.json`, `timeline.json`, `scenes/*.json` และ `assets/manifest.json`
   - `character_factory.py`: โคลนตัวละครเฉพาะเรื่องจาก **Immutable Base VRM 1.0** (`library/defaults/characters/`) พร้อมตรวจ SHA-256 integrity และกำหนด `character_profile.json` (Thai Appearance + Voice Profile) เพื่อไม่ให้กระทบโมเดลตั้งต้น
2. **Production & Workflow (`modules/production/`)**:
   - เจ้าของ 6-Stage Hard-Gated State Machine (`0_plan`, `1_audio`, `2_assets`, `3_scenes`, `4_preview`, `5_release`) ใน `build/project_state.json`
   - ทุก Stage เก็บ SHA-256 input hash หากต้นทางเปลี่ยนจะทำเครื่องหมาย `STALE` ไล่ลงทุก Stage ปลายน้ำอัตโนมัติ
   - `audio.py`: สังเคราะห์เสียงและล็อกเฟรมแบบ Audio-First + เสียงบรรยากาศตรงระดับเฟรม
   - `worker.py`: Background Render Worker ดึงคิวงานจากตาราง `render_jobs` ใน PostgreSQL ด้วย `FOR UPDATE SKIP LOCKED`
3. **Domain Core (`domain/`)**:
   - `scene_ir.py`: คอมไพล์โปรเจ็กต์เป็น **Unified Scene/Shot IR v2** (`shots[]`, `actors[]`, `viseme_keyframes[]`, `lighting`) ใช้ร่วมกันทั้ง Three.js และ Blender
   - `director_audit.py` + `pose_gate.py`: ตรวจสอบอัตโนมัติตาม **Christopher Nolan 6 Iron Laws** (The Watcher POV, Dead Air ≤ `0.60s`, Motivated Action & T-Pose Gate, Dynamic Object Focus, Emotional Truth)
4. **Catalog (`modules/catalog/`)**:
   - สร้าง Read Model ใน PostgreSQL, คำนวณ WAV RMS Lip-Sync (`audio_lipsync.py`), ให้บริการ `/api/studio/defaults/catalog` และตรวจ `ReleasePolicy` ก่อนเปิดดาวน์โหลด MP4
5. **UI Client (`ui/`)**:
   - แยก API Access ไว้ใน `ui/services/catalog-api.js` และแยกหน้า Presentation เป็น 5 มุมมอง: **คลังภาพยนตร์**, **สตูดิโอ**, **ห้องพรีวิวสด** (Three.js + `@pixiv/three-vrm`, Multi-Character, 5-Finger Pose, Hand-Socket Prop, Atmosphere Fog/Particles, Real-time Sidechain Ambience, Synced Timeline + Playhead, Nolan HUD, PostgreSQL Render Queue), **สถาปัตยกรรม** (Diagram/List), และ **ขั้นตอนการทำงาน**

---

## 4. กลยุทธ์การเก็บข้อมูล (Persistence Strategy)

| แหล่งเก็บข้อมูล | ข้อมูลที่เก็บ | เหตุผลเชิงวิศวกรรม |
| --- | --- | --- |
| **Git / Filesystem** | `series.json`, `story_spec.json`, `timeline.json`, `scenes/*.json`, `manifest.json`, ไฟล์ `.vrm`, `.glb`, `.wav`, `.mp4` | เป็น Content Source of Truth ที่ diff/review/ย้อนเวอร์ชันได้ และไม่ทำให้ฐานข้อมูลบวมจากไฟล์ media |
| **PostgreSQL 16 (Docker `:55432`)** | ตาราง `series`, `episodes`, `scenes`, `timeline_events`, `workflow_stages`, `render_jobs` | เก็บ Timing (frame/sec), Metadata, Camera/Lighting/Blocking JSON, Stage State และคิวงานเรนเดอร์ด้วย ACID transaction (**ห้ามเก็บ Binary วิดีโอลง DB**) |

---

## 5. ท่อผลิตสื่อ (Code-to-Video Media Pipeline)

1. **AI Voice & Lip-Sync**: `F5ThaiSpeechSynthesizer` (รัน Local บน **RTX 4060 Ti** ด้วย Zero-Shot Thai Voice Cloning + Analog Warmth + Watcher Reverb) หรือ Edge-TTS Fallback → `audio_lipsync.py` วิเคราะห์คลื่นเสียง WAV จริงสร้างคีย์เฟรมสระไทย + ช่วงหยุดหายใจ (`sil`) เฟรมต่อเฟรม
2. **3D Preview & Render**: Blender 4.5 LTS (`scene_loader.py` + `camera_rig.py` + `cache_manager.py`) ใช้ **EEVEE Next** สำหรับ Stage 3/4 Keyframe Previews และ **Cycles + OptiX** สำหรับ Stage 5 Production Render (ปิด inverted-hull outline บนโมเดลสมจริง VRM 1.0 และรองรับฉาก 3-Wall Soundstage `.glb`)
3. **Post-Production Mastering (`ffmpeg_finalizer.py`)**: Sidechain Audio Ducking (`sidechaincompress` กดเสียงบรรยากาศเมื่อคนพูด), Two-Pass `loudnorm` (`-14 LUFS`, True Peak `≤ -1 dBTP`), สร้างและฝังซับไตเติลไทย (`mov_text` จาก `.srt`), รองรับ 3D LUT `.cube` และตรวจ QA ด้วย `ebur128` + `ffprobe` (คลาดเคลื่อนไม่เกิน 1 เฟรม)

---

## 6. บันทึกการตัดสินใจเชิงสถาปัตยกรรม (ADR)

| วันที่ | การตัดสินใจ | เหตุผลและ Trade-off |
| --- | --- | --- |
| 2026-12-12 | Modular Monolith + 3 Bounded Domains | รักษาขอบเขตไม่ query ข้ามโดเมน ขณะที่ยังพัฒนาและทดสอบง่ายใน process เดียว |
| 2026-12-12 | Git/JSON เป็น Source of Truth + Read Model Projection | diff/review/rollback บทและซีนได้ด้วย Git; Read Model สร้างซ้ำได้เสมอ |
| 2026-12-13 | PostgreSQL 16 (Docker `:55432`) สำหรับ Timing, Metadata & `render_jobs` | ได้ความแม่นยำ ACID และคิวงานแบบ `FOR UPDATE SKIP LOCKED` โดยไม่เก็บ binary วิดีโอลง DB |
| 2026-12-13 | Unified Scene/Shot IR v2 + Audio-Driven WAV Lip-Sync | ลดช่องว่าง WYSIWYG ระหว่าง Three.js Live Preview กับ Blender Render และขยับปากตรงคลื่นเสียง WAV จริง |
| 2026-12-13 | Immutable Base VRM 1.0 + Isolated Character Factory | ป้องกันโมเดลตั้งต้นเสียหายเมื่อสร้างตัวละครใหม่ในแต่ละเรื่อง พร้อมตรวจ SHA-256 |
| 2026-12-13 | Local GPU F5-TTS Thai (`RTX 4060 Ti`) + FFmpeg Sidechain Ducking/SRT | ได้เสียงไทยธรรมชาติแบบ Zero-Shot Voice Cloning ฟรีไม่จำกัด และระบบเสียงมาสเตอร์ระดับภาพยนตร์ |
| 2026-12-13 | ปฏิรูปฝั่ง Graphics & Directing (Vertical Slice): EEVEE Next + AgX + Compositor, Full-Room Anchored `.blend` Stages (180° Rule), Cosine-Smoothed Lip-Sync, Multi-Emotion F5-TTS Bank, Dramatic Beat Pacing (`≤ 2.5s`) และ Contact Sheet Gate | แก้ Architectural Imbalance ระหว่าง Backend ที่แข็งแรงกับคุณภาพภาพ/การกำกับ โดยแช่แข็งระบบหลังบ้านแล้วอัปเกรด LookDev, Spatial Anchors และ Visual Inspection จริง |
