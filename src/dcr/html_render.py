"""Shared HTML rendering for the conversations overview.

Used by both:
- ``dcr html`` (static generation, ``cmd_html`` in ``cli.py``)
- ``dcr serve`` (interactive HTTP server, ``serve.py``)

The public entry points are :func:`render_overview_html` (fragment: table +
sort script, optional server-pagination/refresh/filter JS) and
:func:`render_overview_page` (full HTML document wrapping the fragment).

Factorisation rationale (ADR-0010): the static and interactive views share
the same table structure and column layout. Centralising the render here
avoids drift between the two consumers and prevents the circular import
``cli.py`` ↔ ``serve.py`` (``serve.py`` imports this module directly, never
``cli.py``).
"""

from __future__ import annotations

import datetime
import html as html_mod
import json
from typing import Any, Sequence

from dcr.parser import (
    VARIANT_CHECKPOINT,
    VARIANT_COMMAND_RESULT,
    VARIANT_PLANNER_RESPONSE,
    VARIANT_RUN_COMMAND,
    VARIANT_USER_INPUT,
)

# Home prefix shortened for display (matches ``cmd_html`` historical behaviour).
_HOME_PREFIX = "/home/julien/Sources/"
_HOME_REPLACEMENT = "~/Sources/"

_PAGE_STYLE = """
  :root {
    --bg: #f8f9fa; --surface: #ffffff; --surface-2: #f1f3f5; --surface-3: #e9ecef;
    --hover: #f8f9fa; --text: #222222; --text-dim: #444444;
    --muted: #666666; --muted-2: #888888;
    --border: #eeeeee; --border-strong: #cccccc;
    --link: #06c; --ok: #2a7a2a; --err: #cc3333; --warn: #aa6600;
    --error-bg: #fff3f3; --error-border: #f5c2c2; --error-text: #aa3333;
    --shadow: 0 1px 3px rgba(0,0,0,0.1);
    color-scheme: light;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0d1117; --surface: #161b22; --surface-2: #21262d; --surface-3: #30363d;
      --hover: #1c2128; --text: #e6edf3; --text-dim: #c9d1d9;
      --muted: #8b949e; --muted-2: #6e7681;
      --border: #30363d; --border-strong: #484f58;
      --link: #58a6ff; --ok: #3fb950; --err: #f85149; --warn: #d29922;
      --error-bg: rgba(248,81,73,0.12); --error-border: #5c2b2e; --error-text: #ffa198;
      --shadow: 0 1px 3px rgba(0,0,0,0.4);
      color-scheme: dark;
    }
  }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 2rem; background: var(--bg); color: var(--text); }
  h1 { font-size: 1.5rem; margin-bottom: 0.5rem; }
  .meta { color: var(--muted); font-size: 0.85rem; margin-bottom: 1.5rem; }
  table { border-collapse: collapse; width: 100%; background: var(--surface); box-shadow: var(--shadow); }
  th, td { padding: 0.5rem 0.75rem; text-align: left; border-bottom: 1px solid var(--border); font-size: 0.85rem; }
  th { background: var(--surface-2); font-weight: 600; position: sticky; top: 0; cursor: pointer; }
  th:hover { background: var(--surface-3); }
  tr:hover { background: var(--hover); }
  td.title { font-weight: 500; max-width: 300px; white-space: normal; overflow-wrap: break-word; }
  td.num { text-align: right; font-variant-numeric: tabular-nums; color: var(--muted); }
  code { font-size: 0.8rem; color: var(--muted-2); }
  .summary { display: flex; gap: 2rem; margin-bottom: 1.5rem; }
  .stat { background: var(--surface); padding: 0.75rem 1.25rem; border-radius: 8px; box-shadow: var(--shadow); }
  .stat .val { font-size: 1.5rem; font-weight: 700; }
  .stat .label { font-size: 0.75rem; color: var(--muted); text-transform: uppercase; }
  .toolbar { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; }
  #refresh-btn { padding: 0.4rem 1rem; font-size: 0.85rem; border: 1px solid var(--border-strong); border-radius: 6px; background: var(--surface); color: var(--text); cursor: pointer; }
  #refresh-btn:hover:not(:disabled) { background: var(--surface-2); }
  #refresh-btn:disabled { opacity: 0.6; cursor: wait; }
  #refresh-status { font-size: 0.85rem; color: var(--muted); }
  #error-banner { background: var(--error-bg); border: 1px solid var(--error-border); color: var(--error-text); padding: 0.5rem 0.75rem; border-radius: 6px; margin-bottom: 1rem; display: none; font-size: 0.85rem; }
  tr[data-id] { cursor: pointer; }
  #drawer-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.3); display: none; z-index: 40; }
  #drawer-overlay.open { display: block; }
  #drawer { position: fixed; top: 0; right: 0; height: 100vh; width: 480px; max-width: 90vw; background: var(--surface); box-shadow: -2px 0 8px rgba(0,0,0,0.15); transform: translateX(100%); transition: transform 0.2s ease; z-index: 50; overflow-y: auto; padding: 1.25rem 1.5rem; box-sizing: border-box; }
  #drawer.open { transform: translateX(0); }
  #drawer-close { position: absolute; top: 0.75rem; right: 1rem; font-size: 1.5rem; line-height: 1; background: none; border: none; cursor: pointer; color: var(--muted); }
  #drawer-close:hover { color: var(--text); }
  #drawer h2 { font-size: 1.15rem; margin: 0 0 0.5rem; padding-right: 1.5rem; }
  #drawer .drawer-meta { color: var(--muted); font-size: 0.8rem; margin-bottom: 1rem; }
  #drawer .drawer-section { margin-bottom: 1.25rem; }
  #drawer .drawer-section h3 { font-size: 0.8rem; text-transform: uppercase; color: var(--muted); margin: 0 0 0.4rem; letter-spacing: 0.03em; }
  #drawer .drawer-section p, #drawer .drawer-section li { font-size: 0.85rem; line-height: 1.5; margin: 0; word-break: break-word; white-space: pre-wrap; }
  #drawer .drawer-section ul { margin: 0; padding-left: 1.2rem; }
  #drawer .drawer-empty { color: var(--muted-2); font-style: italic; font-size: 0.85rem; }
  #drawer .drawer-loading { color: var(--muted); font-size: 0.85rem; }
  #drawer .drawer-error { color: var(--error-text); font-size: 0.85rem; }
  #drawer .kv { display: grid; grid-template-columns: 7rem 1fr; gap: 0.25rem 0.5rem; font-size: 0.85rem; }
  #drawer .kv dt { color: var(--muted); }
  #drawer .kv dd { margin: 0; word-break: break-word; }
  .filters { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 1rem; font-size: 0.85rem; color: var(--text-dim); }
  .filters select { padding: 0.25rem 0.4rem; border: 1px solid var(--border-strong); border-radius: 5px; background: var(--surface); color: var(--text); max-width: 22rem; }
  .pagination { display: flex; align-items: center; gap: 0.75rem; margin: 0.75rem 0; font-size: 0.85rem; color: var(--text-dim); }
  .pagination button { padding: 0.3rem 0.7rem; border: 1px solid var(--border-strong); border-radius: 5px; background: var(--surface); color: var(--text); cursor: pointer; }
  .pagination button:disabled { opacity: 0.45; cursor: default; }
  .sort-note { font-size: 0.78rem; color: var(--muted-2); margin: -0.35rem 0 0.45rem; }
  tr.hidden-by-filter { display: none; }
  td.status-en-cours, td.status-actif { color: var(--ok); font-weight: 600; }
  td.status-interrompu { color: var(--err); font-weight: 600; }
"""

# Conversation thread page styles (``/conversation/<id>``, serve mode only).
_CONV_STYLE = """
  :root {
    --bg: #f8f9fa; --surface: #ffffff; --surface-2: #f1f3f5; --surface-3: #e9ecef;
    --text: #222222; --text-dim: #444444; --muted: #666666; --muted-2: #888888;
    --border: #eeeeee; --border-strong: #d5dbe3;
    --link: #06c; --ok: #2a7a2a; --err: #cc3333; --warn: #aa6600;
    --user-bg: #edf6ff; --user-border: #cfe7ff;
    --question-bg: #f5f9ff; --question-border: #8ab6ff;
    --code-bg: #f6f8fa; --branch: #cc99aa;
    --shadow: 0 1px 2px rgba(0,0,0,0.04);
    color-scheme: light;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0d1117; --surface: #161b22; --surface-2: #21262d; --surface-3: #30363d;
      --text: #e6edf3; --text-dim: #c9d1d9; --muted: #8b949e; --muted-2: #6e7681;
      --border: #30363d; --border-strong: #3a4250;
      --link: #58a6ff; --ok: #3fb950; --err: #f85149; --warn: #d29922;
      --user-bg: #152238; --user-border: #2b4a6b;
      --question-bg: #101d2b; --question-border: #2b4a6b;
      --code-bg: #0d1117; --branch: #d2a0c0;
      --shadow: 0 1px 2px rgba(0,0,0,0.3);
      color-scheme: dark;
    }
  }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 0; background: var(--bg); color: var(--text); }
  .conv-header { background: var(--surface); border-bottom: 1px solid var(--border); padding: 0.8rem 2rem 0.7rem; position: sticky; top: 0; z-index: 10; }
  .conv-topline { display: flex; align-items: baseline; gap: 1rem; }
  .conv-header h1 { font-size: 1.15rem; margin: 0; flex: 1; min-width: 12rem; }
  .conv-actions { font-size: 0.82rem; white-space: nowrap; }
  .conv-actions a, .conv-header a.back { color: var(--link); text-decoration: none; }
  .conv-header a.back { font-size: 0.85rem; }
  .conv-meta { margin-top: 0.35rem; font-size: 0.8rem; }
  .conv-meta summary { cursor: pointer; color: var(--muted); display: inline-flex; align-items: center; gap: 0.3rem; list-style: none; }
  .conv-meta summary::-webkit-details-marker { display: none; }
  .conv-meta summary::before { content: '▸'; color: var(--muted-2); }
  .conv-meta[open] summary::before { content: '▾'; }
  .conv-header .meta { color: var(--muted); font-size: 0.8rem; display: flex; gap: 1.25rem; flex-wrap: wrap; margin-top: 0.45rem; }
  .conv-header .meta b { color: var(--text-dim); font-weight: 600; }
  .thread { max-width: 60rem; margin: 1.25rem auto; padding: 0 1rem 4rem; }
  .msg { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 0.9rem 1.1rem; margin-bottom: 0.85rem; box-shadow: var(--shadow); }
  .msg .head { display: flex; gap: 0.75rem; align-items: baseline; font-size: 0.75rem; color: var(--muted-2); margin-bottom: 0.45rem; }
  .msg .role { font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }
  .msg.role-user { background: var(--user-bg); border-color: var(--user-border); margin-left: 4rem; }
  .msg.role-assistant { background: var(--surface); border-color: var(--border-strong); margin-right: 4rem; }
  .msg.role-user .role { color: var(--link); }
  .msg.role-assistant .role { color: var(--ok); }
  .msg.branch, .aux-item.branch { border-left: 3px solid var(--branch); }
  .msg .body { font-size: 0.94rem; line-height: 1.6; white-space: pre-wrap; word-break: break-word; }
  .user-question { border-left: 3px solid var(--question-border); background: var(--question-bg); border-radius: 6px; padding: 0.55rem 0.75rem; margin-top: 0.45rem; }
  .user-question .qheader { font-size: 0.72rem; color: var(--muted); font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }
  .user-question .qtext { font-size: 0.9rem; line-height: 1.45; margin-top: 0.2rem; white-space: pre-wrap; }
  .user-question ul { margin: 0.3rem 0 0; padding-left: 1.1rem; font-size: 0.82rem; color: var(--text-dim); }
  .step-extra { margin-top: 0.65rem; font-size: 0.8rem; border: 1px solid var(--border); border-radius: 7px; background: var(--surface-2); }
  .step-extra summary { cursor: pointer; color: var(--muted); padding: 0.45rem 0.65rem; }
  .step-extra pre, .step-extra .toolcall { background: var(--code-bg); border-radius: 6px; padding: 0.5rem 0.75rem; overflow-x: auto; font-size: 0.78rem; margin: 0 0.65rem 0.65rem; white-space: pre-wrap; word-break: break-word; }
  .toolcall .tname { font-weight: 600; color: var(--text-dim); }
  .toolcall .targs { color: var(--muted-2); margin: 0.35rem 0 0; }
  .aux-group { margin: 0.5rem 0 0.9rem; border: 1px dashed var(--border-strong); border-radius: 9px; background: var(--surface-2); }
  .aux-group > summary { cursor: pointer; padding: 0.55rem 0.85rem; color: var(--muted); font-size: 0.8rem; display: flex; gap: 0.6rem; align-items: center; list-style: none; }
  .aux-group > summary::-webkit-details-marker { display: none; }
  .aux-group > summary::before { content: '▸'; color: var(--muted-2); }
  .aux-group[open] > summary::before { content: '▾'; }
  .aux-group[open] > summary { border-bottom: 1px solid var(--border); }
  .aux-count { font-weight: 650; }
  .aux-hint { color: var(--muted-2); }
  .aux-items { padding: 0.35rem 0.85rem 0.65rem; }
  .aux-item { border-top: 1px solid var(--border); padding: 0.55rem 0 0.65rem; }
  .aux-item:first-child { border-top: none; padding-top: 0.2rem; }
  .aux-item .head { display: flex; gap: 0.65rem; align-items: baseline; font-size: 0.72rem; color: var(--muted-2); margin-bottom: 0.3rem; }
  .aux-item .role { font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }
  .aux-item.role-system .role { color: var(--warn); }
  .aux-item.role-tool .role { color: var(--muted-2); }
  .aux-item .body { font-size: 0.8rem; line-height: 1.5; white-space: pre-wrap; word-break: break-word; color: var(--text-dim); }
  .aux-item .step-extra { background: var(--surface); }
  @media (max-width: 720px) {
    .conv-header { padding: 0.8rem 1rem 0.7rem; }
    .conv-topline { flex-wrap: wrap; gap: 0.35rem 0.75rem; }
    .msg.role-user, .msg.role-assistant { margin-left: 0; margin-right: 0; }
  }
"""

# Sort script shared by both modes (clickable column headers).
_SORT_SCRIPT = """
  document.querySelectorAll('th[data-sortable="1"]').forEach((th, i) => {
    th.onclick = () => {
      const table = th.closest('table');
      const tbody = table.querySelector('tbody');
      const rows = Array.from(tbody.querySelectorAll('tr'));
      const col = Array.from(th.parentNode.children).indexOf(th);
      const dir = th.dataset.dir === 'asc' ? -1 : 1;
      th.dataset.dir = dir === 1 ? 'asc' : 'desc';
      rows.sort((a, b) => {
        if (!a.children[col] || !b.children[col]) return 0;
        const ca = a.children[col].getAttribute('data-sort');
        const cb = b.children[col].getAttribute('data-sort');
        if (ca !== null && cb !== null) {
          return (parseFloat(ca) - parseFloat(cb)) * dir;
        }
        const va = a.children[col].textContent.trim();
        const vb = b.children[col].textContent.trim();
        const na = parseFloat(va), nb = parseFloat(vb);
        if (!isNaN(na) && !isNaN(nb)) return (na - nb) * dir;
        return va.localeCompare(vb) * dir;
      });
      rows.forEach(r => tbody.appendChild(r));
    };
  });
"""

# Server-pagination/filter/refresh script, only embedded when
# ``with_refresh_button=True``. The initial state is injected by
# render_overview_html(). Navigation never syncs; only Refresh passes sync=1.
_REFRESH_SCRIPT = r"""
  const state = __INITIAL_STATE__;
  let loadSeq = 0;
  function _fmtTs(ts) {
    if (!ts) return '—';
    const d = new Date(ts * 1000);
    const pad = n => String(n).padStart(2, '0');
    return d.getFullYear() + '-' + pad(d.getMonth()+1) + '-' + pad(d.getDate())
         + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function _esc(s) {
    if (s === null || s === undefined) return '';
    return String(s).replace(/[&<>"']/g, c => ({
      '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
    })[c]);
  }
  function _shortenHome(p) {
    if (!p) return '—';
    return p.startsWith('/home/julien/Sources/') ? '~/' + p.slice('/home/julien/Sources/'.length) : p;
  }
  function _workspaceList(c) {
    let dirs = c.workspace_dirs;
    if (typeof dirs === 'string' && dirs) {
      try { dirs = JSON.parse(dirs); } catch (e) { dirs = []; }
    }
    const project = c.project_path;
    if (Array.isArray(dirs) && dirs.length) {
      const clean = dirs.filter(d => d);
      return project && !clean.includes(project) ? [project].concat(clean) : clean;
    }
    return project ? [project] : [];
  }
  function _sessionKind(c) {
    return c.source_type === 'cascade' ? 'cascade' : (c.session_kind || '');
  }
  function _buildRow(c) {
    const createdTs = c.created_at || 0;
    const updatedTs = c.updated_at || 0;
    const kind = _sessionKind(c);
    const origin = c.session_origin || '';
    const status = c.run_status || '';
    const workspaces = _esc(JSON.stringify(_workspaceList(c)));
    const statusCls = status === 'en-cours' || status === 'actif' ? 'status-en-cours'
      : status === 'interrompu' ? 'status-interrompu' : '';
    return '<tr data-id="' + c.id + '" data-kind="' + _esc(kind) + '" data-source-type="' + _esc(c.source_type || '') + '" data-origin="' + _esc(origin) + '" data-workspaces="' + workspaces + '">'
      + '<td>' + c.id + '</td>'
      + '<td class="title">' + _esc(c.title || '—') + '</td>'
      + '<td>' + _esc(_shortenHome(c.project_path)) + '</td>'
      + '<td>' + _esc(c.git_branch || '—') + '</td>'
      + '<td>' + _esc(c.model || '—') + '</td>'
      + '<td>' + _esc(kind || '—') + '</td>'
      + '<td>' + _esc(origin || '—') + '</td>'
      + '<td class="' + statusCls + '">' + _esc(status || '—') + '</td>'
      + '<td data-sort="' + createdTs + '">' + _fmtTs(c.created_at) + '</td>'
      + '<td data-sort="' + updatedTs + '">' + _fmtTs(c.updated_at) + '</td>'
      + '<td class="num">' + c.step_count + '</td>'
      + '<td class="num">' + c.round_count + '</td>'
      + '<td class="num">' + c.checkpoint_count + '</td>'
      + '<td><code>' + _esc(c.cascade_id) + '</code></td>'
      + '</tr>';
  }
  function _resetSortState() {
    document.querySelectorAll('th').forEach(th => { delete th.dataset.dir; });
  }
  function _paramsForState() {
    const params = new URLSearchParams();
    params.set('page', String(state.page));
    if (state.filters.project) params.set('project', state.filters.project);
    if (state.filters.kind) params.set('kind', state.filters.kind);
    if (state.filters.origin) params.set('origin', state.filters.origin);
    return params;
  }
  function _apiUrl(sync) {
    const params = _paramsForState();
    params.set('limit', String(state.limit));
    if (sync) params.set('sync', '1');
    return '/api/conversations?' + params.toString();
  }
  function _rootUrl() {
    const params = _paramsForState();
    if (state.limit !== 100) params.set('limit', String(state.limit));
    const qs = params.toString();
    return qs ? '/?' + qs : '/';
  }
  function _pushUrl() {
    history.pushState(null, '', _rootUrl());
  }
  function _setSelectOptions(sel, values, allLabel, current, displayFn) {
    const clean = Array.isArray(values) ? values.slice() : [];
    if (current && !clean.includes(current)) clean.unshift(current);
    sel.innerHTML = '<option value="">' + _esc(allLabel) + '</option>'
      + clean.map(v => '<option value="' + _esc(v) + '"' + (v === current ? ' selected' : '') + '>'
        + _esc(displayFn ? displayFn(v) : v) + '</option>').join('');
    sel.value = current || '';
  }
  function _renderOptions(options) {
    const typeSel = document.getElementById('filter-type');
    const projectSel = document.getElementById('filter-project');
    const originSel = document.getElementById('filter-origin');
    _setSelectOptions(typeSel, options.kind || [], 'Tous', state.filters.kind, null);
    _setSelectOptions(projectSel, options.project || [], 'Tous les projets', state.filters.project, _shortenHome);
    _setSelectOptions(originSel, options.origin || [], 'Toutes les origines', state.filters.origin, null);
  }
  function _renderPagination() {
    const pages = Math.max(1, Math.ceil((state.total || 0) / state.limit));
    document.getElementById('page-info').textContent =
      'Page ' + state.page + ' / ' + pages + ' — ' + state.total + ' conversation' + (state.total > 1 ? 's' : '');
    document.getElementById('page-prev').disabled = state.page <= 1;
    document.getElementById('page-next').disabled = state.page >= pages;
  }
  function _renderRows(rows) {
    const tbody = document.querySelector('table tbody');
    tbody.innerHTML = rows.map(_buildRow).join('');
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="14" style="text-align:center;color:var(--muted-2);padding:1.5rem">Aucune conversation pour ces filtres.</td></tr>';
    }
    _resetSortState();
  }
  function _renderMeta(data) {
    const meta = document.querySelector('.meta');
    if (meta) {
      meta.textContent = 'Generated ' + (data.generated_at || '') + ' — ' + state.total + ' conversation' + (state.total > 1 ? 's' : '') + ' dans l’archive filtrée';
    }
  }
  function _applyData(data) {
    state.total = data.total;
    state.limit = data.limit;
    state.offset = data.offset;
    state.page = data.page;
    _renderRows(data.rows || []);
    _renderOptions(data.options || {});
    _renderPagination();
    _renderMeta(data);
  }
  async function _load(sync) {
    const seq = ++loadSeq;
    const status = document.getElementById('refresh-status');
    const banner = document.getElementById('error-banner');
    if (sync) status.textContent = 'Syncing...';
    banner.style.display = 'none';
    try {
      const resp = await fetch(_apiUrl(sync), { headers: { 'Accept': 'application/json' } });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      const data = await resp.json();
      if (seq !== loadSeq) return;
      _applyData(data);
      if (sync) {
        const s = data.sync_info || {};
        status.textContent = 'Refreshed — new: ' + (s.new || 0) + ', updated: ' + (s.updated || 0) + ', archived: ' + (s.archived || 0);
      } else {
        status.textContent = '';
      }
    } catch (err) {
      if (seq !== loadSeq) return;
      banner.textContent = (sync ? 'Refresh' : 'Chargement') + ' failed: ' + (err.message || err);
      banner.style.display = 'block';
      status.textContent = (sync ? 'Refresh failed' : 'Chargement impossible');
    }
  }
  function _navigate(mutate) {
    mutate();
    _pushUrl();
    _load(false);
  }
  ['filter-type', 'filter-project', 'filter-origin'].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener('change', () => {
      const key = id === 'filter-type' ? 'kind' : (id === 'filter-project' ? 'project' : 'origin');
      _navigate(() => {
        state.filters[key] = el.value;
        state.page = 1;
      });
    });
  });
  document.getElementById('page-prev').addEventListener('click', () => {
    if (state.page > 1) _navigate(() => { state.page -= 1; });
  });
  document.getElementById('page-next').addEventListener('click', () => {
    const pages = Math.max(1, Math.ceil((state.total || 0) / state.limit));
    if (state.page < pages) _navigate(() => { state.page += 1; });
  });
  window.addEventListener('popstate', () => {
    const params = new URLSearchParams(window.location.search);
    state.page = Math.max(1, parseInt(params.get('page') || '1', 10) || 1);
    state.filters.project = params.get('project') || '';
    state.filters.kind = params.get('kind') || '';
    state.filters.origin = params.get('origin') || '';
    _load(false);
  });
  const btn = document.getElementById('refresh-btn');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    try { await _load(true); }
    finally { btn.disabled = false; }
  });
"""

# Side drawer script (phase 2). Bound to ``<tr data-id="...">`` clicks.
# Fetches ``/api/conversation/<id>/summary`` and renders the summary in a
# right-side drawer. Échap or overlay click closes the drawer. Clicking
# another row replaces the content (no close/reopen — clarify Q3).
_DRAWER_SCRIPT = """
  (function () {
    const overlay = document.getElementById('drawer-overlay');
    const drawer = document.getElementById('drawer');
    const closeBtn = document.getElementById('drawer-close');
    const content = document.getElementById('drawer-content');

    function openDrawer() {
      overlay.classList.add('open');
      drawer.classList.add('open');
    }
    function closeDrawer() {
      overlay.classList.remove('open');
      drawer.classList.remove('open');
    }
    function setLoading(msg) {
      content.innerHTML = '<p class="drawer-loading">' + _esc(msg) + '</p>';
    }
    function setError(msg) {
      content.innerHTML = '<p class="drawer-error">' + _esc(msg) + '</p>';
    }
    function fmtTs(ts) {
      if (!ts) return '—';
      const d = new Date(ts * 1000);
      const pad = n => String(n).padStart(2, '0');
      return d.getFullYear() + '-' + pad(d.getMonth()+1) + '-' + pad(d.getDate())
           + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
    }
    function shortenHome(p) {
      if (!p) return '—';
      return p.startsWith('/home/julien/Sources/') ? '~/' + p.slice('/home/julien/Sources/'.length) : p;
    }
    function renderSummary(data) {
      const c = data.conversation || {};
      const cp = data.last_checkpoint;
      const parts = [];
      parts.push('<h2>' + _esc(c.title || '—') + '</h2>');
      parts.push('<div class="drawer-meta">Conversation #' + (c.id != null ? c.id : '—')
        + ' — <a href="/conversation/' + c.id + '" target="_blank" style="color:var(--link)">voir la conversation ↗</a></div>');
      parts.push('<div class="drawer-section"><dl class="kv">'
        + '<dt>Project</dt><dd>' + _esc(shortenHome(c.project_path)) + '</dd>'
        + '<dt>Branch</dt><dd>' + _esc(c.git_branch || '—') + '</dd>'
        + '<dt>Model</dt><dd>' + _esc(c.model || '—') + '</dd>'
        + '<dt>Source</dt><dd>' + _esc(c.source_type || '—') + '</dd>'
        + '<dt>Created</dt><dd>' + fmtTs(c.created_at) + '</dd>'
        + '<dt>Updated</dt><dd>' + fmtTs(c.updated_at) + '</dd>'
        + '<dt>Steps</dt><dd>' + (c.step_count != null ? c.step_count : '—') + '</dd>'
        + '<dt>Rounds</dt><dd>' + (c.round_count != null ? c.round_count : '—') + '</dd>'
        + '<dt>Checkpoints</dt><dd>' + (c.checkpoint_count != null ? c.checkpoint_count : '—') + '</dd>'
        + '<dt>Cascade</dt><dd><code>' + _esc(c.cascade_id || '—') + '</code></dd>'
        + '</dl></div>');
      if (cp) {
        parts.push('<div class="drawer-section"><h3>Dernier checkpoint</h3>');
        if (cp.user_intent) parts.push('<p><strong>User intent</strong></p><p>' + _esc(cp.user_intent) + '</p>');
        if (cp.session_summary) parts.push('<p><strong>Session summary</strong></p><p>' + _esc(cp.session_summary) + '</p>');
        if (cp.code_change_summary) parts.push('<p><strong>Code changes</strong></p><p>' + _esc(cp.code_change_summary) + '</p>');
        if (cp.memory_summary) parts.push('<p><strong>Memory</strong></p><p>' + _esc(cp.memory_summary) + '</p>');
        const files = Array.isArray(cp.edited_files) ? cp.edited_files : [];
        if (files.length) {
          parts.push('<p><strong>Edited files</strong></p><ul>'
            + files.map(f => '<li><code>' + _esc(f) + '</code></li>').join('')
            + '</ul>');
        }
        parts.push('</div>');
      } else {
        parts.push('<div class="drawer-section"><h3>Dernier checkpoint</h3>'
          + '<p class="drawer-empty">Aucun checkpoint enregistré</p></div>');
      }
      content.innerHTML = parts.join('');
    }

    async function loadSummary(id) {
      openDrawer();
      setLoading('Chargement du résumé…');
      try {
        const resp = await fetch('/api/conversation/' + id + '/summary', { headers: { 'Accept': 'application/json' } });
        if (resp.status === 404) {
          setError('Conversation ' + id + ' introuvable.');
          return;
        }
        if (!resp.ok) {
          setError('Erreur HTTP ' + resp.status);
          return;
        }
        const data = await resp.json();
        renderSummary(data);
      } catch (err) {
        setError('Échec du chargement : ' + (err.message || err));
      }
    }

    // Click on a row → load its summary. Rebind after each refresh by
    // using event delegation on <tbody> (rows are rebuilt by the refresh
    // script, so per-row listeners would leak).
    document.querySelector('table tbody').addEventListener('click', (ev) => {
      const tr = ev.target.closest('tr[data-id]');
      if (!tr) return;
      loadSummary(tr.getAttribute('data-id'));
    });

    closeBtn.addEventListener('click', closeDrawer);
    overlay.addEventListener('click', closeDrawer);
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') closeDrawer();
    });
  })();
"""


def _fmt_ts(ts: float | None) -> str:
    """Format a Unix timestamp as YYYY-MM-DD HH:MM."""
    if ts is None:
        return "—"
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def _workspace_dirs(c: dict[str, Any]) -> list[str]:
    """Return directories usable for project filtering/display.

    ``project_path`` remains included for backward compatibility with the
    historical project filter; stored ``workspace_dirs`` extend it. When no
    explicit workspace list exists, ``project_path`` is the fallback.
    """
    dirs = c.get("workspace_dirs")
    if isinstance(dirs, str) and dirs:
        try:
            dirs = json.loads(dirs)
        except json.JSONDecodeError:
            dirs = []
    project = c.get("project_path")
    if isinstance(dirs, list) and dirs:
        clean = [d for d in dirs if isinstance(d, str) and d]
        if project and project not in clean:
            return [project, *clean]
        return clean
    return [project] if project else []


def _session_kind(c: dict[str, Any]) -> str:
    """Return the filterable type of a conversation (cascade/desktop/cli/acp)."""
    if c.get("source_type") == "cascade":
        return "cascade"
    return c.get("session_kind") or ""


def _row_html(c: dict[str, Any]) -> str:
    """Render a single conversation row as an HTML ``<tr>`` string."""
    created = _fmt_ts(c.get("created_at"))
    updated = _fmt_ts(c.get("updated_at"))
    project_raw = c.get("project_path")
    project = html_mod.escape(
        project_raw.replace(_HOME_PREFIX, _HOME_REPLACEMENT) if project_raw else "—"
    )
    branch = html_mod.escape(c.get("git_branch") or "—")
    model = html_mod.escape(c.get("model") or "—")
    title = html_mod.escape(c.get("title") or "—")
    created_ts = c.get("created_at") or 0
    updated_ts = c.get("updated_at") or 0
    kind = _session_kind(c)
    origin = c.get("session_origin") or ""
    status = c.get("run_status") or ""
    status_cls = (
        "status-en-cours" if status in ("en-cours", "actif")
        else "status-interrompu" if status == "interrompu"
        else ""
    )
    workspaces = html_mod.escape(json.dumps(_workspace_dirs(c), ensure_ascii=False), quote=True)
    return (
        f"<tr data-id=\"{c['id']}\" data-kind=\"{html_mod.escape(kind)}\" "
        f"data-source-type=\"{html_mod.escape(c.get('source_type') or '')}\" "
        f"data-origin=\"{html_mod.escape(origin)}\" data-workspaces=\"{workspaces}\">\n"
        f"      <td>{c['id']}</td>\n"
        f"      <td class=\"title\">{title}</td>\n"
        f"      <td>{project}</td>\n"
        f"      <td>{branch}</td>\n"
        f"      <td>{model}</td>\n"
        f"      <td>{html_mod.escape(kind or '—')}</td>\n"
        f"      <td>{html_mod.escape(origin or '—')}</td>\n"
        f"      <td class=\"{status_cls}\">{html_mod.escape(status or '—')}</td>\n"
        f"      <td data-sort=\"{created_ts}\">{created}</td>\n"
        f"      <td data-sort=\"{updated_ts}\">{updated}</td>\n"
        f"      <td class=\"num\">{c.get('step_count', 0)}</td>\n"
        f"      <td class=\"num\">{c.get('round_count', 0)}</td>\n"
        f"      <td class=\"num\">{c.get('checkpoint_count', 0)}</td>\n"
        f"      <td><code>{html_mod.escape(c.get('cascade_id') or '')}</code></td>\n"
        f"    </tr>"
    )


def _json_for_script(value: Any) -> str:
    """Serialize JSON safely for embedding inside a ``<script>`` element."""
    return json.dumps(value, ensure_ascii=False).replace("</", "<\\/")


def _selected_options(
    values: Sequence[str], selected: str | None, *, shorten: bool = False
) -> str:
    """Render ``<option>`` tags, preserving a manually supplied selected value."""
    clean = list(values)
    if selected and selected not in clean:
        clean.insert(0, selected)
    parts = []
    for value in clean:
        display = value.replace(_HOME_PREFIX, _HOME_REPLACEMENT) if shorten else value
        selected_attr = " selected" if value == selected else ""
        parts.append(
            f'<option value="{html_mod.escape(value, quote=True)}"{selected_attr}>'
            f'{html_mod.escape(display)}</option>'
        )
    return "".join(parts)


def _kind_sort_key(kind: str) -> tuple[int, str]:
    """Order known session kinds predictably, then unknown values alphabetically."""
    known = {"cascade": 0, "desktop": 1, "cli": 2, "acp": 3}
    return (known.get(kind, 10), kind)


def _filter_bar_html(
    options: dict[str, list[str]] | None,
    filters: dict[str, str | None] | None,
) -> str:
    """Render the serve-mode contextual filter bar (type/project/origin)."""
    options = options or {}
    filters = filters or {}
    kinds = sorted(options.get("kind", []), key=_kind_sort_key)
    projects = options.get("project", [])
    origins = options.get("origin", [])
    return (
        '<div class="filters">\n'
        '  <label>Type <select id="filter-type">'
        '<option value="">Tous</option>'
        + _selected_options(kinds, filters.get("kind")) +
        '</select></label>\n'
        '  <label>Projet <select id="filter-project"><option value="">Tous les projets</option>'
        + _selected_options(projects, filters.get("project"), shorten=True) +
        '</select></label>\n'
        '  <label>Origin <select id="filter-origin"><option value="">Toutes les origines</option>'
        + _selected_options(origins, filters.get("origin")) +
        '</select></label>\n'
        '</div>\n'
    )


def _pagination_html(page: int, total: int, limit: int) -> str:
    """Render simple server-side pagination controls."""
    pages = max(1, (total + limit - 1) // limit)
    plural = "s" if total > 1 else ""
    return (
        '<div class="pagination">\n'
        f'  <button id="page-prev" type="button"{" disabled" if page <= 1 else ""}>← Précédent</button>\n'
        f'  <span id="page-info">Page {page} / {pages} — {total} conversation{plural}</span>\n'
        f'  <button id="page-next" type="button"{" disabled" if page >= pages else ""}>Suivant →</button>\n'
        '</div>\n'
    )


def render_overview_html(
    convs: Sequence[dict[str, Any]],
    *,
    with_refresh_button: bool = False,
    total: int | None = None,
    limit: int = 100,
    offset: int = 0,
    page: int = 1,
    filters: dict[str, str | None] | None = None,
    options: dict[str, list[str]] | None = None,
) -> str:
    """Render the overview fragment (table + pagination + scripts).

    Args:
        convs: Rows of the current page (or the full list for legacy static
            ``dcr html`` output).
        with_refresh_button: If True, include the serve-mode controls and the
            JS fetch logic. If False (legacy ``dcr html``), only the local sort
            script is embedded.
        total: Filtered archive total. Defaults to ``len(convs)`` for static
            rendering.
        limit: Page size used by the server.
        offset: Zero-based offset of the current page.
        page: One-based current page number reflected in the URL.
        filters: Active ``project``/``kind``/``origin`` filters.
        options: Contextual filter options computed server-side.

    Returns:
        An HTML fragment containing the conversations table and controls.
    """
    total = len(convs) if total is None else total
    filters = filters or {"project": None, "kind": None, "origin": None}
    options = options or {"project": [], "kind": [], "origin": []}
    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows_html = "\n".join(_row_html(c) for c in convs)
    if not rows_html:
        rows_html = (
            '<tr><td colspan="14" style="text-align:center;color:var(--muted-2);padding:1.5rem">'
            'Aucune conversation pour ces filtres.</td></tr>'
        )

    toolbar = ""
    filter_bar = ""
    pagination = ""
    sort_note = ""
    if with_refresh_button:
        toolbar = (
            '<div class="toolbar">\n'
            '    <button id="refresh-btn">Refresh</button>\n'
            '    <span id="refresh-status"></span>\n'
            '  </div>\n'
            '  <div id="error-banner"></div>\n'
        )
        filter_bar = _filter_bar_html(options, filters)
        pagination = _pagination_html(page, total, limit)
        sort_note = '<div class="sort-note">Tri par clic : cette page seulement.</div>\n'

    drawer = ""
    if with_refresh_button:
        drawer = (
            '<div id="drawer-overlay"></div>\n'
            '<aside id="drawer" aria-hidden="true">\n'
            '  <button id="drawer-close" aria-label="Fermer">×</button>\n'
            '  <div id="drawer-content"></div>\n'
            '</aside>\n'
        )

    plural = "s" if total > 1 else ""
    state = {
        "page": page,
        "limit": limit,
        "offset": offset,
        "total": total,
        "filters": {
            "project": filters.get("project") or "",
            "kind": filters.get("kind") or "",
            "origin": filters.get("origin") or "",
        },
        "options": options,
    }
    interactive_script = _REFRESH_SCRIPT.replace("__INITIAL_STATE__", _json_for_script(state))

    fragment = f"""<h1>Conversations Overview</h1>
<div class="meta">Generated {generated_at} — {total} conversation{plural} dans l’archive filtrée</div>
{toolbar}{filter_bar}{pagination}{sort_note}<table>
<thead><tr>
  <th data-sortable="1">ID</th><th data-sortable="1">Title</th><th data-sortable="1">Project</th><th data-sortable="1">Branch</th><th data-sortable="1">Model</th><th data-sortable="1">Type</th><th data-sortable="1">Origin</th><th data-sortable="1">Statut</th>
  <th data-sortable="1">Created</th><th data-sortable="1">Updated</th><th data-sortable="1">Steps</th><th data-sortable="1">Rounds</th><th data-sortable="1">CPs</th><th data-sortable="1">Cascade</th>
</tr></thead>
<tbody>
{rows_html}
</tbody>
</table>
{drawer}<script>
{_SORT_SCRIPT}
{interactive_script if with_refresh_button else ''}
{_DRAWER_SCRIPT if with_refresh_button else ''}
</script>"""
    return fragment


def render_overview_page(
    convs: Sequence[dict[str, Any]],
    *,
    with_refresh_button: bool = False,
    title: str = "DCR — Conversations Overview",
    total: int | None = None,
    limit: int = 100,
    offset: int = 0,
    page: int = 1,
    filters: dict[str, str | None] | None = None,
    options: dict[str, list[str]] | None = None,
) -> str:
    """Render a full HTML document wrapping the overview fragment."""
    fragment = render_overview_html(
        convs,
        with_refresh_button=with_refresh_button,
        total=total,
        limit=limit,
        offset=offset,
        page=page,
        filters=filters,
        options=options,
    )
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<title>{html_mod.escape(title)}</title>
<style>
{_PAGE_STYLE}
</style>
</head>
<body>
{fragment}
</body>
</html>"""


# --- Conversation thread page (``/conversation/<id>``) ---


def _fmt_hms(ts: float | None) -> str:
    """Format a Unix timestamp as HH:MM:SS."""
    if ts is None:
        return ""
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def _shorten_path(p: str | None) -> str:
    if not p:
        return "—"
    return p.replace(_HOME_PREFIX, _HOME_REPLACEMENT)


def _render_tool_calls(calls_json: str | None) -> str:
    """Render a step's ``tool_calls_json`` as compact tool-call blocks."""
    if not calls_json:
        return ""
    try:
        calls = json.loads(calls_json)
    except (json.JSONDecodeError, TypeError):
        return ""
    if not isinstance(calls, list) or not calls:
        return ""
    blocks = []
    for call in calls:
        if not isinstance(call, dict):
            continue
        name = html_mod.escape(str(call.get("name") or "?"))
        args = call.get("arguments")
        args_text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
        blocks.append(
            '<div class="toolcall"><span class="tname">' + name + '</span>'
            '<pre class="targs">' + html_mod.escape(str(args_text)) + '</pre></div>'
        )
    return "".join(blocks) if blocks else ""


_VARIANT_STEP_LABELS = {
    VARIANT_USER_INPUT: "user_input",
    VARIANT_PLANNER_RESPONSE: "planner_response",
    VARIANT_RUN_COMMAND: "run_command",
    VARIANT_CHECKPOINT: "checkpoint",
    VARIANT_COMMAND_RESULT: "command_result",
}
_QUESTION_ANSWER_PREFIX = "User answered your questions:"


def _css_token(value: Any) -> str:
    """Return a conservative CSS class token for a role/kind label."""
    return "".join(
        ch if ch.isalnum() or ch in ("-", "_") else "-"
        for ch in str(value).lower()
    ) or "step"


def _extract_ask_user_questions(tool_calls_json: str | None) -> list[dict[str, Any]]:
    """Extract visible questions from ``ask_user_question`` tool calls."""
    if not tool_calls_json:
        return []
    try:
        calls = json.loads(tool_calls_json)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(calls, list):
        return []
    questions: list[dict[str, Any]] = []
    for call in calls:
        if not isinstance(call, dict) or call.get("name") != "ask_user_question":
            continue
        args = call.get("arguments") or {}
        if not isinstance(args, dict):
            continue
        for question in args.get("questions") or []:
            if not isinstance(question, dict):
                continue
            options = [
                str(option.get("label") or "?")
                for option in (question.get("options") or [])
                if isinstance(option, dict)
            ]
            questions.append({
                "header": str(question.get("header") or ""),
                "question": str(question.get("question") or ""),
                "options": options,
            })
    return questions


def _format_question_answer(content: str) -> str:
    """Return a readable user answer from an ``ask_user_question`` result."""
    raw = content[len(_QUESTION_ANSWER_PREFIX):].strip()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw
    if not isinstance(payload, dict):
        return raw

    lines = []
    multiple = len(payload) > 1
    for question, answer in payload.items():
        if not isinstance(answer, dict):
            answer_text = str(answer)
        elif answer.get("skipped"):
            answer_text = "Réponse ignorée"
        else:
            selected = answer.get("selected") or []
            if not isinstance(selected, list):
                selected = [selected]
            parts = [str(item) for item in selected if item]
            custom = str(answer.get("custom_text") or "").strip()
            if custom:
                parts.append(custom)
            answer_text = " — ".join(parts) or "(sans réponse)"
        lines.append(f"{question}: {answer_text}" if multiple else answer_text)
    return "\n".join(lines) or raw


def _dialogue_role(
    step: dict[str, Any],
    *,
    question_call_ids: frozenset[str] = frozenset(),
) -> str | None:
    """Return ``user``/``assistant`` when a step belongs to the visible dialogue.

    Assistant turns that only invoke tools are technical context, not visible
    responses. They are therefore grouped into the auxiliary accordions unless
    they carry either visible text or a user-facing question.
    """
    role = step.get("role")
    variant = step.get("variant_field")
    content = (step.get("content_text") or "").strip()

    if role == "user" or variant == VARIANT_USER_INPUT:
        return "user"
    if role == "tool" and (
        str(step.get("tool_call_id") or "") in question_call_ids
        or content.startswith(_QUESTION_ANSWER_PREFIX)
    ):
        return "user"
    if role == "assistant" or variant == VARIANT_PLANNER_RESPONSE:
        if content or _extract_ask_user_questions(step.get("tool_calls_json")):
            return "assistant"
    return None


def _step_label(step: dict[str, Any]) -> str:
    """Return a compact human label for a non-dialogue step."""
    role = step.get("role")
    if role:
        return str(role)
    variant = step.get("variant_field")
    if variant is not None:
        return _VARIANT_STEP_LABELS.get(variant, f"variant_{variant}")
    step_type = step.get("type")
    return f"type_{step_type}" if step_type is not None else "step"


def _render_head(step: dict[str, Any], label: str) -> str:
    """Render the compact metadata line shared by dialogue and auxiliary steps."""
    parts = ['<div class="head"><span class="role">' + html_mod.escape(label) + "</span>"]
    idx = step.get("step_index")
    if idx is not None:
        parts.append(f'<span>#{idx}</span>')
    ts = _fmt_hms(step.get("timestamp"))
    if ts:
        parts.append(f'<span>{ts}</span>')
    if step.get("on_main_chain") not in (1, None):
        parts.append("<span>· branche</span>")
    parts.append("</div>")
    return "".join(parts)


def _render_user_questions(tool_calls_json: str | None) -> str:
    """Render ``ask_user_question`` payloads as visible dialogue content."""
    blocks = []
    for question in _extract_ask_user_questions(tool_calls_json):
        parts = ['<div class="user-question">']
        if question["header"]:
            parts.append(
                '<div class="qheader">' + html_mod.escape(question["header"]) + "</div>"
            )
        if question["question"]:
            parts.append(
                '<div class="qtext">' + html_mod.escape(question["question"]) + "</div>"
            )
        if question["options"]:
            parts.append(
                "<ul>"
                + "".join("<li>" + html_mod.escape(opt) + "</li>" for opt in question["options"])
                + "</ul>"
            )
        parts.append("</div>")
        blocks.append("".join(parts))
    return "".join(blocks)


def _render_content_and_extras(
    step: dict[str, Any], *, strip_answer_prefix: bool = False
) -> str:
    """Render visible text first, with thinking/tool calls in closed accordions."""
    content = step.get("content_text") or ""
    if strip_answer_prefix and content.startswith(_QUESTION_ANSWER_PREFIX):
        content = _format_question_answer(content)
    thinking = step.get("thinking") or ""
    body_parts = []
    if content:
        body_parts.append('<div class="body">' + html_mod.escape(content) + "</div>")
    questions_html = _render_user_questions(step.get("tool_calls_json"))
    if questions_html:
        body_parts.append(questions_html)
    if thinking:
        body_parts.append(
            '<details class="step-extra thinking"><summary>thinking</summary><pre>'
            + html_mod.escape(thinking) + "</pre></details>"
        )
    tool_html = _render_tool_calls(step.get("tool_calls_json"))
    if tool_html:
        body_parts.append(
            '<details class="step-extra toolcalls"><summary>tool calls</summary>'
            + tool_html + "</details>"
        )
    if not body_parts:
        body_parts.append('<div class="body" style="color:var(--muted-2)">(pas de texte visible)</div>')
    return "".join(body_parts)


def _render_step_msg(step: dict[str, Any], role: str) -> str:
    """Render one user/assistant step as a primary dialogue bubble."""
    branch_cls = "" if step.get("on_main_chain") in (1, None) else " branch"
    return (
        f'<div class="msg dialogue role-{_css_token(role)}{branch_cls}">'
        + _render_head(step, role)
        + _render_content_and_extras(
            step, strip_answer_prefix=(role == "user" and step.get("role") == "tool")
        )
        + "</div>"
    )


def _render_aux_item(step: dict[str, Any]) -> str:
    """Render one technical step inside an auxiliary accordion group."""
    label = _step_label(step)
    branch_cls = "" if step.get("on_main_chain") in (1, None) else " branch"
    return (
        f'<div class="aux-item role-{_css_token(label)}{branch_cls}">'
        + _render_head(step, label)
        + _render_content_and_extras(step)
        + "</div>"
    )


def _render_aux_group(steps: list[dict[str, Any]]) -> str:
    """Render consecutive technical steps as one closed accordion."""
    count = len(steps)
    label = "1 étape technique" if count == 1 else f"{count} étapes techniques"
    items = "".join(_render_aux_item(s) for s in steps)
    return (
        '<details class="aux-group"><summary>'
        f'<span class="aux-count">{label}</span>'
        '<span class="aux-hint">outils · système · commandes</span>'
        '</summary><div class="aux-items">'
        + items
        + "</div></details>"
    )


def _render_thread(
    steps: list[dict[str, Any]],
    *,
    question_call_ids: frozenset[str] = frozenset(),
) -> str:
    """Render steps in order, grouping consecutive non-dialogue context."""
    parts: list[str] = []
    aux_steps: list[dict[str, Any]] = []

    def flush_aux() -> None:
        if aux_steps:
            parts.append(_render_aux_group(aux_steps))
            aux_steps.clear()

    for step in steps:
        dialogue_role = _dialogue_role(step, question_call_ids=question_call_ids)
        if dialogue_role:
            flush_aux()
            parts.append(_render_step_msg(step, dialogue_role))
        else:
            aux_steps.append(step)
    flush_aux()
    return "\n".join(parts)


def _step_has_answered_question(step: dict[str, Any], tool_calls: list[dict[str, Any]]) -> bool:
    """Return True when a step's ``ask_user_question`` call already has a result."""
    step_id = step.get("id")
    if step_id is None:
        return False
    for tool_call in tool_calls:
        if tool_call.get("step_id") != step_id:
            continue
        if tool_call.get("tool_name") != "ask_user_question":
            continue
        if (tool_call.get("result_text") or "").strip():
            return True
    return False


def render_conversation_page(conv: dict[str, Any], *, full: bool = False) -> str:
    """Render a full conversation thread as a standalone HTML page.

    Args:
        conv: Conversation dict as returned by
            :meth:`dcr.indexer.Indexer.get_conversation_by_db_id` (metadata +
            ``steps`` + ``tool_calls`` + ``checkpoints`` + ``rounds``).
        full: If True, include lateral branches (``on_main_chain=0``). Default
            shows the main chain only.

    Returns:
        A complete HTML document.
    """
    steps = conv.get("steps") or []
    tool_calls = conv.get("tool_calls") or []
    if not full:
        pending_step_ids = {
            s.get("id")
            for s in steps
            if s.get("id") is not None
            and _extract_ask_user_questions(s.get("tool_calls_json"))
            and not _step_has_answered_question(s, tool_calls)
        }
        steps = [
            s for s in steps
            if s.get("on_main_chain") in (1, None) or s.get("id") in pending_step_ids
        ]

    title = html_mod.escape(conv.get("title") or "—")
    cid = conv.get("id")
    kind = _session_kind(conv) or "—"
    origin = conv.get("session_origin") or "—"
    status = conv.get("run_status") or "—"
    meta_items = [
        f'<span>#<b>{cid}</b></span>',
        f'<span>type <b>{html_mod.escape(kind)}</b></span>',
        f'<span>origin <b>{html_mod.escape(str(origin))}</b></span>',
        f'<span>statut <b>{html_mod.escape(str(status))}</b></span>',
        f'<span>projet <b>{html_mod.escape(_shorten_path(conv.get("project_path")))}</b></span>',
        f'<span>modèle <b>{html_mod.escape(conv.get("model") or "—")}</b></span>',
        f'<span>créée <b>{_fmt_ts(conv.get("created_at"))}</b></span>',
        f'<span>maj <b>{_fmt_ts(conv.get("updated_at"))}</b></span>',
        f'<span>{len(steps)} steps affichés</span>',
    ]
    full_link = (
        '<a href="/conversation/' + str(cid) + '">chaîne principale</a>'
        if full else
        '<a href="/conversation/' + str(cid) + '?full=1">arbre complet (?full=1)</a>'
    )
    question_call_ids = frozenset(
        str(tc.get("tool_call_id"))
        for tc in tool_calls
        if tc.get("tool_name") == "ask_user_question" and tc.get("tool_call_id")
    )
    msgs = _render_thread(steps, question_call_ids=question_call_ids) or (
        '<p style="color:var(--muted-2);text-align:center">Aucun step.</p>'
    )

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<title>DCR — {title}</title>
<style>
{_CONV_STYLE}
</style>
</head>
<body>
<div class="conv-header">
  <div class="conv-topline">
    <a class="back" href="/">← Overview</a>
    <h1>{title}</h1>
    <div class="conv-actions">{full_link}</div>
  </div>
  <details class="conv-meta">
    <summary>Métadonnées</summary>
    <div class="meta">{''.join(meta_items)}</div>
  </details>
</div>
<div class="thread">
{msgs}
</div>
</body>
</html>"""
