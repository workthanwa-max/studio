# Studio Shared Defaults Library (`library/defaults/`)

คลังมาตรฐานกลางของ Studio สำหรับใช้ร่วมกันทุกโปรเจกต์ เพื่อไม่ต้องสร้างหรือผูกโมเดล ท่าทาง อารมณ์ และฉากพื้นฐานไว้กับเรื่องใดเรื่องหนึ่ง

## โครงสร้าง
- `manifest.json` — ทะเบียน Asset มาตรฐานกลาง (`defaults://...`)
- `animations/` — คลิปท่าทาง Humanoid มาตรฐาน (CC0 1.0 จาก KinemIQ / Quaternius Universal Animation Library) รองรับ VRM 1.0 & VRMA retargeting
- `behaviors/emotion-profiles.json` — พารามิเตอร์ Emotion State Machine (ความเร็วท่าทาง, แรงตึงกล้ามเนื้อ, การสบตา, Blend Shapes)
- `behaviors/micro-behaviors.json` — พฤติกรรมรอง (กะพริบตา, หายใจ, ถ่ายน้ำหนัก, กวาดสายตา)
- `environments/presets.json` — ค่าเริ่มต้นฉาก แสง บรรยากาศ และกล้อง
- `characters/` — พื้นที่วางหุ่น Base VRM 1.0 มาตรฐานของสตูดิโอ (เช่น `base-female.vrm`, `base-male.vrm` ที่สร้างเองจาก VRoid Studio / Blender)
