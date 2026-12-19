'use strict';
// Luna Studio front-end. Talks only to /api/*; all logic lives server-side.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fileUrl = (name) => '/files/' + encodeURIComponent(name);
const AUTO = '__auto__';

const App = { settingsPatchers: [], board: null, settings: null, selected: new Set(), selectedMusic: new Set(), jobsBusy: false, lastDone: 0 };

async function api(method, path, body) {
  const opts = { method, headers: { 'X-Luna-Studio': '1' } };
  if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function toast(msg, isError = false) {
  const t = $('#toast');
  t.textContent = msg; t.className = 'toast show' + (isError ? ' error' : '');
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.className = 'toast'), isError ? 5000 : 2500);
}
const guard = (fn) => async (...args) => { try { await fn(...args); } catch (e) { toast(e.message, true); } };
const fmtBytes = (b) => b > 1e9 ? (b / 1e9).toFixed(2) + ' GB' : b > 1e6 ? (b / 1e6).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' KB';

// ---------------------------------------------------------------- tabs
function initTabs() {
  $('#tabs').addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-tab]'); if (!btn) return;
    $$('#tabs button').forEach((b) => b.classList.toggle('active', b === btn));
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
  const html = dirs.map((d) => `<option value="${esc(d)}" ${d === data.current ? 'selected' : ''}>${esc(d || '（根目錄）')}</option>`).join('');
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
  $('#script-dir-dialog').showModal();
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
const pickLabel = (n) => (n.startsWith(SHARED) ? '🌐 共用：' + n.slice(SHARED.length) : n);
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
  const autoLabel = `自動：${row[slot] && !isOverride ? pickLabel(row[slot]) : '（無）'}`;
  const html = optionList(names, row[slot], { auto: true, autoLabel, starred });
  const value = isOverride ? (row[slot] || '') : AUTO;
  return `<select data-row="${esc(row.id)}" data-slot="${slot}" data-value="${esc(value)}">${html}</select>`;
}

function sourceNote(row, slot) {
  const src = row[slot + '_source'];
  if (slot === 'image' && row.image_ambiguous) return '<div class="src ambiguous">⚠ 多張同集圖片，請確認</div>';
  return { auto: '<div class="src">依集數自動配對</div>', default: '<div class="src">資料夾預設</div>', override: '<div class="src">手動指定</div>' }[src] || '';
}

function renderBadge(row) {
  const map = { done: ['ok', '✓ 已渲染'], stale: ['warn', '素材已變更'], none: ['none', '未渲染'] };
  const [cls, label] = map[row.render_status] || map.none;
  let html = `<span class="badge ${cls}">${label}</span>`;
  if (row.youtube && row.youtube.url) html += ` <a class="badge ok" href="${esc(row.youtube.url)}" target="_blank" rel="noopener">▶ YouTube</a>`;
  if (row.upload_deferred) html += ' <span class="badge warn" title="今日 YouTube 上傳配額已用完；配額重置後自動上傳">⏳ 等待配額</span>';
  const when = row.meta && row.meta.publish_at;
  if (when && !(row.youtube && row.youtube.video_id)) html += ` <span class="badge warn" title="排程公開時間">📅 ${esc(new Date(when).toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }))}</span>`;
  return html;
}

function storyRow(row, files) {
  const images = files.images.map((f) => f.name);
  const audios = files.audios.map((f) => f.name);
  const dur = (files.audios.find((a) => a.name === row.id) || {}).duration || '';
  const img = row.image ? `<img class="thumb" loading="lazy" src="${fileUrl(row.image)}" alt="">` : '';
  return `<tr class="${row.hidden ? 'hidden-row' : ''}">
    <td><input type="checkbox" class="pick" data-id="${esc(row.id)}" ${App.selected.has(row.id) ? 'checked' : ''}></td>
    <td class="ep">${esc(row.ep || '—')}</td>
    <td><div class="name">${esc(row.title || row.id)}</div><div class="sub">${esc(row.id)} · ${esc(dur)}
      <button class="icon" data-play="${esc(row.id)}" title="試聽">▶</button></div>
      ${row.warnings.length ? `<div class="warnings">${row.warnings.map(esc).join('<br>')}</div>` : ''}</td>
    <td><div class="cell-img">${img}${slotSelect(row, 'image', images, row.image_candidates)}${sourceNote(row, 'image')}</div></td>
    <td>${slotSelect(row, 'intro', audios, row.music_candidates)}${sourceNote(row, 'intro')}</td>
    <td>${slotSelect(row, 'outro', audios, row.music_candidates)}${sourceNote(row, 'outro')}</td>
    <td>${renderBadge(row)}</td>
    <td class="actions">
      <button class="ghost small" data-render="${esc(row.id)}">渲染</button>
      <button class="ghost small" data-upload="${esc(row.id)}">上傳</button>
      <button class="icon" data-meta="${esc(row.id)}" title="編輯 YouTube 資訊">✎</button>
      ${row.render_status !== 'none' ? `<button class="icon" data-preview="${esc(row.output)}" title="預覽影片">🎬</button>` : ''}
      <button class="icon" data-hide="${esc(row.id)}" data-hidden="${row.hidden ? 1 : 0}" title="${row.hidden ? '取消隱藏' : '隱藏'}">${row.hidden ? '👁' : '🙈'}</button>
    </td></tr>`;
}

function musicRow(row, files) {
  const images = files.images.map((f) => f.name);
  const img = row.image ? `<img class="thumb" loading="lazy" src="${fileUrl(row.image)}" alt="">` : '';
  return `<tr class="${row.hidden ? 'hidden-row' : ''}">
    <td><input type="checkbox" class="pick-music" data-id="${esc(row.id)}" ${App.selectedMusic.has(row.id) ? 'checked' : ''}></td>
    <td class="ep">${esc(row.ep || '—')}</td>
    <td><div class="name">${esc(row.title)}</div><div class="sub">${esc(row.id)} <button class="icon" data-play="${esc(row.id)}">▶</button></div></td>
    <td><div class="cell-img">${img}${slotSelect(row, 'image', images, row.image_candidates)}${sourceNote(row, 'image')}</div></td>
    <td>${renderBadge(row)}</td>
    <td class="actions"><button class="ghost small" data-render="${esc(row.id)}">渲染</button>
      <button class="ghost small" data-upload="${esc(row.id)}">上傳</button><button class="icon" data-meta="${esc(row.id)}">✎</button>
      ${row.render_status !== 'none' ? `<button class="icon" data-preview="${esc(row.output)}">🎬</button>` : ''}
      <button class="icon" data-hide="${esc(row.id)}" data-hidden="${row.hidden ? 1 : 0}">${row.hidden ? '👁' : '🙈'}</button></td></tr>`;
}

function visible(rows) {
  const showHidden = $('#show-hidden').checked, onlyTodo = $('#only-todo').checked;
  return rows.filter((r) => (showHidden || !r.hidden) && (!onlyTodo || r.render_status !== 'done' || !(r.youtube && r.youtube.video_id)));
}

// Episode order from a key id like "P7-EP02.5" (rows without a key go last).
function keyOrder(key) {
  const m = /^(?:P(\d+)-)?EP(\d+)(\.5)?$/.exec(key || '');
  return m ? [0, +(m[1] || 0), +m[2], m[3] ? 1 : 0] : [1, 0, 0, 0];
}
const byKey = (a, b) => { const x = keyOrder(a.key), y = keyOrder(b.key); for (let i = 0; i < 4; i++) if (x[i] !== y[i]) return x[i] - y[i]; return 0; };

function pendingRow(p) {
  const img = p.image ? `<img class="thumb" loading="lazy" src="${fileUrl(p.image)}" alt="" title="封面已就緒">` : '';
  return `<tr class="pending-row">
    <td></td><td class="ep">${esc(p.ep)}</td>
    <td colspan="4"><div class="name">${esc(p.title)}</div><div class="sub">尚無旁白音檔 ${img}</div></td>
    <td>${p.sent ? '<span class="badge warn">已送出，等待下載</span>' : '<span class="badge none">待旁白</span>'}</td>
    <td><a class="ghost small btn-link" href="#scripts" title="到稿件分頁複製朗讀版">📝 稿件</a></td></tr>`;
}

function renderBoard() {
  const b = App.board; if (!b) return;
  const stories = visible(b.stories), music = visible(b.music);
  const pending = $('#show-pending').checked ? (b.pending || []) : [];  // always unfinished, so also in 只看未完成
  const rows = stories.map((r) => ({ key: r.key, html: storyRow(r, pickable(b)) }))
    .concat(pending.map((p) => ({ key: p.key, html: pendingRow(p) })));
  rows.sort(byKey);
  $('#story-table tbody').innerHTML = rows.map((r) => r.html).join('');
  $('#music-table tbody').innerHTML = music.map((r) => musicRow(r, pickable(b))).join('');
  $('#story-empty').style.display = rows.length ? 'none' : 'block';
  $('#music-empty').style.display = music.length ? 'none' : 'block';
  $('#story-count').textContent = `${b.stories.length} 集 · 已渲染 ${b.stories.filter((r) => r.render_status === 'done').length}`
    + ((b.pending || []).length ? ` · 待旁白 ${b.pending.length}` : '');
  $('#music-count').textContent = `${b.music.length} 首`;
  $$('select[data-slot]').forEach((s) => { s.value = s.dataset.value; });
  renderFolder(b);
  document.dispatchEvent(new CustomEvent('board-rendered'));
}

function renderFolder(b) {
  const f = b.folder, pick = pickable(b), images = pick.images.map((x) => x.name), audios = pick.audios.map((x) => x.name);
  $('#f-series_name').value = f.series_name || '';
  $('#f-scripts_dir').value = f.scripts_dir || '';
  $('#f-auto_music').value = f.auto_music || 'outro';
  $('#f-default_image').innerHTML = optionList(images); $('#f-default_image').value = f.default_image || '';
  $('#f-default_intro').innerHTML = optionList(audios); $('#f-default_intro').value = f.default_intro || '';
  $('#f-default_outro').innerHTML = optionList(audios); $('#f-default_outro').value = f.default_outro || '';
  ['tags', 'title_template', 'description_template'].forEach((k) => ($('#f-' + k).value = f[k] || ''));
  api('GET', '/api/providers').then(({ providers }) => {
    $('#f-narration_provider').innerHTML = providers.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}${p.automatic ? '' : ''}</option>`).join('');
    $('#f-narration_provider').value = f.narration_provider || 'notebooklm';
  }).catch(() => {});
  const pl = $('#f-playlist_id');
  if (f.playlist_id && ![...pl.options].some((o) => o.value === f.playlist_id)) pl.insertAdjacentHTML('beforeend', `<option value="${esc(f.playlist_id)}">${esc(f.playlist_id)}</option>`);
  pl.value = f.playlist_id || '';
  $('#folder-summary').textContent = f.series_name ? `— ${f.series_name}` : '— 尚未設定系列名稱';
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
      if (el.matches('.pick')) { el.checked ? App.selected.add(el.dataset.id) : App.selected.delete(el.dataset.id); return; }
      if (el.matches('.pick-music')) { el.checked ? App.selectedMusic.add(el.dataset.id) : App.selectedMusic.delete(el.dataset.id); return; }
      if (el.matches('select[data-slot]')) {
        const value = el.value === AUTO ? null : el.value;
        await api('POST', '/api/row', { id: el.dataset.row, patch: { [el.dataset.slot]: value } });
        await loadBoard();
      }
    }));
    t.addEventListener('click', guard(async (e) => {
      const btn = e.target.closest('button'); if (!btn) return;
      if (btn.dataset.render) { await api('POST', '/api/render', { ids: [btn.dataset.render] }); toast('已加入佇列'); pollJobs(); }
      else if (btn.dataset.preview) openVideo(btn.dataset.preview);
      else if (btn.dataset.play) play(btn.dataset.play);
      else if (btn.dataset.hide) { await api('POST', '/api/row', { id: btn.dataset.hide, patch: { hidden: btn.dataset.hidden === '1' ? null : true } }); await loadBoard(); }
    }));
  });
  $('#select-all-stories').addEventListener('change', (e) => {
    visible(App.board.stories).forEach((r) => (e.target.checked ? App.selected.add(r.id) : App.selected.delete(r.id))); renderBoard();
  });
  $('#select-all-music').addEventListener('change', (e) => {
    visible(App.board.music).forEach((r) => (e.target.checked ? App.selectedMusic.add(r.id) : App.selectedMusic.delete(r.id))); renderBoard();
  });
  $('#show-hidden').addEventListener('change', renderBoard);
  $('#show-pending').addEventListener('change', renderBoard);
  $('#only-todo').addEventListener('change', renderBoard);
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
    await api('POST', '/api/folder', { patch }); toast('系列設定已儲存'); await loadBoard();
  }));
  $$(WORKDIR_PICKERS).forEach((sel) => sel.addEventListener('change', guard((e) => switchWorkdir(e.target.value))));
  $('#refresh-btn').addEventListener('click', guard(async () => { await loadWorkdirs(); await loadBoard(); }));
  $('#season-new').addEventListener('click', guard(async () => {
    const data = await api('GET', '/api/seasons');
    if (!data.seasons.length) { toast('找不到故事資料庫（故事資料庫_Story_Projects）或裡面沒有集數稿', true); return; }
    $('#season-pick').innerHTML = data.seasons.map((c, i) => `<option value="${esc(c.dir)}" ${i ? '' : 'selected'}>${esc(c.title)}　— ${c.episodes} 集，最新 ${esc(c.latest)}</option>`).join('');
    $('#season-dialog').showModal();
  }));
  $('#season-dialog').addEventListener('close', guard(async () => {
    if ($('#season-dialog').returnValue !== 'ok' || !$('#season-pick').value) return;
    const r = await api('POST', '/api/season', { dir: $('#season-pick').value });
    App.selected.clear(); App.selectedMusic.clear();
    await loadWorkdirs(); await loadBoard();
    document.dispatchEvent(new CustomEvent('workdir-changed', { detail: r.workdir }));
    toast(r.created ? `已建立 ${r.workdir}，故事稿在劇本分頁` : `已切換到既有的 ${r.workdir}`);
  }));
}

// ---------------------------------------------------------------- media preview
function play(name) { const p = $('#player'); p.src = fileUrl(name); p.play(); $('#player-name').textContent = name; }
function openVideo(name) {
  $('#preview-video').src = fileUrl(name); $('#modal-title').textContent = name; $('#video-modal').classList.add('open');
}
function initModal() {
  const close = () => { $('#video-modal').classList.remove('open'); $('#preview-video').pause(); $('#preview-video').removeAttribute('src'); };
  $('#modal-close').addEventListener('click', close);
  $('#video-modal').addEventListener('click', (e) => { if (e.target.id === 'video-modal') close(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
}

// ---------------------------------------------------------------- files tab
function renderFiles() {
  const b = App.board; if (!b) return;
  const roleOf = (name) => (b.stories.some((r) => r.id === name) ? 'narration' : b.music.some((r) => r.id === name) ? 'music' : 'ignore');
  $('#images-list').innerHTML = b.files.images.map((f) => `<div class="file-item">
      <img class="thumb" loading="lazy" src="${fileUrl(f.name)}" alt=""><span class="name">${esc(f.name)}</span>
      <span class="muted">${fmtBytes(f.size)}</span><button class="icon" data-del="${esc(f.name)}" title="刪除">🗑</button></div>`).join('') || '<div class="empty">沒有圖片</div>';
  $('#audios-list').innerHTML = b.files.audios.map((f) => `<div class="file-item">
      <button class="icon" data-play="${esc(f.name)}">▶</button><span class="name">${esc(f.name)}<br><span class="muted">${esc(f.duration)} · ${esc(f.codec)}</span></span>
      <select data-role="${esc(f.name)}">${['narration', 'music', 'ignore'].map((r) => `<option value="${r}" ${roleOf(f.name) === r ? 'selected' : ''}>${{ narration: '旁白', music: '主題曲', ignore: '忽略' }[r]}</option>`).join('')}</select>
      <button class="icon" data-del="${esc(f.name)}" title="刪除">🗑</button></div>`).join('') || '<div class="empty">沒有音檔</div>';
  $('#videos-list').innerHTML = b.files.videos.map((f) => `<div class="file-item">
      <button class="icon" data-preview="${esc(f.name)}">🎬</button><span class="name">${esc(f.name)}</span><span class="muted">${fmtBytes(f.size)}</span>
      <a class="icon" href="${fileUrl(f.name)}" download title="下載">⬇</a><button class="icon" data-del="${esc(f.name)}" title="刪除">🗑</button></div>`).join('') || '<div class="empty">沒有影片</div>';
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
  input.addEventListener('change', () => uploadFiles(input.files));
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
    xhr.setRequestHeader('X-Luna-Studio', '1');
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
  if (!tasks.length) { $('#jobs-list').innerHTML = '<div class="empty">沒有工作</div>'; return; }
  $('#jobs-list').innerHTML = tasks.slice().reverse().map((t) => `<div class="job">
    <div class="row1"><span>${esc(t.label)}</span><span class="badge ${t.status === 'done' ? 'ok' : t.status === 'failed' ? 'err' : t.status === 'running' ? 'warn' : 'none'}">${STATUS[t.status] || t.status}</span></div>
    ${t.status === 'running' || t.status === 'queued' ? `<div class="bar"><div style="width:${t.progress.toFixed(1)}%"></div></div>
      <div class="detail">${t.progress.toFixed(1)}% ${esc(t.detail || '')} ${esc(t.speed || '')}
      <button class="icon" data-cancel="${esc(t.id)}" title="取消">✕</button></div>` : ''}
    ${t.error ? `<div class="error">${esc(t.error)}</div>` : ''}
    ${t.result && t.result.warnings && t.result.warnings.length ? `<div class="detail">⚠ ${t.result.warnings.map(esc).join('<br>')}</div>` : ''}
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
async function loadSettings() {
  App.settings = await api('GET', '/api/settings');
  for (const [group, keys] of Object.entries(SETTING_FIELDS)) keys.forEach((k) => {
    const el = $(`#s-${group}-${k}`); if (el.type === 'checkbox') el.checked = !!App.settings[group][k]; else el.value = App.settings[group][k];
  });
  $('#s-music_exts').value = App.settings.music_exts.join(', ');
  document.dispatchEvent(new CustomEvent('settings-loaded'));
}
function initSettings() {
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
window.LunaStudio = { api, $, $$, esc, toast, guard, fileUrl, loadBoard, pollJobs, App };
document.addEventListener('DOMContentLoaded', guard(async () => {
  initTabs(); initBoard(); initFiles(); initJobs(); initSettings(); initModal(); initScriptDirPicker();
  await loadWorkdirs(); await loadSettings(); await loadBoard(); pollJobs(); showTabFromHash();
  window.addEventListener('hashchange', showTabFromHash);
}));
