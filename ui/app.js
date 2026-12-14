function routeUrl(view, params = {}) {
  const url = new URL(location.href);
  url.search = '';
  url.searchParams.set('view', view);
  for (const [key, value] of Object.entries(params)) {
    if (value) url.searchParams.set(key, value);
  }
  return url;
}

function applyMainRoute() {
  const view = new URLSearchParams(location.search).get('view') || 'library';
  const isStudio = view === 'studio';
  const isRealtime = view === 'realtime';
  const isArch = view === 'architecture';
  const isWorkflow = view === 'workflow';
  const isLibrary = !isStudio && !isRealtime && !isArch && !isWorkflow;

  const navMap = [
    ['#libraryNav', isLibrary],
    ['#studioNav', isStudio],
    ['#realtimeNav', isRealtime],
    ['#archNav', isArch],
    ['#workflowNav', isWorkflow],
  ];
  for (const [sel, active] of navMap) {
    const el = document.querySelector(sel);
    if (!el) continue;
    el.classList.toggle('active', active);
    if (active) el.setAttribute('aria-current', 'page');
    else el.removeAttribute('aria-current');
  }

  document.querySelector('#crumbCurrent').textContent = isRealtime
    ? 'ห้องพรีวิวสด'
    : isStudio
      ? 'สตูดิโอ'
      : isArch
        ? 'สถาปัตยกรรม'
        : isWorkflow
          ? 'ขั้นตอนการทำงาน'
          : 'ผลงานทั้งหมด';
  document.querySelector('#refreshButton').classList.toggle('hidden', !isLibrary);

  window.LibraryPage.hide();
  window.StudioPage.hide();
  window.RealtimePage?.hide();
  window.ArchitecturePage?.hide();
  window.WorkflowPage?.hide();

  if (isRealtime) {
    window.RealtimePage?.show();
  } else if (isStudio) {
    window.StudioPage.show();
  } else if (isArch) {
    window.ArchitecturePage?.show();
  } else if (isWorkflow) {
    window.WorkflowPage?.show();
  } else {
    window.LibraryPage.show();
  }
}

document.querySelector('#libraryNav').addEventListener('click', () => {
  history.pushState({}, '', routeUrl('library'));
  applyMainRoute();
});
document.querySelector('#studioNav').addEventListener('click', () => {
  history.pushState({}, '', routeUrl('studio'));
  applyMainRoute();
});
document.querySelector('#realtimeNav')?.addEventListener('click', () => {
  history.pushState({}, '', routeUrl('realtime'));
  applyMainRoute();
});
document.querySelector('#archNav')?.addEventListener('click', () => {
  history.pushState({}, '', routeUrl('architecture'));
  applyMainRoute();
});
document.querySelector('#workflowNav')?.addEventListener('click', () => {
  history.pushState({}, '', routeUrl('workflow'));
  applyMainRoute();
});
window.addEventListener('popstate', applyMainRoute);
applyMainRoute();
