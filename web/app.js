'use strict';
const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const fmt = (x) => Number(x).toLocaleString('en-US');
const kb = (x) => (x / 1024).toFixed(1) + ' KiB';
const options = (xs, value) =>
  xs
    .map((x) => {
      const [v, t] = Array.isArray(x) ? x : [x, x];
      return `<option value="${esc(v)}" ${v === value ? 'selected' : ''}>${esc(t)}</option>`;
    })
    .join('');
const button = (action, label, cls = '') =>
  `<button class="${cls}" data-action="${action}">${esc(label)}</button>`;
const stats = (pairs) =>
  '<div class="stats">' +
  pairs.map(([l, n]) => `<div><small>${l}</small><b>${n}</b></div>`).join('') +
  '</div>';
const table = (labels, rows) =>
  `<div class="scroll"><table><thead><tr>${labels.map((h) => '<th>' + esc(h) + '</th>').join('')}</tr></thead><tbody>${rows.map((r) => '<tr>' + r.map((v) => '<td class="wraptext">' + esc(v ?? '∅') + '</td>').join('') + '</tr>').join('')}</tbody></table></div>`;
const icon =
  '<svg width="40" height="40" viewBox="0 0 22 22" stroke="currentColor" stroke-width="1.6" fill="none"><rect x="2" y="3" width="18" height="16" rx="2"/><path d="M2 8h18M2 13h18M9 8v11"/></svg>';
let sources = [],
  join,
  choices,
  relation,
  current,
  page = 0,
  historyList = [],
  report,
  issuePage = 0,
  selected = [],
  busy = false;
const refs = () => sources.map((s) => s.ref);
const spec = () => ({ refs: refs(), join, choices });
async function api(path, body = {}, download = false) {
  const r = await fetch('/' + path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Loom': '1' },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw Error((await r.json()).error);
  if (!download) return r.json();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await r.blob());
  a.download = download;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
async function task(fn) {
  if (busy) return;
  busy = true;
  $('warning').textContent = '';
  $('status').className = '';
  $('status').hidden = false;
  $('status').textContent = 'Working locally…';
  document.querySelector('main').inert = true;
  $('dialogBody').inert = true;
  try {
    await fn();
    $('status').hidden = true;
  } catch (e) {
    $('status').className = 'error';
    $('status').textContent = e.message;
    if ($('modal').open) $('warning').textContent = e.message;
  } finally {
    busy = false;
    document.querySelector('main').inert = false;
    $('dialogBody').inert = false;
  }
}
function show(id) {
  for (const [section, nav] of [
    ['work', 'workspace'],
    ['library', 'catalog'],
    ['runs', 'history'],
  ]) {
    $(section).hidden = section !== id;
    if (section === id) $(nav).setAttribute('aria-current', 'page');
    else $(nav).removeAttribute('aria-current');
  }
  window.scrollTo(0, 0);
}
function modal(html) {
  $('dialogBody').innerHTML = html;
  if (!$('modal').open) $('modal').showModal();
}
function summary() {
  const a = relation?.audit;
  $('summary').innerHTML = `<div class="lead"><h1>${esc(sources[0].title)}</h1><div class="pair">
    ${button('edit', 'Edit join')}${button('export', 'Export run ↓', 'primary')}</div></div>
    <div class="card route">${sources.map((s, i) => `<div class="source">${icon}<div><div class="eyebrow">${i ? 'Lookup' : 'Facts'} · v${s.selected}</div><b>${esc(s.title)}</b><small>${fmt(s.profile.rows)} rows · ${button('view:' + s.id + ':' + s.selected, s.profile.sha256.slice(0, 10), 'plain')}</small></div></div>`).join('<span class="connector">+</span>')}
    <div class="source"><div><div class="eyebrow">Many to one</div>${a ? `<b>${fmt(a.matched)} matched · ${fmt(a.unmatched)} unmatched</b><small>${fmt(a.exceptions)} exceptions · ${button('auditDetail', 'View audit', 'plain')}</small>` : '<b>Review keys to continue</b>'}</div></div></div>`;
  const save = document.querySelector('[data-action="export"]');
  save.disabled = !current;
  save.title = 'Includes all joined rows, results, exceptions and lineage';
}
function edit() {
  current = relation = report = null;
  summary();
  show('work');
  $('analysis').hidden = true;
  $('joinPanel').hidden = false;
  $('joinPanel').innerHTML =
    `<div class="card"><div class="row"><h2>Reconcile sources</h2>${button('catalog', 'Change sources')}</div>
    <div class="cols">${sources
      .map(
        (s, i) =>
          `<label>${i ? 'Lookup' : 'Fact'} key<select id="key${i}">${options(
            s.profile.columns.map((c) => c.name),
            i ? join?.lookup : join?.foreign,
          )}</select></label>`,
      )
      .join('')}
    <label>Matching<select id="fold">${options(
      [
        ['exact', 'Exact text'],
        ['fold', 'Trim and ignore case'],
      ],
      join?.fold ? 'fold' : 'exact',
    )}</select></label>
    <label>Unmatched facts<select id="unmatched">${options(
      [
        ['keep', 'Keep with null lookup'],
        ['hold', 'Hold as exceptions'],
      ],
      join?.unmatched,
    )}</select></label></div>
    <p class="muted">Blank keys never match. A duplicate lookup key requires a decision. Versions stay pinned until you change them.</p>
    ${button('audit', 'Audit join', 'primary')}<div id="review"></div></div>`;
  $('joinPanel').onchange = (e) => {
    if (e.target.type === 'radio')
      selected[Number(e.target.name.slice(1))] = Number(e.target.value);
    else {
      report = null;
      $('review').innerHTML = '';
    }
  };
}
function review() {
  const r = report,
    start = issuePage * 8;
  $('review').innerHTML =
    stats([
      ['No match', fmt(r.missing)],
      ['Ambiguous facts', fmt(r.ambiguous)],
      ['Excess rows avoided', fmt(r.excess)],
      ['Duplicate keys', fmt(r.issues.length)],
    ]) +
    `<p>${fmt(r.blankFacts)} blank fact keys · ${fmt(r.blankLookup)} blank lookup keys</p>` +
    r.issues
      .slice(start, start + 8)
      .map(({ key, rows, values }, j) => {
        const i = j + start;
        const radio = (v, label) =>
          `<label><input type="radio" name="d${i}" value="${v}" ${selected[i] === v ? 'checked' : ''}> ${esc(label)}</label>`;
        return `<div class="issue"><b>${esc(key)}</b>${rows.map((n, k) => radio(n, 'Row ' + n + ' · ' + values[k].map((v, h) => r.lookupHeaders[h] + ' = ' + v).join(' / '))).join('')}${radio(0, 'Hold this key')}</div>`;
      })
      .join('') +
    `<div class="pair">${start ? button('issues:-1', 'Previous') : ''}${start + 8 < r.issues.length ? button('issues:1', 'Next keys') : ''}${r.issues.length ? button('hold', 'Hold all undecided') : ''}${button('join', 'Build joined table', 'primary')}</div>`;
}
function filters(test) {
  const k = $('filter').value,
    type = relation.types.find(([n]) => n === k)?.[1];
  const tests = type === 'integer' ? ['=', '!=', '<', '<=', '>', '>='] : ['=', '!='];
  $('test').innerHTML = options([...tests, ['null', 'Is null'], ['present', 'Present']], test);
  $('test').disabled = !k;
  $('value').disabled = !k || ['null', 'present'].includes($('test').value);
}
function controls(q = {}, budget = 131072) {
  $('joinPanel').hidden = true;
  $('analysis').hidden = false;
  const names = relation.types.map(([n]) => n);
  const metrics = relation.types.filter(([, t]) => t === 'integer').map(([n]) => n);
  for (const o of $('op').options) o.disabled = o.value !== 'count' && !metrics.length;
  $('op').value = q.op || (metrics.length ? 'sum' : 'count');
  $('metric').innerHTML = options(metrics, q.metric);
  $('metric').disabled = $('op').value === 'count';
  $('group').innerHTML = options([['', 'All rows'], ...names], q.group);
  const [k, test, value] = q.filters?.[0] || [];
  $('filter').innerHTML = options([['', 'No filter'], ...names], k);
  $('value').value = value ?? '';
  filters(test);
  $('budget').value = budget;
  const a = relation.audit;
  $('lineage').innerHTML =
    `<div class="card"><h2>Row lineage</h2><p class="muted">${esc(join.foreign)} → ${esc(join.lookup)} · ${join.fold ? 'Trimmed, case folded' : 'Exact text'} · ${join.unmatched === 'hold' ? 'Hold' : 'Keep'} unmatched · SQL join checked</p>
  ${stats([
    ['Matched', fmt(a.matched)],
    ['Unmatched', fmt(a.unmatched)],
    ['Duplicate keys', fmt(a.duplicates)],
    ['Exceptions', fmt(a.exceptions)],
  ])}
  <details><summary>Joined preview · first 10 rows</summary>${table(
    ['Fact row', 'Lookup row', ...names],
    relation.preview.map((r, i) => [...relation.pairs[i], ...r]),
  )}</details>
  <details><summary>Exceptions · first 20 rows</summary>${table(['Source', 'Row', 'Reason'], relation.exceptions)}</details>
  <details><summary>Input fingerprints and decisions</summary>${sources.map((s) => `<p>${esc(s.title)} v${s.selected}<br><code>${s.profile.sha256}</code></p>`).join('')}<p>Duplicate choices in source order, 0 means held</p><code>${esc(JSON.stringify(choices))}</code></details></div>`;
  clearResult();
}
function clearResult() {
  current = null;
  summary();
  $('result').innerHTML =
    '<div class="card"><h2>Ready to query</h2><p>Choose a measure and grouping. Every run checks the result against SQLite.</p></div>';
}
function query() {
  const op = $('op').value,
    k = $('filter').value;
  return {
    group: $('group').value || null,
    op,
    metric: op === 'count' ? null : $('metric').value,
    filters: k ? [[k, $('test').value, $('value').disabled ? '' : $('value').value]] : [],
  };
}
function results(run) {
  current = run;
  summary();
  const { data, reference, plan: p, storage: s, timing: t } = run.result;
  const q = query(),
    max = Math.max(1, ...data.map((r) => Math.abs(Number(r[1]))));
  const val = (x) => (x === null ? '∅' : BigInt(x).toLocaleString('en-US'));
  const bars = data
    .slice(0, 100)
    .map(([key, v], i) => {
      const w = (Math.abs(Number(v)) * 100) / max;
      return `<tr><td class="wraptext">${esc(q.group ? (key ?? '∅') : 'All')}</td><td class="bars"><svg viewBox="0 0 100 10" preserveAspectRatio="none" aria-hidden="true"><rect width="100" height="10" rx="1" fill="#f0f4f2"/><rect width="${w}" height="10" rx="1" fill="${Number(v) < 0 ? '#b45032' : '#188777'}"/></svg></td><td class="num">${val(v)}</td><td class="num">${val(reference[i][1])}</td></tr>`;
    })
    .join('');
  $('result').innerHTML =
    `<div class="card"><div class="row"><div class="pair"><h2>Results</h2><span class="tag">✓ Exact match</span></div><small>${fmt(p.matched)} of ${fmt(s.rows)} rows · ${((100 * p.matched) / s.rows).toFixed(1)}%</small></div>
    <div class="scroll"><table class="results"><thead><tr><th colspan="2">${esc(q.group || 'Group')}</th><th class="num">${q.op} ${esc(q.metric || '')}</th><th class="num">SQLite</th></tr></thead><tbody>${bars}</tbody></table></div>
    <small>${data.length > 100 ? 'First 100 of ' : ''}${fmt(data.length)} groups · Bars show magnitude · ∅ means null</small></div>
    <div class="card"><div class="row"><h2>Execution plan</h2><small>Median of ${t.repeats} warm runs</small></div>
    ${stats([
      ['Compressed', t.compressed.toFixed(3) + ' ms'],
      ['SQLite', t.sqlite.toFixed(3) + ' ms'],
      ['Index reserved', kb(s.reserved)],
      ['Column payload', kb(s.payload)],
    ])}
    <div class="trace">${p.trace.map((kind, i) => `<span class="${kind}" title="Block ${i + 1} · ${kind}">${p.trace.length > 9 ? kind[0] : kind === 'bits' ? 'Bitmap' : kind}</span>`).join('')}</div>
    <small>${s.blocks} blocks · ${kb(p.decoded)} encoded data accessed by decode · ${kb(s.indexLimit)} index budget</small>
    <details><summary>Storage and build costs</summary><p>Projection and encoding ${t.build.toFixed(2)} ms · SQLite load ${t.load.toFixed(2)} ms</p>
    <p>Projected data and indexes · ${kb(s.payload + s.index)} logical · ${kb(t.baseObjects + t.indexObjects)} estimated in memory</p>
    <p class="muted">Data objects ${kb(t.baseObjects)} · Index objects ${kb(t.indexObjects)}. Shared references may be counted again. These figures exclude raw and joined rows, SQLite, and export buffers.</p>
    ${table(
      ['Column', 'Encoding', 'Payload', 'Index'],
      s.columns.map((c) => [c.name, c.codecs.join(', '), kb(c.bytes), kb(c.index)]),
    )}
    <p class="muted">Logical column and index sizes exclude container overhead. The budget covers optional indexes only. Warm timings exclude import, joins, builds and export.</p></details>
    <details><summary>Run fingerprint</summary><code>${run.digest}</code><p class="muted">Export rebuilds this run and checks the manifest. The ZIP includes the full joined table, including filtered rows. Treat CSV fields as text to prevent formula evaluation.</p></details></div>`;
  $('result').className = 'output';
}
async function library() {
  const r = await api('catalog', { q: $('search').value, offset: page * 50 });
  $('tables').innerHTML =
    `<div class="row"><h2>${r.total} datasets</h2><small>Choose a version to inspect or use in a join.</small></div>` +
    r.items
      .map(
        (s) =>
          `<div class="item row"><div><h3>${esc(s.title)}</h3><small>v${s.rev} · ${fmt(s.rows)} rows · ${s.width} fields · ${esc(s.source)}</small></div><div class="pair">${button('view:' + s.id + ':' + s.rev, 'View versions')}${button('new:' + s.id + ':' + s.rev, 'Add version')}</div></div>`,
      )
      .join('') +
    `<div class="pair">${page ? button('page:-1', 'Previous') : ''}${(page + 1) * 50 < r.total ? button('page:1', 'Next') : ''}</div>`;
  show('library');
}
async function version(id, rev) {
  const s = await api('version', { id, rev });
  const p = s.profile,
    d = s.diff;
  modal(`<h2>${esc(s.title)}</h2><div class="pair"><label>Version<select id="revision">${options(
    Array.from({ length: s.rev }, (_, i) => [i + 1, 'v' + (i + 1)]),
    rev,
  )}</select></label>
    ${button('facts:' + id + ':' + rev, 'Use as facts', 'primary')}${button('lookup:' + id + ':' + rev, 'Use as lookup')}${button('source:' + id + ':' + rev, 'Save CSV')}</div>
    <p>${fmt(p.rows)} rows · ${p.columns.length} fields</p>
    ${table(
      ['Column', 'Type', 'Nulls', 'Distinct'],
      p.columns.map((c) => [c.name, c.type, c.nulls, c.distinct]),
    )}
    ${
      d
        ? `<h3>Changes since v${rev - 1}</h3><p>Row change ${d.rows} · Reordered ${d.reordered ? 'yes' : 'no'}</p><p>Added ${esc(d.added.join(', ') || '—')} · Removed ${esc(d.removed.join(', ') || '—')}</p>${table(
            ['Field', 'Property', 'Before', 'After'],
            d.changed.map((c) => [c.name, c.field, c.before, c.after]),
          )}`
        : ''
    }
    <p>Original SHA-256<br><code>${p.sha256}</code></p><p>Schema SHA-256<br><code>${p.schema}</code></p>`);
  $('revision').onchange = () => task(() => version(id, Number($('revision').value)));
}
function upload(id, base) {
  modal(`<h2>${id ? 'Add version after v' + base : 'Import CSV'}</h2>
    <p>UTF-8 · 4 MiB · 16 fields · 100,000 rows · 500,000 cells</p>
    <p class="muted">Original bytes and derived runs persist locally. Empty fields are null. Only canonical whole numbers within ±10¹² are numeric.</p>
    <div class="fields"><label>CSV file<input type="file" accept=".csv,text/csv" id="file"></label>
    ${id ? '' : '<label>Dataset title<input id="title" maxlength="100"></label>'}
    ${button('save', 'Save to catalog', 'primary')}</div>`);
  $('file').onchange = () => {
    if (!id && !$('title').value)
      $('title').value = $('file').files[0]?.name.replace(/\.csv$/i, '') || '';
  };
  document.querySelector('[data-action="save"]').onclick = () =>
    task(async () => {
      const file = $('file').files[0];
      if (!file || file.size > 4194304) throw Error('Choose a CSV up to 4 MiB.');
      const csv = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(
        await file.arrayBuffer(),
      );
      const saved = await api('import', {
        csv,
        id,
        base,
        title: id ? undefined : $('title').value,
      });
      $('search').value = '';
      page = 0;
      await library();
      await version(saved.id, saved.rev);
    });
}
async function historyPage() {
  historyList = (await api('catalog')).runs;
  $('runs').innerHTML =
    `<div class="lead"><h1>Run history</h1><small>Latest 25 distinct runs · Pinned inputs</small></div><div class="card">` +
    historyList
      .map(
        (
          { digest, recipe: r },
          i,
        ) => `<div class="item row"><div><h3>${esc(r.query.op + ' ' + (r.query.metric || 'rows') + ' by ' + (r.query.group || 'all'))}</h3>
    <small>${r.spec.refs.map((s) => 'Table ' + s.id + ' v' + s.rev + ' · ' + s.sha256.slice(0, 8)).join(' + ')} · ${kb(r.budget)}</small>
    <p>${esc(r.query.filters.map((f) => f.join(' ')).join(', ') || 'All rows')} · <code>${digest.slice(0, 12)}</code></p></div>${button('replay:' + i, 'Replay & verify')}</div>`,
      )
      .join('') +
    '</div>';
  show('runs');
}
async function restore(digest) {
  const run = await api('replay', { digest }),
    r = run.recipe;
  sources = await Promise.all(r.spec.refs.map((ref) => api('version', ref)));
  join = r.spec.join;
  choices = r.spec.choices;
  relation = run.relation;
  controls(r.query, r.budget);
  results(run);
  show('work');
}
async function runQuery() {
  results(await api('query', { spec: spec(), query: query(), budget: Number($('budget').value) }));
}
async function handle(action) {
  const [name, x, y] = action.split(':'),
    id = Number(x),
    rev = Number(y);
  switch (name) {
    case 'workspace':
      return show('work');
    case 'catalog':
    case 'find':
      page = 0;
      return library();
    case 'page':
      page += id;
      return library();
    case 'view':
      return version(id, rev);
    case 'history':
      return historyPage();
    case 'replay':
      return restore(historyList[id].digest);
    case 'import':
      return upload();
    case 'new':
      return upload(id, rev);
    case 'source':
      return api(
        'source',
        { ref: (await api('version', { id, rev })).ref },
        'table-' + id + '-v' + rev + '.csv',
      );
    case 'facts':
    case 'lookup':
      sources[name === 'facts' ? 0 : 1] = await api('version', { id, rev });
      $('modal').close();
      join = null;
      return edit();
    case 'edit':
      return edit();
    case 'audit':
      join = {
        foreign: $('key0').value,
        lookup: $('key1').value,
        fold: $('fold').value === 'fold',
        unmatched: $('unmatched').value,
      };
      report = await api('audit', { refs: refs(), join });
      selected = Array(report.issues.length).fill(null);
      issuePage = 0;
      return review();
    case 'issues':
      issuePage += id;
      return review();
    case 'hold':
      selected = selected.map((x) => x ?? 0);
      return review();
    case 'join':
      if (selected.includes(null)) throw Error('Choose or hold each duplicate key.');
      choices = selected;
      relation = await api('join', { spec: spec() });
      controls();
      return show('work');
    case 'auditDetail':
      $('lineage').querySelector('details').open = true;
      $('lineage').scrollIntoView();
      return;
    case 'run':
      return runQuery();
    case 'export':
      return api(
        'export',
        { digest: current.digest },
        'loom-' + current.digest.slice(0, 12) + '.zip',
      );
  }
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b || (!b.id && !b.dataset.action) || b.dataset.action === 'save') return;
  task(() => handle(b.dataset.action || b.id));
});
$('search').onkeydown = (e) => {
  if (e.key === 'Enter') task(() => handle('find'));
};
document.querySelector('aside').oninput = (e) => {
  if (e.target.id === 'op') $('metric').disabled = $('op').value === 'count';
  if (e.target.id === 'filter') filters();
  if (e.target.id === 'test') filters($('test').value);
  clearResult();
};
task(async () => {
  const latest = (await api('catalog')).runs[0];
  if (latest) return restore(latest.digest);
  sources = await Promise.all([1, 2].map((id) => api('version', { id, rev: 1 })));
  join = { foreign: 'date', lookup: 'date', fold: false, unmatched: 'keep' };
  choices = [];
  relation = await api('join', { spec: spec() });
  controls({
    op: 'sum',
    metric: 'rides',
    group: 'lookup.weekday',
    filters: [['lookup.year', '=', '2012']],
  });
  await runQuery();
});
