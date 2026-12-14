# สเปก UX/UI: เมนูสตูดิโอ

สถานะเอกสาร: **สเปกและ acceptance criteria สำหรับ implementation**
ขอบเขต: เพิ่มพื้นที่อ่านข้อมูลการผลิตของโปรเจ็กต์ โดยยังไม่เปลี่ยนโฟลว์คลังภาพยนตร์เดิม

## App Context และเป้าหมาย

- **App Context:** SaaS Workspace / Productivity สำหรับผู้สร้างหนังที่ต้องตรวจงานจาก IDE
- **User Role:** ผู้สร้าง/ผู้กำกับหนึ่งบทบาทใน MVP; เข้าอ่าน metadata, preview และ timeline ได้
- **Visual Profile:** **Profile A — Precision Production** เพราะข้อมูลสำคัญคือรายการ asset, เวลา และตำแหน่งที่ต้องตรวจให้ตรง
- **Theme:** คงธีมสว่างและ semantic tokens ปัจจุบัน; ใช้พื้นผิวเรียบกับเส้นแบ่งบาง, สีสถานะที่มีความหมาย และคอนทราสต์ WCAG AA
- **ข้อจำกัดสิทธิ์:** Studio เป็น read-only; ไม่มีการแก้บท/เวลา/ตำแหน่ง, สร้าง/ลบ asset, สั่ง render หรือดาวน์โหลดจากหน้า Studio

### 3 คำถามแกนกลาง

1. ผู้ใช้เข้ามาเพื่ออะไร: ตรวจองค์ประกอบของโปรเจ็กต์และความสัมพันธ์ระหว่างภาพ เสียง ซีน และเวลา
2. ต้องการข้อมูลอะไร: ภาพรวมเรื่อง/ตอน, บทพูดกับ timing, ตัวละคร/โมเดล, ฉาก และ timeline ที่รวมแทร็กไว้
3. ควรทำอะไรต่อ: เลือกโปรเจ็กต์ แล้วเปิดหมวดข้อมูลที่ต้องการตรวจ; กลับไปยังหมวดหรือโปรเจ็กต์ก่อนหน้าได้เสมอ

## Information Architecture

```text
ห้องสมุด
├── คลังภาพยนตร์     ดู/เล่น/ดาวน์โหลดไฟล์วิดีโอ ตามโฟลว์เดิม
└── สตูดิโอ           ดูข้อมูลการผลิตเท่านั้น
    └── รายการโปรเจ็กต์
        └── ภาพรวมโปรเจ็กต์
            ├── เนื้อเรื่อง
            ├── เสียงและเวลา
            ├── โมเดล
            ├── ฉาก
            └── รวมภาพ เสียง และจังหวะ
```

โปรเจ็กต์ใน Studio map กับ `projects/<series-id>` ปัจจุบัน โดย `series_id` เป็น project ID และ episodes เป็นตอนภายในโปรเจ็กต์นั้น ไม่สร้างคำเรียกใหม่ให้ผู้ใช้สับสน

## User Journey และ Page Flow

1. เปิดเมนู **สตูดิโอ** ใน navigation ของห้องสมุด
2. เห็นรายการโปรเจ็กต์ เรียงตามชื่อ; การ์ดแสดงชื่อเรื่อง, visual style, จำนวนตอน และระยะเวลารวมที่คำนวณจาก timeline
3. เลือกโปรเจ็กต์เพื่อเปิดหน้าภาพรวม มีการ์ดหมวดทั้งห้า
4. เลือกการ์ดเพื่อเปิดหน้ารายการของหมวดนั้น พร้อม breadcrumb `สตูดิโอ / โปรเจ็กต์ / หมวด` และทางกลับที่คง project context
5. ในหมวดที่มีข้อมูลระดับตอน เลือกตอนเพื่อกรองรายการ; ในหมวด timeline เลือกตอนเพื่อแสดง timeline ของตอนนั้น

### URL / Deep Link

- `?view=studio` — รายการโปรเจ็กต์
- `?view=studio&project=last-train` — ภาพรวมโปรเจ็กต์
- `?view=studio&project=last-train&area=story` — เนื้อเรื่อง
- `?view=studio&project=last-train&area=audio&episode=ep-001` — เสียงและเวลา/ตอน
- `?view=studio&project=last-train&area=models` — โมเดล
- `?view=studio&project=last-train&area=scenes&episode=ep-001` — ฉาก/ตอน
- `?view=studio&project=last-train&area=timeline&episode=ep-001` — timeline/ตอน

Back/Forward และ reload ต้องคืนหน้ากับตอนที่เลือกได้; URL ของคลังภาพยนตร์เดิมต้องทำงานต่อได้

## หน้าภาพรวมโปรเจ็กต์

มีข้อมูลบริบทโปรเจ็กต์หนึ่งส่วนและการ์ดหมวดห้าใบในพื้นที่นำทางหลัก ไม่เพิ่ม KPI strip หรือ card ซ้อน card การ์ดแต่ละใบมีไม่เกิน 3 จุดข้อมูล: ชื่อหมวด, จำนวนรายการจริง, สรุปสถานะ/คำอธิบายสั้น

| การ์ด | รายการเมื่อเปิด | สิ่งที่แสดง |
| --- | --- | --- |
| **เนื้อเรื่อง** | ภาพรวมโปรเจ็กต์และรายการตอน | setting/canon ที่มี, logline ต่อ episode, ลำดับตอน, จำนวนซีน; เลือกตอนเพื่ออ่านเรื่องย่อและบทพูด |
| **เสียงและเวลา** | รายการบทพูด/voice line ต่อ episode | ผู้พูด, ข้อความ, voice ID, ช่วงเฟรมและวินาที, audio file และสถานะ alignment; ถ้าไม่มีไฟล์ให้บอกตรง ๆ |
| **โมเดล** | รายการตัวละครและ asset กลาง | ชื่อตัวละคร, traits, asset ID/path/version; แยกโมเดลตัวละครออกจาก environment/prop ที่เป็น asset ประกอบ |
| **ฉาก** | รายการ scene ต่อ episode | scene ID/ชื่อ, ระยะเวลา, environment, ตัวละคร, camera preset, lighting preset และ blocking ที่มีใน scene spec |
| **รวมภาพ เสียง และจังหวะ** | timeline viewer ต่อ episode | ruler เวลา/เฟรม, แทร็กซีนภาพ, บทพูด/เสียง, เพลง/SFX และ subtitle; เลือก clip เพื่ออ่านรายละเอียดได้ |

ทุกหน้ามีเพียงข้อมูลที่สัมพันธ์กับหมวดนั้น ไม่แสดงตัวควบคุมแก้ไข, drag/drop, resize, delete, render หรือ save

## Timeline แบบดูอย่างเดียว

- จัดเป็น workspace เดียว: แถบเลือกตอนและเวลาอยู่ด้านบน; แถว track อยู่ใน canvas เดียว; รายละเอียด clip ที่เลือกอยู่ด้านล่างหรือแผงข้าง โดยไม่เพิ่ม dashboard ซ้อน
- **Video/Scenes:** scene block วางตาม `start_frame`/`end_frame`; แสดงชื่อ scene และใช้ scene spec ที่มีเพื่อบอกกล้อง/แสงเมื่อเลือก
- **Dialogue/Audio:** ใช้ event ที่อ้าง dialogue เป็น clip ตามเฟรม พร้อมชื่อผู้พูดและสถานะไฟล์; ถ้า `audio_ref` ว่าง แสดง `ยังไม่มีไฟล์เสียง` และห้ามวาด waveform ปลอม
- **BGM/SFX:** แสดงแทร็กว่างพร้อมข้อความ `ยังไม่มีข้อมูลเพลงหรือเสียงประกอบ` หาก schema ยังไม่มีรายการ
- **Subtitles:** clip จาก subtitle ที่มีใน timeline; ไม่มีข้อความให้แสดง empty lane แบบเรียบ
- แสดง ruler เป็นวินาทีและเฟรมตาม FPS; playhead/การเลือก clip เป็น interaction สำหรับอ่านเท่านั้น
- รองรับ zoom และเลื่อนแนวนอนเพื่ออ่านช่วงยาว 10–20 นาที; ไม่มี affordance ที่ทำให้เข้าใจว่าลากแล้วแก้เวลาได้
- Desktop: track labels คงที่ด้านซ้ายและ ruler/clip canvas เลื่อนได้; mobile: เปลี่ยนเป็นรายการเวลาเรียงแนวตั้งหรือ timeline แนวนอนที่เลื่อนได้โดยไม่ตัดชื่อ track

## Page States ที่ต้องออกแบบ

### Ideal

- รายการโปรเจ็กต์: แสดงข้อมูลจริงจาก catalog และปุ่มเปิดที่การ์ดทั้งใบใช้งานด้วยเมาส์/คีย์บอร์ดได้
- ภาพรวมโปรเจ็กต์: แสดง 5 หมวดชัดเจน; count เป็นค่าจริงและซ่อน count ที่เป็นศูนย์ในบริบทคอนเทนต์
- หมวด: แสดงรายการจริงพร้อมเลือกตอน/ดูรายละเอียดเมื่อเกี่ยวข้อง
- Timeline: แสดง block จาก frame data จริง พร้อมระบุ FPS และช่วงเวลารวม

### Loading

ใช้ skeleton ที่รักษาสัดส่วน list/card/timeline; เปลี่ยนเฉพาะพื้นที่ที่กำลังโหลด; ป้องกันการกดซ้ำระหว่างเปลี่ยน route โดยไม่ทำให้หน้าเดิมกระโดด

### Empty

- ไม่มีโปรเจ็กต์: ข้อความหนึ่งจุดว่าต้องเพิ่มโปรเจ็กต์ใน source directory; ไม่มีปุ่มสร้างเพราะ Studio เป็น read-only
- ไม่มี episode/scene/โมเดล/บทพูด: บอกหมวดและสิ่งที่ไม่มี ไม่แสดง KPI ศูนย์หลายตำแหน่ง
- ไม่มีเสียงหรือ artifact จริง: แสดงสถานะเฉพาะแถว/แทร็ก ไม่ซ้อนกล่อง empty ทั่วทั้งหน้า

### Error

ผิดพลาดโหลดรายการ: ข้อความสั้น ปุ่ม `ลองอีกครั้ง`, คง URL/context ไว้ และมีทางกลับรายการโปรเจ็กต์

### Partial / Offline

ถ้า metadata โหลดได้แต่ไฟล์ asset/audio/video หาย ให้แสดงข้อมูลส่วนอื่นต่อ พร้อม status `ไม่มีไฟล์` ตรงรายการ; ถ้า API offline และไม่มี cache ให้แสดง error พร้อม Retry (ไม่อ้างว่ามี stale data)

### Restricted

N/A ใน MVP เพราะมีผู้ใช้บทบาทเดียวและไม่มี auth/role gate; ทุกข้อมูลเป็น read-only ตาม product scope ไม่ใช่สถานะ permission locked

## Visual / UI Guardrails

- ใช้ semantic tokens ปัจจุบัน: canvas/surface/inset, primary/secondary/muted text, subtle/strong border, accent และ status semantic; ห้าม hardcode สีใน page script
- Profile A: surface flat, 1px hairline, spacing grid 4/8px, body อย่างน้อย 14px, metadata อย่างน้อย 12px ยกเว้นข้อจำกัดจำเป็น, tabular numerals สำหรับเวลา/เฟรม
- WCAG AA: ข้อความปกติ contrast ≥ 4.5:1; focus ring ชัด ≥ 3:1; keyboard navigation ครบ; reduced motion รองรับ
- Desktop ≥1024: persistent sidebar 240–260px; tablet 768–1023: navigation rail 72–80px และยังคงข้อมูลสองคอลัมน์; mobile <768: top header พร้อมทางเลือก navigation ที่เข้าถึงได้ (ห้ามซ่อนเมนู Studio)
- touch target อย่างน้อย 44×44px; ไม่แสดงไอคอนตกแต่ง/จุดสถานะปลอม; card แยกด้วย gap 12–16px; หลีกเลี่ยง gradient และ shadow หนัก
- 2–3 โซนหลักต่อหน้า; card มีข้อมูลไม่เกิน 3–4 จุด; timeline tracks นับเป็น canvas เดียว

## Terminology

| Concept | Preferred term | หลีกเลี่ยง |
| --- | --- | --- |
| Studio workspace | สตูดิโอ | Production dashboard |
| Project | โปรเจ็กต์ | เรื่อง/ซีรีส์ปะปนกัน |
| Episode | ตอน | Episode ใน microcopy ผู้ใช้ |
| Scene | ซีน (ใช้สม่ำเสมอใน UI) | ฉาก/ช็อตสลับความหมาย |
| Event timing from spec | เวลาที่กำหนด | เวลาเสียงจริง / align แล้ว |
| Missing file | ยังไม่มีไฟล์เสียง/โมเดล/วิดีโอ ตามชนิด | พร้อมใช้งาน เมื่อไม่มี artifact |

## ข้อมูลจริงและข้อจำกัดปัจจุบัน

- โปรเจ็กต์ปัจจุบันแทนด้วย series JSON; episode JSON, story spec, timeline, scene spec และ asset manifest เป็น source of truth
- timeline เก็บเวลาเป็น frame; event มี subtitle และ `audio_ref` แต่ตัวอย่างปัจจุบันไม่มีไฟล์เสียงและไม่มี word/phoneme alignment
- asset manifest มี character/environment/prop references แต่ไฟล์ asset จริงยังไม่ครบ; Studio ต้องแสดงความต่างระหว่าง manifest reference กับไฟล์ที่ตรวจพบ
- BGM/SFX track schema, waveform, model preview และ production art assets ยังไม่มี; starter Pillow/FFmpeg renderer สร้าง pixel-art preview MP4 จาก metadata ได้ แต่ UI ต้องไม่แสดงเหมือนเป็นโมเดล/ไฟล์เสียงจริง
- timeline data ของแต่ละ episode เป็น local time; ใช้ scene ordering/episode timeline ในการวางรวม และระวังไม่บวกเวลารวมซ้ำสองครั้ง

## Client / API Boundary

- `ui/pages/studio.js`: presentation, navigation และ local selected-clip state เท่านั้น
- `ui/services/catalog-api.js`: ทุก API call และ error normalization ของ Library/Studio; ห้ามเรียก `fetch` ใน page
- Backend Catalog service เป็น read-model API; เพิ่ม typed DTOs/endpoints แยกข้อมูลโปรเจ็กต์, story, audio/timing, models, scenes และ timeline ตามการโหลดที่ต้องใช้
- ฝั่ง server เปิดเฉพาะ GET สำหรับ Studio; ไม่เพิ่ม mutation endpoint; ตรวจ project/episode IDs และ path containment ที่ backend
- UI ซ่อนปุ่มไม่ใช่ security boundary; backend ต้องไม่มี write route ใน feature นี้

## Acceptance Criteria สำหรับรอบ implementation ถัดไป

1. เมนู **สตูดิโอ** เข้าถึงได้บน desktop, tablet และ mobile; เมนู **คลังภาพยนตร์** เดิมยังทำงาน
2. เลือกโปรเจ็กต์แล้วพบการ์ดครบ 5 ใบตามชื่อ/ขอบเขตข้างต้น; แต่ละใบพาไปหน้ารายการของหมวดที่ตรงกัน
3. ทุก category และ selected episode สะท้อนใน URL; refresh และ browser Back/Forward คืน state ถูกต้อง
4. story/episode, timing, model, scene และ timeline แสดงจาก source data จริง; missing media ระบุชัด ไม่สร้างข้อมูลปลอม
5. timeline รวม scene และ event ตาม frame ranges ได้ถูกต้องที่ FPS ของ episode; tracks ไม่มี edit affordances
6. Studio มี read-only behavior และไม่มี write/render/download action; คลังวิดีโอเดิมยังคงการดู/ดาวน์โหลดแยกจาก Studio
7. loading/empty/error/partial/offline/restricted states ครบตาม applicability; ไม่มี stacked empty states
8. ผ่าน responsive review ที่ 360px, 768px, 1024px และ desktop; keyboard/focus/contrast checks ผ่าน

## Implementation Plan

1. ขยาย Catalog read DTO/service จาก ProjectService ให้ aggregate series + episodes + scene/timeline/asset metadata โดยไม่ query ข้าม module
2. เพิ่ม read-only GET routes และ typed client methods; จัดการ path/ID validation ที่ backend
3. เพิ่ม Studio list/dashboard/category page flow และ URL states; คงหน้า library ไว้
4. ทำ story/audio/models/scenes lists จาก data contract ปัจจุบัน พร้อม empty/missing states
5. สร้าง timeline viewer แบบไม่แก้ไข ใช้ pixel-per-second scale, ruler, lanes และ selected-clip details
6. ปรับ responsive/navigation และ keyboard interactions ตาม breakpoints
7. ตรวจ flow spec, UI anti-slop, frontend boundaries, contrast, responsive, accessibility และเอกสารก่อนส่งมอบ
