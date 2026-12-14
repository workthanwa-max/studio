(() => {
  const $ = (selector) => document.querySelector(selector);
  const areaDefinitions = [
    { id: 'story', title: 'เนื้อเรื่อง', description: 'ภาพรวมเรื่องและลำดับตอน', countKey: 'story', hint: 'เรื่องย่อและตอนในโปรเจ็กต์', icon: '01' },
    { id: 'audio', title: 'เสียงและเวลา', description: 'บทพูด ช่วงเวลา และไฟล์เสียง', countKey: 'audio', hint: 'ผู้พูด บทพูด และ timing', icon: '02' },
    { id: 'models', title: 'โมเดล', description: 'ตัวละครและ asset ที่ใช้ร่วมกัน', countKey: 'models', hint: 'ตัวละคร สภาพแวดล้อม และไฟล์อ้างอิง', icon: '03' },
    { id: 'scenes', title: 'ฉาก', description: 'รายละเอียดซีน กล้อง แสง และ blocking', countKey: 'scenes', hint: 'รายการซีนและการจัดวาง', icon: '04' },
  ];
  const state = { projects: [], projectId: '', overview: null, areaData: null, areaId: '', episodeId: '', zoom: 48, selectedClip: null };

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
  }
  function formatDuration(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const remaining = total % 60;
    if (hours) return `${hours} ชม. ${minutes} นาที`;
    if (minutes) return `${minutes} นาที${remaining ? ` ${remaining} วินาที` : ''}`;
    return `${total} วินาที`;
  }
  function formatTime(seconds) {
    const value = Math.max(0, Number(seconds) || 0);
    const hours = Math.floor(value / 3600);
    const minutes = Math.floor((value % 3600) / 60);
    const secs = Math.floor(value % 60);
    return hours ? `${hours}:${String(minutes).padStart(2, '0')}:${String(secs).padStart(2, '0')}` : `${minutes}:${String(secs).padStart(2, '0')}`;
  }
  function route(params = {}, replace = false) {
    const url = new URL(location.href);
    url.search = '';
    url.searchParams.set('view', 'studio');
    for (const [key, value] of Object.entries(params)) if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value);
    history[replace ? 'replaceState' : 'pushState']({}, '', url);
    show();
  }
  function setMode(mode) {
    $('#studioProjectsPage').classList.toggle('hidden', mode !== 'projects');
    $('#studioProjectPage').classList.toggle('hidden', mode !== 'project');
    $('#studioAreaPage').classList.toggle('hidden', mode !== 'area');
    $('#studioError').classList.add('hidden');
    $('#studioLoading').classList.add('hidden');
  }
  function setLoading(title = 'กำลังโหลดข้อมูล...') {
    $('#studioLoading span:last-child').textContent = title;
    $('#studioLoading').classList.remove('hidden');
    $('#studioError').classList.add('hidden');
    $('#studioProjectsPage').classList.add('hidden');
    $('#studioProjectPage').classList.add('hidden');
    $('#studioAreaPage').classList.add('hidden');
  }
  function showError(message, retry) {
    $('#studioLoading').classList.add('hidden');
    $('#studioProjectsPage').classList.add('hidden');
    $('#studioProjectPage').classList.add('hidden');
    $('#studioAreaPage').classList.add('hidden');
    $('#studioErrorText').textContent = message;
    $('#studioError').classList.remove('hidden');
    $('#studioRetry').onclick = retry;
  }
  function setPageHeading(_title, _subtitle, crumb) {
    $('#crumbCurrent').textContent = crumb;
  }
  function selectedProject() {
    return state.overview?.project || state.projects.find((item) => item.series_id === state.projectId) || null;
  }

  async function showProjects() {
    setLoading('กำลังโหลดโปรเจ็กต์...');
    setPageHeading('สตูดิโอ', 'เปิดดูข้อมูลเรื่องราว เสียง โมเดล และฉากของแต่ละโปรเจ็กต์', 'สตูดิโอ');
    try {
      const data = await window.StudioApi.listStudioProjects();
      state.projects = data.items || [];
      renderProjects();
      setMode('projects');
    } catch (error) {
      showError(error.message, showProjects);
    }
  }

  function renderProjects() {
    const grid = $('#studioProjectsGrid');
    grid.replaceChildren();
    $('#studioProjectCount').textContent = state.projects.length ? `${state.projects.length} โปรเจ็กต์` : '';
    $('#studioProjectsEmpty').classList.toggle('hidden', state.projects.length > 0);
    state.projects.forEach((project, index) => {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'series-card studio-project-card';
      card.setAttribute('aria-label', `เปิดโปรเจ็กต์ ${project.title}`);
      card.innerHTML = `<span class="series-art"><span class="art-orbit"></span><span class="art-number">${String(index + 1).padStart(2, '0')}</span><span class="art-tag">${esc((project.visual_style || 'STUDIO PROJECT').replaceAll('-', ' ').toUpperCase())}</span></span><span class="series-info"><span class="series-copy"><strong></strong><small>${esc(project.language || 'ไม่ระบุภาษา')} · ${formatDuration(project.total_seconds)}</small></span><span class="series-meta">${Number(project.episode_count) || 0}<small>ตอน</small></span></span>`;
      card.querySelector('.series-copy strong').textContent = project.title;
      card.addEventListener('click', () => route({ project: project.series_id }));
      grid.append(card);
    });
  }

  async function loadOverview(projectId) {
    setLoading('กำลังเปิดโปรเจ็กต์...');
    try {
      state.overview = await window.StudioApi.getStudioOverview(projectId);
      state.projectId = projectId;
      renderProjectHome();
      setMode('project');
    } catch (error) {
      showError(error.message, () => loadOverview(projectId));
    }
  }

  function renderProjectHome() {
    const project = selectedProject();
    if (!project) return;
    setPageHeading(project.title, `${project.episode_count} ตอน · ${formatDuration(project.total_seconds)} · ${project.visual_style || 'โปรเจ็กต์'}`, project.title);
    const canon = project.canon || {};
    $('#studioProjectHeader').replaceChildren();
    const kicker = document.createElement('span'); kicker.className = 'section-kicker'; kicker.textContent = `PROJECT / ${project.visual_style || 'STUDIO'}`;
    const title = document.createElement('h2'); title.textContent = project.title;
    const setting = document.createElement('p'); setting.textContent = canon.setting || 'ยังไม่มีข้อมูลฉากหลังหรือโลกของเรื่อง';
    $('#studioProjectHeader').append(kicker, title, setting);
    const cards = $('#studioAreaCards');
    cards.replaceChildren();
    areaDefinitions.forEach((area) => {
      const stat = state.overview.counts?.[area.countKey] || {};
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'studio-area-card';
      card.innerHTML = `<span class="studio-area-card-top"><span class="studio-area-card-icon">${area.icon}</span><span class="studio-area-card-kicker">PROJECT CONTENT</span><span class="studio-area-card-count">${Number(stat.count) || 0}</span></span><strong class="studio-area-card-title"></strong><span class="studio-area-card-summary"></span><span class="studio-area-card-hint"></span>`;
      card.querySelector('.studio-area-card-title').textContent = area.title;
      card.querySelector('.studio-area-card-summary').textContent = stat.summary || area.hint;
      card.querySelector('.studio-area-card-hint').textContent = area.hint;
      card.setAttribute('aria-label', `เปิดหมวด ${area.title}: ${stat.summary || area.hint}`);
      card.addEventListener('click', () => {
        const firstEpisode = state.overview.episodes?.[0]?.episode_id || '';
        route({ project: project.series_id, area: area.id,
          episode: ['audio', 'scenes', 'timeline'].includes(area.id) ? firstEpisode : '' });
      });
      cards.append(card);
    });
  }

  async function loadArea(projectId, areaId, episodeId) {
    const definition = areaDefinitions.find((item) => item.id === areaId);
    if (!definition) { route({ project: projectId }, true); return; }
    if (state.projectId !== projectId || state.areaId !== areaId || state.episodeId !== (episodeId || '')) state.selectedClip = null;
    state.projectId = projectId;
    state.areaId = areaId;
    state.episodeId = episodeId || '';
    setLoading(`กำลังโหลด${definition.title}...`);
    try {
      if (!state.overview || state.overview.project?.series_id !== projectId) {
        state.overview = await window.StudioApi.getStudioOverview(projectId);
      }
      const needsEpisode = ['audio', 'scenes', 'timeline'].includes(areaId);
      const effectiveEpisode = needsEpisode ? (episodeId || state.overview.episodes?.[0]?.episode_id || '') : '';
      if (needsEpisode && effectiveEpisode && !episodeId) {
        route({ project: projectId, area: areaId, episode: effectiveEpisode }, true);
        return;
      }
      state.episodeId = effectiveEpisode;
      state.areaData = await window.StudioApi.getStudioArea(projectId, areaId, effectiveEpisode);
      renderArea(definition, effectiveEpisode);
      setMode('area');
    } catch (error) {
      showError(error.message, () => loadArea(projectId, areaId, episodeId));
    }
  }

  function renderArea(definition, episodeId) {
    const project = selectedProject();
    setPageHeading(project?.title || 'สตูดิโอ', 'ดูข้อมูลโปรเจ็กต์แบบอ่านอย่างเดียว', `${project?.title || 'โปรเจ็กต์'} / ${definition.title}`);
    $('#studioAreaKicker').textContent = `STUDIO / ${definition.id.toUpperCase()}`;
    $('#studioAreaTitle').textContent = definition.title;
    $('#studioAreaDescription').textContent = definition.description;
    const filter = $('#studioEpisodeFilter');
    const usesEpisode = ['audio', 'scenes', 'timeline'].includes(definition.id);
    filter.classList.toggle('hidden', !usesEpisode);
    if (usesEpisode) {
      const select = $('#studioEpisodeSelect');
      select.replaceChildren();
      (state.overview.episodes || []).forEach((episode) => {
        const option = document.createElement('option');
        option.value = episode.episode_id;
        option.textContent = `ตอน ${episode.episode_number} · ${episode.title}`;
        option.selected = episode.episode_id === episodeId;
        select.append(option);
      });
      select.onchange = () => route({ project: state.projectId, area: state.areaId, episode: select.value });
    }
    const content = $('#studioAreaContent');
    content.replaceChildren();
    if (definition.id === 'story') renderStory(content, state.areaData);
    if (definition.id === 'audio') renderAudio(content, state.areaData, episodeId);
    if (definition.id === 'models') renderModels(content, state.areaData);
    if (definition.id === 'scenes') renderScenes(content, state.areaData, episodeId);
    if (definition.id === 'timeline') renderTimeline(content, state.areaData);
  }

  function renderStory(content, data) {
    const rules = data.canon?.rules || [];
    if (data.canon?.setting || rules.length) {
      const canon = document.createElement('section'); canon.className = 'studio-canon';
      canon.innerHTML = '<span class="section-kicker">เรื่องย่อของโลก</span><p class="canon-setting"></p>';
      canon.querySelector('.canon-setting').textContent = data.canon.setting || 'ยังไม่มีข้อมูล setting';
      if (rules.length) {
        const list = document.createElement('ul');
        rules.forEach((rule) => { const li = document.createElement('li'); li.textContent = rule; list.append(li); });
        canon.append(list);
      }
      content.append(canon);
    }
    const episodes = data.episodes || [];
    if (!episodes.length) return emptyMessage(content, 'ยังไม่มีตอนในโปรเจ็กต์นี้');
    const heading = document.createElement('div'); heading.className = 'studio-list-heading';
    heading.innerHTML = `<span class="section-kicker">EPISODES</span><span>${episodes.length} ตอน</span>`;
    content.append(heading);
    const list = document.createElement('div'); list.className = 'studio-record-list';
    episodes.forEach((episode) => {
      const row = document.createElement('article'); row.className = 'studio-record';
      row.innerHTML = `<span class="studio-record-index">${String(episode.episode_number).padStart(2, '0')}</span><span class="studio-record-main"><strong></strong><small></small></span><span class="studio-record-meta"></span>`;
      row.querySelector('strong').textContent = episode.title;
      row.querySelector('small').textContent = episode.logline || 'ยังไม่มีเรื่องย่อของตอนนี้';
      row.querySelector('.studio-record-meta').textContent = `${episode.scene_count || 0} ซีน · ${formatDuration(episode.duration_seconds)}`;
      list.append(row);
    });
    content.append(list);
  }

  function renderAudio(content, data, episodeId) {
    const items = (data.items || []).filter((line) => line.episode_id === episodeId);
    if (!items.length) return emptyMessage(content, 'ตอนนี้ยังไม่มีบทพูดหรือข้อมูลเสียง');
    const list = document.createElement('div'); list.className = 'studio-record-list';
    items.forEach((line) => {
      const row = document.createElement('article'); row.className = 'audio-record';
      const timings = line.timing || [];
      row.innerHTML = `<div class="audio-record-heading"><div><span class="section-kicker"></span><h3></h3></div><span class="status-label"></span></div><p class="audio-line-text"></p><div class="audio-player-wrap"></div><div class="audio-line-meta"></div><div class="audio-timing-list"></div>`;
      row.querySelector('.section-kicker').textContent = `${line.line_id} · ${line.voice_id || 'ไม่ระบุ voice'}`;
      row.querySelector('h3').textContent = line.speaker || 'ไม่ระบุผู้พูด';
      const firstAudio = timings.find((timing) => timing.audio_available && timing.audio_url);
      row.querySelector('.status-label').textContent = firstAudio ? 'พร้อมฟัง' : 'ยังไม่มีไฟล์เสียง';
      row.querySelector('.audio-line-text').textContent = line.text;
      const playerWrap = row.querySelector('.audio-player-wrap');
      if (firstAudio) {
        const audio = document.createElement('audio');
        audio.controls = true;
        audio.preload = 'none';
        audio.src = firstAudio.audio_url;
        audio.className = 'studio-audio-player';
        playerWrap.append(audio);
      }
      row.querySelector('.audio-line-meta').textContent = 'เวลาที่กำหนดจาก timeline · กดเล่นเพื่อตรวจความชัดของเสียงพูด';
      const timingList = row.querySelector('.audio-timing-list');
      if (!timings.length) {
        const note = document.createElement('span'); note.className = 'muted-note'; note.textContent = 'ยังไม่ได้กำหนดช่วงเวลา'; timingList.append(note);
      } else timings.forEach((timing) => {
        const item = document.createElement('span'); item.className = 'timing-chip';
        item.textContent = `${timing.scene_id} · ${formatTime(timing.start_seconds)}–${formatTime(timing.end_seconds)} · เฟรม ${timing.start_frame}–${timing.end_frame}`;
        timingList.append(item);
      });
      list.append(row);
    });
    content.append(list);
  }

  async function renderModels(content, data) {
    let defaultChars = [];
    try {
      const defaultsRes = await window.StudioApi.getDefaultCharacters();
      defaultChars = defaultsRes?.items || [];
    } catch {
      defaultChars = [];
    }
    const groups = [
      { title: 'โมเดล VRM เปลือยตั้งต้น (Immutable Base Templates — แยกโคลนไปสร้างต่อ)', items: defaultChars.map((item) => ({
        name: item.label, id: item.base_id, sub: `${item.path} · ${item.integrity_ok ? 'SHA-256 ปกติ (ห้ามแก้ไขทับ)' : 'ไฟล์ไม่ครบ'}`,
        available: item.file_available, kind: 'โมเดลตั้งต้น', isCharacter: true,
        mediaUrl: item.media_url, thumbnailUrl: '', kindLabel: 'Base Bare VRM',
      })) },
      { title: 'ตัวละครเฉพาะเรื่อง (Isolated Story Characters)', items: (data.characters || []).map((item) => ({
        name: item.name, id: item.character_id, sub: (item.traits || []).join(' · ') || item.asset_id,
        available: item.asset_available, kind: 'ไฟล์โมเดล', isCharacter: true,
        mediaUrl: item.media_url, thumbnailUrl: item.thumbnail_url, kindLabel: 'Character VRM',
      })) },
      { title: 'สภาพแวดล้อม', items: (data.environments || []).map((item) => ({
        name: item.name, id: item.environment_id, sub: item.asset_id,
        available: item.asset_available, kind: 'ไฟล์ฉาก', isCharacter: false,
        mediaUrl: item.media_url, thumbnailUrl: item.thumbnail_url, kindLabel: 'Environment',
      })) },
      { title: 'Asset อื่น', items: (data.assets || []).filter((item) => !['character', 'environment'].includes(item.kind)).map((item) => ({
        name: item.asset_id, id: item.asset_id, sub: `${item.kind} · ${item.path} · v${item.version}`,
        available: item.file_available, kind: 'ไฟล์ asset', isCharacter: false,
        mediaUrl: item.media_url, thumbnailUrl: item.thumbnail_url, kindLabel: item.kind,
      })) },
    ];
    let rendered = false;
    groups.forEach((group) => {
      if (!group.items.length) return;
      rendered = true;
      const section = document.createElement('section'); section.className = 'studio-model-section';
      const heading = document.createElement('div'); heading.className = 'studio-list-heading';
      heading.innerHTML = `<span class="section-kicker"></span><span>${group.items.length} รายการ</span>`;
      heading.querySelector('.section-kicker').textContent = group.title;
      const list = document.createElement('div'); list.className = 'studio-model-grid';
      group.items.forEach((item) => {
        const card = document.createElement('article'); card.className = 'studio-model-card';
        card.innerHTML = `<div class="model-thumb-wrap"></div><span class="section-kicker"></span><h3></h3><p></p><div class="model-card-actions"><span class="model-file-status"></span><button type="button" class="inspect-3d-btn">เปิดดูตัวอย่าง 3 มิติ</button></div>`;
        if (item.thumbnailUrl) {
          const img = document.createElement('img');
          img.src = item.thumbnailUrl;
          img.alt = item.name;
          img.className = 'model-thumb-img';
          card.querySelector('.model-thumb-wrap').append(img);
        }
        card.querySelector('.section-kicker').textContent = item.id;
        card.querySelector('h3').textContent = item.name;
        card.querySelector('p').textContent = item.sub || 'ยังไม่มีรายละเอียดเพิ่มเติม';
        const status = card.querySelector('.model-file-status');
        status.textContent = item.available ? 'พร้อมใช้งาน' : `ยังไม่มี${item.kind}`;
        status.classList.toggle('status-ready', item.available);
        const btn = card.querySelector('.inspect-3d-btn');
        btn.disabled = !item.available;
        btn.addEventListener('click', () => {
          if (window.StudioVRMInspector) window.StudioVRMInspector.open(item);
        });
        list.append(card);
      });
      section.append(heading, list); content.append(section);
    });
    if (!rendered) emptyMessage(content, 'ยังไม่มีข้อมูลโมเดลในโปรเจ็กต์นี้');
  }

  function renderScenes(content, data, episodeId) {
    const scenes = (data.items || []).filter((scene) => scene.episode_id === episodeId);
    if (!scenes.length) return emptyMessage(content, 'ตอนนี้ยังไม่มีข้อมูลซีน');
    const list = document.createElement('div'); list.className = 'studio-record-list';
    scenes.forEach((scene, index) => {
      const details = document.createElement('details'); details.className = 'scene-record';
      const summary = document.createElement('summary'); summary.className = 'scene-summary';
      summary.innerHTML = `<span class="studio-record-index">${String(index + 1).padStart(2, '0')}</span><span class="studio-record-main"><strong></strong><small></small></span><span class="studio-record-meta"></span>`;
      summary.querySelector('strong').textContent = scene.title;
      summary.querySelector('small').textContent = scene.summary || scene.environment_name || scene.environment_id || 'ไม่มีคำอธิบายซีน';
      summary.querySelector('.studio-record-meta').textContent = `${formatDuration(scene.duration_seconds)} · ${scene.fps} FPS`;
      const detail = document.createElement('div'); detail.className = 'scene-detail-grid';
      const facts = [
        ['สภาพแวดล้อม', scene.environment_name || scene.environment_id || 'ไม่ระบุ'],
        ['ตัวละคร', (scene.character_names || []).join(', ') || 'ไม่มีตัวละครในภาพ'],
        ['กล้อง', scene.camera?.preset || 'ยังไม่กำหนด'],
        ['แสง', scene.lighting?.preset || 'ยังไม่กำหนด'],
        ['เวลา', `${scene.start_frame}–${scene.end_frame} เฟรม`],
      ];
      facts.forEach(([label, value]) => {
        const fact = document.createElement('div'); fact.className = 'scene-fact';
        const key = document.createElement('span'); key.textContent = label;
        const val = document.createElement('strong'); val.textContent = value;
        fact.append(key, val); detail.append(fact);
      });
      if (scene.preview_urls?.length) {
        const strip = document.createElement('div'); strip.className = 'scene-preview-strip';
        scene.preview_urls.forEach((p) => {
          const fig = document.createElement('figure'); fig.className = 'scene-preview-frame';
          const img = document.createElement('img'); img.src = p.url; img.alt = `${scene.title} (${p.label})`;
          const cap = document.createElement('figcaption'); cap.textContent = p.label.toUpperCase();
          fig.append(img, cap); strip.append(fig);
        });
        details.append(summary, strip, detail);
      } else {
        details.append(summary, detail);
      }
      list.append(details);
    });
    content.append(list);
  }

  function renderTimeline(content, data) {
    const fps = data.fps || 30;
    const durationSeconds = Math.max(1, Number(data.duration_seconds) || 1);
    const lanePad = 16;
    const width = Math.max(640, Math.ceil(durationSeconds * state.zoom) + lanePad * 2);
    const tickStep = durationSeconds <= 60 ? 5 : Math.max(10, Math.ceil(durationSeconds / 12 / 10) * 10);
    const selectedEpisode = (state.overview?.episodes || []).find((item) => item.episode_id === data.episode_id);
    const toolbar = document.createElement('div'); toolbar.className = 'timeline-toolbar';
    toolbar.innerHTML = `<div class="timeline-facts"><span>${fps} FPS</span><span>${formatDuration(durationSeconds)}</span><span>${data.duration_frames.toLocaleString()} เฟรม</span></div><div class="timeline-zoom"><span>ซูมมุมมอง</span><button type="button" aria-label="ซูมออก">−</button><button type="button" aria-label="ซูมเข้า">+</button></div>`;
    toolbar.querySelector('[aria-label="ซูมออก"]').addEventListener('click', () => { state.zoom = Math.max(18, state.zoom - 10); renderTimeline(content, data); });
    toolbar.querySelector('[aria-label="ซูมเข้า"]').addEventListener('click', () => { state.zoom = Math.min(96, state.zoom + 10); renderTimeline(content, data); });
    const board = document.createElement('div'); board.className = 'timeline-scroll';
    const trackList = document.createElement('div'); trackList.className = 'timeline-board'; trackList.style.setProperty('--ruler-width', `${width}px`);
    const rulerRow = document.createElement('div'); rulerRow.className = 'timeline-ruler-row';
    rulerRow.innerHTML = '<div class="timeline-track-label">แทร็ก</div><div class="timeline-ruler"></div>';
    const ruler = rulerRow.querySelector('.timeline-ruler'); ruler.style.width = `${width}px`;
    for (let second = 0; second <= durationSeconds; second += tickStep) {
      const tick = document.createElement('span'); tick.className = 'timeline-tick'; tick.style.left = `${lanePad + second * state.zoom}px`; tick.textContent = formatTime(second); ruler.append(tick);
    }
    trackList.append(rulerRow);
    const tracks = data.tracks || [];
    tracks.forEach((track) => {
      const row = document.createElement('div'); row.className = `timeline-track-row track-${track.kind}`;
      const label = document.createElement('div'); label.className = 'timeline-track-label'; label.textContent = track.label;
      const lane = document.createElement('div'); lane.className = 'timeline-lane'; lane.style.width = `${width}px`;
      for (let second = 0; second <= durationSeconds; second += tickStep) {
        const gridLine = document.createElement('span'); gridLine.className = 'timeline-grid-line'; gridLine.style.left = `${lanePad + second * state.zoom}px`; lane.append(gridLine);
      }
      if (!track.clips?.length) {
        const empty = document.createElement('span'); empty.className = 'timeline-lane-empty';
        empty.textContent = track.track_id === 'music-sfx' ? 'ยังไม่มีข้อมูลเพลงหรือเสียงประกอบ' : track.track_id === 'subtitles' ? 'ยังไม่มีซับไตเติลใน timeline' : 'ยังไม่มีรายการ';
        lane.append(empty);
      } else track.clips.forEach((clip) => {
        const start = clip.start_frame / fps;
        const duration = Math.max(clip.duration_frames / fps, .25);
        const block = document.createElement('button'); block.type = 'button';
        block.className = `timeline-clip clip-${track.kind}${state.selectedClip?.id === `${track.track_id}:${clip.event_id || clip.scene_id}` ? ' selected' : ''}`;
        block.style.left = `${lanePad + start * state.zoom + 6}px`;
        block.style.width = `${Math.max(20, duration * state.zoom - 12)}px`;
        block.title = `${clip.title || clip.speaker || clip.text || ''} · ${formatTime(start)}–${formatTime(start + duration)}`;
        block.textContent = clip.title || clip.speaker || clip.subtitle || clip.text || clip.scene_id || 'คลิป';
        block.setAttribute('aria-label', `${track.label}: ${block.title}`);
        block.addEventListener('click', () => {
          state.selectedClip = { id: `${track.track_id}:${clip.event_id || clip.scene_id}`, track: track.label, clip, start, duration };
          renderTimeline(content, data);
        });
        lane.append(block);
      });
      row.append(label, lane); trackList.append(row);
    });
    board.append(trackList);
    const selected = document.createElement('div'); selected.className = 'timeline-selection';
    selected.innerHTML = '<span class="section-kicker">รายละเอียดที่เลือก</span><p></p>';
    const info = selected.querySelector('p');
    if (state.selectedClip) {
      const clip = state.selectedClip.clip;
      info.textContent = `${state.selectedClip.track} · ${clip.title || clip.speaker || clip.subtitle || clip.text || clip.scene_id} · ${formatTime(state.selectedClip.start)}–${formatTime(state.selectedClip.start + state.selectedClip.duration)} · เฟรม ${clip.start_frame}–${clip.end_frame}${clip.audio_available === false ? ' · ยังไม่มีไฟล์เสียง' : ''}`;
    } else info.textContent = 'เลือกคลิปเพื่อดูรายละเอียด; การเลือกนี้ไม่แก้ข้อมูลในโปรเจ็กต์';
    content.replaceChildren(toolbar, board, selected);
  }

  function emptyMessage(parent, message) {
    const empty = document.createElement('div'); empty.className = 'studio-empty-inline'; empty.textContent = message; parent.append(empty);
  }

  function show() {
    $('#studioView').classList.remove('hidden');
    const params = new URLSearchParams(location.search);
    const projectId = params.get('project');
    const area = params.get('area');
    const episodeId = params.get('episode');
    if (!projectId) { state.overview = null; state.projectId = ''; showProjects(); return; }
    if (!area) { loadOverview(projectId); return; }
    loadArea(projectId, area, episodeId);
  }

  $('#studioBackProjects').addEventListener('click', () => route());
  $('#studioBackProject').addEventListener('click', () => route({ project: state.projectId }));
  $('#studioRetry').addEventListener('click', show);
  $('#studioRefresh').addEventListener('click', showProjects);
  window.StudioPage = Object.freeze({ show, hide() { $('#studioView').classList.add('hidden'); } });
})();
