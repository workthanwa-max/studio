import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const EMOTIONS = [
  { id: 'neutral', label: 'ปกติ', expr: { happy: 0, sad: 0, angry: 0, surprised: 0, relaxed: 0.15 }, headPitch: 0, speed: 1.0 },
  { id: 'happy', label: 'ดีใจ', expr: { happy: 0.85, sad: 0, angry: 0, surprised: 0, relaxed: 0.3 }, headPitch: 0.05, speed: 1.1 },
  { id: 'sad', label: 'เศร้า', expr: { happy: 0, sad: 0.85, angry: 0, surprised: 0, relaxed: 0 }, headPitch: -0.18, speed: 0.72 },
  { id: 'angry', label: 'โกรธ', expr: { happy: 0, sad: 0, angry: 0.85, surprised: 0, relaxed: 0 }, headPitch: -0.07, speed: 1.18 },
  { id: 'uneasy', label: 'กังวล', expr: { happy: 0, sad: 0.4, angry: 0.1, surprised: 0.15, relaxed: 0 }, headPitch: -0.06, speed: 0.88 },
  { id: 'fear', label: 'กลัว', expr: { happy: 0, sad: 0.35, angry: 0, surprised: 0.65, relaxed: 0 }, headPitch: 0.04, speed: 1.05 },
  { id: 'surprised', label: 'ตกใจ', expr: { happy: 0, sad: 0, angry: 0, surprised: 0.9, relaxed: 0 }, headPitch: 0.07, speed: 1.15 },
];

const FACIAL_CONTROLS = [
  { key: 'aa', label: 'AA · สระ "อะ / อา / อำ"', hint: 'อ้าปากกว้าง (เช่น กา, มะลิ, ขำ)' },
  { key: 'ih', label: 'IH · สระ "อิ / อี / อึ / อือ"', hint: 'เหยียดมุมปาก (เช่น นี่, สิ, คืน)' },
  { key: 'ou', label: 'OU · สระ "อุ / อู"', hint: 'ห่อปากกลมเล็ก (เช่น ดู, พูด, คุณ)' },
  { key: 'ee', label: 'EE · สระ "เอะ / เอ / แอ"', hint: 'อ้าปากปานกลาง (เช่น เชิญ, เที่ยว, แล้ว)' },
  { key: 'oh', label: 'OH · สระ "โอะ / โอ / ออ"', hint: 'ห่อปากกลมกว้าง (เช่น โลก, รอ, นอน)' },
  { key: 'blink', label: 'BLINK · กะพริบตา', hint: 'หลับตาทั้งสองข้าง' },
];

function extractThaiVisemes(text) {
  const seq = [];
  for (const ch of text) {
    if ('ะาำไใั'.includes(ch)) seq.push('aa');
    else if ('ิีึื'.includes(ch)) seq.push('ih');
    else if ('ุู'.includes(ch)) seq.push('ou');
    else if ('เแ'.includes(ch)) seq.push('ee');
    else if ('โอ'.includes(ch)) seq.push('oh');
  }
  return seq.length ? seq : ['aa', 'ee', 'oh', 'ih'];
}

function defaultLineForCharacter(item) {
  const id = String(item.id || '').toLowerCase();
  const name = String(item.name || '').toLowerCase();
  if (id.includes('conductor') || name.includes('นายตรวจ')) {
    return {
      text: 'เชิญขึ้นขบวนรถไฟเที่ยวสุดท้ายได้เลยครับคุณมะลิ นาฬิกาใกล้จะเที่ยงคืนสิบสามนาทีแล้ว',
      voice: 'male',
    };
  }
  if (id.includes('mali') || name.includes('มะลิ')) {
    return {
      text: 'ตั๋วสีน้ำเงินใบนี้...เขียนชื่อฉันไว้ได้ยังไงกัน ทั้งที่ฉันไม่ได้ซื้อไว้เลย',
      voice: 'female',
    };
  }
  return { text: `สวัสดี ฉันคือ ${item.name || 'ตัวละคร'}`, voice: 'female' };
}

const BEHAVIORS = [
  { id: 'idle', label: 'ยืนนิ่ง (Idle)' },
  { id: 'walk', label: 'เดิน (Walk Cycle)' },
  { id: 'look', label: 'มองสำรวจ (Look Around)' },
  { id: 'nod', label: 'พยักหน้า (Nod)' },
];

function createModalHost() {
  let host = document.getElementById('studio3DModal');
  if (host) return host;
  host = document.createElement('div');
  host.id = 'studio3DModal';
  host.className = 'inspector-modal hidden';
  host.setAttribute('role', 'dialog');
  host.setAttribute('aria-modal', 'true');
  host.innerHTML = `
    <div class="inspector-shell">
      <header class="inspector-header">
        <div>
          <span class="section-kicker" id="inspectorKicker">3D INTERACTIVE PREVIEW</span>
          <h3 id="inspectorTitle">ตัวอย่าง 3 มิติ</h3>
        </div>
        <button type="button" class="inspector-close" id="inspectorClose" aria-label="ปิดหน้าต่าง">✕ ปิด</button>
      </header>
      <div class="inspector-body">
        <div class="inspector-canvas-wrap">
          <div id="inspectorCanvasHost" class="inspector-canvas-host"></div>
          <div id="inspectorOverlay" class="inspector-overlay">กำลังเตรียม 3D Viewport...</div>
        </div>
        <aside class="inspector-controls" id="inspectorControls"></aside>
      </div>
    </div>
  `;
  document.body.append(host);
  return host;
}

class StudioVRMInspector {
  constructor() {
    this.host = null;
    this.renderer = null;
    this.scene = null;
    this.camera = null;
    this.controls = null;
    this.vrm = null;
    this.meshGroup = null;
    this.rafId = 0;
    this.clock = new THREE.Clock();
    this.state = {
      emotion: 'neutral',
      behavior: 'idle',
      lipSyncActive: false,
      lipSyncEnd: 0,
      micro: { autoBlink: true, breathing: true, gazeFollow: true, weightShift: true, springBone: true },
      facial: { aa: 0, ih: 0, ou: 0, ee: 0, oh: 0, blink: 0 },
      pointer: new THREE.Vector2(0, 0),
      nextBlinkTime: 2.0,
      blinkProgress: -1,
    };
    this.lookAtTarget = new THREE.Object3D();
  }

  open(item) {
    this.host = createModalHost();
    this.host.classList.remove('hidden');
    document.getElementById('inspectorKicker').textContent = `3D INSPECTOR · ${(item.kindLabel || 'MODEL').toUpperCase()}`;
    document.getElementById('inspectorTitle').textContent = item.name || item.id;
    document.getElementById('inspectorClose').onclick = () => this.close();
    this.host.onclick = (e) => { if (e.target === this.host) this.close(); };

    this._initScene();
    this._renderControls(item);
    this._loadItem(item);
    this._startLoop();
  }

  close() {
    if (this.rafId) cancelAnimationFrame(this.rafId);
    this.rafId = 0;
    if (this.vrm) {
      VRMUtils.deepDispose(this.vrm.scene);
      this.vrm = null;
    }
    if (this.renderer) {
      this.renderer.dispose();
      this.renderer = null;
    }
    if (this.host) this.host.classList.add('hidden');
  }

  _initScene() {
    const container = document.getElementById('inspectorCanvasHost');
    container.replaceChildren();
    const width = Math.max(360, container.clientWidth || 640);
    const height = Math.max(320, container.clientHeight || 480);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.append(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xf1efe9);

    this.camera = new THREE.PerspectiveCamera(34, width / height, 0.1, 100);
    this.camera.position.set(0, 1.05, 3.6);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.set(0, 0.85, 0);
    this.controls.enableDamping = true;
    this.controls.update();

    const grid = new THREE.GridHelper(8, 16, 0xb8b2a6, 0xd8d3c8);
    this.scene.add(grid);

    const keyLight = new THREE.DirectionalLight(0xffffff, 1.9);
    keyLight.position.set(2.5, 4.0, 3.0);
    const rimLight = new THREE.DirectionalLight(0x93c5fd, 0.9);
    rimLight.position.set(-2.5, 3.0, -3.0);
    const fillLight = new THREE.AmbientLight(0xf8fafc, 0.95);
    this.scene.add(keyLight, rimLight, fillLight);
    this.scene.add(this.lookAtTarget);

    this.renderer.domElement.addEventListener('pointermove', (ev) => {
      const rect = this.renderer.domElement.getBoundingClientRect();
      this.state.pointer.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
      this.state.pointer.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    });
  }

  async _loadItem(item) {
    const overlay = document.getElementById('inspectorOverlay');
    overlay.classList.remove('hidden');
    overlay.textContent = 'กำลังโหลดโมเดล 3 มิติ...';

    if (!item.mediaUrl || (!item.mediaUrl.includes('.vrm') && !item.mediaUrl.includes('.glb'))) {
      this._buildFallbackStage(item);
      overlay.classList.add('hidden');
      return;
    }

    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    try {
      const gltf = await loader.loadAsync(item.mediaUrl, (xhr) => {
        if (xhr.total > 0) {
          const pct = Math.min(100, Math.round((xhr.loaded / xhr.total) * 100));
          const mbLoaded = (xhr.loaded / (1024 * 1024)).toFixed(1);
          const mbTotal = (xhr.total / (1024 * 1024)).toFixed(1);
          overlay.textContent = pct < 100
            ? `กำลังโหลดโมเดล 3 มิติ... ${pct}% (${mbLoaded} / ${mbTotal} MB)`
            : 'กำลังประมวลผล 3D Mesh...';
        }
      });
      const vrm = gltf.userData.vrm;
      if (vrm) {
        VRMUtils.rotateVRM0(vrm);
        if (vrm.lookAt) vrm.lookAt.target = this.lookAtTarget;
        const neck = vrm.humanoid?.getNormalizedBoneNode('neck') || vrm.humanoid?.getNormalizedBoneNode('chest');
        const head = vrm.humanoid?.getNormalizedBoneNode('head');
        if (String(item.id || '').includes('mali') && neck) {
          const scarf = new THREE.Mesh(new THREE.TorusGeometry(0.11, 0.032, 12, 24), new THREE.MeshStandardMaterial({ color: 0xc81d25, roughness: 0.7 }));
          scarf.rotation.x = Math.PI / 2; scarf.position.set(0, -0.02, 0); neck.add(scarf);
        }
        if (String(item.id || '').includes('conductor') && head) {
          const cap = new THREE.Mesh(new THREE.CylinderGeometry(0.135, 0.135, 0.085, 24), new THREE.MeshStandardMaterial({ color: 0x0f1a38, roughness: 0.6 }));
          cap.position.set(0, 0.15, 0);
          const band = new THREE.Mesh(new THREE.CylinderGeometry(0.138, 0.138, 0.02, 24), new THREE.MeshStandardMaterial({ color: 0xe0b23c, metalness: 0.6, roughness: 0.3 }));
          band.position.set(0, 0.115, 0); head.add(cap, band);
        }
        this.scene.add(vrm.scene);
        // VRM models are authored standing at y=0 (~1.55m tall); frame cleanly head-to-toe
        vrm.scene.position.set(0, 0, 0);
        this.controls.target.set(0, 0.80, 0);
        this.camera.position.set(0, 0.95, 3.15);
        this.controls.update();
        this.vrm = vrm;
      } else {
        this.scene.add(gltf.scene);
        gltf.scene.updateMatrixWorld(true);
        const box = new THREE.Box3().setFromObject(gltf.scene);
        const center = box.getCenter(new THREE.Vector3());
        const size = box.getSize(new THREE.Vector3());
        const maxDim = Math.max(size.x, size.y, size.z, 0.5);
        this.controls.target.copy(center);
        this.camera.position.set(center.x + maxDim * 1.1, center.y + maxDim * 0.7, center.z + maxDim * 1.5);
        this.controls.update();
        this.meshGroup = gltf.scene;
      }
      overlay.classList.add('hidden');
    } catch (err) {
      overlay.textContent = `โหลดโมเดลไม่สำเร็จ: ${err.message || err}`;
    }
  }

  _buildFallbackStage(item) {
    const group = new THREE.Group();
    const floor = new THREE.Mesh(
      new THREE.BoxGeometry(5, 0.2, 5),
      new THREE.MeshStandardMaterial({ color: 0x223047, roughness: 0.7 })
    );
    floor.position.y = -0.1;
    group.add(floor);
    const prop = new THREE.Mesh(
      new THREE.BoxGeometry(0.6, 0.9, 0.6),
      new THREE.MeshStandardMaterial({ color: 0x3b82f6, roughness: 0.4 })
    );
    prop.position.y = 0.45;
    group.add(prop);
    this.scene.add(group);
    this.meshGroup = group;
    this.controls.target.set(0, 0.5, 0);
    this.camera.position.set(2.5, 2.0, 3.2);
  }

  _renderControls(item) {
    const panel = document.getElementById('inspectorControls');
    panel.replaceChildren();
    if (!item.isCharacter) {
      panel.innerHTML = `
        <div class="inspector-section">
          <span class="section-kicker">ENVIRONMENT / PROP</span>
          <p>ลากเมาส์เพื่อหมุนดู 360° และซูมตรวจสอบสัดส่วนบนพื้นอ้างอิง Z=0</p>
        </div>
        <div class="inspector-section">
          <span class="section-kicker">LIGHTING MOOD</span>
          <div class="inspector-btn-grid">
            <button type="button" class="insp-btn active" data-bg="0xf1efe9">Studio Light</button>
            <button type="button" class="insp-btn" data-bg="0xdce5f0">Cool Daylight</button>
            <button type="button" class="insp-btn" data-bg="0xf4eadc">Warm Interior</button>
            <button type="button" class="insp-btn" data-bg="0x1e293b">Night Preview</button>
          </div>
        </div>
      `;
      panel.querySelectorAll('[data-bg]').forEach((btn) => {
        btn.onclick = () => { if (this.scene) this.scene.background = new THREE.Color(Number(btn.dataset.bg)); };
      });
      return;
    }

    const emotionBtns = EMOTIONS.map((e) =>
      `<button type="button" class="insp-btn${e.id === this.state.emotion ? ' active' : ''}" data-emotion="${e.id}">${e.label}</button>`
    ).join('');
    const behaviorBtns = BEHAVIORS.map((b) =>
      `<button type="button" class="insp-btn${b.id === this.state.behavior ? ' active' : ''}" data-behavior="${b.id}">${b.label}</button>`
    ).join('');

    const roleSpeech = defaultLineForCharacter(item);
    this.state.speechVoice = roleSpeech.voice;
    this.state.visemeSeq = extractThaiVisemes(roleSpeech.text);

    panel.innerHTML = `
      <div class="inspector-section">
        <span class="section-kicker">1. EMOTION STATE</span>
        <div class="inspector-btn-grid">${emotionBtns}</div>
      </div>
      <div class="inspector-section">
        <span class="section-kicker">2. BODY BEHAVIOR</span>
        <div class="inspector-btn-grid">${behaviorBtns}</div>
      </div>
      <div class="inspector-section">
        <span class="section-kicker">3. FACIAL &amp; LIP SYNC (สระไทยภาคกลาง)</span>
        <input type="text" id="inspSpeechText" class="insp-speech-input" value="${roleSpeech.text}" aria-label="ข้อความทดสอบพูด" />
        <button type="button" class="insp-btn insp-btn-primary insp-btn-wide" id="inspLipTest">▶ ทดสอบพูด (เสียงไทย + ขยับปาก)</button>
        <div class="insp-status-note" id="inspSpeechStatus">ใช้เสียง Neural Thai TTS ตรงตามบทและอารมณ์ที่เลือก</div>
        <div class="inspector-sliders">
          ${FACIAL_CONTROLS.map((c) => `
            <div class="insp-slider-row">
              <div class="insp-slider-head">
                <strong>${c.label}</strong>
                <span class="insp-slider-val" data-facial-val="${c.key}">0%</span>
              </div>
              <small>${c.hint}</small>
              <input type="range" min="0" max="1" step="0.05" value="0" data-facial="${c.key}" />
            </div>
          `).join('')}
        </div>
      </div>
      <div class="inspector-section">
        <span class="section-kicker">4. MICRO BEHAVIOR &amp; PHYSICS</span>
        <div class="inspector-toggles">
          <label><input type="checkbox" checked data-micro="autoBlink" /> กะพริบตาอัตโนมัติ (Auto-Blink)</label>
          <label><input type="checkbox" checked data-micro="breathing" /> การหายใจ (Breathing)</label>
          <label><input type="checkbox" checked data-micro="gazeFollow" /> สายตามองตามเมาส์ (Gaze LookAt)</label>
          <label><input type="checkbox" checked data-micro="weightShift" /> ถ่ายเทน้ำหนัก (Weight Shift)</label>
          <label><input type="checkbox" checked data-micro="springBone" /> ฟิสิกส์ผม/ผ้า (SpringBone)</label>
        </div>
      </div>
    `;

    panel.querySelectorAll('[data-emotion]').forEach((btn) => {
      btn.onclick = () => {
        this.state.emotion = btn.dataset.emotion;
        panel.querySelectorAll('[data-emotion]').forEach((b) => b.classList.toggle('active', b === btn));
      };
    });
    panel.querySelectorAll('[data-behavior]').forEach((btn) => {
      btn.onclick = () => {
        this.state.behavior = btn.dataset.behavior;
        panel.querySelectorAll('[data-behavior]').forEach((b) => b.classList.toggle('active', b === btn));
      };
    });
    panel.querySelectorAll('[data-facial]').forEach((input) => {
      input.oninput = () => {
        const val = Number(input.value);
        this.state.facial[input.dataset.facial] = val;
        const badge = panel.querySelector(`[data-facial-val="${input.dataset.facial}"]`);
        if (badge) badge.textContent = `${Math.round(val * 100)}%`;
      };
    });
    panel.querySelectorAll('[data-micro]').forEach((chk) => {
      chk.onchange = () => { this.state.micro[chk.dataset.micro] = chk.checked; };
    });
    document.getElementById('inspLipTest').onclick = async () => {
      const textInput = document.getElementById('inspSpeechText');
      const status = document.getElementById('inspSpeechStatus');
      const phrase = (textInput?.value || '').trim() || roleSpeech.text;
      this.state.visemeSeq = extractThaiVisemes(phrase);
      if (this.ttsAudio) { this.ttsAudio.pause(); }
      const url = `/api/studio/tts-preview?text=${encodeURIComponent(phrase)}&voice=${encodeURIComponent(this.state.speechVoice)}&emotion=${encodeURIComponent(this.state.emotion)}`;
      if (status) status.textContent = 'กำลังสังเคราะห์เสียงไทยภาคกลาง...';
      try {
        const audio = new Audio(url);
        this.ttsAudio = audio;
        audio.onplay = () => {
          this.state.lipSyncActive = true;
          this.state.lipSyncEnd = this.clock.elapsedTime + Math.max(2.0, audio.duration || 5.0);
          if (status) status.textContent = `กำลังพูด (${this.state.emotion}): "${phrase}"`;
        };
        audio.onended = () => {
          this.state.lipSyncActive = false;
          if (status) status.textContent = 'พูดทดสอบเสร็จสิ้น';
        };
        audio.onerror = () => {
          this.state.lipSyncActive = false;
          if (status) status.textContent = 'เล่นเสียงไม่สำเร็จ — ตรวจสอบ edge-tts บนเซิร์ฟเวอร์';
        };
        await audio.play();
      } catch (err) {
        if (status) status.textContent = `เล่นเสียงไม่สำเร็จ: ${err.message || err}`;
      }
    };
  }

  _startLoop() {
    const tick = () => {
      this.rafId = requestAnimationFrame(tick);
      const dt = Math.min(this.clock.getDelta(), 0.05);
      const t = this.clock.elapsedTime;
      if (this.vrm) this._updateVRM(t, dt);
      if (this.controls) this.controls.update();
      if (this.renderer && this.scene && this.camera) {
        this.renderer.render(this.scene, this.camera);
      }
    };
    tick();
  }

  _updateVRM(t, dt) {
    const vrm = this.vrm;
    const emo = EMOTIONS.find((e) => e.id === this.state.emotion) || EMOTIONS[0];
    const em = vrm.expressionManager;

    if (em) {
      for (const [key, val] of Object.entries(emo.expr)) {
        em.setValue(key, val);
      }
      if (this.state.lipSyncActive) {
        if (t > this.state.lipSyncEnd) {
          this.state.lipSyncActive = false;
        } else {
          const seq = this.state.visemeSeq || ['aa', 'ee', 'oh', 'ih'];
          const idx = Math.floor(t * 7.5) % seq.length;
          const activeViseme = seq[idx];
          const pulse = 0.45 + 0.38 * Math.abs(Math.sin(t * 14));
          for (const k of ['aa', 'ih', 'ou', 'ee', 'oh']) {
            em.setValue(k, k === activeViseme ? pulse : 0);
          }
        }
      } else {
        for (const k of ['aa', 'ih', 'ou', 'ee', 'oh']) em.setValue(k, this.state.facial[k] || 0);
      }

      let blinkVal = this.state.facial.blink || 0;
      if (this.state.micro.autoBlink) {
        if (t >= this.state.nextBlinkTime) {
          this.state.blinkProgress = 0;
          this.state.nextBlinkTime = t + 2.4 + Math.random() * 2.8;
        }
        if (this.state.blinkProgress >= 0) {
          this.state.blinkProgress += dt * 7.5;
          blinkVal = Math.max(blinkVal, Math.sin(Math.min(1, this.state.blinkProgress) * Math.PI));
          if (this.state.blinkProgress >= 1) this.state.blinkProgress = -1;
        }
      }
      em.setValue('blink', blinkVal);
    }

    const hum = vrm.humanoid;
    if (hum) {
      const hips = hum.getNormalizedBoneNode('hips');
      const spine = hum.getNormalizedBoneNode('spine');
      const chest = hum.getNormalizedBoneNode('chest');
      const head = hum.getNormalizedBoneNode('head');
      const lUpperArm = hum.getNormalizedBoneNode('leftUpperArm');
      const rUpperArm = hum.getNormalizedBoneNode('rightUpperArm');
      const lLowerArm = hum.getNormalizedBoneNode('leftLowerArm');
      const rLowerArm = hum.getNormalizedBoneNode('rightLowerArm');
      const lUpperLeg = hum.getNormalizedBoneNode('leftUpperLeg');
      const rUpperLeg = hum.getNormalizedBoneNode('rightUpperLeg');
      const lLowerLeg = hum.getNormalizedBoneNode('leftLowerLeg');
      const rLowerLeg = hum.getNormalizedBoneNode('rightLowerLeg');

      const s = t * emo.speed;
      if (lUpperArm) lUpperArm.rotation.z = -1.25;
      if (rUpperArm) rUpperArm.rotation.z = 1.25;
      if (lLowerArm) lLowerArm.rotation.z = -0.10;
      if (rLowerArm) rLowerArm.rotation.z = 0.10;
      if (lUpperLeg) lUpperLeg.rotation.x = 0;
      if (rUpperLeg) rUpperLeg.rotation.x = 0;
      if (lLowerLeg) lLowerLeg.rotation.x = 0;
      if (rLowerLeg) rLowerLeg.rotation.x = 0;

      if (this.state.behavior === 'walk') {
        const stride = Math.sin(s * 5.2);
        if (lUpperLeg) lUpperLeg.rotation.x = stride * 0.45;
        if (rUpperLeg) rUpperLeg.rotation.x = -stride * 0.45;
        if (lLowerLeg) lLowerLeg.rotation.x = Math.max(0, -stride * 0.55);
        if (rLowerLeg) rLowerLeg.rotation.x = Math.max(0, stride * 0.55);
        if (lUpperArm) lUpperArm.rotation.x = -stride * 0.35;
        if (rUpperArm) rUpperArm.rotation.x = stride * 0.35;
        if (hips) hips.position.y = Math.abs(Math.cos(s * 5.2)) * 0.035;
      } else {
        if (lUpperArm) lUpperArm.rotation.x = 0;
        if (rUpperArm) rUpperArm.rotation.x = 0;
        if (hips) hips.position.y = 0;
      }

      if (this.state.micro.breathing && chest) {
        chest.rotation.x = Math.sin(t * 1.65) * 0.025;
      }
      if (this.state.micro.weightShift && spine && this.state.behavior !== 'walk') {
        spine.rotation.z = Math.sin(t * 0.85) * 0.025;
      }
      if (head) {
        let yaw = 0;
        let pitch = emo.headPitch;
        if (this.state.behavior === 'look') yaw = Math.sin(s * 1.3) * 0.32;
        if (this.state.behavior === 'nod') pitch += Math.sin(s * 5.5) * 0.14;
        if (this.state.micro.gazeFollow) {
          yaw += this.state.pointer.x * 0.18;
          pitch += this.state.pointer.y * 0.10;
        }
        head.rotation.set(pitch, yaw, 0);
      }
    }

    if (this.state.micro.gazeFollow) {
      this.lookAtTarget.position.set(this.state.pointer.x * 1.2, 1.45 + this.state.pointer.y * 0.6, 2.0);
    } else {
      this.lookAtTarget.position.set(0, 1.45, 2.0);
    }

    if (vrm.springBoneManager && !this.state.micro.springBone) {
      // Keep spring bones settled when physics toggle is off
    }
    vrm.update(dt);
  }
}

window.StudioVRMInspector = new StudioVRMInspector();
