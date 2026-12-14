import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { VRMLoaderPlugin, VRMUtils } from '@pixiv/three-vrm';

const EMOTION_EXPR = {
  neutral: { happy: 0, sad: 0, angry: 0, surprised: 0, relaxed: 0.15 },
  happy: { happy: 0.85, sad: 0, angry: 0, surprised: 0, relaxed: 0.3 },
  sad: { happy: 0, sad: 0.85, angry: 0, surprised: 0, relaxed: 0 },
  angry: { happy: 0, sad: 0, angry: 0.85, surprised: 0, relaxed: 0 },
  uneasy: { happy: 0, sad: 0.4, angry: 0.1, surprised: 0.15, relaxed: 0 },
  fear: { happy: 0, sad: 0.35, angry: 0, surprised: 0.65, relaxed: 0 },
  surprised: { happy: 0, sad: 0, angry: 0, surprised: 0.9, relaxed: 0 },
};

const EMOTION_TH = {
  neutral: 'ปกติ', happy: 'ดีใจ', sad: 'เศร้า', angry: 'โกรธ',
  uneasy: 'กังวล', fear: 'กลัว', surprised: 'ตกใจ',
};

function fmtTime(sec) {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function extractThaiVisemes(text) {
  const seq = [];
  for (const ch of String(text || '')) {
    if ('ะาำไใั'.includes(ch)) seq.push('aa');
    else if ('ิีึื'.includes(ch)) seq.push('ih');
    else if ('ุู'.includes(ch)) seq.push('ou');
    else if ('เแ'.includes(ch)) seq.push('ee');
    else if ('โอ'.includes(ch)) seq.push('oh');
  }
  return seq.length ? seq : ['aa', 'ee', 'oh', 'ih'];
}

function attachCharacterIdentity(vrm, charId) {
  // Keep VRM base appearance clean; avoid crude primitive torus/cylinder attachments.
  vrm.scene.userData.storyIdentityCharId = charId;
}

class RealtimeStagePage {
  constructor() {
    this.initialized = false;
    this.renderer = null;
    this.scene = null;
    this.camera = null;
    this.controls = null;
    this.rafId = 0;
    this.clock = new THREE.Clock();
    this.loader = new GLTFLoader();
    this.loader.register((parser) => new VRMLoaderPlugin(parser));

    this.vrmCache = new Map();
    this.envCache = new Map();
    this.propCache = new Map();
    this.activeChars = new Map();
    this.activeVrm = null;
    this.activeEnv = null;
    this.activeProp = null;
    this.gridHelper = null;
    this.atmosphereParticles = null;
    this.lights = null;
    this.activeSpeakerId = '';
    this.ambienceAudio = new Audio();
    this.ambienceAudio.loop = true;
    this.ambienceAudio.volume = 0.28;

    this.projectId = '';
    this.episodeId = '';
    this.modelsData = null;
    this.scenes = [];
    this.dialogueEvents = [];
    this.timelineData = null;
    this.timelineZoom = 48;
    this.timelineLanePad = 16;
    this.selectedClip = null;
    this.directorAudit = null;
    this.compiledIR = null;
    this.visemeByFrame = new Map();
    this.activeDialogueText = '';
    this.releases = new Map();
    this.viewMode = 'live';
    this.durationSec = 60;
    this.timelineDurationSec = 60;
    this.currentTime = 0;
    this.playing = false;
    this.freeCam = false;
    this.activeSceneIdx = -1;
    this.audio = new Audio();
    this.activeAudioEventId = '';
    this.nextBlink = 2.5;
    this.blinkProg = -1;
    this.fpsAccum = 0;
    this.fpsFrames = 0;
    this.recorder = null;
    this.recordedChunks = [];
  }

  async show() {
    document.getElementById('realtimeView').classList.remove('hidden');
    if (!this.initialized) {
      this._bindUI();
      this._initThree();
      this.initialized = true;
    }
    try {
      await this._loadProjects();
    } catch (error) {
      this._setOverlay(`โหลดข้อมูลพรีวิวไม่สำเร็จ: ${error.message}`);
    }
    this._startLoop();
  }

  hide() {
    document.getElementById('realtimeView').classList.add('hidden');
    this.playing = false;
    this.audio.pause();
    this.ambienceAudio.pause();
    this._updatePlayBtn();
    if (this.rafId) cancelAnimationFrame(this.rafId);
    this.rafId = 0;
  }

  _bindUI() {
    document.getElementById('rtPlayBtn').onclick = () => this._togglePlay();
    document.getElementById('rtResetBtn').onclick = () => this._seek(0);
    document.getElementById('rtScrubber').oninput = (e) => this._seek(Number(e.target.value));
    document.getElementById('rtCameraBtn').onclick = () => {
      this.freeCam = !this.freeCam;
      document.getElementById('rtCameraBtn').textContent = this.freeCam ? 'กล้อง: อิสระ (Orbit)' : 'กล้อง: ตามซีน';
    };
    document.getElementById('rtRecordBtn').onclick = () => this._toggleRecord();
    document.getElementById('rtProjectSelect').onchange = (e) => this._loadProject(e.target.value);
    document.getElementById('rtEpisodeSelect').onchange = (e) => this._loadEpisode(e.target.value);
    document.getElementById('rtFinalMode').onclick = () => this._setViewMode('final');
    document.getElementById('rtLiveMode').onclick = () => this._setViewMode('live');
    document.getElementById('rtRefreshButton').onclick = () => this._loadProjects();
    document.getElementById('rtQueuePreviewBtn')?.addEventListener('click', () => this._enqueueJob('preview'));
    document.getElementById('rtQueueRenderBtn')?.addEventListener('click', () => this._enqueueJob('render_episode'));
    document.getElementById('rtQueueMuxBtn')?.addEventListener('click', () => this._enqueueJob('mux_master'));
    document.getElementById('rtQueueRefreshBtn')?.addEventListener('click', () => this._loadRenderJobs());
    const video = document.getElementById('rtFinalVideo');
    video.onerror = () => document.getElementById('rtVideoError').classList.remove('hidden');
    const syncFromVideo = () => {
      if (this.viewMode !== 'final') return;
      this.currentTime = Number(video.currentTime) || 0;
      document.getElementById('rtScrubber').value = String(this.currentTime);
      document.getElementById('rtTimeLabel').textContent = `${fmtTime(this.currentTime)} / ${fmtTime(this.durationSec)}`;
      this._syncLiveStatusAndPlayhead();
    };
    video.addEventListener('timeupdate', syncFromVideo);
    video.addEventListener('seeked', syncFromVideo);
    video.addEventListener('play', syncFromVideo);
    video.addEventListener('pause', syncFromVideo);
  }

  _initThree() {
    const host = document.getElementById('rtCanvasHost');
    const w = Math.max(640, host.clientWidth || 960);
    const h = Math.max(360, host.clientHeight || 500);
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: 'high-performance' });
    this.renderer.setSize(w, h);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.15;
    host.replaceChildren(this.renderer.domElement);

    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0xe6ecf5);
    this.camera = new THREE.PerspectiveCamera(38, w / h, 0.1, 100);
    this.camera.position.set(0, 1.55, 4.6);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.set(0, 0.9, 0);
    this.controls.enableDamping = true;
    this.controls.update();

    const grid = new THREE.GridHelper(16, 32, 0xb8c2d0, 0xd8dfe8);
    grid.position.y = -0.01;
    this.gridHelper = grid;
    this.scene.add(grid);

    const key = new THREE.DirectionalLight(0xffffff, 1.9);
    key.position.set(3, 5, 4);
    const rim = new THREE.DirectionalLight(0x93c5fd, 1.0);
    rim.position.set(-3, 3, -3);
    const fill = new THREE.AmbientLight(0xf8fafc, 0.95);
    this.scene.add(key, rim, fill);
    this.lights = { key, rim, fill };
  }

  async _loadProjects() {
    const data = await window.StudioApi.listStudioProjects();
    const sel = document.getElementById('rtProjectSelect');
    sel.replaceChildren();
    (data.items || []).forEach((p) => {
      const opt = document.createElement('option');
      opt.value = p.series_id;
      opt.textContent = p.title;
      sel.append(opt);
    });
    const wanted = this.projectId || new URLSearchParams(location.search).get('project') || data.items?.[0]?.series_id || '';
    if (wanted) {
      sel.value = wanted;
      await this._loadProject(wanted);
    } else this._setOverlay('ยังไม่มีโปรเจ็กต์ให้พรีวิว');
  }

  async _loadProject(projectId) {
    this.projectId = projectId;
    const [overview, models, releaseData] = await Promise.all([
      window.StudioApi.getStudioOverview(projectId),
      window.StudioApi.getStudioArea(projectId, 'models'),
      window.StudioApi.listEpisodes(projectId),
    ]);
    this.modelsData = models;
    this.releases = new Map((releaseData.items || []).map((episode) => [episode.episode_id, episode]));
    const sel = document.getElementById('rtEpisodeSelect');
    sel.replaceChildren();
    (overview.episodes || []).forEach((ep) => {
      const opt = document.createElement('option');
      opt.value = ep.episode_id;
      opt.textContent = `ตอน ${ep.episode_number} · ${ep.title} · ${fmtTime(ep.duration_seconds)}`;
      sel.append(opt);
    });
    const wantedEp = new URLSearchParams(location.search).get('episode') || overview.episodes?.[0]?.episode_id || '';
    if (wantedEp) {
      sel.value = wantedEp;
      await this._loadEpisode(wantedEp);
    }
  }

  async _loadEpisode(episodeId) {
    this.episodeId = episodeId;
    this.activeSceneIdx = -1;
    this.activeAudioEventId = '';
    this.currentTime = 0;
    this.playing = false;
    this.audio.pause();
    this.ambienceAudio.pause();
    this._updatePlayBtn();
    this._setOverlay('กำลังโหลดข้อมูลตอน...');

    const [scenesData, timeline, auditData, irData] = await Promise.all([
      window.StudioApi.getStudioArea(this.projectId, 'scenes', episodeId),
      window.StudioApi.getStudioArea(this.projectId, 'timeline', episodeId),
      window.StudioApi.getDirectorAudit(this.projectId, episodeId).catch(() => null),
      window.StudioApi.getCompiledIR(this.projectId, episodeId).catch(() => null),
    ]);
    this.scenes = (scenesData.items || []).filter((s) => s.episode_id === episodeId);
    this.timelineData = timeline;
    this.directorAudit = auditData;
    this.compiledIR = irData;
    this.visemeByFrame = new Map();
    for (const sc of irData?.scenes || []) {
      for (const ev of sc.dialogue_events || []) {
        for (const kf of ev.viseme_keyframes || []) {
          this.visemeByFrame.set(Number(kf.frame), kf);
        }
      }
    }
    this.selectedClip = null;
    this._loadRenderJobs();
    this.timelineDurationSec = Math.max(1, Number(timeline?.duration_seconds) || 60);
    // The transport follows authored time exactly. Keep speech at its natural
    // rate and let episodes with a small overrun finish at their true duration.
    this.durationSec = this.timelineDurationSec;
    const dialogueTrack = (timeline?.tracks || []).find((t) => t.track_id === 'dialogue');
    this.dialogueEvents = dialogueTrack?.clips || [];
    const musicTrack = (timeline?.tracks || []).find((t) => t.track_id === 'music-sfx');
    const ambClip = (musicTrack?.clips || []).find((c) => c.audio_available && c.audio_url);
    if (ambClip) {
      this.ambienceAudio.src = ambClip.audio_url;
      this.ambienceAudio.currentTime = 0;
    } else {
      this.ambienceAudio.removeAttribute('src');
    }

    this._syncReleaseMode();
    this._renderTimeline();

    const scrubber = document.getElementById('rtScrubber');
    scrubber.max = String(this.durationSec);
    this._renderScenePills();
    await this._seek(0);
    this._setOverlay('');
  }

  _renderScenePills() {
    const wrap = document.getElementById('rtScenePills');
    wrap.replaceChildren();
    this.scenes.forEach((sc, idx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'insp-btn';
      btn.textContent = `ซีน ${idx + 1}: ${sc.title}`;
      btn.onclick = () => this._seek(sc.start_frame / (sc.fps || 30));
      wrap.append(btn);
    });
  }

  _syncReleaseMode() {
    const episode = this.releases.get(this.episodeId);
    const final = (episode?.downloads || []).find((item) => item.artifact_id === 'final');
    const isCurrent = Boolean(final?.is_current_release);
    const button = document.getElementById('rtFinalMode');
    const status = document.getElementById('rtRenderStatus');
    button.disabled = !isCurrent;
    status.textContent = isCurrent
      ? `Stage 5 ผ่าน · ${new Date((final.updated_at_ns || 0) / 1e6).toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' })}`
      : final ? 'พบ MP4 แต่ยังเป็นไฟล์ก่อน release' : 'ยังไม่มี MP4 final ที่ผ่าน Stage 5';
    if (isCurrent) {
      const video = document.getElementById('rtFinalVideo');
      const base = `/media/series/${encodeURIComponent(this.projectId)}/episodes/${encodeURIComponent(this.episodeId)}/artifact-final`;
      video.src = `${base}?v=${encodeURIComponent(final.updated_at_ns || final.size_bytes || Date.now())}`;
      document.getElementById('rtVideoError').classList.add('hidden');
      this._setViewMode('final');
    } else {
      document.getElementById('rtFinalVideo').pause();
      this._setViewMode('live');
    }
  }

  _setViewMode(mode) {
    const finalReady = Boolean((this.releases.get(this.episodeId)?.downloads || [])
      .some((item) => item.artifact_id === 'final' && item.is_current_release));
    this.viewMode = mode === 'final' && finalReady ? 'final' : 'live';
    const showFinal = this.viewMode === 'final';
    document.getElementById('rtVideoWrap').classList.toggle('hidden', !showFinal);
    document.getElementById('rtStageWrap').classList.toggle('hidden', showFinal);
    document.getElementById('rtFinalMode').classList.toggle('active', showFinal);
    document.getElementById('rtFinalMode').setAttribute('aria-pressed', String(showFinal));
    document.getElementById('rtLiveMode').classList.toggle('active', !showFinal);
    document.getElementById('rtLiveMode').setAttribute('aria-pressed', String(!showFinal));
    if (showFinal) {
      this.playing = false;
      this.audio.pause();
      this._updatePlayBtn();
    } else document.getElementById('rtFinalVideo').pause();
  }

  async _ensureScene(idx) {
    if (idx === this.activeSceneIdx || !this.scenes[idx]) return;
    this.activeSceneIdx = idx;
    const sc = this.scenes[idx];
    document.getElementById('rtSceneBadge').textContent = `ซีน ${idx + 1} · ${sc.title}`;
    const emotion = sc.blocking?.[0]?.emotion || 'neutral';
    document.getElementById('rtEmotionBadge').textContent = EMOTION_TH[emotion] || emotion;

    document.querySelectorAll('#rtScenePills button').forEach((b, i) => b.classList.toggle('active', i === idx));

    // Apply cinematic atmosphere (FogExp2 + 3-point mood lighting + particle mist/dust)
    const presetName = sc.lighting?.preset || 'studio-stage';
    const moodMap = {
      'blue-noir': { bg: 0x101a28, fog: 0x132236, density: 0.055, key: 0x9ebbd7, ki: 2.2, rim: 0x3ba6d1, ri: 1.7, fill: 0x5f7a9a, fi: 0.55, p: 'mist' },
      'rainy-alley': { bg: 0x0b121c, fog: 0x121e2e, density: 0.068, key: 0x8db6d9, ki: 1.9, rim: 0xe8a048, ri: 1.6, fill: 0x4b627d, fi: 0.50, p: 'rain' },
      'warm-thai-dusk': { bg: 0x2a1e1a, fog: 0x3d2a22, density: 0.032, key: 0xffb870, ki: 2.1, rim: 0x7b90c8, ri: 1.1, fill: 0xc89d7c, fi: 0.65, p: 'dust' },
      'golden-train-interior': { bg: 0x1f1916, fog: 0x2b221c, density: 0.025, key: 0xffd79c, ki: 1.85, rim: 0x4a84c8, ri: 1.0, fill: 0x8e7968, fi: 0.60, p: 'dust' },
      'studio-stage': { bg: 0xe8edf3, fog: 0xe8edf3, density: 0.008, key: 0xffffff, ki: 1.9, rim: 0x93c5fd, ri: 0.95, fill: 0xf8fafc, fi: 0.90, p: 'none' },
    };
    const mood = moodMap[presetName] || moodMap['warm-thai-dusk'];
    this.scene.background = new THREE.Color(mood.bg);
    this.scene.fog = new THREE.FogExp2(mood.fog, mood.density);
    if (this.lights) {
      this.lights.key.color.set(mood.key);
      this.lights.key.intensity = mood.ki;
      this.lights.rim.color.set(mood.rim);
      this.lights.rim.intensity = mood.ri;
      this.lights.fill.color.set(mood.fill);
      this.lights.fill.intensity = mood.fi;
    }
    this._setAtmosphereParticles(mood.p);

    if (this.activeEnv) this.activeEnv.visible = false;
    if (this.activeProp) {
      if (this.activeProp.parent && this.activeProp.parent !== this.scene) {
        this.scene.add(this.activeProp);
      }
      this.activeProp.visible = false;
    }
    for (const entry of this.activeChars.values()) {
      if (entry?.vrm?.scene) entry.vrm.scene.visible = false;
    }
    this.activeChars.clear();

    // Load environment GLB (and hide wireframe grid when real 3D set is present)
    const envMeta = (this.modelsData?.environments || []).find((e) => e.environment_id === sc.environment_id);
    if (envMeta?.media_url && envMeta.media_url.includes('.glb')) {
      const envObj = await this._getEnv(envMeta.media_url);
      envObj.visible = true;
      this.activeEnv = envObj;
      if (this.gridHelper) this.gridHelper.visible = false;
    } else if (this.gridHelper) {
      this.gridHelper.visible = true;
    }

    // Load ALL characters in scene blocking (multi-character + Named Anchors support)
    const blockingList = (sc.blocking && sc.blocking.length)
      ? sc.blocking
      : (sc.character_ids || []).map((cid, i) => ({ character_id: cid, position: [(i - 0.5) * 1.1, 0, 0], action: 'idle', emotion: 'neutral' }));

    const anchorCenter = this.activeEnv?.getObjectByName?.('ANCHOR_CENTER') || null;
    const anchorA = this.activeEnv?.getObjectByName?.('ANCHOR_STAND_A') || null;
    const anchorB = this.activeEnv?.getObjectByName?.('ANCHOR_STAND_B') || null;

    for (let i = 0; i < blockingList.length; i++) {
      const blk = blockingList[i];
      const charId = blk.character_id;
      const charMeta = (this.modelsData?.characters || []).find((c) => c.character_id === charId);
      if (!charMeta?.media_url || !charMeta.media_url.includes('.vrm')) continue;
      const vrm = await this._getVrm(charMeta.media_url, charId);
      const pos = Array.isArray(blk.position) ? blk.position : [i * 1.1, 0, 0];
      vrm.scene.visible = true;
      if (blockingList.length === 1 && anchorCenter) {
        const wp = new THREE.Vector3();
        anchorCenter.getWorldPosition(wp);
        vrm.scene.position.set(wp.x, 0, wp.z);
        vrm.scene.rotation.y = 0.08;
      } else if (blockingList.length >= 2 && anchorA && anchorB) {
        const wp = new THREE.Vector3();
        (i === 0 ? anchorA : anchorB).getWorldPosition(wp);
        vrm.scene.position.set(wp.x, 0, wp.z);
        vrm.scene.rotation.y = i === 0 ? 0.92 : -0.92;
      } else {
        vrm.scene.position.set(Number(pos[0]) || 0, 0, Number(pos[2] ?? pos[1]) || 0);
        vrm.scene.rotation.y = blockingList.length >= 2 ? (i === 0 ? 0.75 : -0.75) : 0.0;
      }
      vrm.scene.updateMatrixWorld(true);
      const headNode = vrm.humanoid?.getNormalizedBoneNode?.('head');
      const headWorld = new THREE.Vector3(vrm.scene.position.x, 1.48, vrm.scene.position.z);
      if (headNode) headNode.getWorldPosition(headWorld);
      this.activeChars.set(charId, { vrm, blocking: blk, index: i, headY: headWorld.y || 1.48 });
      if (i === 0) this.activeVrm = vrm;
    }

    // Load prop, normalize to realistic handheld size (~14cm), and attach to rightHand socket
    const focusProp = sc.camera?.focus_prop;
    const propMeta = focusProp && (this.modelsData?.assets || []).find((asset) => asset.asset_id === focusProp);
    if (propMeta?.media_url && propMeta.media_url.endsWith('.glb')) {
      const prop = await this._getProp(propMeta);
      if (!prop.userData.normalizedScale) {
        const box = new THREE.Box3().setFromObject(prop);
        const size = box.getSize(new THREE.Vector3());
        const maxDim = Math.max(size.x, size.y, size.z, 0.01);
        const targetSize = focusProp.includes('watch') ? 0.08 : 0.13;
        prop.scale.setScalar(targetSize / maxDim);
        prop.userData.normalizedScale = true;
      }
      const primary = this.activeChars.values().next().value;
      const handBone = primary?.vrm?.humanoid?.getNormalizedBoneNode('rightHand');
      if (handBone) {
        handBone.add(prop);
        prop.position.set(0.02, -0.02, 0.05);
        prop.rotation.set(0.25, 0.15, 0.0);
        prop.visible = true;
        this.activeProp = prop;
      } else {
        prop.visible = false;
      }
    }
  }

  _setAtmosphereParticles(kind) {
    if (this.atmosphereParticles) {
      this.scene.remove(this.atmosphereParticles);
      this.atmosphereParticles.geometry.dispose();
      this.atmosphereParticles.material.dispose();
      this.atmosphereParticles = null;
    }
    if (!kind || kind === 'none') return;
    const count = kind === 'rain' ? 240 : 120;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      positions[i * 3] = (Math.random() - 0.5) * 10;
      positions[i * 3 + 1] = Math.random() * 4.5;
      positions[i * 3 + 2] = (Math.random() - 0.5) * 10;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const mat = new THREE.PointsMaterial({
      color: kind === 'rain' ? 0xaad4f5 : kind === 'mist' ? 0x9ebbd7 : 0xf4dfb8,
      size: kind === 'rain' ? 0.04 : 0.055,
      transparent: true,
      opacity: kind === 'rain' ? 0.55 : 0.35,
    });
    const pts = new THREE.Points(geo, mat);
    pts.userData.kind = kind;
    this.scene.add(pts);
    this.atmosphereParticles = pts;
  }

  async _getVrm(url, charId = '') {
    if (this.vrmCache.has(url)) return this.vrmCache.get(url);
    const gltf = await this.loader.loadAsync(url, (xhr) => {
      if (xhr.total > 0) {
        const pct = Math.min(100, Math.round((xhr.loaded / xhr.total) * 100));
        this._setOverlay(pct < 100 ? `กำลังโหลดโมเดล VRM... ${pct}%` : 'กำลังเตรียม 3D Rig...');
      }
    });
    const vrm = gltf.userData.vrm;
    VRMUtils.rotateVRM0(vrm);
    attachCharacterIdentity(vrm, charId || url);
    vrm.scene.visible = false;
    this.scene.add(vrm.scene);
    this.vrmCache.set(url, vrm);
    return vrm;
  }

  async _getEnv(url) {
    const bustUrl = url.includes('?') ? `${url}&v=20261213-8` : `${url}?v=20261213-8`;
    if (this.envCache.has(bustUrl)) return this.envCache.get(bustUrl);
    const gltf = await this.loader.loadAsync(bustUrl);
    gltf.scene.visible = false;
    this.scene.add(gltf.scene);
    this.envCache.set(bustUrl, gltf.scene);
    return gltf.scene;
  }

  async _getProp(asset) {
    if (this.propCache.has(asset.asset_id)) return this.propCache.get(asset.asset_id);
    const gltf = await this.loader.loadAsync(asset.media_url);
    const prop = gltf.scene;
    const bounds = new THREE.Box3().setFromObject(prop);
    const size = bounds.getSize(new THREE.Vector3());
    const longestSide = Math.max(size.x, size.y, size.z, 0.001);
    const targetSize = asset.asset_id.includes('watch') ? 0.58 : 0.72;
    prop.scale.multiplyScalar(targetSize / longestSide);
    prop.visible = false;
    this.scene.add(prop);
    this.propCache.set(asset.asset_id, prop);
    return prop;
  }

  _togglePlay() {
    this.playing = !this.playing;
    if (!this.playing) this.audio.pause();
    this._updatePlayBtn();
  }

  _updatePlayBtn() {
    document.getElementById('rtPlayBtn').textContent = this.playing ? '⏸ หยุด' : '▶ เล่น';
  }

  async _seek(sec) {
    this.currentTime = Math.max(0, Math.min(this.durationSec, sec));
    this.activeAudioEventId = '';
    this.audio.pause();
    document.getElementById('rtScrubber').value = String(this.currentTime);
    document.getElementById('rtTimeLabel').textContent = `${fmtTime(this.currentTime)} / ${fmtTime(this.durationSec)}`;
    if (this.viewMode === 'final') {
      const video = document.getElementById('rtFinalVideo');
      if (Number.isFinite(video.duration) && Math.abs(video.currentTime - this.currentTime) > 0.08) {
        video.currentTime = this.currentTime;
      }
    }
    const timelineTime = this._timelineTime();
    const idx = this.scenes.findIndex((sc) => {
      const fps = sc.fps || 30;
      return timelineTime >= sc.start_frame / fps && timelineTime < sc.end_frame / fps;
    });
    if (idx >= 0) await this._ensureScene(idx);
    this._syncAudioAndSubtitle();
    this._syncLiveStatusAndPlayhead();
  }

  _syncAudioAndSubtitle() {
    const timelineTime = this._timelineTime();
    const activeEvt = this.dialogueEvents.find(
      (ev) => timelineTime >= ev.start_seconds && timelineTime < ev.end_seconds
    );
    const subEl = document.getElementById('rtSubtitle');
    this.activeDialogueText = activeEvt ? (activeEvt.text || activeEvt.subtitle || '') : '';
    this.activeSpeakerId = activeEvt?.actor_id || activeEvt?.speaker || '';
    if (activeEvt) {
      const isWatcher = activeEvt.speaker?.includes('ผู้เฝ้ามอง') || activeEvt.line_id === 'line-001' && activeEvt.speaker === '';
      subEl.textContent = `${activeEvt.speaker ? `${activeEvt.speaker}: ` : ''}${activeEvt.subtitle || activeEvt.text}`;
      subEl.classList.remove('hidden');
      if (this.playing && activeEvt.audio_available && activeEvt.audio_url) {
        if (this.activeAudioEventId !== activeEvt.event_id) {
          this.activeAudioEventId = activeEvt.event_id;
          this.audio.src = activeEvt.audio_url;
          this.audio.currentTime = Math.max(0, timelineTime - activeEvt.start_seconds);
          this.audio.playbackRate = 1;
          this.audio.play().catch(() => {});
        } else if (this.audio.paused) {
          this.audio.currentTime = Math.max(0, timelineTime - activeEvt.start_seconds);
          this.audio.playbackRate = 1;
          this.audio.play().catch(() => {});
        }
      }
    } else {
      subEl.classList.add('hidden');
      this.activeAudioEventId = '';
      if (!this.audio.paused) this.audio.pause();
    }
    if (this.ambienceAudio.src) {
      if (this.playing) {
        this.ambienceAudio.volume = activeEvt ? 0.14 : 0.30;
        if (this.ambienceAudio.paused) this.ambienceAudio.play().catch(() => {});
      } else if (!this.ambienceAudio.paused) {
        this.ambienceAudio.pause();
      }
    }
    return Boolean(activeEvt);
  }

  _timelineTime() {
    return this.currentTime;
  }

  _toggleRecord() {
    const btn = document.getElementById('rtRecordBtn');
    if (this.recorder && this.recorder.state === 'recording') {
      this.recorder.stop();
      btn.textContent = '● บันทึก WebM';
      btn.classList.remove('active');
      return;
    }
    if (!this.renderer?.domElement?.captureStream) return;
    this.recordedChunks = [];
    const stream = this.renderer.domElement.captureStream(30);
    this.recorder = new MediaRecorder(stream, { mimeType: 'video/webm' });
    this.recorder.ondataavailable = (e) => { if (e.data.size > 0) this.recordedChunks.push(e.data); };
    this.recorder.onstop = () => {
      const blob = new Blob(this.recordedChunks, { type: 'video/webm' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `${this.projectId}-${this.episodeId}-realtime.webm`;
      a.click();
    };
    this.recorder.start();
    btn.textContent = '■ หยุดบันทึก';
    btn.classList.add('active');
  }

  _setOverlay(text) {
    const el = document.getElementById('rtOverlay');
    el.textContent = text;
    el.classList.toggle('hidden', !text);
  }

  _startLoop() {
    const tick = () => {
      this.rafId = requestAnimationFrame(tick);
      const dt = Math.min(this.clock.getDelta(), 0.05);
      const t = this.clock.elapsedTime;

      this.fpsAccum += dt;
      this.fpsFrames += 1;
      if (this.fpsAccum >= 0.5) {
        document.getElementById('rtFpsBadge').textContent = `${Math.round(this.fpsFrames / this.fpsAccum)} FPS`;
        this.fpsAccum = 0;
        this.fpsFrames = 0;
      }

      if (this.playing) {
        this.currentTime += dt;
        if (this.currentTime >= this.durationSec) {
          this.currentTime = this.durationSec;
          this.playing = false;
          this._updatePlayBtn();
        }
        document.getElementById('rtScrubber').value = String(this.currentTime);
        document.getElementById('rtTimeLabel').textContent = `${fmtTime(this.currentTime)} / ${fmtTime(this.durationSec)}`;
        const timelineTime = this._timelineTime();
        const idx = this.scenes.findIndex((sc) => {
          const fps = sc.fps || 30;
          return timelineTime >= sc.start_frame / fps && timelineTime < sc.end_frame / fps;
        });
        if (idx >= 0 && idx !== this.activeSceneIdx) this._ensureScene(idx);
        this._syncLiveStatusAndPlayhead();
      }

      const speaking = this._syncAudioAndSubtitle();
      if (this.activeChars.size > 0) {
        for (const [charId, entry] of this.activeChars.entries()) {
          const isCharSpeaking = speaking && this.playing && (this.activeChars.size === 1 || charId === this.activeSpeakerId);
          this._updateVrm(t, dt, isCharSpeaking, entry.vrm, entry.blocking);
        }
      } else if (this.activeVrm) {
        this._updateVrm(t, dt, speaking && this.playing);
      }

      if (this.atmosphereParticles) {
        const posAttr = this.atmosphereParticles.geometry.attributes.position;
        const isRain = this.atmosphereParticles.userData.kind === 'rain';
        for (let i = 0; i < posAttr.count; i++) {
          let y = posAttr.getY(i) - dt * (isRain ? 4.5 : 0.12);
          if (y < 0) y = 4.5;
          posAttr.setY(i, y);
        }
        posAttr.needsUpdate = true;
      }

      if (!this.freeCam && this.activeSceneIdx >= 0) {
        const sc = this.scenes[this.activeSceneIdx];
        const fps = sc.fps || 30;
        const timelineTime = this._timelineTime();
        const p = Math.max(0, Math.min(1, (timelineTime - sc.start_frame / fps) / Math.max(0.1, sc.duration_seconds)));
        const preset = sc.camera?.preset || 'medium_shot';
        const motion = sc.camera?.motion || 'push_in';
        const speakerEntry = this.activeChars.get(this.activeSpeakerId) || this.activeChars.values().next().value;
        const speakerX = speakerEntry ? speakerEntry.vrm.scene.position.x : 0;
        const speakerZ = speakerEntry ? speakerEntry.vrm.scene.position.z : 0;
        const headY = speakerEntry?.headY || 1.48;
        const panOffset = motion === 'pan_right' ? (p - 0.5) * 0.65 : motion === 'pan_left' ? (0.5 - p) * 0.65 : 0;
        let rollRad = 0;

        // 180-Degree Shot-Reverse-Shot OTS when 2 characters are on stage with Named Anchors
        const otsAtoB = this.activeEnv?.getObjectByName?.('CAM_OTS_A_TO_B') || null;
        const otsBtoA = this.activeEnv?.getObjectByName?.('CAM_OTS_B_TO_A') || null;
        const camWide = this.activeEnv?.getObjectByName?.('CAM_WIDE_MASTER') || null;
        if (this.activeChars.size >= 2 && otsAtoB && otsBtoA && preset !== 'wide_establishing' && preset !== 'imax_wide') {
          const anchor = (speakerEntry?.index === 1) ? otsAtoB : otsBtoA;
          const cp = new THREE.Vector3();
          anchor.getWorldPosition(cp);
          this.camera.fov = 34;
          this.camera.position.set(cp.x + panOffset * 0.25, cp.y, cp.z - p * 0.16);
          this.controls.target.set(speakerX, headY + 0.02, speakerZ);
        } else if (preset === 'close_up' || preset === 'close_up_prop') {
          this.camera.fov = 28;
          this.camera.position.set(speakerX + 0.26 + panOffset * 0.20, headY + 0.04, speakerZ + 1.48 - p * 0.18);
          this.controls.target.set(speakerX, headY + 0.02, speakerZ);
        } else if (preset === 'dramatic_low_angle' || preset === 'low_angle') {
          this.camera.fov = 36;
          this.camera.position.set(speakerX - 0.30 + panOffset * 0.30, headY - 0.45, speakerZ + 2.15 - p * 0.20);
          this.controls.target.set(speakerX, headY - 0.02, speakerZ);
          rollRad = -0.025;
        } else if (preset === 'dutch_tension') {
          this.camera.fov = 34;
          this.camera.position.set(speakerX + 0.38 + panOffset * 0.25, headY + 0.02, speakerZ + 2.05 - p * 0.18);
          this.controls.target.set(speakerX, headY, speakerZ);
          rollRad = 0.06;
        } else if (preset === 'handheld_chase') {
          this.camera.fov = 38;
          const shakeX = Math.sin(t * 7.3) * 0.02;
          const shakeY = Math.cos(t * 9.1) * 0.014;
          this.camera.position.set(speakerX - 0.22 + shakeX, headY - 0.05 + shakeY, speakerZ + 2.25 - p * 0.26);
          this.controls.target.set(speakerX, headY - 0.10, speakerZ);
          rollRad = Math.sin(t * 3.1) * 0.02;
        } else if (preset === 'over_the_shoulder') {
          this.camera.fov = 34;
          this.camera.position.set(speakerX - 0.55 + panOffset * 0.28, headY + 0.05, speakerZ + 1.90 - p * 0.18);
          this.controls.target.set(speakerX, headY, speakerZ);
        } else if ((preset === 'imax_wide' || preset === 'wide_establishing') && camWide) {
          const cp = new THREE.Vector3();
          camWide.getWorldPosition(cp);
          this.camera.fov = 38;
          this.camera.position.set(cp.x + panOffset * 0.65, cp.y, cp.z - p * 0.32);
          this.controls.target.set(speakerX * 0.5, headY - 0.22, speakerZ);
        } else if (preset === 'imax_wide') {
          this.camera.fov = 42;
          this.camera.position.set(-0.35 + panOffset * 0.8, 1.78, speakerZ + 3.55 - p * 0.42);
          this.controls.target.set(speakerX * 0.5, headY - 0.25, speakerZ);
        } else if (preset === 'wide_establishing') {
          this.camera.fov = 40;
          this.camera.position.set(-0.28 + panOffset * 0.7, 1.72, speakerZ + 3.25 - p * 0.35);
          this.controls.target.set(speakerX * 0.5, headY - 0.25, speakerZ);
        } else {
          this.camera.fov = 36;
          this.camera.position.set(speakerX + 0.25 + panOffset * 0.30, headY, speakerZ + 2.35 - p * 0.22);
          this.controls.target.set(speakerX, headY - 0.08, speakerZ);
        }
        this.camera.updateProjectionMatrix();
        this.controls.update();
        if (rollRad !== 0) this.camera.rotation.z += rollRad;
      } else {
        this.controls.update();
      }
      this.renderer.render(this.scene, this.camera);
    };
    if (!this.rafId) tick();
  }

  _updateVrm(t, dt, speaking, vrmOverride = null, blkOverride = null) {
    const vrm = vrmOverride || this.activeVrm;
    const sc = this.scenes[this.activeSceneIdx];
    const blk = blkOverride || sc?.blocking?.[0] || {};
    const emotion = blk.emotion || 'neutral';
    const action = String(blk.action || '').toLowerCase();
    const isWalk = action.includes('walk') || action.includes('board');
    const expr = EMOTION_EXPR[emotion] || EMOTION_EXPR.neutral;

    if (vrm.expressionManager) {
      for (const [k, v] of Object.entries(expr)) vrm.expressionManager.setValue(k, v);
      // ARKit micro-expressions when supported by VRM 1.0 realistic models
      const setOpt = (name, val) => {
        try { if (vrm.expressionManager.getExpression(name)) vrm.expressionManager.setValue(name, val); } catch {}
      };
      setOpt('browInnerUp', emotion === 'uneasy' || emotion === 'sad' ? 0.55 : emotion === 'surprised' ? 0.8 : 0.08 * Math.sin(t * 0.9));
      setOpt('browDownLeft', emotion === 'angry' ? 0.75 : emotion === 'uneasy' ? 0.25 : 0);
      setOpt('browDownRight', emotion === 'angry' ? 0.75 : emotion === 'uneasy' ? 0.25 : 0);
      setOpt('cheekSquintLeft', emotion === 'happy' ? 0.5 : 0);
      setOpt('cheekSquintRight', emotion === 'happy' ? 0.5 : 0);

      if (speaking) {
        const fps = this.timelineData?.fps || 30;
        const curFrame = Math.round(this._timelineTime() * fps);
        const kf = this.visemeByFrame.get(curFrame);
        if (kf) {
          for (const k of ['aa', 'ih', 'ou', 'ee', 'oh']) {
            vrm.expressionManager.setValue(k, k === kf.viseme ? kf.weight : 0);
          }
          setOpt('jawOpen', kf.jaw_open || 0);
        } else {
          const seq = extractThaiVisemes(this.activeDialogueText || sc?.summary || '');
          const activeViseme = seq[Math.floor(t * 8.5) % seq.length];
          const pulse = 0.45 + 0.38 * Math.abs(Math.sin(t * 14));
          for (const k of ['aa', 'ih', 'ou', 'ee', 'oh']) {
            vrm.expressionManager.setValue(k, k === activeViseme ? pulse : 0);
          }
          setOpt('jawOpen', activeViseme === 'aa' ? pulse * 0.55 : pulse * 0.25);
        }
      } else {
        for (const k of ['aa', 'ih', 'ou', 'ee', 'oh']) vrm.expressionManager.setValue(k, 0);
        setOpt('jawOpen', 0);
      }
      if (t >= this.nextBlink) { this.blinkProg = 0; this.nextBlink = t + 2.5 + Math.random() * 2.5; }
      let blink = 0;
      if (this.blinkProg >= 0) {
        this.blinkProg += dt * 7.5;
        blink = Math.sin(Math.min(1, this.blinkProg) * Math.PI);
        if (this.blinkProg >= 1) this.blinkProg = -1;
      }
      vrm.expressionManager.setValue('blink', blink);
    }

    if (vrm.lookAt && this.camera) {
      if (!vrm.lookAt.target) vrm.lookAt.target = new THREE.Object3D();
      const saccadeX = Math.sin(t * 1.3) * 0.04;
      const saccadeY = Math.cos(t * 1.7) * 0.02;
      vrm.lookAt.target.position.set(
        this.camera.position.x + saccadeX,
        this.camera.position.y + saccadeY,
        this.camera.position.z
      );
    }

    const hum = vrm.humanoid;
    if (hum) {
      const hips = hum.getNormalizedBoneNode('hips');
      const spine = hum.getNormalizedBoneNode('spine');
      const head = hum.getNormalizedBoneNode('head');
      const lSh = hum.getNormalizedBoneNode('leftShoulder');
      const rSh = hum.getNormalizedBoneNode('rightShoulder');
      const lUA = hum.getNormalizedBoneNode('leftUpperArm');
      const rUA = hum.getNormalizedBoneNode('rightUpperArm');
      const lLA = hum.getNormalizedBoneNode('leftLowerArm');
      const rLA = hum.getNormalizedBoneNode('rightLowerArm');
      const lUL = hum.getNormalizedBoneNode('leftUpperLeg');
      const rUL = hum.getNormalizedBoneNode('rightUpperLeg');
      const lLL = hum.getNormalizedBoneNode('leftLowerLeg');
      const rLL = hum.getNormalizedBoneNode('rightLowerLeg');
      const chest = hum.getNormalizedBoneNode('chest');

      const breath = Math.sin(t * 1.65);
      if (hips) hips.rotation.z = Math.sin(t * 0.65) * 0.015;
      if (spine) spine.rotation.y = Math.sin(t * 0.5) * 0.02;
      if (chest) chest.rotation.x = breath * 0.025 + (emotion === 'fear' || emotion === 'uneasy' ? 0.04 : 0);
      if (lSh) lSh.rotation.z = breath * 0.015;
      if (rSh) rSh.rotation.z = -breath * 0.015;

      const emotionPitch = emotion === 'sad' ? 0.14 : emotion === 'uneasy' ? 0.06 : emotion === 'surprised' ? -0.08 : 0;
      if (head) {
        head.rotation.x = emotionPitch + (speaking ? Math.sin(t * 3.8) * 0.04 : 0);
        head.rotation.y = action.includes('turn') ? Math.sin(t * 1.2) * 0.30 : Math.sin(t * 0.7) * 0.05;
      }

      // Natural arms-down rest pose (~71 deg down from VRM T-pose)
      if (lUL) lUL.rotation.x = 0;
      if (rUL) rUL.rotation.x = 0;
      if (lLL) lLL.rotation.x = 0;
      if (rLL) rLL.rotation.x = 0;
      if (lUA) { lUA.rotation.x = 0.06; lUA.rotation.z = -1.24; }
      if (rUA) { rUA.rotation.x = 0.06; rUA.rotation.z = 1.24; }
      if (lLA) { lLA.rotation.x = -0.14; lLA.rotation.y = 0.16; }
      if (rLA) { rLA.rotation.x = -0.14; rLA.rotation.y = -0.16; }

      let rightHandMode = 'relaxed';
      if (isWalk && this.playing) {
        const stride = Math.sin(t * 4.8);
        if (lUL) lUL.rotation.x = stride * 0.40;
        if (rUL) rUL.rotation.x = -stride * 0.40;
        if (lLL) lLL.rotation.x = Math.max(0, -stride * 0.45);
        if (rLL) rLL.rotation.x = Math.max(0, stride * 0.45);
        if (lUA) lUA.rotation.x = -stride * 0.32;
        if (rUA) rUA.rotation.x = stride * 0.32;
      } else if (action.includes('ticket') || action.includes('hold')) {
        if (rUA) { rUA.rotation.x = -0.58; rUA.rotation.z = 0.78; }
        if (rLA) { rLA.rotation.x = -0.95; rLA.rotation.y = -0.35; }
        if (head) head.rotation.x += 0.14;
        rightHandMode = 'hold';
      } else if (action.includes('clock') || action.includes('point')) {
        if (rUA) { rUA.rotation.x = -1.10; rUA.rotation.z = 0.52; }
        if (rLA) { rLA.rotation.x = -0.22; rLA.rotation.y = -0.10; }
        if (head) head.rotation.x -= 0.12;
        rightHandMode = 'point';
      } else if (speaking || action.includes('talk')) {
        if (rUA) { rUA.rotation.x = -0.26 + Math.sin(t * 2.4) * 0.08; rUA.rotation.z = 1.08; }
        if (rLA) { rLA.rotation.x = -0.55 + Math.cos(t * 3.1) * 0.12; rLA.rotation.y = -0.24; }
        if (lUA) { lUA.rotation.x = -0.16 + Math.cos(t * 1.9) * 0.05; lUA.rotation.z = -1.12; }
        if (lLA) { lLA.rotation.x = -0.38; lLA.rotation.y = 0.20; }
        rightHandMode = 'talk';
      }

      this._applyHandPose(hum, 'left', 'relaxed', t);
      this._applyHandPose(hum, 'right', rightHandMode, t);
    }
    vrm.update(dt);
  }

  _applyHandPose(hum, side, mode, t) {
    const sign = side === 'left' ? 1 : -1;
    const fingers = ['Index', 'Middle', 'Ring', 'Little'];
    fingers.forEach((f, idx) => {
      let curl = 0.22 + idx * 0.05 + Math.sin(t * 1.4 + idx) * 0.03;
      if (mode === 'hold') curl = 0.78;
      else if (mode === 'point') curl = f === 'Index' ? 0.04 : 0.85;
      else if (mode === 'talk') curl = 0.16 + idx * 0.04 + Math.sin(t * 3.2 + idx) * 0.08;
      for (const seg of ['Proximal', 'Intermediate', 'Distal']) {
        const bone = hum.getNormalizedBoneNode(`${side}${f}${seg}`);
        if (bone) bone.rotation.z = sign * curl * (seg === 'Distal' ? 0.7 : 1.0);
      }
    });
    const thumb = hum.getNormalizedBoneNode(`${side}ThumbProximal`);
    if (thumb) thumb.rotation.z = sign * (mode === 'hold' ? 0.45 : 0.18);
  }

  _renderTimeline() {
    const host = document.getElementById('rtTimelineHost');
    const data = this.timelineData;
    if (!host || !data) return;

    const fps = data.fps || 30;
    const durationSeconds = Math.max(1, Number(data.duration_seconds) || 1);
    const lanePad = this.timelineLanePad;
    const width = Math.max(640, Math.ceil(durationSeconds * this.timelineZoom) + lanePad * 2);
    const tickStep = durationSeconds <= 60 ? 5 : Math.max(10, Math.ceil(durationSeconds / 12 / 10) * 10);

    const toolbar = document.createElement('div');
    toolbar.className = 'timeline-toolbar';
    toolbar.innerHTML = `<div class="timeline-facts"><span>${fps} FPS</span><span>${fmtTime(durationSeconds)}</span><span>${Number(data.duration_frames || 0).toLocaleString()} เฟรม</span></div><div class="timeline-zoom"><span>ซูมมุมมอง</span><button type="button" aria-label="ซูมออก">−</button><button type="button" aria-label="ซูมเข้า">+</button></div>`;
    toolbar.querySelector('[aria-label="ซูมออก"]').addEventListener('click', () => {
      this.timelineZoom = Math.max(18, this.timelineZoom - 10);
      this._renderTimeline();
    });
    toolbar.querySelector('[aria-label="ซูมเข้า"]').addEventListener('click', () => {
      this.timelineZoom = Math.min(96, this.timelineZoom + 10);
      this._renderTimeline();
    });

    const boardWrap = document.createElement('div');
    boardWrap.className = 'timeline-scroll';
    const trackList = document.createElement('div');
    trackList.className = 'timeline-board rt-timeline-board';
    trackList.style.setProperty('--ruler-width', `${width}px`);

    const playhead = document.createElement('div');
    playhead.id = 'rtPlayhead';
    playhead.className = 'rt-playhead';
    trackList.append(playhead);

    const rulerRow = document.createElement('div');
    rulerRow.className = 'timeline-ruler-row';
    rulerRow.innerHTML = '<div class="timeline-track-label">แทร็ก</div><div class="timeline-ruler"></div>';
    const ruler = rulerRow.querySelector('.timeline-ruler');
    ruler.style.width = `${width}px`;
    for (let second = 0; second <= durationSeconds; second += tickStep) {
      const tick = document.createElement('span');
      tick.className = 'timeline-tick';
      tick.style.left = `${lanePad + second * this.timelineZoom}px`;
      tick.textContent = fmtTime(second);
      ruler.append(tick);
    }
    trackList.append(rulerRow);

    const tracks = data.tracks || [];
    tracks.forEach((track) => {
      const row = document.createElement('div');
      row.className = `timeline-track-row track-${track.kind}`;
      const label = document.createElement('div');
      label.className = 'timeline-track-label';
      label.textContent = track.label;
      const lane = document.createElement('div');
      lane.className = 'timeline-lane';
      lane.style.width = `${width}px`;
      for (let second = 0; second <= durationSeconds; second += tickStep) {
        const gridLine = document.createElement('span');
        gridLine.className = 'timeline-grid-line';
        gridLine.style.left = `${lanePad + second * this.timelineZoom}px`;
        lane.append(gridLine);
      }
      if (!track.clips?.length) {
        const empty = document.createElement('span');
        empty.className = 'timeline-lane-empty';
        empty.textContent = track.track_id === 'music-sfx'
          ? 'ยังไม่มีข้อมูลเพลงหรือเสียงประกอบ'
          : track.track_id === 'subtitles'
            ? 'ยังไม่มีซับไตเติลใน timeline'
            : 'ยังไม่มีรายการ';
        lane.append(empty);
      } else {
        track.clips.forEach((clip) => {
          const start = clip.start_frame / fps;
          const duration = Math.max(clip.duration_frames / fps, 0.25);
          const end = start + (clip.duration_frames / fps);
          const clipKey = `${track.track_id}:${clip.event_id || clip.scene_id}`;
          const block = document.createElement('button');
          block.type = 'button';
          block.className = `timeline-clip clip-${track.kind}${this.selectedClip?.id === clipKey ? ' selected' : ''}`;
          block.dataset.startSec = String(start);
          block.dataset.endSec = String(end);
          block.style.left = `${lanePad + start * this.timelineZoom + 6}px`;
          block.style.width = `${Math.max(20, duration * this.timelineZoom - 12)}px`;
          block.title = `${clip.title || clip.speaker || clip.text || ''} · ${fmtTime(start)}–${fmtTime(end)}`;
          block.textContent = clip.title || clip.speaker || clip.subtitle || clip.text || clip.scene_id || 'คลิป';
          block.setAttribute('aria-label', `${track.label}: ${block.title}`);
          block.addEventListener('click', () => {
            this.selectedClip = { id: clipKey, track: track.label, clip, start, duration };
            this._seek(start);
            this._renderTimeline();
          });
          lane.append(block);
        });
      }
      row.append(label, lane);
      trackList.append(row);
    });

    boardWrap.append(trackList);
    const selected = document.createElement('div');
    selected.className = 'timeline-selection';
    selected.innerHTML = '<span class="section-kicker">รายละเอียดคลิปที่เลือก</span><p></p>';
    const info = selected.querySelector('p');
    if (this.selectedClip) {
      const clip = this.selectedClip.clip;
      info.textContent = `${this.selectedClip.track} · ${clip.title || clip.speaker || clip.subtitle || clip.text || clip.scene_id} · ${fmtTime(this.selectedClip.start)}–${fmtTime(this.selectedClip.start + this.selectedClip.duration)} · เฟรม ${clip.start_frame}–${clip.end_frame}${clip.audio_available === false ? ' · ยังไม่มีไฟล์เสียง' : ''}`;
    } else {
      info.textContent = 'คลิกที่คลิปใดก็ได้บนไทม์ไลน์เพื่อกระโดดไปยังช่วงเวลานั้นทันที';
    }
    host.replaceChildren(toolbar, boardWrap, selected);
    this._syncLiveStatusAndPlayhead();
  }

  _syncLiveStatusAndPlayhead() {
    const t = this._timelineTime();
    const fps = this.timelineData?.fps || 30;
    const totalFrames = Number(this.timelineData?.duration_frames) || Math.round(this.durationSec * fps);
    const frame = Math.min(totalFrames, Math.max(0, Math.round(t * fps)));

    const frameEl = document.getElementById('rtStatusFrame');
    if (frameEl) frameEl.textContent = `${fmtTime(t)} · เฟรม ${frame} / ${totalFrames}`;

    const activeScene = this.scenes.find((sc) => {
      const scFps = sc.fps || fps;
      return t >= sc.start_frame / scFps && t < sc.end_frame / scFps;
    });
    const sceneEl = document.getElementById('rtStatusScene');
    if (sceneEl) sceneEl.textContent = activeScene ? `${activeScene.title}` : '—';

    const activeEvt = this.dialogueEvents.find((ev) => t >= ev.start_seconds && t < ev.end_seconds);
    const audioEl = document.getElementById('rtStatusAudio');
    if (audioEl) {
      audioEl.textContent = activeEvt
        ? `${activeEvt.speaker ? `${activeEvt.speaker}: ` : ''}${activeEvt.text || activeEvt.subtitle || 'กำลังพูด'}`
        : 'เงียบ / ไม่มีเสียงพูด';
    }
    const subEl = document.getElementById('rtStatusSub');
    if (subEl) {
      subEl.textContent = activeEvt?.subtitle || activeEvt?.text || '—';
    }

    const playhead = document.getElementById('rtPlayhead');
    if (playhead) {
      playhead.style.left = `${148 + this.timelineLanePad + t * this.timelineZoom}px`;
    }

    document.querySelectorAll('#rtTimelineHost .timeline-clip').forEach((el) => {
      const s = Number(el.dataset.startSec || 0);
      const e = Number(el.dataset.endSec || 0);
      el.classList.toggle('active-now', t >= s && t < e);
    });
    this._renderDirectorAudit(activeScene);
  }

  _renderDirectorAudit(activeScene) {
    const host = document.getElementById('rtDirectorAudit');
    if (!host) return;
    const audit = this.directorAudit;
    if (!audit) {
      host.replaceChildren();
      return;
    }
    const scAudit = activeScene ? (audit.scenes || []).find((s) => s.scene_id === activeScene.scene_id) : null;
    const left = document.createElement('div');
    left.className = 'rt-nolan-left';

    const scoreBadge = document.createElement('span');
    scoreBadge.className = `rt-nolan-badge ${audit.verdict === 'APPROVED' ? 'pass' : 'warn'}`;
    scoreBadge.textContent = `Nolan Director Score: ${audit.score}/100 (${audit.passed_scenes}/${audit.total_scenes} ซีนผ่าน)`;
    left.append(scoreBadge);

    if (scAudit) {
      const deadAirBadge = document.createElement('span');
      deadAirBadge.className = `rt-nolan-badge ${scAudit.dead_air_ok ? 'pass' : 'warn'}`;
      deadAirBadge.textContent = `Dead Air: ${scAudit.dead_air_seconds.toFixed(2)}s`;
      left.append(deadAirBadge);

      const actionBadge = document.createElement('span');
      actionBadge.className = `rt-nolan-badge ${scAudit.motivated_action_ok ? 'pass' : 'warn'}`;
      actionBadge.textContent = scAudit.motivated_action_ok ? 'Action: ชัดเจน' : 'Action: ขาดท่าทาง';
      left.append(actionBadge);

      const focusBadge = document.createElement('span');
      focusBadge.className = `rt-nolan-badge ${scAudit.object_focus_ok ? 'pass' : 'warn'}`;
      focusBadge.textContent = scAudit.object_focus_ok ? 'Object Focus: ตรงจุด' : 'Object Focus: ยังไม่โฟกัสพร็อพ';
      left.append(focusBadge);
    }

    const notes = document.createElement('span');
    notes.className = `rt-nolan-notes ${scAudit?.warnings?.length ? 'warn' : ''}`;
    notes.textContent = scAudit?.warnings?.length
      ? scAudit.warnings.join(' · ')
      : audit.has_watcher_narration
        ? 'The Watcher 3rd-Person Framing: Active · ผ่านเกณฑ์ผู้กำกับ'
        : 'คำเตือน: ยังไม่มีเสียงเล่าผู้เฝ้ามอง (The Watcher)';

    host.replaceChildren(left, notes);
  }

  async _loadRenderJobs() {
    const listEl = document.getElementById('rtRenderJobList');
    if (!listEl || !this.projectId) return;
    try {
      const data = await window.StudioApi.listRenderJobs(this.projectId, this.episodeId);
      const items = data.items || [];
      listEl.replaceChildren();
      if (!items.length) {
        const empty = document.createElement('div');
        empty.className = 'studio-empty-inline';
        empty.textContent = 'ยังไม่มีคิวงานเรนเดอร์ในตอนนี้นี้ (รัน python3 studio.py worker เพื่อประมวลผลคิว)';
        listEl.append(empty);
        return;
      }
      items.forEach((job) => {
        const row = document.createElement('div');
        row.className = 'rt-job-row';
        const tone = job.status === 'COMPLETED' ? 'pass' : job.status === 'FAILED' ? 'warn' : '';
        row.innerHTML = `<div class="rt-job-meta"><strong></strong><span class="rt-nolan-badge ${tone}"></span><span></span></div><div class="rt-job-meta"><div class="rt-job-bar"><span style="width:${Number(job.progress_pct) || 0}%"></span></div><span>${Number(job.progress_pct) || 0}%</span></div>`;
        row.querySelector('strong').textContent = `${job.job_type} (${job.job_id})`;
        row.querySelector('.rt-nolan-badge').textContent = job.status;
        row.querySelector('.rt-job-meta > span:last-child').textContent = job.error_text || job.message || '';
        if (job.status === 'QUEUED' || job.status === 'RUNNING') {
          const cancelBtn = document.createElement('button');
          cancelBtn.type = 'button';
          cancelBtn.className = 'insp-btn';
          cancelBtn.textContent = 'ยกเลิก';
          cancelBtn.onclick = async () => {
            await window.StudioApi.cancelRenderJob(job.job_id);
            this._loadRenderJobs();
          };
          row.querySelector('.rt-job-meta:last-child').append(cancelBtn);
        }
        listEl.append(row);
      });
    } catch (err) {
      listEl.textContent = `โหลดคิวงานไม่สำเร็จ: ${err.message}`;
    }
  }

  async _enqueueJob(jobType) {
    if (!this.projectId || !this.episodeId) return;
    try {
      await window.StudioApi.enqueueRenderJob({
        project_id: this.projectId,
        episode_id: this.episodeId,
        job_type: jobType,
      });
      await this._loadRenderJobs();
    } catch (err) {
      alert(`ส่งคิวงานไม่สำเร็จ: ${err.message}`);
    }
  }
}

window.RealtimePage = new RealtimeStagePage();
