const $ = (selector) => document.querySelector(selector);
const state = { series: [], filteredSeries: [], selectedSeries: null, episodes: [], selectedEpisode: null, search: '' };

function formatDuration(seconds) {
  const value = Math.max(0, Math.floor(seconds || 0));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  if (hours) return `${hours} ชม. ${minutes} นาที`;
  if (minutes) return `${minutes} นาที`;
  return `${value} วินาที`;
}

function showError(message) {
  $('#loading').classList.add('hidden');
  $('#seriesSection').classList.add('hidden');
  $('#episodeSection').classList.add('hidden');
  $('#errorText').textContent = message;
  $('#errorState').classList.remove('hidden');
}

async function loadSeries() {
  $('#loading').classList.remove('hidden');
  $('#errorState').classList.add('hidden');
  $('#seriesSection').classList.add('hidden');
  $('#episodeSection').classList.add('hidden');
  $('#emptyState').classList.add('hidden');
  try {
    const data = await window.StudioApi.listSeries();
    state.series = data.items || [];
    renderSeries();
    const params = new URLSearchParams(location.search);
    const requestedSeries = state.series.find((item) => item.series_id === params.get('series'));
    if (requestedSeries) await openSeries(requestedSeries, { push: false, requestedEpisode: params.get('episode') });
  } catch (error) {
    showError(`โหลดข้อมูลไม่สำเร็จ (${error.message})`);
  } finally {
    $('#loading').classList.add('hidden');
  }
}

function renderSeries() {
  const grid = $('#seriesGrid');
  grid.replaceChildren();
  state.filteredSeries = state.series.filter((series) => `${series.title} ${series.visual_style || ''}`.toLocaleLowerCase('th').includes(state.search.toLocaleLowerCase('th')));
  $('#seriesCount').textContent = `${state.filteredSeries.length} จาก ${state.series.length} เรื่อง`;
  const totalEpisodes = state.series.reduce((sum, series) => sum + (Number(series.episode_count) || 0), 0);
  $('#libraryStats').innerHTML = `<span><b>${state.series.length}</b> เรื่อง</span><span><b>${totalEpisodes}</b> ตอน</span><span><b>${state.filteredSeries.length}</b> รายการที่ตรงกับการค้นหา</span>`;
  if (!state.series.length || !state.filteredSeries.length) {
    $('#emptyState').classList.remove('hidden');
    $('#emptyState').querySelector('h2').textContent = state.search ? 'ไม่พบเรื่องที่ค้นหา' : 'ยังไม่มีเรื่องในคลัง';
    $('#emptyState').querySelector('p').textContent = state.search ? 'ลองค้นด้วยชื่อเรื่องหรือรูปแบบภาพยนตร์' : 'เพิ่มซีรีส์และตอนในโฟลเดอร์ projects แล้วรีเฟรชหน้านี้';
    $('#seriesSection').classList.toggle('hidden', !state.series.length);
    return;
  }
  $('#emptyState').classList.add('hidden');
  $('#seriesSection').classList.remove('hidden');
  state.filteredSeries.forEach((series, index) => {
    const card = document.createElement('article');
    card.className = 'series-card';
    card.tabIndex = 0;
    card.setAttribute('role', 'button');
    card.innerHTML = `<div class="series-art"><div class="art-orbit"></div><div class="art-number">${String(index + 1).padStart(2, '0')}</div><span class="art-tag">${escapeHtml((series.visual_style || 'STUDIO ORIGINAL').replaceAll('-', ' ').toUpperCase())}</span></div><div class="series-info"><div><h3></h3><p>${escapeHtml(series.language || '—')} · ${formatDuration(series.total_seconds)}</p></div><div class="series-meta">${series.episode_count}<small>ตอน</small></div></div>`;
    card.querySelector('h3').textContent = series.title;
    card.addEventListener('click', () => openSeries(series));
    card.addEventListener('keydown', (event) => { if (event.key === 'Enter' || event.key === ' ') openSeries(series); });
    grid.append(card);
  });
  $('#seriesSection').classList.remove('hidden');
}

async function openSeries(series, options = {}) {
  state.selectedSeries = series;
  state.selectedEpisode = null;
  if (options.push !== false) {
    const url = new URL(location.href);
    url.searchParams.set('series', series.series_id);
    url.searchParams.delete('episode');
    history.pushState({}, '', url);
  }
  $('#crumbCurrent').textContent = series.title;
  $('#seriesSection').classList.add('hidden');
  $('#emptyState').classList.add('hidden');
  $('#episodeSection').classList.remove('hidden');
  $('#selectedSeries').replaceChildren();
  const kicker = document.createElement('span'); kicker.className = 'section-kicker'; kicker.textContent = 'SERIES / ' + (series.visual_style || 'STUDIO ORIGINAL').toUpperCase();
  const title = document.createElement('h2'); title.textContent = series.title;
  const detail = document.createElement('p'); detail.textContent = `${series.episode_count} ตอน · ${formatDuration(series.total_seconds)} · ${series.language || 'ไม่ระบุภาษา'}`;
  $('#selectedSeries').append(kicker, title, detail);
  $('#episodeList').innerHTML = '<div class="loading-state"><span class="loader"></span> กำลังโหลดตอน...</div>';
  $('#detailPanel').innerHTML = '<div class="detail-placeholder"><b>เลือกตอนเพื่อดูรายละเอียด</b><p>คลิปตัวอย่างและไฟล์ดาวน์โหลดจะแสดงตรงนี้</p></div>';
  try {
    const data = await window.StudioApi.listEpisodes(series.series_id);
    state.episodes = data.items || [];
    renderEpisodes();
    const requestedEpisode = state.episodes.find((item) => item.episode_id === options.requestedEpisode);
    if (requestedEpisode) selectEpisode(requestedEpisode, { push: false });
  } catch (error) {
    $('#episodeList').textContent = `โหลดรายการตอนไม่สำเร็จ (${error.message})`;
  }
}

function renderEpisodes() {
  const list = $('#episodeList');
  list.replaceChildren();
  $('#episodeCount').textContent = `${state.episodes.length} ตอน`;
  state.episodes.forEach((episode) => {
    const row = document.createElement('article');
    row.className = `episode-row${state.selectedEpisode?.episode_id === episode.episode_id ? ' selected' : ''}`;
    row.tabIndex = 0;
    row.setAttribute('role', 'button');
    row.setAttribute('aria-label', `ดูตอนที่ ${episode.episode_number}: ${episode.title}`);
    const final = (episode.downloads || []).find((item) => item.artifact_id === 'final');
    const available = Boolean(final);
    const current = Boolean(final?.is_current_release);
    const badge = !available ? 'ยังไม่มีวิดีโอ' : current ? 'ฉบับล่าสุด' : 'มีไฟล์ · ยังไม่ผ่าน release';
    row.innerHTML = `<div class="episode-index">${String(episode.episode_number).padStart(2, '0')}</div><div class="episode-text"><h3></h3><p>EPISODE ${String(episode.episode_number).padStart(2, '0')} · ${formatDuration(episode.duration_seconds)} · ${episode.fps} FPS</p></div><span class="${current ? 'ready-badge' : 'pending-badge'}">${badge}</span><span class="episode-arrow">›</span>`;
    row.querySelector('h3').textContent = episode.title;
    row.addEventListener('click', () => selectEpisode(episode));
    row.addEventListener('keydown', (event) => { if (event.key === 'Enter' || event.key === ' ') selectEpisode(episode); });
    list.append(row);
  });
  if (!state.episodes.length) list.innerHTML = '<div class="empty-state"><h2>ยังไม่มีตอน</h2><p>เพิ่ม episode ในโปรเจ็กต์แล้วรีเฟรชคลัง</p></div>';
}

function selectEpisode(episode, options = {}) {
  state.selectedEpisode = episode;
  if (options.push !== false) {
    const url = new URL(location.href);
    url.searchParams.set('series', state.selectedSeries.series_id);
    url.searchParams.set('episode', episode.episode_id);
    history.pushState({}, '', url);
  }
  renderEpisodes();
  renderDetails(episode);
}

function renderDetails(episode) {
  const panel = $('#detailPanel');
  panel.replaceChildren();
  const head = document.createElement('div'); head.className = 'detail-head';
  head.innerHTML = `<span class="section-kicker">EPISODE ${String(episode.episode_number).padStart(2, '0')}</span><h3></h3><p>${formatDuration(episode.duration_seconds)} · ${episode.fps} FPS</p>`;
  head.querySelector('h3').textContent = episode.title;
  panel.append(head);
  const frame = document.createElement('div'); frame.className = 'video-frame';
  let versionNote = null;
  const finalVideo = (episode.downloads || []).find((item) => item.artifact_id === 'final');
  if (finalVideo) {
    const video = document.createElement('video'); video.controls = true; video.preload = 'metadata';
    video.src = mediaUrl(state.selectedSeries.series_id, episode.episode_id, finalVideo.artifact_id, finalVideo.updated_at_ns);
    video.onerror = () => {
      if (frame.querySelector('.video-load-error')) return;
      const note = document.createElement('small'); note.className = 'video-load-error';
      note.textContent = 'เปิดไฟล์วิดีโอไม่ได้ ลองรีเฟรชรายการเพื่อตรวจสอบไฟล์ล่าสุด';
      frame.append(note);
    };
    frame.append(video);
    versionNote = document.createElement('small'); versionNote.className = 'video-version-note';
    const renderedAt = finalVideo.updated_at_ns ? new Date(finalVideo.updated_at_ns / 1e6).toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' }) : 'ไม่ทราบเวลา';
    const size = Number(finalVideo.size_bytes) ? `${(finalVideo.size_bytes / (1024 ** 3)).toFixed(2)} GB` : 'ไม่ทราบขนาด';
    versionNote.textContent = `แก้ไขไฟล์ ${renderedAt} · ${size}`;
    if (!finalVideo.is_current_release) {
      const note = document.createElement('small'); note.className = 'video-status-note';
      note.textContent = 'ไฟล์นี้ยังไม่ผ่าน release stage จึงแสดงเป็นฉบับที่มีอยู่'; frame.append(note);
    }
  } else {
    frame.innerHTML = '<div class="video-unavailable"><b>ยังไม่มีไฟล์หนังฉบับเต็ม</b><small>เมื่อเรนเดอร์เสร็จ ไฟล์จะแสดงในรายการดาวน์โหลด</small></div>';
  }
  panel.append(frame);
  if (versionNote) panel.append(versionNote);
  const downloads = document.createElement('div'); downloads.className = 'download-list';
  const title = document.createElement('h4'); title.textContent = 'ไฟล์วิดีโอ'; downloads.append(title);
  const items = episode.downloads || [];
  if (!items.length) {
    const note = document.createElement('p'); note.className = 'no-download'; note.textContent = 'ยังไม่มีไฟล์ให้ดาวน์โหลด'; downloads.append(note);
  } else {
    items.forEach((item) => {
      const row = document.createElement('div'); row.className = 'download-item';
      const label = document.createElement('span'); label.textContent = `${item.label} · ${item.file_name}`;
      const link = document.createElement('a'); link.href = downloadUrl(state.selectedSeries.series_id, episode.episode_id, item.artifact_id, item.updated_at_ns); link.textContent = 'ดาวน์โหลด ↓';
      row.append(label, link); downloads.append(row);
    });
  }
  panel.append(downloads);
}

function downloadUrl(seriesId, episodeId, artifactId, version = '') {
  const url = `/download/series/${encodeURIComponent(seriesId)}/episodes/${encodeURIComponent(episodeId)}/artifact-${encodeURIComponent(artifactId)}`;
  return version ? `${url}?v=${encodeURIComponent(version)}` : url;
}

function mediaUrl(seriesId, episodeId, artifactId, version = '') {
  const url = `/media/series/${encodeURIComponent(seriesId)}/episodes/${encodeURIComponent(episodeId)}/artifact-${encodeURIComponent(artifactId)}`;
  return version ? `${url}?v=${encodeURIComponent(version)}` : url;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}

$('#refreshButton').addEventListener('click', loadSeries);
$('#retryButton').addEventListener('click', loadSeries);
$('#seriesSearch').addEventListener('input', (event) => { state.search = event.target.value.trim(); renderSeries(); });
document.addEventListener('keydown', (event) => {
  if (event.key === '/' && !['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) {
    event.preventDefault(); $('#seriesSearch').focus();
  }
  if (event.key === 'Escape' && document.activeElement === $('#seriesSearch')) { $('#seriesSearch').value = ''; state.search = ''; renderSeries(); $('#seriesSearch').blur(); }
});
$('#backButton').addEventListener('click', () => {
  state.selectedSeries = null; state.selectedEpisode = null;
  history.pushState({}, '', location.pathname);
  $('#crumbCurrent').textContent = 'ผลงานทั้งหมด';
  $('#episodeSection').classList.add('hidden'); $('#seriesSection').classList.remove('hidden');
});

window.LibraryPage = Object.freeze({
  show() {
    $('#libraryView').classList.remove('hidden');
    loadSeries();
  },
  hide() { $('#libraryView').classList.add('hidden'); },
});
