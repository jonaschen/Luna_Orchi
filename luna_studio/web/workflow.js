'use strict';
// Steps 1–2 of the pipeline: story scripts → NotebookLM, and importing the downloads back.
(() => {
  const { api, $, $$, esc, toast, guard, App, loadBoard } = window.LunaStudio;
  const W = { scripts: [], prompts: [], series: '', downloads: [] };

  const fill = (tpl, s) => tpl.replace(/\{(title|ep|series)\}/g, (_, k) => ({ title: s.title, ep: s.ep, series: W.series }[k] || ''));

  async function copy(text, label) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) {
      const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
      document.execCommand('copy'); ta.remove();
    }
    toast(`已複製${label}`);
  }

  // ------------------------------------------------------------ scripts
  async function loadScripts() {
    const data = await api('GET', '/api/scripts');
    Object.assign(W, { scripts: data.scripts, prompts: data.prompts, series: data.series, active: data.active });
    $('#scripts-dir').textContent = data.dir ? `— ${data.dir}${data.resolved ? '' : '（找不到此資料夾）'}` : '';
    renderScripts();
  }

  function renderScripts() {
    const pendingOnly = $('#scripts-pending').checked;
    const rows = W.scripts.filter((s) => !pendingOnly || !s.has_narration);
    $('#scripts-empty').style.display = W.scripts.length ? 'none' : 'block';
    $('#scripts-table tbody').innerHTML = rows.map((s) => `<tr class="${s.rel === W.active ? 'active-ep' : ''}">
      <td class="ep">${esc(s.ep)}</td>
      <td><div class="name">${esc(s.title)}</div><div class="sub">${esc(s.rel)}</div></td>
      <td class="muted">${Math.round(s.size / 3).toLocaleString()}</td>
      <td>${s.has_narration ? '<span class="badge ok">已有音檔</span>' : s.sent ? '<span class="badge warn">已送出，等待下載</span>' : '<span class="badge none">待送出</span>'}</td>
      <td><a class="ghost small btn-link" href="/script-file?rel=${encodeURIComponent(s.rel)}">⬇ .md</a>
          <button class="ghost small" data-copy-clean="${esc(s.rel)}" title="去掉作者筆記、角色地理導覽、表格與 Markdown 符號，適合貼進 NotebookLM 或 TTS">複製朗讀版</button>
          <button class="ghost small" data-copy-script="${esc(s.rel)}">複製全文</button>
          <button class="icon" data-view="${esc(s.rel)}" title="預覽">👁</button></td>
      <td><div class="prompt-btns">${W.prompts.map((p, i) => `<button class="ghost small" data-prompt="${i}" data-rel="${esc(s.rel)}">${esc(p.name)}</button>`).join('')}
          <button class="ghost small" data-theme="${esc(s.rel)}" title="帶入本集標題與開頭摘要，貼到 Gemini 產生主題曲">🎵 主題曲</button></div></td>
      <td><input type="checkbox" data-sent="${esc(s.rel)}" ${s.sent ? 'checked' : ''}></td></tr>`).join('');
  }

  // The episode copied last is "active": smart import falls back to it for unlabelled downloads.
  function markActive(rel) {
    W.active = rel;
    $$('#scripts-table tbody tr').forEach((tr) => tr.classList.toggle('active-ep', !!tr.querySelector(`[data-rel="${CSS.escape(rel)}"]`)));
    api('POST', '/api/script-active', { rel }).catch(() => {});
  }

  function initScripts() {
    $('#scripts-pending').addEventListener('change', renderScripts);
    const table = $('#scripts-table');
    table.addEventListener('click', guard(async (e) => {
      const btn = e.target.closest('button'); if (!btn) return;
      const rel = btn.dataset.copyScript || btn.dataset.copyClean || btn.dataset.rel || btn.dataset.theme;
      if (rel && !btn.dataset.view) markActive(rel);
      if (btn.dataset.theme) { const d = await api('GET', '/api/theme-prompt?rel=' + encodeURIComponent(btn.dataset.theme)); await copy(d.text, '主題曲提示詞'); }
      else if (btn.dataset.copyScript) { const d = await api('GET', '/api/script?rel=' + encodeURIComponent(btn.dataset.copyScript)); await copy(d.text, '全文'); }
      else if (btn.dataset.copyClean) { const d = await api('GET', '/api/script?rel=' + encodeURIComponent(btn.dataset.copyClean)); await copy(d.clean_text, '朗讀版'); }
      else if (btn.dataset.prompt) {
        const s = W.scripts.find((x) => x.rel === btn.dataset.rel); await copy(fill(W.prompts[+btn.dataset.prompt].text, s), '提示詞');
      } else if (btn.dataset.view) {
        const d = await api('GET', '/api/script?rel=' + encodeURIComponent(btn.dataset.view));
        $('#script-modal-title').textContent = d.title || d.rel; $('#script-modal-text').textContent = d.text;
        $('#script-modal').classList.add('open');
      }
    }));
    table.addEventListener('change', guard(async (e) => {
      if (e.target.dataset.sent) { await api('POST', '/api/script-sent', { rel: e.target.dataset.sent, sent: e.target.checked }); await loadScripts(); }
    }));
    $('#script-modal').addEventListener('click', (e) => { if (e.target.id === 'script-modal' || e.target.dataset.close !== undefined) $('#script-modal').classList.remove('open'); });
  }

  // ------------------------------------------------------------ import
  async function loadDownloads() {
    const data = await api('GET', '/api/downloads');
    W.downloads = data.items;
    $('#import-dir').textContent = `— ${data.dir}（${data.days} 天內）`;
    const labels = new Set((App.board ? App.board.stories.concat(App.board.music) : []).map((r) => r.label).filter(Boolean));
    $('#ep-labels').innerHTML = [...labels].sort().map((l) => `<option value="${esc(l)}">`).join('');
    renderDownloads();
  }

  function preview(item) {
    const url = '/download-file?name=' + encodeURIComponent(item.name);
    return item.role === 'image' ? `<img class="thumb" loading="lazy" src="${url}" alt="">`
      : `<button class="icon" data-listen="${esc(url)}" title="試聽">▶</button>`;
  }

  // How the episode was guessed (S11-3): file name EP marker, title match, or the episode copied last.
  function sourceBadge(d) {
    if (d.source === 'filename') return '<div class="badge ok small" title="檔名裡有集數">檔名集數</div>';
    if (d.source === 'title') return `<div class="badge ok small" title="檔名與劇本標題相符">標題相符 ${Math.round(d.confidence * 100)}%</div>`;
    if (d.source === 'active') return '<div class="badge warn small" title="檔名認不出集數；這是你最近一小時複製過的集數，請確認後再勾選">最近複製的集數？</div>';
    return '';
  }

  function renderDownloads() {
    $('#import-empty').style.display = W.downloads.length ? 'none' : 'block';
    $('#import-table tbody').innerHTML = W.downloads.map((d, i) => `<tr data-i="${i}">
      <td><input type="checkbox" class="imp-pick" ${d.label && d.source !== 'active' ? 'checked' : ''}></td>
      <td>${preview(d)}</td>
      <td><div class="name">${esc(d.name)}</div><div class="sub">${new Date(d.mtime * 1000).toLocaleString()}</div></td>
      <td>${d.role === 'image' ? '圖片' : `<select class="imp-role"><option value="narration" ${d.role === 'narration' ? 'selected' : ''}>旁白</option><option value="music" ${d.role === 'music' ? 'selected' : ''}>主題曲</option></select>`}</td>
      <td><input type="text" class="imp-label" list="ep-labels" value="${esc(d.label)}" placeholder="EP05">${sourceBadge(d)}</td>
      <td><input type="text" class="imp-title" value="${esc(d.title)}"></td>
      <td><select class="imp-action"><option value="move">移動</option><option value="copy">複製</option></select></td></tr>`).join('');
  }

  function initImport() {
    $('#import-scan').addEventListener('click', guard(loadDownloads));
    $('#import-all').addEventListener('change', (e) => $$('.imp-pick').forEach((c) => (c.checked = e.target.checked)));
    $('#import-table').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-listen]'); if (!btn) return;
      const p = $('#player'); p.src = btn.dataset.listen; p.play();
    });
    $('#import-go').addEventListener('click', guard(async () => {
      const items = $$('#import-table tbody tr').filter((tr) => $('.imp-pick', tr).checked).map((tr) => {
        const d = W.downloads[+tr.dataset.i];
        return { name: d.name, role: $('.imp-role', tr) ? $('.imp-role', tr).value : 'image',
          label: $('.imp-label', tr).value.trim(), title: $('.imp-title', tr).value.trim(), action: $('.imp-action', tr).value };
      });
      if (!items.length) return toast('請勾選要匯入的檔案', true);
      const missing = items.filter((i) => !i.label);
      if (missing.length && !confirm(`${missing.length} 個檔案沒有填集數，將無法自動配對。仍要匯入？`)) return;
      const res = await api('POST', '/api/import', { items });
      toast(`已匯入 ${res.imported.length} 個檔案`); await loadBoard(); await loadDownloads();
    }));
  }

  // ------------------------------------------------------------ settings (prompts, downloads)
  function renderPromptEditors(prompts) {
    $('#s-prompts').innerHTML = prompts.map((p, i) => `<div class="prompt-edit" data-i="${i}">
      <input class="p-name" value="${esc(p.name)}"><textarea class="p-text">${esc(p.text)}</textarea>
      <button class="icon" data-remove-prompt="${i}" title="移除">🗑</button></div>`).join('');
  }
  const readPrompts = () => $$('#s-prompts .prompt-edit').map((el) => ({ name: $('.p-name', el).value.trim(), text: $('.p-text', el).value }))
    .filter((p) => p.name && p.text.trim());

  function initSettingsExtras() {
    document.addEventListener('settings-loaded', () => {
      $('#s-downloads_dir').value = App.settings.downloads_dir; $('#s-import_days').value = App.settings.import_days;
      renderPromptEditors(App.settings.notebooklm_prompts);
      $('#s-theme_song_prompt').value = App.settings.theme_song_prompt || '';
    });
    App.settingsPatchers.push(() => ({ downloads_dir: $('#s-downloads_dir').value.trim(),
      import_days: Number($('#s-import_days').value) || 7, notebooklm_prompts: readPrompts(),
      theme_song_prompt: $('#s-theme_song_prompt').value }));
    $('#s-prompt-add').addEventListener('click', () => renderPromptEditors(readPrompts().concat([{ name: '新提示詞', text: '' }])));
    $('#s-prompts').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-remove-prompt]'); if (!btn) return;
      const list = readPrompts(); list.splice(+btn.dataset.removePrompt, 1); renderPromptEditors(list);
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initScripts(); initImport(); initSettingsExtras();
    // Coming back from NotebookLM / Gemini: rescan the downloads if the import tab is open.
    let lastScan = 0;
    const rescanIfImportOpen = () => {
      if (document.hidden || !$('#tab-import').classList.contains('active') || Date.now() - lastScan < 3000) return;
      lastScan = Date.now(); loadDownloads().catch((err) => toast(err.message, true));
    };
    window.addEventListener('focus', rescanIfImportOpen);
    document.addEventListener('visibilitychange', rescanIfImportOpen);
    // Each work folder has its own story-script folder: switching it switches the series shown here.
    const reloadOpenTab = () => {
      if ($('#tab-scripts').classList.contains('active')) loadScripts().catch((err) => toast(err.message, true));
      if ($('#tab-import').classList.contains('active')) loadDownloads().catch((err) => toast(err.message, true));
    };
    document.addEventListener('workdir-changed', reloadOpenTab);
    document.addEventListener('scripts-dir-changed', reloadOpenTab);
    document.addEventListener('tab-shown', (e) => {
      if (e.detail === 'scripts') loadScripts().catch((err) => toast(err.message, true));
      if (e.detail === 'import') loadDownloads().catch((err) => toast(err.message, true));
    });
  });
})();
