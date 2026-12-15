/* Prolific — interface web (vanilla JS) */

const $ = (sel) => document.querySelector(sel);

let currentJobId = null;
let pollTimer = null;
let lastDetailKey = null;
let detailTab = 'images';
const jobsLimit = 20;
let jobsOffset = 0;
let jobsTotal = 0;
let jobsSearch = '';
let jobsStatus = '';
let searchTimer = null;
let appConfig = null;

const PRESET_STYLE_LABELS = { tags: 'Tags', prose: 'Langage naturel', both: 'Les deux', neutral: 'Neutre' };
const STYLE_PRIORITY = {
  tags: ['tags', 'both', 'neutral', 'prose'],
  prose: ['prose', 'both', 'neutral', 'tags'],
  hybrid: ['both', 'neutral', 'tags', 'prose'],
};
const DS_STYLE_BADGE = { tags: 'tag', prose: 'prose', both: 'mix', neutral: '' };

const STATE_LABELS = {
  queued: 'En file',
  drafting: 'Rédaction…',
  generating: 'Génération…',
  done: 'Terminé',
  failed: 'Échoué',
  cancelled: 'Annulé',
  paused: 'En pause',
};

async function api(path, opts) {
  const res = await fetch('/api' + path, opts);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || res.statusText);
  }
  return res.json();
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function fillSelect(sel, items) {
  sel.innerHTML = items.map((i) => `<option value="${i.value}">${escapeHtml(i.label)}</option>`).join('');
}

/* — libellés / badges — */
function stateLabel(job) {
  return STATE_LABELS[job.state] || STATE_LABELS[job.status] || (job.status ?? '—');
}

function tagBadge(tag) {
  if (!tag) return '';
  if (tag.startsWith('eval:')) return '<span class="badge tag-eval">eval</span>';
  if (tag.startsWith('campaign:')) return '<span class="badge tag-campaign">campaign</span>';
  if (tag === 'prod' || tag === 'dev') return `<span class="badge tag-${tag}">${tag}</span>`;
  return `<span class="badge tag-generic">${escapeHtml(tag)}</span>`;
}

async function loadConfig() {
  const cfg = await api('/config');
  appConfig = cfg;
  fillSelect($('#workflow'), cfg.workflows.map((w) => ({ value: w.name, label: `${w.name} — ${w.style}` })));
  fillSelect($('#model'), [{ value: '', label: '— défaut config —' }, ...cfg.models.map((m) => ({ value: m, label: m }))]);
  renderPresets($('#style').value);
  $('#datasets').innerHTML = '';
  $('#random_datasets').innerHTML = '';
  renderDatasetTree($('#datasets'), cfg.dataset_tree || [], 'dataset', $('#style').value);
  renderDatasetTree($('#random_datasets'), cfg.dataset_tree || [], 'random_dataset', $('#style').value);

  const anyRandomSource = () =>
    document.querySelectorAll('input[name="dataset"]:checked').length > 0 ||
    document.querySelectorAll('input[name="random_dataset"]:checked').length > 0;
  const refreshRandomState = () => {
    $('#random_tags_count').disabled = !$('#random_tags').checked || !anyRandomSource();
  };
  $('#datasets').addEventListener('change', refreshRandomState);
  $('#random_datasets').addEventListener('change', refreshRandomState);
  $('#random_tags').addEventListener('change', refreshRandomState);
  $('#style').addEventListener('change', () => {
    renderPresets($('#style').value);
    reRenderDatasetTrees($('#style').value);
  });
}

function csvToList(value) {
  return String(value || '').split(',').map((s) => s.trim()).filter(Boolean);
}

// champ liste pouvant arriver en JSON texte (ex. "[]") : normalise en tableau
function asList(value) {
  if (Array.isArray(value)) return value;
  if (typeof value === 'string') {
    try {
      const parsed = JSON.parse(value);
      return Array.isArray(parsed) ? parsed : [];
    } catch (e) { return value ? [value] : []; }
  }
  return [];
}

function formToPayload() {
  const objectiveType = document.querySelector('input[name="objective_type"]:checked').value;
  const datasets = [...document.querySelectorAll('input[name="dataset"]:checked')].map((c) => c.value);
  const random_datasets = [...document.querySelectorAll('input[name="random_dataset"]:checked')].map((c) => c.value);
  const jaccardSel = $('#jaccard_enabled').value;
  return {
    theme: $('#theme').value.trim(),
    workflow: $('#workflow').value,
    model: $('#model').value || null,
    objective_type: objectiveType,
    n: objectiveType === 'count' ? parseInt($('#n').value, 10) : null,
    minutes: objectiveType === 'duration' ? parseInt($('#minutes').value, 10) : null,
    orientation: $('#orientation').value,
    style: $('#style').value,
    preset: $('#preset').value || null,
    datasets,
    random_datasets: random_datasets.length ? random_datasets : null,
    swap_vram: $('#swap_vram').checked,
    positive_suffix: $('#positive_suffix').value.trim() || null,
    positive_prefix: $('#positive_prefix').value.trim() || null,
    visible_prefix: $('#visible_prefix').value.trim() || null,
    forbidden_tags: csvToList($('#forbidden_tags').value),
    negative: $('#negative').value.trim() || null,
    filename_prefix: $('#filename_prefix').value.trim() || null,
    draft_batch_size: $('#draft_batch_size').value ? parseInt($('#draft_batch_size').value, 10) : null,
    temperature: $('#temperature').value ? parseFloat($('#temperature').value) : null,
    max_tokens: $('#max_tokens').value ? parseInt($('#max_tokens').value, 10) : null,
    repeat_penalty: $('#repeat_penalty').value ? parseFloat($('#repeat_penalty').value) : null,
    batch: parseInt($('#batch').value, 10) || 1,
    min_words: parseInt($('#min_words').value, 10) || 0,
    random_tags: $('#random_tags').checked,
    random_tags_count: parseInt($('#random_tags_count').value, 10) || 15,
    seed: $('#seed').value ? parseInt($('#seed').value, 10) : null,
    enable_traces: $('#enable_traces').checked,
    test_mode: $('#test_mode').checked,
    draft_only: $('#draft_only').checked,
    check_tags: $('#check_tags').checked,
    tag: $('#tag').value.trim() || null,
    forced_searches: $('#forced_searches').value ? parseInt($('#forced_searches').value, 10) : null,
    jaccard_enabled: jaccardSel === '' ? null : jaccardSel === 'true',
    jaccard_threshold: $('#jaccard_threshold').value ? parseFloat($('#jaccard_threshold').value) : null,
    max_regenerations: $('#max_regenerations').value ? parseInt($('#max_regenerations').value, 10) : null,
  };
}

/* — liste des jobs — */
function renderJobList(jobs) {
  return jobs.map((j) => {
    const current = j.id === currentJobId ? ' current' : '';
    const progress = j.draft_only
      ? `<span class="job-progress">${j.prompts_done ?? 0} prompts</span>`
      : `<span class="job-progress">${j.images_done}/${j.images_target ?? '—'}</span>`;
    return `
    <li class="job${current}" data-id="${j.id}">
      <span class="job-id">#${j.id}</span>
      <span class="job-theme">${escapeHtml(j.theme)} ${tagBadge(j.tag)}</span>
      ${progress}
      <span class="badge state-${j.state ?? j.status}">${stateLabel(j)}</span>
      <button type="button" class="reuse-btn ghost" data-id="${j.id}" title="Copier les paramètres dans le formulaire">Réutiliser</button>
    </li>
  `;
  }).join('');
}

function bindJobList() {
  document.querySelectorAll('#job-list li').forEach((li) =>
    li.addEventListener('click', (e) => {
      if (e.target.closest('.reuse-btn')) return;
      loadJobDetail(parseInt(li.dataset.id, 10), { force: true });
    }));
  document.querySelectorAll('#job-list .reuse-btn').forEach((btn) =>
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      copyJobParams(parseInt(btn.dataset.id, 10));
    }));
}

async function fetchJobs(offset = 0, limit = jobsLimit) {
  const q = new URLSearchParams({
    search: jobsSearch, status: jobsStatus,
    offset: String(offset), limit: String(limit),
  });
  return await api('/jobs?' + q.toString());
}

function updateLoadMoreBtn() {
  const btn = $('#load-more-btn');
  btn.hidden = jobsOffset >= jobsTotal;
}

async function refreshJobs() {
  const data = await fetchJobs(0, Math.max(jobsLimit, jobsOffset));
  jobsTotal = data.total;
  $('#job-list').innerHTML = renderJobList(data.jobs);
  jobsOffset = data.jobs.length;
  bindJobList();
  updateLoadMoreBtn();
}

async function loadMoreJobs() {
  const data = await fetchJobs(jobsOffset, jobsLimit);
  jobsTotal = data.total;
  $('#job-list').insertAdjacentHTML('beforeend', renderJobList(data.jobs));
  jobsOffset += data.jobs.length;
  bindJobList();
  updateLoadMoreBtn();
}

function resetJobs() {
  jobsOffset = 0;
  refreshJobs();
}

/* — copie des paramètres d'un job vers le formulaire — */
function setCheckboxes(sel, values) {
  document.querySelectorAll(sel).forEach((c) => { c.checked = values.includes(c.value); });
  // rafraîchit l'état tri-state des dossiers
  document.querySelectorAll('.ds-tree').forEach((container) => {
    if (container.querySelector(sel)) updateDirStates(container);
  });
}

/* — presets groupés par style + tri selon le style choisi — */
function renderPresets(style) {
  const presets = appConfig?.presets || [];
  const order = STYLE_PRIORITY[style] || ['neutral', 'both', 'tags', 'prose'];
  const groups = {};
  for (const p of presets) (groups[p.style] ||= []).push(p);
  let html = '<option value="">— défaut (draft_system.txt) —</option>';
  const emit = (s) => {
    const items = groups[s] || [];
    if (!items.length) return;
    html += `<optgroup label="${PRESET_STYLE_LABELS[s] || s}">`;
    for (const p of items) html += `<option value="${escapeHtml(p.name)}">${escapeHtml(p.name)}</option>`;
    html += '</optgroup>';
    delete groups[s];
  };
  for (const s of order) emit(s);
  for (const s of Object.keys(groups)) emit(s);
  $('#preset').innerHTML = html;
}

function sortNodesByStyle(nodes, style) {
  const order = STYLE_PRIORITY[style] || ['neutral', 'both', 'tags', 'prose'];
  const rank = (s) => { const i = order.indexOf(s); return i === -1 ? 99 : i; };
  return [...nodes].sort((a, b) => rank(a.style) - rank(b.style) || a.name.localeCompare(b.name));
}

function reRenderDatasetTrees(style) {
  const checked = (id, name) => [...document.querySelectorAll(`#${id} input[name="${name}"]:checked`)].map((c) => c.value);
  const ds = checked('datasets', 'dataset');
  const rds = checked('random_datasets', 'random_dataset');
  renderDatasetTree($('#datasets'), appConfig?.dataset_tree || [], 'dataset', style);
  renderDatasetTree($('#random_datasets'), appConfig?.dataset_tree || [], 'random_dataset', style);
  setCheckboxes('input[name="dataset"]', ds);
  setCheckboxes('input[name="random_dataset"]', rds);
}

/* — arbre des datasets (dossiers dépliables + feuilles) — */
function renderDatasetTree(container, nodes, inputName, style = 'tags') {
  container.dataset.input = inputName;
  if (!nodes || !nodes.length) {
    container.innerHTML = '<em>Aucun dataset indexé.</em>';
    return;
  }
  const sorted = sortNodesByStyle(nodes, style);
  container.innerHTML = sorted.map((n) => renderDatasetNode(n, inputName, 0)).join('');

  // dépliage / repli d'un dossier
  container.querySelectorAll('.ds-toggle').forEach((t) => {
    t.addEventListener('click', () => {
      const children = container.querySelector(`[data-children="${t.dataset.toggle}"]`);
      if (children) {
        children.hidden = !children.hidden;
        t.textContent = children.hidden ? '▸' : '▾';
      }
    });
  });

  // cocher/décocher un dossier = propage à tous ses CSV enfants
  container.querySelectorAll('input[data-dir]').forEach((cb) => {
    cb.addEventListener('change', () => {
      const prefix = cb.dataset.dir + '/';
      container.querySelectorAll(`input[name="${inputName}"]`).forEach((l) => {
        if (l.value.startsWith(prefix)) l.checked = cb.checked;
      });
      updateDirStates(container);
      container.dispatchEvent(new Event('change', { bubbles: true }));
    });
  });

  // une feuille cochée/décochée rafraîchit l'état tri-state des dossiers
  container.querySelectorAll(`input[name="${inputName}"]`).forEach((l) => {
    l.addEventListener('change', () => updateDirStates(container));
  });

  updateDirStates(container);
}

function renderDatasetNode(node, inputName, depth) {
  const pad = `padding-left:${depth * 16}px;`;
  const badge = DS_STYLE_BADGE[node.style]
    ? `<span class="ds-style ds-style-${node.style}">${DS_STYLE_BADGE[node.style]}</span>`
    : '';
  if (node.type === 'file') {
    return `<label class="check" style="${pad}"><input type="checkbox" name="${inputName}" value="${escapeHtml(node.id)}"> ${escapeHtml(node.name)}${badge}</label>`;
  }
  return `<div class="ds-dir" style="${pad}">`
    + `<span class="ds-toggle" data-toggle="${escapeHtml(node.id)}">▸</span>`
    + `<label class="check"><input type="checkbox" data-dir="${escapeHtml(node.id)}"> ${escapeHtml(node.name)}/${badge}</label></div>`
    + `<div class="ds-children" data-children="${escapeHtml(node.id)}" hidden>`
    + (node.children || []).map((c) => renderDatasetNode(c, inputName, depth + 1)).join('')
    + '</div>';
}

function updateDirStates(container) {
  const inputName = container.dataset.input;
  if (!inputName) return;
  container.querySelectorAll('input[data-dir]').forEach((cb) => {
    const prefix = cb.dataset.dir + '/';
    const leaves = [...container.querySelectorAll(`input[name="${inputName}"]`)]
      .filter((l) => l.value.startsWith(prefix));
    const checked = leaves.filter((l) => l.checked).length;
    cb.checked = leaves.length > 0 && checked === leaves.length;
    cb.indeterminate = checked > 0 && checked < leaves.length;
  });
}

async function copyJobParams(id) {
  const job = await api('/jobs/' + id);
  $('#theme').value = job.theme ?? '';
  $('#workflow').value = job.workflow ?? '';
  $('#model').value = job.model ?? '';
  $('#style').value = job.style ?? 'tags';
  $('#preset').value = job.preset ?? '';
  $('#orientation').value = job.orientation ?? 'carre';

  const obj = job.objective || {};
  const isDuration = obj.type === 'duration';
  document.querySelector(`input[name="objective_type"][value="${isDuration ? 'duration' : 'count'}"]`).checked = true;
  $('#duration-wrap').hidden = !isDuration;
  if (isDuration) $('#minutes').value = obj.minutes ?? 20;
  else $('#n').value = obj.n ?? 10;

  const datasets = asList(job.datasets);
  setCheckboxes('input[name="dataset"]', datasets);
  const randomDatasets = asList(job.random_datasets);
  setCheckboxes('input[name="random_dataset"]', randomDatasets);  $('#test_mode').checked = !!job.test_mode;
  $('#draft_only').checked = !!job.draft_only;
  $('#check_tags').checked = job.check_tags == null ? true : !!job.check_tags;
  $('#tag').value = job.tag ?? '';
  $('#random_tags').checked = job.random_tags == null ? true : !!job.random_tags;
  $('#random_tags_count').value = job.random_tags_count ?? 15;
  $('#random_tags_count').disabled = !$('#random_tags').checked || (datasets.length === 0 && randomDatasets.length === 0);

  $('#swap_vram').checked = !!job.swap_vram;
  $('#enable_traces').checked = job.enable_traces == null ? true : !!job.enable_traces;
  $('#positive_suffix').value = job.positive_suffix ?? '';
  $('#positive_prefix').value = job.positive_prefix ?? '';
  $('#visible_prefix').value = job.visible_prefix ?? '';
  $('#forbidden_tags').value = asList(job.forbidden_tags).join(', ');
  $('#negative').value = job.negative ?? '';
  $('#filename_prefix').value = job.filename_prefix ?? '';
  $('#draft_batch_size').value = job.draft_batch_size ?? '';
  $('#forced_searches').value = job.forced_searches ?? '';
  $('#batch').value = job.batch ?? 1;
  $('#min_words').value = job.min_words ?? 0;
  $('#temperature').value = job.temperature ?? '';
  $('#max_tokens').value = job.max_tokens ?? '';
  $('#repeat_penalty').value = job.repeat_penalty ?? '';
  $('#seed').value = job.seed ?? '';
  $('#jaccard_enabled').value = job.jaccard_enabled == null ? '' : (job.jaccard_enabled ? 'true' : 'false');
  $('#jaccard_threshold').value = job.jaccard_threshold ?? '';
  $('#max_regenerations').value = job.max_regenerations ?? '';

  updateTemperatureHint();
  showView('form');
  document.getElementById('view-form').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

/* — paramètres d'un job — */
function renderJobParams(job) {
  const fmt = (v) => (v == null || v === '' ? '—' : escapeHtml(String(v)));
  const yn = (v) => (v ? 'oui' : 'non');
  const d = (iso) => (iso ? new Date(iso).toLocaleString() : '—');
  const objective = job.objective
    ? (job.objective.type === 'count' ? `${job.objective.n} prompts` : `${job.objective.minutes} minutes`)
    : '—';
  const rows = [
    ['Objectif', objective],
    ['Thème', escapeHtml(job.theme ?? '')],
    ['Workflow', escapeHtml(job.workflow ?? '')],
    ['Modèle (LLM)', fmt(job.model)],
    ['Style', fmt(job.style)],
    ['Prompt de base', fmt(job.preset)],
    ['Orientation', fmt(job.orientation)],
    ['Datasets', asList(job.datasets).length ? escapeHtml(asList(job.datasets).join(', ')) : '—'],
    ['Datasets aléatoires', asList(job.random_datasets).length ? escapeHtml(asList(job.random_datasets).join(', ')) : '— (mêmes que recherche)'],
    ['Mode test', yn(job.test_mode)],
    ['Draft only', yn(job.draft_only)],
    ['Vérifier les tags', job.check_tags == null ? 'défaut config' : yn(job.check_tags)],
    ['Tag', fmt(job.tag)],
    ['Swap VRAM', yn(job.swap_vram)],
    ['Batch (images par prompt)', fmt(job.batch)],
    ['Taille du lot de rédaction', job.draft_batch_size != null ? job.draft_batch_size : 'tout en un appel'],
    ['Recherches forcées', job.forced_searches ?? 'auto'],
    ['Longueur min', fmt(job.min_words)],
    ['Mots aléatoires (nb)', job.random_tags_count != null ? job.random_tags_count : 15],
    ['Préfixe visible', fmt(job.visible_prefix)],
    ['Tags interdits', asList(job.forbidden_tags).length ? escapeHtml(asList(job.forbidden_tags).join(', ')) : '—'],
    ['Préfixe positif', fmt(job.positive_prefix)],
    ['Suffixe positif', fmt(job.positive_suffix)],
    ['Négatif', fmt(job.negative)],
    ['Température', job.temperature != null ? job.temperature : 'défaut du modèle'],
    ['Max tokens', job.max_tokens != null ? job.max_tokens : 'défaut config'],
    ['Repeat penalty', fmt(job.repeat_penalty)],
    ['Seed', fmt(job.seed)],
    ['Sous-dossier de sortie', fmt(job.filename_prefix)],
    ['Dédup Jaccard', job.jaccard_enabled == null ? 'défaut global' : yn(job.jaccard_enabled)],
    ['Seuil Jaccard', job.jaccard_threshold != null ? job.jaccard_threshold : 'défaut global'],
    ['Régénérations Jaccard', job.max_regenerations != null ? job.max_regenerations : 'défaut global'],
    ['Traces', yn(job.enable_traces)],
    ['Prompts rédigés', job.prompts_done != null ? job.prompts_done : '—'],
    ['Statut', escapeHtml(job.status ?? '')],
    ['Étape', stateLabel(job)],
    ['Créé le', d(job.created_at)],
    ['Démarré le', d(job.started_at)],
    ['Terminé le', d(job.finished_at)],
  ];
  return `<table class="params-table">${rows.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join('')}</table>`;
}

/* — stats — */
function renderJobStats(s) {
  const imgs = s.images || {};
  const div = s.diversity || {};
  const reuse = s.tool_reuse || {};
  const sims = (div.batch_similarities || []).map((x, i) => `batch ${i}→${i + 1} : ${x}`).join(' · ');
  const reusePct = reuse.reuse_rate != null ? `${(reuse.reuse_rate * 100).toFixed(0)}%` : '—';
  return `
    <div class="stats-cards">
      <div class="stat"><b>${s.prompts}</b><span>prompts</span></div>
      <div class="stat"><b>${s.tokens}</b><span>tokens</span></div>
      <div class="stat"><b>${(s.duration_ms / 1000).toFixed(1)}s</b><span>rédaction</span></div>
      <div class="stat"><b>${s.tool_calls}</b><span>tool calls</span></div>
      <div class="stat"><b>${s.avg_tags}</b><span>tags / prompt</span></div>
      <div class="stat"><b>${div.max_similarity != null ? div.max_similarity : '—'}</b><span>diversité (Jaccard max)</span></div>
      <div class="stat"><b>${reusePct}</b><span>termes outils réutilisés</span></div>
      <div class="stat"><b>${imgs.done}/${imgs.total}</b><span>images ok</span></div>
      <div class="stat"><b>${imgs.failed}</b><span>images échouées</span></div>
    </div>
    <div class="stats-detail">
      <p><b>Diversité entre batches</b> : ${sims || '1 seul batch — pas de comparaison possible.'}</p>
      <p><b>Réutilisation des termes des outils</b> : ${reuse.reused_terms ?? 0}/${reuse.tool_terms ?? 0} termes (${reusePct}) — termes renvoyés par search_terms/random_term retrouvés dans les prompts finaux.</p>
    </div>`;
}

async function loadJobStats(id) {
  const s = await api('/jobs/' + id + '/stats');
  return renderJobStats(s);
}

function renderMessages(conversations) {
  if (!conversations.length) return '<p class="meta">Aucune conversation tracée.</p>';
  return conversations.map((conv) => {
    const msgs = conv.messages.map((m) => {
      let extra = '';
      if (m.tool_calls && m.tool_calls.length) {
        extra += `<div class="msg-toolcalls">🔧 ${escapeHtml(JSON.stringify(m.tool_calls))}</div>`;
      }
      if (m.thinking) {
        extra += `<div class="msg-thinking">💭 ${escapeHtml(m.thinking)}</div>`;
      }
      return `<div class="msg ${m.role}">
        <span class="msg-role">${escapeHtml(m.role)}</span>
        <div class="msg-content">${escapeHtml(m.content || '') || '<em>(vide)</em>'}</div>${extra}
      </div>`;
    }).join('');
    return `<h4 class="msg-batch">Batch ${conv.batch_idx ?? 0}</h4>${msgs}`;
  }).join('');
}

async function loadJobMessages(id) {
  const r = await api('/jobs/' + id + '/messages');
  return renderMessages(r.conversations);
}

function renderDrafts(drafts) {
  if (!drafts.length) return '<p class="meta">Aucun prompt rédigé.</p>';
  return drafts.map((d) => {
    const items = (d.prompts || []).map((p, i) => `
      <div class="draft-item">
        <span class="draft-idx">#${i + 1}</span>
        <span class="draft-ori">${escapeHtml((d.orientations || [])[i] || '')}</span>
        <span class="draft-prompt">${escapeHtml(p)}</span>
      </div>`).join('');
    return `<h4 class="msg-batch">Batch ${d.batch_idx ?? 0}</h4>${items}`;
  }).join('');
}

/* — détail d'un job — */
async function loadJobDetail(id, { force = false } = {}) {
  currentJobId = id;
  const job = await api('/jobs/' + id);
  const key = `${job.status}:${job.state}:${job.images_done ?? ''}:${job.images_target ?? ''}`;
  if (!force && key === lastDetailKey && $('#job-detail').dataset.jobId == id) {
    return;
  }
  lastDetailKey = key;
  const done = asList(job.images).filter((i) => i.status === 'done');
  const draftsResp = await api('/jobs/' + id + '/drafts').catch(() => ({ drafts: [] }));
  const drafts = draftsResp.drafts || [];
  const draftPrompts = drafts.flatMap((d) => d.prompts || []);
  const running = ['running', 'pending', 'queued'].includes(job.status);
  const jobChanged = $('#job-detail').dataset.jobId != id;
  if (jobChanged || force) detailTab = 'images';
  $('#job-detail').dataset.jobId = id;
  $('#job-detail').innerHTML = `
    <h3>Job #${job.id} <span class="badge state-${job.state ?? job.status}">${stateLabel(job)}</span> ${tagBadge(job.tag)}</h3>
    <p class="meta">workflow : ${escapeHtml(job.workflow)} · style : ${escapeHtml(job.style ?? '—')} · ${job.draft_only ? `${job.prompts_done ?? 0} prompts` : `${job.images_done}/${job.images_target ?? '—'} images`}</p>
    ${job.error ? `<p class="error">${escapeHtml(job.error)}</p>` : ''}
    ${running ? '<button id="stop-btn" type="button">Arrêter</button>' : ''}
    ${job.status === 'paused' ? '<button id="resume-btn" type="button">Reprendre</button>' : ''}
    <button id="untrace-btn" type="button" class="ghost">Retirer des traces</button>
    <button id="delete-btn" type="button" class="danger">Supprimer le job (garde les traces)</button>
    <button id="purge-btn" type="button" class="danger">Supprimer job + traces</button>
    <div class="detail-tabs">
      <button type="button" class="tab-btn ${detailTab === 'images' ? 'active' : ''}" data-tab="images">Résultats (${done.length || draftPrompts.length})</button>
      <button type="button" class="tab-btn ${detailTab === 'params' ? 'active' : ''}" data-tab="params">Paramètres</button>
      <button type="button" class="tab-btn ${detailTab === 'stats' ? 'active' : ''}" data-tab="stats">Stats</button>
      <button type="button" class="tab-btn ${detailTab === 'messages' ? 'active' : ''}" data-tab="messages">Messages</button>
    </div>
    <div class="tab-panel" id="panel-images" ${detailTab !== 'images' ? 'hidden' : ''}>
      ${done.length
        ? `<div class="thumbs">${done.map((i) => `<figure data-image-id="${i.id}"><img src="${i.url}" loading="lazy" alt=""><figcaption>${escapeHtml(i.positive)}<button type="button" class="img-del" data-image-id="${i.id}" title="Supprimer cette image">🗑</button></figcaption></figure>`).join('')}</div>`
        : (draftPrompts.length
          ? `<div class="drafts">${renderDrafts(drafts)}</div>`
          : '<p class="meta">Aucune image ni prompt pour l\'instant.</p>')}
    </div>
    <div class="tab-panel" id="panel-params" ${detailTab !== 'params' ? 'hidden' : ''}>
      ${renderJobParams(job)}
    </div>
    <div class="tab-panel" id="panel-stats" ${detailTab !== 'stats' ? 'hidden' : ''}>
      <p class="meta">Chargement des stats…</p>
    </div>
    <div class="tab-panel" id="panel-messages" ${detailTab !== 'messages' ? 'hidden' : ''}>
      <p class="meta">Chargement de la conversation…</p>
    </div>
  `;
  if (detailTab === 'stats') {
    try { $('#panel-stats').innerHTML = await loadJobStats(id); }
    catch (e) { $('#panel-stats').innerHTML = `<p class="error">Stats indisponibles : ${escapeHtml(e.message)}</p>`; }
  }
  if (detailTab === 'messages') {
    try { $('#panel-messages').innerHTML = await loadJobMessages(id); }
    catch (e) { $('#panel-messages').innerHTML = `<p class="error">Conversation indisponible : ${escapeHtml(e.message)}</p>`; }
  }
  const stop = $('#stop-btn');
  if (stop) stop.addEventListener('click', async () => {
    await api('/jobs/' + id + '/stop', { method: 'POST' });
    loadJobDetail(id, { force: true });
  });
  const resume = $('#resume-btn');
  if (resume) resume.addEventListener('click', async () => {
    await api('/jobs/' + id + '/resume', { method: 'POST' });
    loadJobDetail(id, { force: true });
  });
  const untrace = $('#untrace-btn');
  if (untrace) untrace.addEventListener('click', async () => {
    if (!confirm('Retirer ce job des traces (dataset de fine-tuning) ? Le job et ses images restent.')) return;
    await api('/jobs/' + id + '/traces', { method: 'DELETE' });
    loadJobDetail(id, { force: true });
  });
  const del = $('#delete-btn');
  if (del) del.addEventListener('click', async () => {
    if (!confirm('Supprimer le job et ses images ? Les traces (dataset de fine-tuning) seront conservées.')) return;
    await api('/jobs/' + id, { method: 'DELETE' });
    currentJobId = null;
    $('#job-detail').innerHTML = '<p class="meta">Sélectionne un job pour voir ses images.</p>';
    refreshJobs();
  });
  const purge = $('#purge-btn');
  if (purge) purge.addEventListener('click', async () => {
    if (!confirm('Supprimer le job, ses images ET ses traces (dataset de fine-tuning) ? Irréversible.')) return;
    await api('/jobs/' + id + '/purge', { method: 'DELETE' });
    currentJobId = null;
    $('#job-detail').innerHTML = '<p class="meta">Sélectionne un job pour voir ses images.</p>';
    refreshJobs();
  });
  document.querySelectorAll('#job-detail .tab-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      detailTab = btn.dataset.tab;
      document.querySelectorAll('#job-detail .tab-btn').forEach((b) =>
        b.classList.toggle('active', b.dataset.tab === detailTab));
      ['images', 'params', 'stats', 'messages'].forEach((t) => {
        const p = $('#panel-' + t);
        if (p) p.hidden = t !== detailTab;
      });
      if (detailTab === 'stats') {
        try { $('#panel-stats').innerHTML = await loadJobStats(id); }
        catch (e) { $('#panel-stats').innerHTML = `<p class="error">Stats indisponibles : ${escapeHtml(e.message)}</p>`; }
      }
      if (detailTab === 'messages') {
        try { $('#panel-messages').innerHTML = await loadJobMessages(id); }
        catch (e) { $('#panel-messages').innerHTML = `<p class="error">Conversation indisponible : ${escapeHtml(e.message)}</p>`; }
      }
    });
  });
  // suppression fine d'une image
  document.querySelectorAll('#job-detail .img-del').forEach((btn) => {
    btn.addEventListener('click', async (e) => {
      e.stopPropagation();
      const imageId = parseInt(btn.dataset.imageId, 10);
      if (!confirm('Supprimer cette image (fichier + trace) ?')) return;
      try {
        await api(`/jobs/${id}/images/${imageId}`, { method: 'DELETE' });
        loadJobDetail(id, { force: true });
        refreshJobs();
      } catch (err) { alert('Erreur : ' + err.message); }
    });
  });
  attachLightbox();
  refreshJobs(); // met à jour la ligne surlignée
}

/* — lightbox — */
let lightboxImages = [];
let lightboxIndex = -1;

function attachLightbox() {
  const thumbs = document.querySelectorAll('#job-detail .thumbs img');
  lightboxImages = [...thumbs].map((img) => img.src);
  thumbs.forEach((img, idx) => {
    img.addEventListener('click', () => openLightbox(idx));
  });
}

function openLightbox(index) {
  if (index < 0 || index >= lightboxImages.length) return;
  lightboxIndex = index;
  $('#lightbox').hidden = false;
  updateLightbox();
}

function updateLightbox() {
  $('#lightbox-img').src = lightboxImages[lightboxIndex];
  $('#lightbox-prev').disabled = lightboxIndex <= 0;
  $('#lightbox-next').disabled = lightboxIndex >= lightboxImages.length - 1;
  $('#lightbox-counter').textContent = `${lightboxIndex + 1} / ${lightboxImages.length}`;
}

function lightboxPrev() {
  if (lightboxIndex > 0) { lightboxIndex--; updateLightbox(); }
}
function lightboxNext() {
  if (lightboxIndex < lightboxImages.length - 1) { lightboxIndex++; updateLightbox(); }
}
function closeLightbox() { $('#lightbox').hidden = true; }

$('#lightbox').addEventListener('click', (e) => {
  if (e.target === e.currentTarget) closeLightbox();
});
$('#lightbox-prev').addEventListener('click', lightboxPrev);
$('#lightbox-next').addEventListener('click', lightboxNext);
$('#lightbox-close').addEventListener('click', closeLightbox);

document.addEventListener('keydown', (e) => {
  if ($('#lightbox').hidden) return;
  if (e.key === 'ArrowLeft') { e.preventDefault(); lightboxPrev(); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); lightboxNext(); }
  else if (e.key === 'Escape') { closeLightbox(); }
});

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    try {
      await refreshJobs();
      if (currentJobId != null) await loadJobDetail(currentJobId);
    } catch (e) { /* le serveur peut être occupé : on ignore */ }
  }, 2000);
}

/* — navigation (pages) — */
function showView(view) {
  document.querySelectorAll('.nav-tab').forEach((b) =>
    b.classList.toggle('active', b.dataset.view === view));
  $('#view-form').hidden = view !== 'form';
  $('#view-jobs').hidden = view !== 'jobs';
  if (view === 'jobs') refreshJobs();
}
document.querySelectorAll('.nav-tab').forEach((btn) =>
  btn.addEventListener('click', () => showView(btn.dataset.view)));

/* — événements — */
$('#job-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = $('#submit-btn');
  btn.disabled = true;
  try {
    const { job_id } = await api('/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formToPayload()),
    });
    currentJobId = job_id;
    jobsSearch = ''; jobsStatus = '';
    $('#jobs-search').value = ''; $('#jobs-status').value = '';
    await refreshJobs();
    await loadJobDetail(job_id, { force: true });
    showView('jobs');
    startPolling();
  } catch (err) {
    alert('Erreur : ' + err.message);
  } finally {
    btn.disabled = false;
  }
});

$('#preview-btn').addEventListener('click', async () => {
  const btn = $('#preview-btn');
  btn.disabled = true;
  try {
    const r = await api('/jobs/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(formToPayload()),
    });
    $('#preview-system').textContent = r.system;
    $('#preview-user').textContent = r.user;
    $('#preview-box').hidden = false;
  } catch (err) {
    alert('Erreur aperçu : ' + err.message);
  } finally {
    btn.disabled = false;
  }
});

document.querySelectorAll('input[name="objective_type"]').forEach((r) =>
  r.addEventListener('change', () => {
    const isCount = document.querySelector('input[name="objective_type"]:checked').value === 'count';
    $('#duration-wrap').hidden = isCount;
  }));

$('#refresh-btn').addEventListener('click', () => { refreshJobs(); if (currentJobId != null) loadJobDetail(currentJobId, { force: true }); });

$('#pause-all-btn').addEventListener('click', async () => {
  await fetch('/api/jobs/pause-all', { method: 'POST' });
  refreshJobs();
});
$('#resume-all-btn').addEventListener('click', async () => {
  await fetch('/api/jobs/resume-all', { method: 'POST' });
  refreshJobs();
});

$('#jobs-search').addEventListener('input', () => {
  jobsSearch = $('#jobs-search').value.trim();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(resetJobs, 300);
});
$('#jobs-status').addEventListener('change', () => {
  jobsStatus = $('#jobs-status').value;
  resetJobs();
});
$('#load-more-btn').addEventListener('click', loadMoreJobs);

$('#model').addEventListener('change', updateTemperatureHint);

async function updateTemperatureHint() {
  const model = $('#model').value;
  const hint = $('#temperature-hint');
  if (!model) { hint.textContent = ''; return; }
  try {
    const r = await api('/model_temperature?model=' + encodeURIComponent(model));
    hint.textContent = r.temperature != null ? `(modèle : ${r.temperature})` : '(modèle : défaut 0.8)';
  } catch (e) { hint.textContent = ''; }
}

/* — init — */
(async () => {
  try { await loadConfig(); } catch (e) { console.warn('config:', e); }
  try { await refreshJobs(); startPolling(); } catch (e) { console.warn('jobs:', e); }
})();
