'use strict';
// Step 4 of the pipeline: YouTube account, metadata editing and publishing.
(() => {
  const { api, HEADER, $, $$, esc, toast, guard, openDialog, App, loadBoard, pollJobs, copy } = window.Studio;
  const YT_FIELDS = ['privacy', 'category_id', 'language', 'title_template', 'description_template',
    'music_title_template', 'music_description_template', 'tags'];
  let metaRow = null, packRow = null, backToPack = false;

  // ------------------------------------------------------------ publishing
  async function publish(ids, render) {
    if (!ids.length) return toast('請先勾選', true);
    const res = await api('POST', '/api/publish', { ids, render, force: $('#force-upload').checked });
    toast(`已排入 ${res.task_ids.length} 個工作`); pollJobs();
  }

  // ------------------------------------------------------------ batch schedule (S13-2)
  function scheduleIds() {  // selected stories in episode (board) order
    return App.board.stories.filter((r) => App.selected.has(r.id)).map((r) => r.id);
  }
  function previewSchedule() {
    const ids = scheduleIds(), start = $('#schedule-start').value, every = Number($('#schedule-every').value) || 1;
    if (!start) { $('#schedule-preview').textContent = ''; return; }
    const t0 = new Date(start);
    $('#schedule-preview').innerHTML = ids.slice(0, 8).map((id, i) => {
      const d = new Date(t0.getTime() + i * every * 86400000);
      return `${esc(id)} → ${d.toLocaleString()}`;
    }).join('<br>') + (ids.length > 8 ? `<br>…共 ${ids.length} 集` : '');
  }
  function initSchedule() {
    $('#schedule-selected').addEventListener('click', () => {
      if (!scheduleIds().length) return toast('請先勾選要排程的集數', true);
      if (!$('#schedule-start').value) {
        const d = new Date(Date.now() + 86400000); d.setHours(20, 0, 0, 0); $('#schedule-start').value = toLocalInput(d.toISOString());
      }
      previewSchedule(); openDialog('#schedule-dialog');
    });
    ['#schedule-start', '#schedule-every'].forEach((sel) => $(sel).addEventListener('input', previewSchedule));
    $('#schedule-dialog').addEventListener('close', guard(async () => {
      const action = $('#schedule-dialog').returnValue, ids = scheduleIds();
      if (action === 'clear') { await api('POST', '/api/schedule', { ids, clear: true }); toast('已清除排程'); }
      else if (action === 'ok') {
        const r = await api('POST', '/api/schedule', { ids, start: new Date($('#schedule-start').value).toISOString(),
          every_days: Number($('#schedule-every').value) });
        toast(`已排程 ${r.scheduled.length} 集` + (r.skipped_uploaded.length ? `（${r.skipped_uploaded.length} 集已上傳，未變更）` : ''));
      } else return;
      await loadBoard();
    }));
  }

  // ------------------------------------------------------------ daily quota (S13-3)
  function renderQuota() {
    const q = App.board && App.board.quota; if (!q) return;
    const reset = new Date(q.next_reset).toLocaleString([], { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
    let html = q.limit && (q.used || q.deferred) ? `今日上傳 ${q.used}/${q.limit}` : '';
    if (q.deferred) html += ` · <span class="badge warn" title="配額重置：${esc(reset)}（伺服器每 30 分鐘自動檢查）">${q.deferred} 集等待配額</span>
      <button class="small" id="quota-resume">續傳延後的上傳</button>`;
    $('#quota-line').innerHTML = html;
  }

  function initPublishing() {
    document.addEventListener('board-rendered', renderQuota);
    $('#quota-line').addEventListener('click', guard(async (e) => {
      if (e.target.id !== 'quota-resume') return;
      const r = await api('POST', '/api/quota/resume', {});
      toast(r.queued ? `已排入 ${r.queued} 個上傳` : '今日配額已用完，會在配額重置後自動上傳', !r.queued);
      pollJobs(); await loadBoard();
    }));
    initSchedule();
    $('#upload-selected').addEventListener('click', guard(() => publish([...App.selected], false)));
    $('#publish-selected').addEventListener('click', guard(() => publish([...App.selected], true)));
    $('#publish-music-selected').addEventListener('click', guard(() => publish([...App.selectedMusic], true)));
    [$('#story-table'), $('#music-table'), $('#row-menu')].forEach((t) => t.addEventListener('click', guard(async (e) => {
      const btn = e.target.closest('button'); if (!btn) return;
      if (btn.dataset.upload) await publish([btn.dataset.upload], false);
      else if (btn.dataset.meta) await openMeta(btn.dataset.meta);
      else if (btn.dataset.pack) await openPack(btn.dataset.pack);
    })));
  }

  // ------------------------------------------------------------ publish pack (manual upload, no API)
  async function openPack(id) {
    const p = await api('GET', '/api/pack?id=' + encodeURIComponent(id));
    packRow = id;
    $('#pack-row').textContent = id;
    ['title', 'description', 'tags'].forEach((k) => { $('#pack-' + k).value = p[k]; });
    $$('[data-copy-field]').forEach((b) => { b.classList.remove('copied'); b.disabled = !p[b.dataset.copyField]; });
    $('#pack-open').disabled = p.render_status === 'none';
    $('#pack-files').textContent = { none: '影片還沒渲染。可以先複製文字，渲染後再整理檔案。',
      stale: '注意：素材或設定改過，目前的影片是舊的，建議先重新渲染。' }[p.render_status] || '資料夾裡會有影片、縮圖和文字檔。上傳前先確認 YouTube Studio 右上角是正確的頻道。';
    const privacy = { private: '私人', unlisted: '不公開', public: '公開' }[p.privacy];
    $('#pack-options').textContent = `其他欄位：為兒童打造選「${p.made_for_kids ? '是' : '否'}」，瀏覽權限選${p.publish_at ? `「安排時間」${new Date(p.publish_at).toLocaleString()}` : `「${privacy}」`}。`;
    renderPublished(p.youtube);
    if (!$('#pack-dialog').open) openDialog('#pack-dialog');
  }
  function renderPublished(yt) {
    $('#pack-url').value = yt ? yt.url : '';
    $('#pack-record').textContent = yt ? '更新網址' : '標記為已上架';
    $('#pack-published').innerHTML = yt ? `已上架：<a href="${esc(yt.url)}" target="_blank" rel="noopener">${esc(yt.url)}</a>。清空網址再按「更新網址」可以取消標記。` : '貼上後，看板會把這一集標成已上架。';
  }
  function initPack() {
    $('#pack-open').addEventListener('click', guard(async () => {
      const btn = $('#pack-open'); btn.disabled = true;
      try {
        const r = await api('POST', '/api/pack', { id: packRow });
        $('#pack-files').textContent = [r.opened ? `已打開：${r.folder}` : `無法自動打開，請自行前往：${r.folder}`].concat(r.warnings).join('。');
      } finally { btn.disabled = false; }
    }));
    $('#pack-dialog').addEventListener('click', guard(async (e) => {
      const btn = e.target.closest('[data-copy-field]'); if (!btn) return;
      await copy($('#pack-' + btn.dataset.copyField).value, btn.textContent.replace('複製', '')); btn.classList.add('copied');
    }));
    $('#pack-record').addEventListener('click', guard(async () => {
      const url = $('#pack-url').value.trim(), row = App.board.stories.concat(App.board.music).find((r) => r.id === packRow);
      if (!url && !(row && row.youtube)) return toast('請先貼上影片網址', true);
      await api('POST', '/api/pack/published', { id: packRow, url });
      toast(url ? '已標記為上架' : '已取消上架標記'); await loadBoard();
      renderPublished((App.board.stories.concat(App.board.music).find((r) => r.id === packRow) || {}).youtube);
    }));
    $('#pack-edit').addEventListener('click', guard(async () => { await openMeta(packRow); $('#pack-dialog').close(''); backToPack = true; }));
    $('#meta-dialog').addEventListener('close', guard(async () => { if (backToPack) { backToPack = false; await openPack(packRow); } }));
  }

  // ------------------------------------------------------------ metadata dialog
  const toLocalInput = (iso) => {
    if (!iso) return '';
    const d = new Date(iso); const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  };

  async function openMeta(id) {
    const data = await api('GET', '/api/meta?id=' + encodeURIComponent(id));
    metaRow = id;
    const c = data.computed, o = data.overrides || {};
    $('#meta-row').textContent = id;
    $('#meta-title').value = o.title ?? ''; $('#meta-title').placeholder = c.title;
    $('#meta-description').value = o.description ?? ''; $('#meta-description').placeholder = c.description;
    $('#meta-tags').value = o.tags ?? ''; $('#meta-tags').placeholder = c.tags.join(', ');
    $('#meta-privacy').value = o.privacy || '';
    $('#meta-publish_at').value = toLocalInput(o.publish_at);
    const row = App.board.stories.concat(App.board.music).find((r) => r.id === id);
    const yt = row && row.youtube;
    $('#meta-uploaded').innerHTML = yt ? `已上傳：<a href="${esc(yt.url)}" target="_blank" rel="noopener">${esc(yt.url)}</a>（${esc(yt.uploaded_at || '')}）` : '尚未上傳';
    if (!$('#meta-dialog').open) openDialog('#meta-dialog');
  }

  function initMetaModal() {
    $('#meta-save').addEventListener('click', guard(async () => {
      const v = (id) => $(id).value.trim();
      const publishAt = v('#meta-publish_at');
      const meta = { title: v('#meta-title') || null, description: $('#meta-description').value.trim() || null,
        tags: v('#meta-tags') || null, privacy: v('#meta-privacy') || null,
        publish_at: publishAt ? new Date(publishAt).toISOString() : null };
      await api('POST', '/api/row', { id: metaRow, patch: { meta } });
      $('#meta-dialog').close(''); toast('已儲存'); await loadBoard();
    }));
    $('#meta-reset').addEventListener('click', guard(async () => {
      await api('POST', '/api/row', { id: metaRow, patch: { meta: { title: null, description: null, tags: null, privacy: null, publish_at: null } } });
      await openMeta(metaRow);
    }));
  }

  // ------------------------------------------------------------ account
  async function loadStatus() {
    const s = await api('GET', '/api/youtube/status');
    const lines = [];
    if (!s.libs_installed) lines.push('尚未安裝 Google API 套件：在專案資料夾執行 <code>./run.sh</code>（會自動建立 .venv 並安裝），或 <code>pip install -r requirements.txt</code>');
    lines.push(s.client_secret ? '✓ 已設定 OAuth 用戶端' : '✗ 尚未提供 client_secret.json');
    if (s.authorized) lines.push(`✓ 已連結頻道：<b>${esc((s.channel && s.channel.title) || '（讀取中）')}</b>`);
    else lines.push('✗ 尚未連結 YouTube 帳號');
    if (s.auth_in_progress) lines.push(`等待瀏覽器授權… ${s.auth_url ? `若瀏覽器沒有自動開啟，<a href="${esc(s.auth_url)}" target="_blank" rel="noopener">點此授權</a>` : ''}`);
    if (s.auth_error) lines.push(`<span class="warnings">${esc(s.auth_error)}</span>`);
    $('#yt-status').innerHTML = lines.join('<br>');
    $('#yt-connect').disabled = !s.libs_installed || !s.client_secret || s.auth_in_progress;
    $('#yt-disconnect').style.display = s.authorized ? '' : 'none';
    if (s.auth_in_progress) setTimeout(() => loadStatus().catch(() => {}), 2000);
    if (s.authorized) loadPlaylists().catch(() => {});
    return s;
  }

  async function loadPlaylists() {
    if (loadPlaylists.done) return; loadPlaylists.done = true;
    const { playlists } = await api('GET', '/api/youtube/playlists');
    const sel = $('#f-playlist_id'), current = (App.board && App.board.folder.playlist_id) || sel.value;
    sel.innerHTML = '<option value="">（不加入）</option>' + playlists.map((p) => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join('');
    if (current && !playlists.some((p) => p.id === current)) sel.insertAdjacentHTML('beforeend', `<option value="${esc(current)}">${esc(current)}</option>`);
    sel.value = current || '';
  }

  function initAccount() {
    $('#yt-secret').addEventListener('change', guard(async (e) => {
      const file = e.target.files[0]; if (!file) return;
      const res = await fetch('/api/youtube/client-secret', { method: 'POST', headers: { [HEADER]: '1' }, body: await file.text() });
      const data = await res.json(); if (!res.ok) throw new Error(data.error);
      toast('已儲存 OAuth 用戶端'); await loadStatus();
    }));
    $('#yt-connect').addEventListener('click', guard(async () => { await api('POST', '/api/youtube/auth', {}); toast('請在開啟的瀏覽器視窗完成授權'); await loadStatus(); }));
    $('#yt-disconnect').addEventListener('click', guard(async () => { if (confirm('中斷與 YouTube 帳號的連結？')) { await api('POST', '/api/youtube/disconnect', {}); await loadStatus(); } }));
  }

  // ------------------------------------------------------------ defaults
  function initDefaults() {
    document.addEventListener('settings-loaded', () => {
      const y = App.settings.youtube;
      YT_FIELDS.forEach((k) => ($('#y-' + k).value = y[k]));
      $('#y-daily_upload_limit').value = y.daily_upload_limit ?? 5;
      $('#y-made_for_kids').checked = !!y.made_for_kids; $('#y-notify_subscribers').checked = !!y.notify_subscribers;
    });
    App.settingsPatchers.push(() => {
      const youtube = {}; YT_FIELDS.forEach((k) => (youtube[k] = $('#y-' + k).value));
      youtube.daily_upload_limit = Math.max(0, Math.round(Number($('#y-daily_upload_limit').value) || 0));
      youtube.made_for_kids = $('#y-made_for_kids').checked; youtube.notify_subscribers = $('#y-notify_subscribers').checked;
      return { youtube };
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initPublishing(); initPack(); initMetaModal(); initAccount(); initDefaults();
    loadStatus().catch(() => {});
    document.addEventListener('tab-shown', (e) => { if (e.detail === 'settings') loadStatus().catch(() => {}); });
  });
})();
