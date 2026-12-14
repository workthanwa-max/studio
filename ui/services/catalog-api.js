// Centralized read-only API client. Views use this service instead of calling fetch directly.
(() => {
  async function request(path) {
    let response;
    try {
      response = await fetch(path, { cache: 'no-store', headers: { Accept: 'application/json' } });
    } catch {
      throw new Error('เชื่อมต่อเซิร์ฟเวอร์ไม่ได้');
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.error || `เกิดข้อผิดพลาด (${response.status})`);
    }
    return response.json();
  }

  window.StudioApi = Object.freeze({
    listSeries: () => request('/api/series'),
    listEpisodes: (seriesId) => request(`/api/series/${encodeURIComponent(seriesId)}/episodes`),
    listStudioProjects: () => request('/api/studio/projects'),
    getStudioOverview: (projectId) => request(`/api/studio/projects/${encodeURIComponent(projectId)}/overview`),
    getStudioArea: (projectId, area, episodeId) => {
      const query = episodeId ? `?episode=${encodeURIComponent(episodeId)}` : '';
      return request(`/api/studio/projects/${encodeURIComponent(projectId)}/${encodeURIComponent(area)}${query}`);
    },
    getDirectorAudit: (projectId, episodeId) => {
      const query = episodeId ? `?episode=${encodeURIComponent(episodeId)}` : '';
      return request(`/api/studio/projects/${encodeURIComponent(projectId)}/director-audit${query}`);
    },
    getCompiledIR: (projectId, episodeId) => {
      const query = episodeId ? `?episode=${encodeURIComponent(episodeId)}` : '';
      return request(`/api/studio/projects/${encodeURIComponent(projectId)}/compiled-ir${query}`);
    },
    listRenderJobs: (projectId, episodeId) => {
      const params = new URLSearchParams();
      if (projectId) params.set('project', projectId);
      if (episodeId) params.set('episode', episodeId);
      const q = params.toString();
      return request(`/api/studio/render-jobs${q ? `?${q}` : ''}`);
    },
    enqueueRenderJob: async (payload) => {
      const res = await fetch('/api/studio/render-jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `เกิดข้อผิดพลาด (${res.status})`);
      return data;
    },
    cancelRenderJob: async (jobId) => {
      const res = await fetch(`/api/studio/render-jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: 'POST',
        headers: { Accept: 'application/json' },
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `เกิดข้อผิดพลาด (${res.status})`);
      return data;
    },
    getDefaultCharacters: () => request('/api/studio/defaults/characters'),
  });
})();
