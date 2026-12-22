'use strict';
// Steps 1–2 of the pipeline: story scripts → NotebookLM, and importing the downloads back.
(() => {
  const { api, $, $$, esc, icon, iconBtn, toast, guard, openDialog, setDirty, play, App, loadBoard } = window.Studio;
  const W = { scripts: [], prompts: [], series: '', downloads: [], edits: {} };
  const copied = new Set();  // buttons already used in this session, so the next step is easy to spot

  const fill = (tpl, s) => tpl.replace(/\{(title|ep|series)\}/g, (_, k) => ({ title: s.title, ep: s.ep, series: W.series }[k] || ''));

  async function copy(text, label) {
    try { await navigator.clipboard.writeText(text); }
    catch (e) {
      const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select();
      document.execCommand('copy'); ta.remove();
    }
    toast(`已複製${label}`);
  }

  window.Studio.copy = copy;

  // ------------------------------------------------------------ scripts
  async function loadScripts() {
    const data = await api('GET', '/api/scripts');
    Object.assign(W, { scripts: data.scripts, prompts: data.prompts, series: data.series, active: data.active });
    $('#scripts-dir').textContent = data.dir ? `${data.dir}${data.resolved ? '' : '（找不到此資料夾）'}` : '';
    renderScripts();
  }

  function renderScripts() {
    const pendingOnly = $('#scripts-pending').checked;
    const rows = W.scripts.filter((s) => !pendingOnly || !s.has_narration);
    $('#scripts-empty').hidden = !!rows.length; $('#scripts-table').hidden = !rows.length;
    $('#scripts-empty').textContent = W.scripts.length ? '所有稿件都已經有音檔了。' : '這個系列還沒有故事稿。切換到其他系列，或按「故事稿資料夾…」選一個。';
    const copyBtn = (attrs, key, label, title = '') => `<button class="small ${copied.has(key) ? 'copied' : ''}" ${attrs} data-key="${esc(key)}" title="${title}">${copied.has(key) ? '✓ ' : ''}${esc(label)}</button>`;
    $('#scripts-table tbody').innerHTML = rows.map((s) => { const rel = esc(s.rel); return `<tr class="${s.rel === W.active ? 'active-ep' : ''}" data-script="${rel}">
      <td class="ep">${esc(s.ep)}</td>
      <td><div class="name" title="${rel}">${esc(s.title)}</div><div class="sub">約 ${Math.round(s.size / 3).toLocaleString()} 字</div></td>
      <td>${s.has_narration ? '<span class="badge ok">已有音檔</span>' : s.sent ? '<span class="badge warn">等待下載</span>' : '<span class="badge none">待送出</span>'}</td>
      <td><div class="btns">${copyBtn(`data-copy-clean="${rel}"`, 'clean:' + s.rel, '朗讀版', '去掉作者筆記、角色地理導覽、表格與 Markdown 符號，適合貼進 NotebookLM 或 TTS')}
          ${copyBtn(`data-copy-script="${rel}"`, 'full:' + s.rel, '全文')}
          ${iconBtn('eye', '預覽稿件', `data-view="${rel}"`)}
          <a class="btn icon" href="/script-file?rel=${encodeURIComponent(s.rel)}" title="下載 .md" aria-label="下載 .md">${icon('inbox')}</a></div></td>
      <td><div class="btns">${W.prompts.map((p, i) => copyBtn(`data-prompt="${i}" data-rel="${rel}"`, `prompt${i}:` + s.rel, p.name)).join('')}
          ${copyBtn(`data-theme="${rel}"`, 'theme:' + s.rel, '主題曲', '帶入本集標題與開頭摘要，貼到 Gemini 產生主題曲')}</div></td>
      <td><input type="checkbox" data-sent="${rel}" aria-label="${esc(s.ep)} 已送出" ${s.sent ? 'checked' : ''}></td></tr>`; }).join('');
  }

  // The episode copied last is "active": smart import falls back to it for unlabelled downloads.
  function markActive(rel) {
    W.active = rel;
    $$('#scripts-table tbody tr').forEach((tr) => tr.classList.toggle('active-ep', tr.dataset.script === rel));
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
        $('#script-dialog-title').textContent = d.title || d.rel; $('#script-dialog-text').textContent = d.text;
        openDialog('#script-dialog'); $('#script-dialog-text').scrollTop = 0;
      }
      if (btn.dataset.key) { copied.add(btn.dataset.key); renderScripts(); }
    }));
    table.addEventListener('change', guard(async (e) => {
      if (e.target.dataset.sent) { await api('POST', '/api/script-sent', { rel: e.target.dataset.sent, sent: e.target.checked }); await loadScripts(); await loadBoard(); }
    }));
  }

  // ------------------------------------------------------------ import
  async function loadDownloads() {
    const data = await api('GET', '/api/downloads');
    W.downloads = data.items;
    $('#import-dir').textContent = `來源：${data.dir}，最近 ${data.days} 天。`;
    const labels = new Set((App.board ? App.board.stories.concat(App.board.music) : []).map((r) => r.label).filter(Boolean));
    $('#ep-labels').innerHTML = [...labels].sort().map((l) => `<option value="${esc(l)}">`).join('');
    renderDownloads();
  }

  function preview(item) {
    const url = '/download-file?name=' + encodeURIComponent(item.name);
    return item.role === 'image' ? `<img class="thumb" loading="lazy" src="${url}" alt="">`
      : iconBtn('play', '試聽', `data-listen="${esc(url)}" data-name="${esc(item.name)}"`);
  }

  // How the episode was guessed (S11-3): file name EP marker, title match, or the episode copied last.
  function sourceBadge(d) {
    if (d.source === 'filename') return '<div class="badge ok">依檔名判斷</div>';
    if (d.source === 'title') return `<div class="badge ok" title="檔名與劇本標題相符">標題相符 ${Math.round(d.confidence * 100)}%</div>`;
    if (d.source === 'active') return '<div class="badge warn" title="檔名認不出集數；這是你最近一小時複製過的集數，請確認後再勾選">最近複製的集數？</div>';
    return '';
  }

  // Coming back to the window rescans, so typed values are kept per file until it is imported.
  function rememberEdits(e) {
    const tr = e.target.closest('tr[data-i]'); if (!tr) return;
    if (e.type === 'input' && e.target.matches('.imp-label') && e.target.value.trim()) $('.imp-pick', tr).checked = true;
    W.edits[W.downloads[+tr.dataset.i].name] = { pick: $('.imp-pick', tr).checked, label: $('.imp-label', tr).value,
      title: $('.imp-title', tr).value, action: $('.imp-action', tr).value, role: $('.imp-role', tr) && $('.imp-role', tr).value };
    updateImport();
  }
  function updateImport() {
    const rows = $$('#import-table tbody tr'), picked = rows.filter((tr) => $('.imp-pick', tr).checked);
    rows.forEach((tr) => {
      const on = $('.imp-pick', tr).checked, label = $('.imp-label', tr);
      tr.classList.toggle('picked', on); label.setAttribute('aria-invalid', on && !label.value.trim());
    });
    $('#import-go').textContent = picked.length ? `匯入 ${picked.length} 個檔案` : '匯入'; $('#import-go').disabled = !picked.length;
    $('#import-all').checked = !!rows.length && picked.length === rows.length;
    $('#import-all').indeterminate = picked.length > 0 && picked.length < rows.length;
  }

  function renderDownloads() {
    $('#import-empty').hidden = !!W.downloads.length; $('#import-table').hidden = !W.downloads.length;
    const options = (map, value) => Object.entries(map).map(([k, label]) => `<option value="${k}" ${k === value ? 'selected' : ''}>${label}</option>`).join('');
    $('#import-table tbody').innerHTML = W.downloads.map((d, i) => {
      const v = Object.assign({ pick: !!d.label && d.source !== 'active', label: d.label, title: d.title, action: 'move', role: d.role }, W.edits[d.name]);
      return `<tr data-i="${i}">
      <td><input type="checkbox" class="imp-pick" aria-label="匯入 ${esc(d.name)}" ${v.pick ? 'checked' : ''}></td>
      <td><div class="media">${preview(d)}<div><div class="name">${esc(d.name)}</div><div class="sub">${new Date(d.mtime * 1000).toLocaleString()}</div></div></div></td>
      <td>${d.role === 'image' ? '圖片' : `<select class="imp-role" aria-label="類型">${options({ narration: '旁白', music: '主題曲' }, v.role)}</select>`}</td>
      <td><input type="text" class="imp-label" aria-label="集數" list="ep-labels" value="${esc(v.label)}" placeholder="EP05">${sourceBadge(d)}</td>
      <td><input type="text" class="imp-title" aria-label="標題" value="${esc(v.title)}"></td>
      <td><select class="imp-action" aria-label="方式">${options({ move: '移動', copy: '複製' }, v.action)}</select></td></tr>`;
    }).join('');
    updateImport();
  }

  function initImport() {
    $('#import-scan').addEventListener('click', guard(loadDownloads));
    $('#import-all').addEventListener('change', (e) => {
      const on = e.target.checked;
      $$('.imp-pick').forEach((c) => { c.checked = on; rememberEdits({ type: 'change', target: c }); });
    });
    ['input', 'change'].forEach((type) => $('#import-table tbody').addEventListener(type, rememberEdits));
    $('#import-table').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-listen]'); if (!btn) return;
      play(btn.dataset.name, btn.dataset.listen);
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
      items.forEach((i) => delete W.edits[i.name]);
      toast(`已匯入 ${res.imported.length} 個檔案`); await loadBoard(); await loadDownloads();
    }));
  }

  // ------------------------------------------------------------ settings (prompts, downloads)
  function renderPromptEditors(prompts) {
    $('#s-prompts').innerHTML = prompts.map((p, i) => `<div class="prompt-edit" data-i="${i}">
      <input class="p-name" aria-label="提示詞名稱" value="${esc(p.name)}"><textarea class="p-text" aria-label="提示詞內容">${esc(p.text)}</textarea>
      ${iconBtn('trash', '移除提示詞', `data-remove-prompt="${i}"`)}</div>`).join('');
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
    $('#s-prompt-add').addEventListener('click', () => { renderPromptEditors(readPrompts().concat([{ name: '新提示詞', text: '' }])); setDirty(true); });
    $('#s-prompts').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-remove-prompt]'); if (!btn) return;
      const list = readPrompts(); list.splice(+btn.dataset.removePrompt, 1); renderPromptEditors(list); setDirty(true);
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
