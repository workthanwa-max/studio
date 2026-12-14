(() => {
  const $ = (sel) => document.querySelector(sel);

  const WORKFLOW_STAGES = [
    {
      id: '0_plan',
      step: '00',
      title: 'วางโครงเรื่องและแผนงาน (Plan & Story Spec)',
      gate: 'Human Approval Gate',
      gateTone: 'warning',
      summary: 'กำหนด series.json, episode.json, story.json (ตัวละคร ฉาก บทพูด) และ timeline.json เบื้องต้น พร้อมตรวจสอบ schema และ frame invariants',
      inputs: ['series.json', 'episode.json', 'story.json', 'timeline.json'],
      outputs: ['build/project_state.json (READY → WAITING_APPROVAL → PASSED)'],
      checks: [
        'ตรวจ JSON Schema ของ story, episode และ timeline ครบทุกฟิลด์',
        'ตรวจความต่อเนื่องของ ID ตัวละคร/ฉาก และลำดับเฟรม (Integer frames + FPS)',
        'ต้องได้รับการอนุมัติจากผู้กำกับ (Human Approval) ก่อนปลดล็อกขั้นถัดไป',
      ],
      command: 'python3 studio.py movie init <episode-dir> && python3 studio.py movie approve <episode-dir> --stage 0',
    },
    {
      id: '1_audio',
      step: '01',
      title: 'สร้างเสียงพูดและวัดจังหวะ (Audio & Timing)',
      gate: 'WAV Timing Gate',
      gateTone: 'accent',
      summary: 'สังเคราะห์เสียงพูดภาษาไทยด้วย Thai Neural TTS ที่ความเร็วธรรมชาติ 1.0x (ไม่บีบเสียงด้วย atempo) แล้ววัดความยาว WAV จริงเพื่ออัปเดต timing ให้ตรงเฟรม',
      inputs: ['story.json (dialogue)', 'timeline.json'],
      outputs: ['audio/lines/*.wav', 'อัปเดต audio_ref + start_frame / end_frame ใน timeline.json'],
      checks: [
        'ความยาวเสียงพูดวัดจากไฟล์ WAV จริง 100% ป้องกันเสียงขาดหรือทับซ้อน',
        'บันทึกลง PostgreSQL (timeline_events) เพื่อใช้ซิงค์กับหน้าเล่นสด',
      ],
      command: 'python3 studio.py movie next <episode-dir>',
    },
    {
      id: '2_assets',
      step: '02',
      title: 'เตรียมและตรวจโมเดล 3D (Assets & VLM Review)',
      gate: 'Asset Manifest + VLM Gate',
      gateTone: 'accent',
      summary: 'ตรวจสอบไฟล์ตัวละคร (.vrm / .glb), สภาพแวดล้อม (.glb), props และ animation clips (.fbx / .vrma) รวมถึง library/defaults/',
      inputs: ['assets/manifest.json', 'ไฟล์ .vrm / .glb / .fbx'],
      outputs: ['build/asset_review.json', 'Thumbnail & Asset verification'],
      checks: [
        'ตรวจ path containment และ dependency ของทุก asset ใน manifest',
        'ตรวจ visual asset review report ที่ผูกกับ SHA-256 hash ของไฟล์โมเดล',
      ],
      command: 'python3 studio.py movie next <episode-dir>',
    },
    {
      id: '3_scenes',
      step: '03',
      title: 'จัดวางซีน กล้อง และเรนเดอร์พรีวิว (Scene Blocking & EEVEE Preview)',
      gate: 'Blender EEVEE Next',
      gateTone: 'accent',
      summary: 'ประกอบซีน 3 มิติด้วย Shared Blender Scene Loader: จัดวางตัวละคร (foot-to-ground), กล้อง, แสง, อารมณ์/การกะพริบตา และเรนเดอร์ภาพ keyframe ต้น/กลาง/ท้าย',
      inputs: ['scenes/*.json', 'timeline.json', 'library/defaults/*'],
      outputs: ['build/previews/<scene>-first|middle|last.png', 'build/render_plan.json'],
      checks: [
        'คำนวณ SHA-256 input hash แยกรายซีน (แก้ซีนหนึ่งไม่กระทบซีนที่ไม่ได้แก้)',
        'ใช้ Blender 4.5 LTS (EEVEE Next GPU) สร้างภาพพรีวิวอย่างรวดเร็ว',
      ],
      command: 'python3 studio.py movie next <episode-dir>',
    },
    {
      id: '4_preview',
      step: '04',
      title: 'ตรวจภาพพรีวิวก่อนเรนเดอร์จริง (Visual Review & Human Approval)',
      gate: 'VLM + Human Approval Gate',
      gateTone: 'warning',
      summary: 'ตรวจคุณภาพภาพ keyframe (แสง, มุมกล้อง, ตำแหน่งตัวละคร, props) พร้อมตรวจสอบในห้องพรีวิวสดแบบ 3D เรียลไทม์ก่อนสั่งเรนเดอร์ความละเอียดสูง',
      inputs: ['build/previews/*.png', 'ข้อมูล Timeline ในห้องพรีวิวสด'],
      outputs: ['build/visual_review.json', 'Human approval unlock'],
      checks: [
        'Visual Review report ต้องผ่าน JSON Schema และผูกกับ keyframe hash',
        'ต้องผ่านการอนุมัติจากคน (Human Approval) เพื่อป้องกันการเสียเวลา GPU เรนเดอร์ฟรี',
      ],
      command: 'python3 studio.py movie approve <episode-dir> --stage 4',
    },
    {
      id: '5_release',
      step: '05',
      title: 'เรนเดอร์ฉบับสมบูรณ์ รวมเสียง และ Release QA (Cycles + FFmpeg)',
      gate: 'Release QA Gate (-14 LUFS)',
      gateTone: 'success',
      summary: 'เรนเดอร์แต่ละซีนแบบ Chunked Rendering ด้วย Cycles + OptiX Denoiser, รวมเสียง WAV ตามเฟรม, ปรับความดังมาตรฐาน ebur128 และออกรายงาน QA',
      inputs: ['Approved Stage 4 state', 'audio/lines/*.wav', 'scenes/*.json'],
      outputs: ['build/scenes/*.mp4', 'audio/mix.wav', 'build/final_movie.mp4', 'build/qa_report.json'],
      checks: [
        'Loudness ~ -14 LUFS และ True Peak ≤ -1 dBTP',
        'ระยะคลาดเคลื่อนภาพและเสียงไม่เกิน 1 เฟรม (ffprobe verified)',
        'เมื่อผ่าน Stage 5 คลังภาพยนตร์และห้องพรีวิวสดจะเปิดให้ดู/ดาวน์โหลด MP4 ฉบับจริง',
      ],
      command: 'python3 studio.py movie next <episode-dir> && python3 studio.py movie verify <episode-dir>',
    },
  ];

  let activeStageId = '0_plan';

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  }

  function render() {
    const host = $('#workflowContent');
    if (!host) return;
    const selected = WORKFLOW_STAGES.find((s) => s.id === activeStageId) || WORKFLOW_STAGES[0];

    const stepperHtml = WORKFLOW_STAGES.map((s) => `
      <button type="button" class="wf-step-pill ${s.id === selected.id ? 'active' : ''}" data-stage-id="${s.id}">
        <span class="wf-step-num">${s.step}</span>
        <span class="wf-step-title">${esc(s.id)}</span>
        <span class="wf-step-gate wf-tone-${s.gateTone}">${esc(s.gate)}</span>
      </button>
    `).join('');

    const cardsHtml = WORKFLOW_STAGES.map((s) => `
      <article class="wf-stage-card ${s.id === selected.id ? 'selected' : ''}" data-stage-id="${s.id}">
        <div class="wf-stage-head">
          <span class="wf-step-num">${s.step}</span>
          <div>
            <span class="section-kicker">${esc(s.id)} · ${esc(s.gate)}</span>
            <h3>${esc(s.title)}</h3>
          </div>
        </div>
        <p>${esc(s.summary)}</p>
        <div class="wf-io-grid">
          <div>
            <strong>Input</strong>
            <ul>${s.inputs.map((i) => `<li><code>${esc(i)}</code></li>`).join('')}</ul>
          </div>
          <div>
            <strong>Output</strong>
            <ul>${s.outputs.map((o) => `<li><code>${esc(o)}</code></li>`).join('')}</ul>
          </div>
        </div>
        <div class="wf-checks">
          <strong>เงื่อนไขผ่านด่าน (Gate Checks)</strong>
          <ul>${s.checks.map((c) => `<li>${esc(c)}</li>`).join('')}</ul>
        </div>
        <div class="wf-cmd"><code>${esc(s.command)}</code></div>
      </article>
    `).join('');

    host.innerHTML = `
      <div class="wf-stepper" role="tablist" aria-label="ขั้นตอนการผลิต 1 เรื่อง">${stepperHtml}</div>
      <div class="wf-invariant-banner">
        <strong>กฎความถูกต้องอัตโนมัติ (SHA-256 Stale Propagation):</strong>
        ทุก Stage เก็บ Input Hash ใน <code>build/project_state.json</code> และซิงค์เข้า PostgreSQL — หากแก้ไขไฟล์ต้นทางของ Stage N ระบบจะทำเครื่องหมาย Stage N และทุก Stage ปลายน้ำเป็น <code>STALE</code> ทันที เพื่อป้องกันไฟล์เก่าปะปนกับฉบับใหม่
      </div>
      <div class="wf-stage-grid">${cardsHtml}</div>
    `;

    host.querySelectorAll('[data-stage-id]').forEach((el) => {
      el.addEventListener('click', () => {
        activeStageId = el.getAttribute('data-stage-id');
        render();
      });
    });
  }

  function show() {
    $('#workflowView')?.classList.remove('hidden');
    render();
  }

  function hide() {
    $('#workflowView')?.classList.add('hidden');
  }

  window.WorkflowPage = Object.freeze({ show, hide });
})();
