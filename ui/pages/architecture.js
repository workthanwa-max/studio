(() => {
  const $ = (sel) => document.querySelector(sel);

  const ARCH_NODES = [
    {
      id: 'ui',
      layer: 'interfaces',
      title: 'Static Web UI (5 Views)',
      subtitle: 'Three.js + VRM · Timeline Sync · Nolan HUD',
      x: 36, y: 28, w: 265, h: 74,
      tone: 'accent',
      owns: 'คลังภาพยนตร์, สตูดิโอ, ห้องพรีวิวสด (Multi-Char 3D, 5-Finger, Hand-Socket Prop, Atmosphere, Sidechain Ambience, Timeline Sync, Render Queue), สถาปัตยกรรม และ Workflow',
      forbids: 'ห้ามเรียก SQL หรืออ่านไฟล์โปรเจ็กต์ตรง ต้องผ่าน /api/* และ ui/services/catalog-api.js เท่านั้น',
      files: ['ui/index.html', 'ui/app.js', 'ui/pages/realtime.js', 'ui/pages/architecture.js', 'ui/services/catalog-api.js'],
    },
    {
      id: 'http-cli',
      layer: 'interfaces',
      title: 'HTTP Server & CLI Controller',
      subtitle: 'server.py (ETag/304) · controller.py',
      x: 335, y: 28, w: 265, h: 74,
      tone: 'accent',
      owns: 'รับ HTTP/CLI request, ตรวจรูปแบบ ID/Path containment, แคช 3D asset (ETag/304), จัดการคิวงาน POST /api/studio/render-jobs และ stream สื่อ',
      forbids: 'ห้ามมี business logic, SQL หรือเรียก subprocess renderer โดยตรง',
      files: ['src/studio/interfaces/http/server.py', 'src/studio/interfaces/cli/controller.py'],
    },
    {
      id: 'bootstrap',
      layer: 'composition',
      title: 'Composition Root (bootstrap.py)',
      subtitle: 'เลือก Adapter จริงจุดเดียว',
      x: 634, y: 28, w: 230, h: 74,
      tone: 'neutral',
      owns: 'ผูก Services เข้ากับ Adapters จริง: เลือก PostgreSQL Docker (หรือ SQLite fallback) และ F5-TTS GPU (หรือ Edge-TTS fallback)',
      forbids: 'ห้ามมี business logic หรือ state machine',
      files: ['src/studio/bootstrap.py'],
    },
    {
      id: 'projects-svc',
      layer: 'modules',
      title: 'Projects & Character Factory',
      subtitle: 'modules/projects/ · SHA-256 Base VRM',
      x: 36, y: 146, w: 205, h: 76,
      tone: 'primary',
      owns: 'เจ้าของ series, episode, story, scenes, manifest validation และโคลนตัวละครแยกจาก Immutable Base VRM 1.0 พร้อม Thai Appearance Preset',
      forbids: 'ไม่รู้จัก HTTP/CLI หรือ SQL และห้ามแก้ไฟล์ใน library/defaults/',
      files: ['src/studio/modules/projects/service.py', 'src/studio/modules/projects/character_factory.py'],
    },
    {
      id: 'production-svc',
      layer: 'modules',
      title: 'Production, Workflow & Worker',
      subtitle: '6-Stage Gate · Audio-First · RenderWorker',
      x: 261, y: 146, w: 220, h: 76,
      tone: 'primary',
      owns: '6-Stage Hard Gate State Machine, SHA-256 Stale Propagation, Audio-First Timing และ Background Render Worker (FOR UPDATE SKIP LOCKED)',
      forbids: 'ห้ามเรียก Blender/FFmpeg subprocess เอง ต้องผ่าน MediaRenderer / SpeechSynthesizer port',
      files: ['src/studio/modules/production/workflow.py', 'src/studio/modules/production/audio.py', 'src/studio/modules/production/worker.py'],
    },
    {
      id: 'catalog-svc',
      layer: 'modules',
      title: 'Catalog, Compiled IR & Audit',
      subtitle: 'modules/catalog/ · Read Model',
      x: 501, y: 146, w: 210, h: 76,
      tone: 'primary',
      owns: 'สร้าง PostgreSQL Read Model, คอมไพล์ Unified Scene IR + WAV Lip-Sync, บริการ Defaults Catalog และตรวจ ReleasePolicy',
      forbids: 'ห้ามเป็น Source of Truth ของบท/ซีน หรือ query ตารางของโมดูลอื่นตรง',
      files: ['src/studio/modules/catalog/service.py'],
    },
    {
      id: 'domain-ports',
      layer: 'domain',
      title: 'Pure Domain Core & Outbound Ports',
      subtitle: 'Unified Scene/Shot IR v2 · Nolan Audit · T-Pose Gate · Behavior Engine · Ports',
      x: 36, y: 262, w: 828, h: 64,
      tone: 'success',
      owns: 'Typed Models, Deterministic Scene Hash, Unified Scene/Shot IR v2 (ใช้ร่วมกันทั้ง Three.js และ Blender), Nolan 6 Iron-Law Audit, T-Pose Gate และ Protocol Ports',
      forbids: 'ห้าม import infrastructure, database, filesystem หรือ network library ใดๆ',
      files: ['src/studio/domain/scene_ir.py', 'src/studio/domain/director_audit.py', 'src/studio/domain/pose_gate.py', 'src/studio/domain/behavior_engine.py', 'src/studio/application/ports.py'],
    },
    {
      id: 'json-repo',
      layer: 'infra',
      title: 'Git/JSON & Defaults Library',
      subtitle: 'projects/* · library/defaults/*',
      x: 36, y: 368, w: 195, h: 84,
      tone: 'warning',
      owns: 'Content Source of Truth (JSON specs + ไฟล์ .vrm/.glb/.wav/.mp4) และคลังตั้งต้น (VRM 1.0, 8 Voices, 14 Actions, 6 Atmospheres, 5 Thai Presets)',
      forbids: 'ไม่เก็บสถานะ query/queue ซ้ำซ้อนของ viewer',
      files: ['src/studio/infrastructure/filesystem.py', 'library/defaults/manifest.json'],
    },
    {
      id: 'postgres-repo',
      layer: 'infra',
      title: 'PostgreSQL 16 (Docker :55432)',
      subtitle: 'Catalog + Timing + render_jobs',
      x: 248, y: 368, w: 205, h: 84,
      tone: 'warning',
      owns: 'เก็บ series, episodes, scenes, timeline_events, workflow_stages และ render_jobs (ACID + FOR UPDATE SKIP LOCKED)',
      forbids: 'ห้ามเก็บไฟล์วิดีโอ/เสียง Binary (BLOB) ลงฐานข้อมูล เก็บเฉพาะ path + metadata',
      files: ['src/studio/infrastructure/postgres_catalog.py', 'src/studio/infrastructure/postgres_render_jobs.py', 'docker-compose.yml'],
    },
    {
      id: 'tts-infra',
      layer: 'infra',
      title: 'F5-TTS Thai (RTX 4060 Ti)',
      subtitle: 'Zero-Shot Voice + WAV Lip-Sync',
      x: 470, y: 368, w: 190, h: 84,
      tone: 'warning',
      owns: 'สังเคราะห์เสียงไทยธรรมชาติบน GPU (F5-TTS Thai + Edge-TTS fallback) พร้อม Watcher Reverb และวิเคราะห์ WAV RMS Lip-Sync เฟรมต่อเฟรม',
      forbids: 'ห้ามมีคำภาษาอังกฤษปนในบทพูดไทย (Fail-Closed)',
      files: ['src/studio/infrastructure/f5_thai_tts.py', 'src/studio/infrastructure/thai_neural_tts.py', 'src/studio/infrastructure/audio_lipsync.py'],
    },
    {
      id: 'media-infra',
      layer: 'infra',
      title: 'Blender 4.5 + FFmpeg Master',
      subtitle: 'EEVEE/Cycles · Ducking · SRT/LUT',
      x: 677, y: 368, w: 187, h: 84,
      tone: 'warning',
      owns: '3-Wall Soundstage GLB, EEVEE Next Preview, Cycles+OptiX, .blend Cache, FFmpeg Sidechain Ducking, -14 LUFS QA และ Thai SRT Subtitles',
      forbids: 'ห้ามถือครอง business rules หรือข้าม Approval Gates',
      files: ['src/studio/infrastructure/blender_npr_renderer.py', 'src/studio/infrastructure/blender/scene_loader.py', 'src/studio/infrastructure/ffmpeg_finalizer.py'],
    },
  ];

  const LAYER_ROWS = [
    {
      layer: '1. Interfaces & Presentation',
      modules: 'ui/*, interfaces/http/server.py, interfaces/cli/controller.py',
      responsibility: 'รับคำสั่ง HTTP/CLI, ตรวจ ID/Path containment, แคช 3D asset (ETag/304), แสดงผล 5 หน้าหลัก และส่งคิวงาน Render Jobs',
      forbidden: 'ห้ามมี business logic, SQL หรืออ่านไฟล์โปรเจ็กต์ตรงใน UI',
    },
    {
      layer: '2. Bounded Application Modules',
      modules: 'modules/projects, modules/production, modules/catalog',
      responsibility: 'จัดการ Use Cases, 6-Stage Hard Gate, Isolated Character Factory, Audio-First Timing, Background Render Worker และ Read Model',
      forbidden: 'ห้ามรู้จัก HTTP/CLI, ห้ามเขียน SQL ตรง และห้ามเรียก subprocess renderer เอง',
    },
    {
      layer: '3. Pure Domain Core & Ports',
      modules: 'domain/* (scene_ir, director_audit, pose_gate, behavior_engine), application/ports.py',
      responsibility: 'Typed Models, Deterministic Hash, Unified Scene/Shot IR v2 (shared by Three.js & Blender), Nolan Audit, T-Pose Gate และ Protocols',
      forbidden: 'ห้าม import infrastructure, database, filesystem หรือ network library',
    },
    {
      layer: '4. Infrastructure Adapters',
      modules: 'infrastructure/* (Postgres, F5-TTS GPU, WAV Lip-Sync, Blender 4.5, FFmpeg)',
      responsibility: 'Implement Ports: PostgreSQL 16 (Timing/Metadata/Queue), F5-TTS Thai บน RTX 4060 Ti, Blender EEVEE/Cycles + .blend Cache, FFmpeg Ducking/SRT/LUT',
      forbidden: 'ห้ามถือครอง business rules และห้ามเก็บ binary วิดีโอลงฐานข้อมูล',
    },
    {
      layer: '5. Composition Root',
      modules: 'src/studio/bootstrap.py',
      responsibility: 'จุดเดียวที่เลือกและผูก Concrete Adapters (PostgreSQL/SQLite, F5-TTS GPU/Edge-TTS)',
      forbidden: 'ห้ามมี business logic หรือ state machine',
    },
  ];

  const ADR_ROWS = [
    {
      date: '2026-12-12',
      decision: 'Modular Monolith + 3 Bounded Domains',
      rationale: 'รักษาขอบเขตไม่ query ข้ามโดเมน ขณะที่ยังดูแลและทดสอบง่ายใน process เดียว',
    },
    {
      date: '2026-12-12',
      decision: 'Git/JSON เป็น Content Source of Truth',
      rationale: 'diff/review/ย้อนเวอร์ชันบทและซีนได้ด้วย Git; Read Model สร้างซ้ำได้เสมอ',
    },
    {
      date: '2026-12-13',
      decision: 'PostgreSQL 16 (Docker :55432) สำหรับ Timing, Metadata & render_jobs',
      rationale: 'เก็บ Timing, Scene/Event Metadata, Stage State และคิวงานเรนเดอร์ (FOR UPDATE SKIP LOCKED) ด้วย ACID โดยไม่เก็บ binary วิดีโอลง DB',
    },
    {
      date: '2026-12-13',
      decision: 'Unified Scene/Shot IR v2 + Audio-Driven WAV Lip-Sync',
      rationale: 'ให้ Three.js Preview และ Blender Render อ่านสัญญาเดียวกัน 100% และขยับปากตรงคลื่นเสียง WAV จริงพร้อมช่วงหยุดหายใจ',
    },
    {
      date: '2026-12-13',
      decision: 'Immutable Base VRM 1.0 + Isolated Character Factory',
      rationale: 'ป้องกันโมเดลตั้งต้นเสียหายเมื่อสร้างตัวละครใหม่ในแต่ละเรื่อง พร้อมตรวจ SHA-256 และ Thai Appearance Presets',
    },
    {
      date: '2026-12-13',
      decision: 'Local GPU F5-TTS Thai (RTX 4060 Ti) + FFmpeg Sidechain Ducking/SRT',
      rationale: 'ได้เสียงพากย์ไทยธรรมชาติแบบ Zero-Shot Voice Cloning ฟรีไม่จำกัด พร้อมมิกซ์เสียงมาสเตอร์ -14 LUFS และซับไทยอัตโนมัติ',
    },
  ];

  let mode = 'diagram';
  let selectedNodeId = 'postgres-repo';
  let healthData = null;

  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  }

  async function loadHealth() {
    try {
      const res = await fetch('/api/health', { cache: 'no-store' });
      if (res.ok) healthData = await res.json();
    } catch {
      healthData = null;
    }
    renderDbStatus();
  }

  function renderDbStatus() {
    const badge = $('#archDbBadge');
    if (!badge) return;
    const db = healthData?.database;
    if (db?.backend === 'postgresql' && db.connected) {
      badge.className = 'arch-db-badge status-ready';
      badge.textContent = `PostgreSQL 16 (Docker) เชื่อมต่อแล้ว · ${db.episodes_indexed ?? 0} ตอน · ${db.timeline_events_indexed ?? 0} timing events`;
    } else if (db?.backend === 'sqlite') {
      badge.className = 'arch-db-badge';
      badge.textContent = 'SQLite Fallback Mode (ไม่พบ PostgreSQL)';
    } else {
      badge.className = 'arch-db-badge';
      badge.textContent = 'กำลังตรวจสถานะฐานข้อมูล...';
    }
  }

  function setMode(nextMode) {
    mode = nextMode;
    $('#archDiagramBtn')?.classList.toggle('active', mode === 'diagram');
    $('#archListBtn')?.classList.toggle('active', mode === 'list');
    $('#archDiagramBtn')?.setAttribute('aria-pressed', String(mode === 'diagram'));
    $('#archListBtn')?.setAttribute('aria-pressed', String(mode === 'list'));
    renderContent();
  }

  function renderDiagram() {
    const nodeColors = {
      accent: { fill: '#f2e8d5', stroke: '#80520f' },
      primary: { fill: '#fffdf9', stroke: '#282720' },
      success: { fill: '#e5efe8', stroke: '#286044' },
      warning: { fill: '#f4ecd9', stroke: '#76500a' },
      neutral: { fill: '#efede7', stroke: '#6d6b63' },
    };

    const arrows = [
      'M 168 102 L 138 146',
      'M 467 102 L 371 146',
      'M 467 102 L 606 146',
      'M 138 222 L 138 262',
      'M 371 222 L 371 262',
      'M 606 222 L 606 262',
      'M 133 326 L 133 368',
      'M 350 326 L 350 368',
      'M 565 326 L 565 368',
      'M 770 326 L 770 368',
    ];

    const selected = ARCH_NODES.find((n) => n.id === selectedNodeId) || ARCH_NODES[0];

    const svgNodes = ARCH_NODES.map((n) => {
      const c = nodeColors[n.tone] || nodeColors.neutral;
      const isSel = n.id === selected.id;
      return `
        <g class="arch-svg-node ${isSel ? 'selected' : ''}" data-node-id="${n.id}" tabindex="0" role="button" aria-label="${esc(n.title)}">
          <rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="10"
                fill="${c.fill}" stroke="${isSel ? '#80520f' : c.stroke}" stroke-width="${isSel ? 2.8 : 1.5}" />
          <text x="${n.x + 12}" y="${n.y + 28}" font-size="12.5" font-weight="700" fill="#282720">${esc(n.title)}</text>
          <text x="${n.x + 12}" y="${n.y + 50}" font-size="10.8" fill="#54544d">${esc(n.subtitle)}</text>
        </g>`;
    }).join('');

    const svgArrows = arrows.map((d) =>
      `<path d="${d}" fill="none" stroke="#aaa397" stroke-width="1.8" marker-end="url(#archArrow)" />`
    ).join('');

    return `
      <div class="arch-diagram-shell">
        <div class="arch-diagram-canvas">
          <svg viewBox="0 0 900 475" class="arch-svg" role="img" aria-label="แผนผังสถาปัตยกรรม Studio">
            <defs>
              <marker id="archArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
                <path d="M 0 1 L 10 5 L 0 9 z" fill="#aaa397" />
              </marker>
            </defs>
            <text x="36" y="18" font-size="10.5" font-weight="700" fill="#6d6b63">1. INTERFACES &amp; COMPOSITION ROOT</text>
            <text x="36" y="136" font-size="10.5" font-weight="700" fill="#6d6b63">2. BOUNDED BUSINESS MODULES (USE CASES)</text>
            <text x="36" y="252" font-size="10.5" font-weight="700" fill="#6d6b63">3. PURE DOMAIN CORE &amp; OUTBOUND PORTS (ZERO INFRASTRUCTURE IMPORTS)</text>
            <text x="36" y="358" font-size="10.5" font-weight="700" fill="#6d6b63">4. INFRASTRUCTURE ADAPTERS &amp; LOCAL GPU RUNTIMES</text>
            ${svgArrows}
            ${svgNodes}
          </svg>
        </div>
        <aside class="arch-inspector">
          <span class="section-kicker">COMPONENT INSPECTOR</span>
          <h3>${esc(selected.title)}</h3>
          <p class="arch-sub">${esc(selected.subtitle)}</p>
          <div class="arch-detail-block">
            <strong>ความรับผิดชอบ (Owns)</strong>
            <p>${esc(selected.owns)}</p>
          </div>
          <div class="arch-detail-block arch-forbid">
            <strong>ข้อห้ามเชิงสถาปัตยกรรม (Boundary Rule)</strong>
            <p>${esc(selected.forbids)}</p>
          </div>
          <div class="arch-detail-block">
            <strong>ไฟล์หลัก</strong>
            <div class="arch-file-chips">
              ${selected.files.map((f) => `<code>${esc(f)}</code>`).join('')}
            </div>
          </div>
        </aside>
      </div>
    `;
  }

  function renderList() {
    return `
      <div class="arch-list-shell">
        <section class="arch-card-section">
          <div class="section-heading"><div><span class="section-kicker">01 · LAYERS &amp; BOUNDARIES</span><h2>โครงสร้างเลเยอร์และกฎการพึ่งพา (Dependency Rule)</h2></div></div>
          <p class="arch-lead">ทิศทางการพึ่งพาในโค้ด: <code>interfaces → modules/*/service.py → domain / application/ports.py ← infrastructure</code> โดยมี <code>bootstrap.py</code> เป็น Composition Root จุดเดียว</p>
          <div class="arch-table-wrap">
            <table class="arch-table">
              <thead><tr><th>เลเยอร์</th><th>โมดูล / ไฟล์</th><th>ความรับผิดชอบ</th><th>ข้อห้าม (Guardrails)</th></tr></thead>
              <tbody>
                ${LAYER_ROWS.map((r) => `
                  <tr>
                    <td><strong>${esc(r.layer)}</strong></td>
                    <td><code>${esc(r.modules)}</code></td>
                    <td>${esc(r.responsibility)}</td>
                    <td class="arch-td-warn">${esc(r.forbidden)}</td>
                  </tr>
                `).join('')}
              </tbody>
            </table>
          </div>
        </section>

        <section class="arch-card-section">
          <div class="section-heading"><div><span class="section-kicker">02 · PERSISTENCE &amp; MEDIA ENGINE</span><h2>การแยกเก็บข้อมูลและท่อผลิตสื่อ (Data &amp; GPU Pipeline)</h2></div></div>
          <div class="arch-two-col">
            <article class="arch-info-card">
              <h3>Git / JSON — Content Source of Truth</h3>
              <p>บทพูด โครงเรื่อง ซีน และไฟล์สื่อต้นฉบับ (<code>.vrm</code>, <code>.glb</code>, <code>.wav</code>, <code>.mp4</code>) รวมถึงคลัง <code>library/defaults/</code> (Immutable Base VRM 1.0, 8 Voices, 14 Actions, 6 Atmospheres, 5 Thai Presets) อยู่ในไฟล์ระบบเพื่อ diff และย้อนเวอร์ชันได้</p>
            </article>
            <article class="arch-info-card">
              <h3>PostgreSQL 16 (Docker :55432) — Timing, Metadata &amp; Queue</h3>
              <p>ตาราง <code>series</code>, <code>episodes</code>, <code>scenes</code>, <code>timeline_events</code>, <code>workflow_stages</code> และ <code>render_jobs</code> เก็บ timing, metadata และคิวงานเรนเดอร์ด้วย ACID transaction <strong>โดยไม่เก็บไฟล์วิดีโอลงฐานข้อมูล</strong></p>
            </article>
            <article class="arch-info-card">
              <h3>F5-TTS Thai (RTX 4060 Ti) + WAV Lip-Sync</h3>
              <p>สังเคราะห์เสียงไทยธรรมชาติแบบ Zero-Shot Voice Cloning บน GPU พร้อม Watcher Reverb และวิเคราะห์คลื่นเสียง WAV จริง (<code>audio_lipsync.py</code>) สร้างคีย์เฟรมปากและช่วงหยุดหายใจเฟรมต่อเฟรม</p>
            </article>
            <article class="arch-info-card">
              <h3>Blender 4.5 LTS + FFmpeg Mastering</h3>
              <p>Unified Scene IR v2 ใช้ร่วมกันทั้ง Three.js และ Blender (EEVEE Next Preview, Cycles+OptiX, 3-Wall Soundstage, <code>.blend</code> Cache) และมาสเตอร์ด้วย FFmpeg Sidechain Ducking, <code>-14 LUFS</code> QA และซับไตเติลไทย <code>mov_text</code></p>
            </article>
          </div>
        </section>

        <section class="arch-card-section">
          <div class="section-heading"><div><span class="section-kicker">03 · ARCHITECTURE DECISIONS (ADR)</span><h2>บันทึกการตัดสินใจเชิงสถาปัตยกรรม</h2></div></div>
          <div class="arch-adr-grid">
            ${ADR_ROWS.map((a) => `
              <article class="arch-info-card">
                <span class="section-kicker">${esc(a.date)}</span>
                <h3>${esc(a.decision)}</h3>
                <p>${esc(a.rationale)}</p>
              </article>
            `).join('')}
          </div>
        </section>
      </div>
    `;
  }

  function renderContent() {
    const host = $('#archContent');
    if (!host) return;
    host.innerHTML = mode === 'diagram' ? renderDiagram() : renderList();
    if (mode === 'diagram') {
      host.querySelectorAll('.arch-svg-node').forEach((el) => {
        const select = () => {
          selectedNodeId = el.getAttribute('data-node-id');
          renderContent();
        };
        el.addEventListener('click', select);
        el.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); select(); }
        });
      });
    }
  }

  function show() {
    $('#architectureView')?.classList.remove('hidden');
    $('#archDiagramBtn').onclick = () => setMode('diagram');
    $('#archListBtn').onclick = () => setMode('list');
    renderContent();
    loadHealth();
  }

  function hide() {
    $('#architectureView')?.classList.add('hidden');
  }

  window.ArchitecturePage = Object.freeze({ show, hide });
})();
