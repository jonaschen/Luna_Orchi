'use strict';
// Studio front-end. Talks only to /api/*; all logic lives server-side.
// Shared by the sibling studios: keep the scripts identical in both (the brand is read from index.html).

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fileUrl = (name) => '/files/' + encodeURIComponent(name);
const AUTO = '__auto__';
const HEADER = $('meta[name="studio-header"]').content;
const BRAND = document.title;
const icon = (name) => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const iconBtn = (name, label, attrs) => `<button class="icon" ${attrs} title="${esc(label)}" aria-label="${esc(label)}">${icon(name)}</button>`;

const App = { settingsPatchers: [], board: null, settings: null, selected: new Set(), selectedMusic: new Set(), stage: 'all', jobsBusy: false, lastDone: 0 };

async function api(method, path, body) {
  const opts = { method, headers: { [HEADER]: '1' } };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function toast(msg, isError = false) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast' + (isError ? ' error' : '');
  if (t.matches(':popover-open')) t.hidePopover();
  t.showPopover();  // re-shown so it also lands above an open dialog
  clearTimeout(toast._t); toast._t = setTimeout(() => t.hidePopover(), isError ? 6000 : 2500);
}
const guard = (fn) => async (...args) => { try { await fn(...args); } catch (e) { toast(e.message, true); } };
const fmtBytes = (b) => b > 1e9 ? (b / 1e9).toFixed(2) + ' GB' : b > 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' KB';

// ---------------------------------------------------------------- dialogs & menus
function openDialog(sel) {
  const d = $(sel);
  d.returnValue = '';  // otherwise Esc would repeat the answer given last time
  d.showModal();
}
function openMenu(sel, anchor) {
  const menu = $(sel); menu.showPopover();
  const a = anchor.getBoundingClientRect(), m = menu.getBoundingClientRect();
  menu.style.left = Math.max(8, Math.min(a.right - m.width, innerWidth - m.width - 8)) + 'px';
  menu.style.top = (a.bottom + m.height + 12 > innerHeight ? Math.max(8, a.top - m.height - 4) : a.bottom + 4) + 'px';
}
function initOverlays() {
  $$('dialog').forEach((d) => d.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-close]');
    if (btn) d.close(btn.dataset.close); else if (e.target === d) backdropClose(d, e);
  }));
  $$('.menu').forEach((m) => m.addEventListener('click', (e) => { if (e.target.closest('button')) m.hidePopover(); }));
  document.addEventListener('scroll', () => $$('.menu:popover-open').forEach((m) => m.hidePopover()), { passive: true });
}
// Only read-only dialogs close on a backdrop click: a stray click must not discard typed text.
function backdropClose(d, e) {
  const r = d.getBoundingClientRect();
  const outside = e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  if (outside && ['video-dialog', 'script-dialog'].includes(d.id)) d.close('');
}

// ---------------------------------------------------------------- tabs
function initTabs() {
  $('#tabs').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-tab]'); if (!btn) return;
    $$('#tabs button').forEach((b) => { b.classList.toggle('active', b === btn); b.toggleAttribute('aria-current', b === btn); });
    document.title = `${$('h1', $('#tab-' + btn.dataset.tab)).textContent} · ${BRAND}`; scrollTo(0, 0);
    $$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === 'tab-' + btn.dataset.tab));
    history.replaceState(null, '', '#' + btn.dataset.tab);
    document.dispatchEvent(new CustomEvent('tab-shown', { detail: btn.dataset.tab }));
  });
}
function showTabFromHash() {
  const btn = $(`#tabs button[data-tab="${location.hash.slice(1)}"]`);
  if (btn) btn.click();
}

// ---------------------------------------------------------------- work folders
const WORKDIR_PICKERS = '#workdir-select, #scripts-workdir';
async function switchWorkdir(path) {
  App.selected.clear(); App.selectedMusic.clear();
  await api('POST', '/api/workdir', { path });
  $$(WORKDIR_PICKERS).forEach((sel) => { sel.value = path; });
  await loadBoard();
  document.dispatchEvent(new CustomEvent('workdir-changed', { detail: path }));
}
async function loadWorkdirs() {
  const data = await api('GET', '/api/workdirs');
  const dirs = [''].concat(data.dirs);
  if (data.current && !dirs.includes(data.current)) dirs.push(data.current);
  // Group by parent folder, so the part that tells the series apart is what fits in the box.
  const groups = new Map();
  dirs.forEach((d) => { const at = d.lastIndexOf('/'), parent = d.slice(0, Math.max(at, 0)); groups.set(parent, (groups.get(parent) || []).concat(d)); });
  const option = (d) => `<option value="${esc(d)}">${esc(d.split('/').pop() || '（根目錄）')}</option>`;
  const html = [...groups].map(([parent, list]) => (parent ? `<optgroup label="${esc(parent)}">${list.map(option).join('')}</optgroup>` : list.map(option).join(''))).join('');
  // The header picker and the scripts tab's picker (each work folder has its own scripts_dir) stay in step.
  $$(WORKDIR_PICKERS).forEach((sel) => { sel.innerHTML = html; sel.value = data.current; });
}

// ---------------------------------------------------------------- story-script folder picker
// Each work folder points at its own scripts_dir; the picker lists folders holding episode scripts.
let scriptDirs = [];
function renderScriptDirs() {
  const q = $('#script-dir-filter').value.trim().toLowerCase();
  const current = (App.board && App.board.folder.scripts_dir) || '';
  const rows = scriptDirs.filter((d) => !q || d.dir.toLowerCase().includes(q));
  $('#script-dir-pick').innerHTML = rows.map((d) =>
    `<option value="${esc(d.dir)}" ${d.dir === current ? 'selected' : ''}>${esc(d.dir)}　— ${d.episodes} 集</option>`).join('');
}
async function openScriptDirPicker() {
  scriptDirs = (await api('GET', '/api/script-dirs')).dirs;
  if (!scriptDirs.length) { toast('根目錄底下找不到含分集稿的資料夾', true); return; }
  $('#script-dir-workdir').textContent = $('#workdir-select').value || '（根目錄）';
  $('#script-dir-filter').value = '';
  renderScriptDirs();
  openDialog('#script-dir-dialog');
}
function initScriptDirPicker() {
  $$('.pick-script-dir').forEach((b) => b.addEventListener('click', guard(openScriptDirPicker)));
  $('#script-dir-filter').addEventListener('input', renderScriptDirs);
  $('#script-dir-pick').addEventListener('dblclick', () => $('#script-dir-dialog').close('ok'));
  $('#script-dir-dialog').addEventListener('close', guard(async () => {
    const dir = $('#script-dir-pick').value;
    if ($('#script-dir-dialog').returnValue !== 'ok' || !dir) return;
    await api('POST', '/api/folder', { patch: { scripts_dir: dir } });
    $('#f-scripts_dir').value = dir;
    await loadBoard();
    document.dispatchEvent(new CustomEvent('scripts-dir-changed', { detail: dir }));
    toast(`故事稿資料夾已設為 ${dir}`);
  }));
}

// ---------------------------------------------------------------- board
// shared_assets/ files (S12-2) are named "shared:<file>"; usable as cover/intro/outro from every season.
const SHARED = 'shared:';
const pickLabel = (n) => (n.startsWith(SHARED) ? '共用：' + n.slice(SHARED.length) : n);
// Files offered in pickers: the season's own files, then the shared ones (never in the Files lists).
function pickable(b) {
  const sh = b.shared || { images: [], audios: [] };
  return { images: b.files.images.concat(sh.images), audios: b.files.audios.concat(sh.audios) };
}

function optionList(names, current, { auto, autoLabel, starred = [] } = {}) {
  const opts = [];
  if (auto) opts.push(`<option value="${AUTO}">${esc(autoLabel)}</option>`);
  opts.push(`<option value="">（無）</option>`);
  const seen = new Set();
  for (const n of starred.concat(names)) {
    if (seen.has(n)) continue; seen.add(n);
    opts.push(`<option value="${esc(n)}">${starred.includes(n) ? '★ ' : ''}${esc(pickLabel(n))}</option>`);
  }
  return opts.join('');
}

function slotSelect(row, slot, names, starred) {
  const source = row[slot + '_source'];
  const isOverride = source === 'override' || source === 'missing';
  const autoLabel = (source === 'default' ? '預設：' : '自動：') + (row[slot] && !isOverride ? pickLabel(row[slot]) : '（無）');
  const html = optionList(names, row[slot], { auto: true, autoLabel, starred });
  const value = isOverride ? (row[slot] || '') : AUTO;
  const label = { image: '圖片', intro: '片頭', outro: '片尾' }[slot];
  const title = { auto: '依集數自動配對', default: '系列預設', override: '手動指定' }[source] || '';
  const note = slot === 'image' && row.image_ambiguous ? '<div class="note">同集有多張圖片，請確認</div>' : '';
  return `<select class="${isOverride ? '' : 'auto'}" data-row="${esc(row.id)}" data-slot="${slot}" data-value="${esc(value)}"
    aria-label="${esc(row.ep)} ${label}" title="${title}">${html}</select>${note}`;
}

function renderBadge(row) {
  const map = { done: ['ok', '已渲染'], stale: ['warn', '素材已變更'], none: ['none', '待渲染'] };
  const [cls, label] = map[row.render_status] || map.none;
  let html = `<span class="badge ${cls}">${label}</span>`;
  if (row.youtube && row.youtube.url) html += `<a class="badge ok" href="${esc(row.youtube.url)}" target="_blank" rel="noopener">YouTube ↗</a>`;
  if (row.upload_deferred) html += '<span class="badge warn" title="今日 YouTube 上傳配額已用完；配額重置後自動上傳">等待配額</span>';
  const when = row.meta && row.meta.publish_at;
  if (when && !uploaded(row)) html += `<span class="badge warn" title="排程公開時間">${esc(new Date(when).toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }))}</span>`;
  return `<div class="badges">${html}</div>`;
}

const thumb = (name) => (name ? `<img class="thumb" loading="lazy" src="${fileUrl(name)}" alt="">` : `<div class="thumb none" title="還沒有圖片">${icon('image')}</div>`);

function rowActions(row) {
  const id = esc(row.id);
  return `<td><div class="actions">
    ${row.render_status !== 'none' ? iconBtn('film', '預覽影片', `data-preview="${esc(row.output)}"`) : ''}
    ${row.render_status === 'done' ? `<button class="small" data-pack="${id}">上架</button>`
    : `<button class="small" data-render="${id}">${row.render_status === 'none' ? '渲染' : '重新渲染'}</button>`}
    ${iconBtn('edit', '編輯 YouTube 標題與說明', `data-meta="${id}"`)}
    ${iconBtn('more', '更多操作', `data-more="${id}"`)}</div></td>`;
}

// A narration row and a theme-song row differ only in the pick class and the intro/outro columns.
function boardRow(row, files, isStory) {
  const images = files.images.map((f) => f.name), audios = files.audios.map((f) => f.name);
  const picked = (isStory ? App.selected : App.selectedMusic).has(row.id);
  const dur = (files.audios.find((a) => a.name === row.id) || {}).duration || '';
  return `<tr class="${row.hidden ? 'hidden-row' : ''} ${picked ? 'picked' : ''}">
    <td><input type="checkbox" class="${isStory ? 'pick' : 'pick-music'}" data-id="${esc(row.id)}" aria-label="選取 ${esc(row.ep || row.id)}" ${picked ? 'checked' : ''}></td>
    <td class="ep">${esc(row.ep || '—')}</td>
    <td><div class="media"><div class="cover">${thumb(row.image)}${iconBtn('play', '試聽', `data-play="${esc(row.id)}"`)}</div>
      <div><div class="name" title="${esc(row.id)}">${esc(row.title || row.id)}</div><div class="sub">${esc(dur)}${row.hidden ? ' · 已隱藏' : ''}</div>
      ${row.warnings.length ? `<div class="note">${row.warnings.map(esc).join('<br>')}</div>` : ''}</div></div></td>
    <td>${slotSelect(row, 'image', images, row.image_candidates)}</td>
    ${isStory ? ['intro', 'outro'].map((slot) => `<td>${slotSelect(row, slot, audios, row.music_candidates)}</td>`).join('') : ''}
    <td>${renderBadge(row)}</td>${rowActions(row)}</tr>`;
}

// Progress stage of a row; every episode is in exactly one, and the filter chips count them.
const uploaded = (r) => !!(r.youtube && r.youtube.video_id);
const stageOf = (r) => (r.render_status !== 'done' ? 'todo' : uploaded(r) ? 'uploaded' : 'done');
const STAGES = [['all', '全部'], ['pending', '待旁白'], ['todo', '待渲染'], ['done', '已渲染'], ['uploaded', '已上架']];
const shown = (rows) => rows.filter((r) => $('#show-hidden').checked || !r.hidden);
const visibleStories = () => shown(App.board.stories).filter((r) => App.stage === 'all' || stageOf(r) === App.stage);

function renderStages(b) {
  const n = { pending: (b.pending || []).length, todo: 0, done: 0, uploaded: 0 };
  shown(b.stories).forEach((r) => { n[stageOf(r)] += 1; });
  n.all = n.pending + n.todo + n.done + n.uploaded;
  if (App.stage === 'uploaded' && !n.uploaded) App.stage = 'all';
  $('#stage-filter').innerHTML = STAGES.filter(([id]) => id !== 'uploaded' || n.uploaded)
    .map(([id, label]) => `<button data-stage="${id}" aria-pressed="${App.stage === id}">${label} <b>${n[id]}</b></button>`).join('');
  $('#nav-board').textContent = n.todo || '';
  $('#nav-scripts').textContent = (b.pending || []).filter((p) => !p.sent).length || '';
}

function renderSelection() {
  const b = App.board, rows = [[visibleStories(), App.selected, 'story', 'stories', '集'], [shown(b.music), App.selectedMusic, 'music', 'music', '首']];
  for (const [list, set, one, many, unit] of rows) {
    const n = list.filter((r) => set.has(r.id)).length, all = $('#select-all-' + many);
    all.checked = n > 0 && n === list.length; all.indeterminate = n > 0 && n < list.length;
    $(`#${one}-bulk`).hidden = !set.size;
    $(`#${one}-selected`).textContent = `已選取 ${set.size} ${unit}` + (set.size > n ? `（${set.size - n} ${unit}不在目前的篩選裡）` : '');
  }
  $$('.pick, .pick-music').forEach((c) => c.closest('tr').classList.toggle('picked', c.checked));
}

// Episode order from a key id like "P7-EP02.5" (rows without a key go last).
function keyOrder(key) {
  const m = /^(?:P(\d+)-)?EP(\d+)(\.5)?$/.exec(key || '');
  return m ? [0, +(m[1] || 0), +m[2], m[3] ? 1 : 0] : [1, 0, 0, 0];
}
const byKey = (a, b) => { const x = keyOrder(a.key), y = keyOrder(b.key); for (let i = 0; i < 4; i++) if (x[i] !== y[i]) return x[i] - y[i]; return 0; };

function pendingRow(p) {
  return `<tr class="pending-row">
    <td></td><td class="ep">${esc(p.ep)}</td>
    <td colspan="4"><div class="media">${thumb(p.image)}<div><div class="name">${esc(p.title)}</div><div class="sub">還沒有旁白音檔</div></div></div></td>
    <td>${p.sent ? '<span class="badge warn">等待下載</span>' : '<span class="badge none">待旁白</span>'}</td>
    <td><div class="actions">${p.sent ? '<a class="btn small" href="#import">匯入</a>' : '<a class="btn small" href="#scripts">準備稿件</a>'}</div></td></tr>`;
}

function renderBoard() {
  const b = App.board; if (!b) return;
  renderStages(b);
  const music = shown(b.music), files = pickable(b);
  const pending = ['all', 'pending'].includes(App.stage) ? (b.pending || []) : [];
  const rows = visibleStories().map((r) => ({ key: r.key, html: boardRow(r, files, true) }))
    .concat(pending.map((p) => ({ key: p.key, html: pendingRow(p) })));
  rows.sort(byKey);
  $('#story-table tbody').innerHTML = rows.map((r) => r.html).join('');
  $('#music-table tbody').innerHTML = music.map((r) => boardRow(r, files, false)).join('');
  $('#story-table').hidden = !rows.length; $('#music-table').hidden = !music.length;
  $('#story-empty').hidden = !!rows.length; $('#music-empty').hidden = !!music.length;
  $('#story-empty').innerHTML = b.stories.length || (b.pending || []).length ? '這個進度目前沒有集數。'
    : '這個系列還沒有集數。先到<a href="#scripts">準備稿件</a>，或在<a href="#files">檔案</a>上傳旁白音檔（.m4a／.wav）。';
  $('#music-count').textContent = `${b.music.length} 首`;
  $$('select[data-slot]').forEach((s) => { s.value = s.dataset.value; });
  const f = b.folder;
  $('#board-title').textContent = f.series_name || '集數看板';
  $('#folder-summary').textContent = f.series_name ? $('#workdir-select').value || '（根目錄）' : '還沒設定系列名稱，影片標題會用到。請按「系列設定」。';
  renderSelection();
  document.dispatchEvent(new CustomEvent('board-rendered'));
}

// Filled only when the dialog opens: background reloads must not overwrite what is being typed.
function fillFolder(b) {
  const f = b.folder, pick = pickable(b), images = pick.images.map((x) => x.name), audios = pick.audios.map((x) => x.name);
  $('#f-series_name').value = f.series_name || '';
  $('#f-scripts_dir').value = f.scripts_dir || '';
  $('#f-auto_music').value = f.auto_music || 'outro';
  $('#f-default_image').innerHTML = optionList(images); $('#f-default_image').value = f.default_image || '';
  $('#f-default_intro').innerHTML = optionList(audios); $('#f-default_intro').value = f.default_intro || '';
  $('#f-default_outro').innerHTML = optionList(audios); $('#f-default_outro').value = f.default_outro || '';
  ['tags', 'title_template', 'description_template'].forEach((k) => ($('#f-' + k).value = f[k] || ''));
  setSelect($('#f-playlist_id'), f.playlist_id || '');
}
// Select a value even when the list lacks it, so saving never silently drops it.
function setSelect(sel, value) {
  if (value && ![...sel.options].some((o) => o.value === String(value))) sel.insertAdjacentHTML('beforeend', `<option value="${esc(value)}">${esc(value)}</option>`);
  sel.value = value;
}
async function openFolder() {
  const { providers } = await api('GET', '/api/providers');
  $('#f-narration_provider').innerHTML = providers.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  setSelect($('#f-narration_provider'), App.board.folder.narration_provider || 'notebooklm');
  fillFolder(App.board);
  openDialog('#folder-dialog');
}

function openRowMenu(btn) {
  const id = btn.dataset.more, row = App.board.stories.concat(App.board.music).find((r) => r.id === id); if (!row) return;
  const again = row.render_status === 'done' ? `<button data-render="${esc(id)}">${icon('refresh')}重新渲染</button>`
    : `<button data-pack="${esc(id)}">${icon('folder')}上架資料包</button>`;
  $('#row-menu').innerHTML = `${again}
    <button data-upload="${esc(id)}">${icon('upload')}用 API 上傳${$('#force-upload').checked ? '（強制重傳）' : ''}</button>
    <button data-hide="${esc(id)}" data-hidden="${row.hidden ? 1 : 0}">${icon(row.hidden ? 'eye' : 'hide')}${row.hidden ? '取消隱藏' : '隱藏這一集'}</button>`;
  openMenu('#row-menu', btn);
}

async function loadBoard() {
  App.board = await api('GET', '/api/board');
  const ids = new Set(App.board.stories.concat(App.board.music).map((r) => r.id));
  [App.selected, App.selectedMusic].forEach((set) => [...set].forEach((id) => ids.has(id) || set.delete(id)));
  renderBoard();
  renderFiles();
}

function initBoard() {
  const tables = [$('#story-table'), $('#music-table')];
  tables.forEach((t) => {
    t.addEventListener('change', guard(async (e) => {
      const el = e.target;
      if (el.matches('.pick')) { el.checked ? App.selected.add(el.dataset.id) : App.selected.delete(el.dataset.id); renderSelection(); return; }
      if (el.matches('.pick-music')) { el.checked ? App.selectedMusic.add(el.dataset.id) : App.selectedMusic.delete(el.dataset.id); renderSelection(); return; }
      if (el.matches('select[data-slot]')) {
        const value = el.value === AUTO ? null : el.value;
        await api('POST', '/api/row', { id: el.dataset.row, patch: { [el.dataset.slot]: value } });
        await loadBoard();
      }
    }));
  });
  tables.concat($('#row-menu')).forEach((t) => {
    t.addEventListener('click', guard(async (e) => {
      const btn = e.target.closest('button'); if (!btn) return;
      if (btn.dataset.more) openRowMenu(btn);
      else if (btn.dataset.render) { await api('POST', '/api/render', { ids: [btn.dataset.render] }); toast('已加入佇列'); pollJobs(); }
      else if (btn.dataset.preview) openVideo(btn.dataset.preview);
      else if (btn.dataset.play) play(btn.dataset.play);
      else if (btn.dataset.hide) { await api('POST', '/api/row', { id: btn.dataset.hide, patch: { hidden: btn.dataset.hidden === '1' ? null : true } }); await loadBoard(); }
    }));
  });
  $('#select-all-stories').addEventListener('change', (e) => {
    visibleStories().forEach((r) => (e.target.checked ? App.selected.add(r.id) : App.selected.delete(r.id))); renderBoard();
  });
  $('#select-all-music').addEventListener('change', (e) => {
    shown(App.board.music).forEach((r) => (e.target.checked ? App.selectedMusic.add(r.id) : App.selectedMusic.delete(r.id))); renderBoard();
  });
  $('#show-hidden').addEventListener('change', renderBoard);
  $('#stage-filter').addEventListener('click', (e) => {
    const btn = e.target.closest('[data-stage]'); if (!btn) return;
    App.stage = btn.dataset.stage; renderBoard(); $(`[data-stage="${App.stage}"]`).focus();
  });
  $('#select-todo').addEventListener('click', () => {
    const todo = shown(App.board.stories).filter((r) => stageOf(r) === 'todo');
    const ready = todo.filter((r) => r.image && !r.output_conflict);
    ready.forEach((r) => App.selected.add(r.id)); renderBoard();
    if (!ready.length) toast(todo.length ? '待渲染的集數都還沒有圖片' : '沒有待渲染的集數', true);
    else if (ready.length < todo.length) toast(`已選取 ${ready.length} 集，另有 ${todo.length - ready.length} 集缺圖片或檔名衝突`);
  });
  $('#clear-stories').addEventListener('click', () => { App.selected.clear(); renderBoard(); });
  $('#clear-music').addEventListener('click', () => { App.selectedMusic.clear(); renderBoard(); });
  $('#yt-more').addEventListener('click', (e) => openMenu('#yt-menu', e.currentTarget));
  $('#folder-open').addEventListener('click', guard(openFolder));
  $('#render-selected').addEventListener('click', guard(async () => {
    if (!App.selected.size) return toast('請先勾選集數', true);
    await api('POST', '/api/render', { ids: [...App.selected] }); toast(`已排入 ${App.selected.size} 集`); pollJobs();
  }));
  $('#render-music-selected').addEventListener('click', guard(async () => {
    if (!App.selectedMusic.size) return toast('請先勾選音樂', true);
    await api('POST', '/api/render', { ids: [...App.selectedMusic] }); toast(`已排入 ${App.selectedMusic.size} 首`); pollJobs();
  }));
  $('#folder-save').addEventListener('click', guard(async () => {
    const patch = {};
    ['series_name', 'scripts_dir', 'auto_music', 'playlist_id', 'narration_provider', 'tags', 'title_template', 'description_template']
      .forEach((k) => (patch[k] = $('#f-' + k).value.trim()));
    ['default_image', 'default_intro', 'default_outro'].forEach((k) => (patch[k] = $('#f-' + k).value || null));
    await api('POST', '/api/folder', { patch }); $('#folder-dialog').close(''); toast('系列設定已儲存'); await loadBoard();
  }));
  $$(WORKDIR_PICKERS).forEach((sel) => sel.addEventListener('change', guard((e) => switchWorkdir(e.target.value))));
  $('#refresh-btn').addEventListener('click', guard(async () => { await loadWorkdirs(); await loadBoard(); }));
  $('#season-new').addEventListener('click', guard(async () => {
    const data = await api('GET', '/api/seasons');
    if (!data.seasons.length) { toast('找不到故事資料庫（故事資料庫_Story_Projects）或裡面沒有集數稿', true); return; }
    $('#season-pick').innerHTML = data.seasons.map((c, i) => `<option value="${esc(c.dir)}" ${i ? '' : 'selected'}>${esc(c.title)}　— ${c.episodes} 集，最新 ${esc(c.latest)}</option>`).join('');
    openDialog('#season-dialog');
  }));
  $('#season-dialog').addEventListener('close', guard(async () => {
    if ($('#season-dialog').returnValue !== 'ok' || !$('#season-pick').value) return;
    const r = await api('POST', '/api/season', { dir: $('#season-pick').value });
    App.selected.clear(); App.selectedMusic.clear();
    await loadWorkdirs(); await loadBoard();
    document.dispatchEvent(new CustomEvent('workdir-changed', { detail: r.workdir }));
    toast(r.created ? `已建立 ${r.workdir}，故事稿在「準備稿件」` : `已切換到既有的 ${r.workdir}`);
  }));
}

// ---------------------------------------------------------------- media preview
function play(name, url = fileUrl(name)) {
  const p = $('#player'); p.src = url; $('#player-name').textContent = name;
  $('#player-bar').hidden = false; document.body.classList.add('has-player');
  p.play().catch(() => toast(`無法播放 ${name}`, true));
}
function openVideo(name) {
  $('#player').pause();
  $('#preview-video').src = fileUrl(name); $('#video-title').textContent = name; openDialog('#video-dialog');
}
function initMedia() {
  $('#video-dialog').addEventListener('close', () => { $('#preview-video').pause(); $('#preview-video').removeAttribute('src'); });
  $('#player-close').addEventListener('click', () => {
    $('#player').pause(); $('#player').removeAttribute('src');
    $('#player-bar').hidden = true; document.body.classList.remove('has-player');
  });
}

// ---------------------------------------------------------------- files tab
function renderFiles() {
  const b = App.board; if (!b) return;
  const roleOf = (name) => (b.stories.some((r) => r.id === name) ? 'narration' : b.music.some((r) => r.id === name) ? 'music' : 'ignore');
  $('#images-list').innerHTML = b.files.images.map((f) => `<div class="file-item">
      <img class="thumb" loading="lazy" src="${fileUrl(f.name)}" alt=""><span class="name">${esc(f.name)}</span>
      <span class="muted">${fmtBytes(f.size)}</span>${iconBtn('trash', '刪除 ' + f.name, `data-del="${esc(f.name)}"`)}</div>`).join('') || '<div class="empty">沒有圖片</div>';
  $('#audios-list').innerHTML = b.files.audios.map((f) => `<div class="file-item">
      ${iconBtn('play', '試聽', `data-play="${esc(f.name)}"`)}<span class="name">${esc(f.name)}<br><span class="muted">${esc(f.duration)} · ${esc(f.codec)}</span></span>
      <select data-role="${esc(f.name)}" aria-label="${esc(f.name)} 的用途">${['narration', 'music', 'ignore'].map((r) => `<option value="${r}" ${roleOf(f.name) === r ? 'selected' : ''}>${{ narration: '旁白', music: '主題曲', ignore: '忽略' }[r]}</option>`).join('')}</select>
      ${iconBtn('trash', '刪除 ' + f.name, `data-del="${esc(f.name)}"`)}</div>`).join('') || '<div class="empty">沒有音檔</div>';
  $('#videos-list').innerHTML = b.files.videos.map((f) => `<div class="file-item">
      ${iconBtn('film', '預覽影片', `data-preview="${esc(f.name)}"`)}<span class="name">${esc(f.name)}</span><span class="muted">${fmtBytes(f.size)}</span>
      <a class="btn icon" href="${fileUrl(f.name)}" download title="下載" aria-label="下載 ${esc(f.name)}">${icon('inbox')}</a>${iconBtn('trash', '刪除 ' + f.name, `data-del="${esc(f.name)}"`)}</div>`).join('') || '<div class="empty">沒有影片</div>';
  const pick = pickable(b), images = pick.images.map((f) => f.name), audios = b.files.audios.map((f) => f.name);
  const pickAudios = pick.audios.map((f) => f.name);
  const keep = (sel, html) => { const v = sel.value; sel.innerHTML = html; if ([...sel.options].some((o) => o.value === v)) sel.value = v; };
  keep($('#m-image'), images.map((n) => `<option value="${esc(n)}">${esc(pickLabel(n))}</option>`).join(''));
  keep($('#m-intro'), optionList(pickAudios)); keep($('#m-outro'), optionList(pickAudios));
  const checked = new Set($$('#m-audios input:checked').map((i) => i.value));
  $('#m-audios').innerHTML = audios.map((n) => `<label class="check"><input type="checkbox" value="${esc(n)}" ${checked.has(n) ? 'checked' : ''}> ${esc(n)}</label>`).join('');
}

function initFiles() {
  const panel = $('#tab-files');
  panel.addEventListener('click', guard(async (e) => {
    const btn = e.target.closest('button'); if (!btn) return;
    if (btn.dataset.del) {
      if (!confirm(`確定要刪除「${btn.dataset.del}」？此動作無法復原。`)) return;
      await api('POST', '/api/delete', { filename: btn.dataset.del }); toast('已刪除'); await loadBoard();
    } else if (btn.dataset.play) play(btn.dataset.play);
    else if (btn.dataset.preview) openVideo(btn.dataset.preview);
  }));
  panel.addEventListener('change', guard(async (e) => {
    if (e.target.dataset.role) { await api('POST', '/api/role', { file: e.target.dataset.role, role: e.target.value }); await loadBoard(); }
  }));
  const zone = $('#drop-zone'), input = $('#file-input');
  zone.addEventListener('click', () => input.click());
  input.addEventListener('change', () => { uploadFiles(input.files); input.value = ''; });
  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('drag'); });
  zone.addEventListener('dragleave', () => zone.classList.remove('drag'));
  zone.addEventListener('drop', (e) => { e.preventDefault(); zone.classList.remove('drag'); uploadFiles(e.dataTransfer.files); });
  $('#manual-start').addEventListener('click', guard(async () => {
    const audios = $$('#m-audios input:checked').map((i) => i.value);
    await api('POST', '/api/manual', { image: $('#m-image').value, audios, intro: $('#m-intro').value, outro: $('#m-outro').value });
    toast(`已排入 ${audios.length} 個轉檔`); pollJobs();
  }));
}

function uploadFiles(files) {
  [...files].forEach((file) => {
    const item = document.createElement('div'); item.className = 'upload-item'; item.textContent = `${file.name} 0%`;
    $('#upload-list').prepend(item);
    const xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/upload');
    xhr.setRequestHeader(HEADER, '1');
    xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) item.textContent = `${file.name} ${Math.round((e.loaded / e.total) * 100)}%`; };
    xhr.onload = () => {
      const ok = xhr.status === 200, data = JSON.parse(xhr.responseText || '{}');
      item.textContent = ok ? `✓ ${data.filename}` : `✗ ${file.name}：${data.error || xhr.status}`;
      if (ok) loadBoard();
    };
    xhr.send(file);
  });
}

// ---------------------------------------------------------------- jobs
const STATUS = { queued: '排隊中', running: '執行中', done: '完成', failed: '失敗', cancelled: '已取消', skipped: '已略過' };
function renderJobs(tasks) {
  const html = jobsHtml(tasks);
  if (html !== renderJobs._html) { renderJobs._html = html; $('#jobs-list').innerHTML = html; }
}
function jobsHtml(tasks) {
  if (!tasks.length) return '<div class="empty">沒有工作</div>';
  return tasks.slice().reverse().map((t) => `<div class="job">
    <div class="row1"><span>${esc(t.label)}</span><span class="badge ${t.status === 'done' ? 'ok' : t.status === 'failed' ? 'err' : t.status === 'running' ? 'warn' : 'none'}">${STATUS[t.status] || t.status}</span></div>
    ${t.status === 'running' || t.status === 'queued' ? `<div class="bar"><div style="width:${t.progress.toFixed(1)}%"></div></div>
      <div class="detail"><span>${t.progress.toFixed(1)}% ${esc(t.detail || '')} ${esc(t.speed || '')}</span>
      ${iconBtn('close', '取消這個工作', `data-cancel="${esc(t.id)}"`)}</div>` : ''}
    ${t.error ? `<div class="error">${esc(t.error)}</div>` : ''}
    ${t.result && t.result.warnings && t.result.warnings.length ? `<div class="note">${t.result.warnings.map(esc).join('<br>')}</div>` : ''}
  </div>`).join('');
}

async function pollJobs() {
  clearTimeout(pollJobs._t);
  try {
    const data = await api('GET', '/api/jobs');
    renderJobs(data.tasks);
    const done = data.tasks.filter((t) => t.status !== 'queued' && t.status !== 'running').length;
    if (done !== App.lastDone) { App.lastDone = done; loadBoard().catch(() => {}); }
    App.jobsBusy = data.busy;
  } catch (e) { /* server restarting */ }
  pollJobs._t = setTimeout(pollJobs, App.jobsBusy ? 1000 : 4000);
}

function initJobs() {
  $('#jobs-more').addEventListener('click', (e) => openMenu('#jobs-menu', e.currentTarget));
  $('#jobs-list').addEventListener('click', guard(async (e) => {
    const btn = e.target.closest('button[data-cancel]'); if (!btn) return;
    await api('POST', '/api/jobs/cancel', { id: btn.dataset.cancel }); pollJobs();
  }));
  $('#jobs-cancel').addEventListener('click', guard(async () => { if (confirm('取消所有排隊與執行中的工作？')) { await api('POST', '/api/jobs/cancel', {}); pollJobs(); } }));
  $('#jobs-clear').addEventListener('click', guard(async () => { await api('POST', '/api/jobs/clear', {}); pollJobs(); }));
}

// ---------------------------------------------------------------- settings
const SETTING_FIELDS = {
  render: ['resolution', 'fps', 'preset', 'crf', 'pad_color', 'audio_bitrate', 'loudnorm'],
  music: ['intro_mode', 'intro_seconds', 'intro_fade', 'outro_fade_in', 'gap_seconds', 'volume_db'],
};
function setDirty(dirty) {
  App.dirty = dirty; $('#savebar').classList.toggle('dirty', dirty);
  $('#save-state').textContent = dirty ? '有未儲存的變更' : '沒有未儲存的變更';
}
async function loadSettings() {
  App.settings = await api('GET', '/api/settings');
  for (const [group, keys] of Object.entries(SETTING_FIELDS)) keys.forEach((k) => {
    const el = $(`#s-${group}-${k}`); if (el.type === 'checkbox') el.checked = !!App.settings[group][k]; else if (el.tagName === 'SELECT') setSelect(el, App.settings[group][k]); else el.value = App.settings[group][k];
  });
  $('#s-music_exts').value = App.settings.music_exts.join(', ');
  document.dispatchEvent(new CustomEvent('settings-loaded'));
  setDirty(false);
}
function initSettings() {
  $('#tab-settings').addEventListener('input', (e) => { if (e.target.type !== 'file') setDirty(true); });
  $('#settings-nav').addEventListener('click', (e) => { const b = e.target.closest('[data-goto]'); if (b) $('#' + b.dataset.goto).scrollIntoView(); });
  window.addEventListener('beforeunload', (e) => { if (App.dirty) e.preventDefault(); });
  $('#settings-save').addEventListener('click', guard(async () => {
    const patch = { render: {}, music: {} };
    for (const [group, keys] of Object.entries(SETTING_FIELDS)) keys.forEach((k) => {
      const el = $(`#s-${group}-${k}`);
      patch[group][k] = el.type === 'checkbox' ? el.checked : el.type === 'number' ? Number(el.value) : el.value;
    });
    patch.render.fps = Number(patch.render.fps);
    patch.music_exts = $('#s-music_exts').value.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean).map((s) => (s.startsWith('.') ? s : '.' + s));
    App.settingsPatchers.forEach((fn) => Object.assign(patch, fn()));
    await api('POST', '/api/settings', { patch }); toast('設定已儲存'); await loadSettings(); await loadBoard();
  }));
}

// ---------------------------------------------------------------- boot
window.Studio = { api, HEADER, $, $$, esc, icon, iconBtn, toast, guard, openDialog, setDirty, play, loadBoard, pollJobs, App };
document.addEventListener('DOMContentLoaded', guard(async () => {
  initTabs(); initBoard(); initFiles(); initJobs(); initSettings(); initMedia(); initOverlays(); initScriptDirPicker();
  await loadWorkdirs(); await loadSettings(); await loadBoard(); pollJobs(); showTabFromHash();
  window.addEventListener('hashchange', showTabFromHash);
}));
