# Project Scripts & Operations Guide

> อัปเดตล่าสุด: 2026-12-12 | Task Runner หลัก: Python CLI

## 🟢 Development

- `cd /home/se-sskru/Thanwa/studio && python3 -m src.studio.interfaces.http.server --port 8765` — เปิด viewer ที่ `http://127.0.0.1:8765`; bind localhost ตามค่าเริ่มต้น; หยุดด้วย Ctrl+C.
- Viewer มีเมนูคลังภาพยนตร์และ Studio แบบ read-only; Studio API contract อยู่ที่ `api-contract/studio/README.md`.
- เครื่องมือต้องมี Python 3.11+, Pillow, jsonschema, FFmpeg และ ffprobe; ติดตั้ง Python dependencies ด้วย `python3 -m pip install -r requirements.txt`.
- `python3 studio.py validate projects/<series>/episodes/<episode>` — โหลดและตรวจ contract/references/frame ranges; ใช้ก่อนวางแผน render; ไม่มี side effect นอกจากอ่านไฟล์.
- `python3 studio.py plan projects/<series>/episodes/<episode>` — สร้าง `build/render-plan.json`; ซีนที่ artifact ยังไม่มีหรือ hash เปลี่ยนถูกระบุ `render`.

## 🔵 Production & Build

- `python3 studio.py movie init <episode-dir>` — สร้าง `build/project_state.json`; stage 0 เริ่ม READY และ stages ต่อมาถูก LOCKED.
- `python3 studio.py movie status <episode-dir>` — แสดงทุก stage และ next action ที่อนุญาต.
- `python3 studio.py movie next <episode-dir>` — รันเฉพาะ stage ถัดไปที่ READY; หยุดที่ approval checkpoint หรือ gate failure.
- `python3 studio.py movie asset-review-template <episode-dir>` — หลังมีไฟล์ manifest และ PNG thumbnails ครบ สร้าง hash-bound VLM template ที่ `projects/<series>/assets/asset-review.template.json`; บันทึกผล VLM เป็น `asset-review.json` ก่อน Stage 2 verify.
- `python3 studio.py movie verify <episode-dir> --stage <0-5>` — รัน schema, file, ffprobe/ffmpeg, thumbnail/VLM และ release validators; หากไม่ผ่านบันทึก FAILED และ error.
- `python3 studio.py movie approve <episode-dir> --stage 0|4` — บันทึก human checkpoint หลัง gate ผ่านเท่านั้น.
- `python3 studio.py movie rollback <episode-dir> --to <0-5>` — รีเซ็ต stage นั้นและทำ stages ปลายน้ำเป็น STALE.
- `python3 studio.py movie check-drift <episode-dir>` — เทียบ SHA-256 และทำ stages ปลายน้ำเป็น STALE เมื่อ input เปลี่ยน.
- `python3 studio.py movie preview <episode-dir> [--scene <scene-id>]` — สร้าง PNG ต้น/กลาง/ท้ายจาก scene script โดยไม่ encode วิดีโอ พร้อม `visual-review.template.json` และ SHA-256 ต่อซีน; VLM ตรวจครบแล้วให้ส่งผลที่ตรงกับ hash เป็น `visual-review.json` ก่อน Stage 4 verify.
- `python3 studio.py movie render <episode-dir> [--scene <scene-id>]` — เรนเดอร์เฉพาะซีนหลังอนุมัติ Stage 4; ไม่รวมเสียง.
- `python3 studio.py movie mux <episode-dir>` — ตรวจ hash/ความละเอียด/FPS/ระยะเวลาของ MP4 ทุกซีน, จัดเสียง WAV ตามเฟรม, รวมวิดีโอ, วัด loudness/peak และเขียน `build/qa_report.json`.
- `python3 studio.py render-episode <episode-dir>` — alias สำหรับ render ทุกซีน; ต้องผ่าน Stage 4 approval เช่นเดียวกัน.

แต่ละ gate มีจำนวน verify attempts สูงสุด 3 ครั้ง; ใช้ `movie rollback` เพื่อเริ่มการตรวจใหม่หลังแก้ปัญหาเกินกำหนด. State และ media ชั่วคราวถูกเขียนใน `build/.tmp/` ก่อน commit.

## 🔴 Database

- `python3 studio.py catalog <episode-dir>` — สร้าง/อัปเดต `projects/catalog.sqlite3`; เป็น read model ที่ลบและ rebuild ได้จาก source JSON.
- ยังไม่มี migration runner; schema ปัจจุบัน bootstrap ด้วย `CREATE TABLE IF NOT EXISTS`.

## 🟠 DevOps & QA

- โปรเจ็กต์ตัวอย่างยังไม่มี WAV, asset source files/thumbnails และ Python scene scripts จึงยังไปไม่ถึง full render จนกว่าจะเติม artifacts เหล่านี้ผ่าน gates.
- `ffmpeg -version` — ตรวจเวอร์ชัน FFmpeg ที่ renderer ใช้.

