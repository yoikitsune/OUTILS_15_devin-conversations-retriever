"""Shared HTML rendering for the conversations overview.

Used by both:
- ``dcr html`` (static generation, ``cmd_html`` in ``cli.py``)
- ``dcr serve`` (interactive HTTP server, ``serve.py``)

The public entry points are :func:`render_overview_html` (fragment: stats +
table + sort script, optional refresh button + fetch JS) and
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

# Home prefix shortened for display (matches ``cmd_html`` historical behaviour).
_HOME_PREFIX = "/home/julien/Sources/"
_HOME_REPLACEMENT = "~/Sources/"

_PAGE_STYLE = """
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 2rem; background: #f8f9fa; color: #222; }
  h1 { font-size: 1.5rem; margin-bottom: 0.5rem; }
  .meta { color: #666; font-size: 0.85rem; margin-bottom: 1.5rem; }
  table { border-collapse: collapse; width: 100%; background: white; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
  th, td { padding: 0.5rem 0.75rem; text-align: left; border-bottom: 1px solid #eee; font-size: 0.85rem; }
  th { background: #f1f3f5; font-weight: 600; position: sticky; top: 0; cursor: pointer; }
  th:hover { background: #e9ecef; }
  tr:hover { background: #f8f9fa; }
  td.title { font-weight: 500; max-width: 300px; white-space: normal; overflow-wrap: break-word; }
  td.num { text-align: right; font-variant-numeric: tabular-nums; color: #666; }
  code { font-size: 0.8rem; color: #888; }
  .summary { display: flex; gap: 2rem; margin-bottom: 1.5rem; }
  .stat { background: white; padding: 0.75rem 1.25rem; border-radius: 8px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
  .stat .val { font-size: 1.5rem; font-weight: 700; }
  .stat .label { font-size: 0.75rem; color: #666; text-transform: uppercase; }
  .toolbar { display: flex; align-items: center; gap: 1rem; margin-bottom: 1rem; }
  #refresh-btn { padding: 0.4rem 1rem; font-size: 0.85rem; border: 1px solid #ccc; border-radius: 6px; background: white; cursor: pointer; }
  #refresh-btn:hover:not(:disabled) { background: #f1f3f5; }
  #refresh-btn:disabled { opacity: 0.6; cursor: wait; }
  #refresh-status { font-size: 0.85rem; color: #666; }
  #error-banner { background: #fff3f3; border: 1px solid #f5c2c2; color: #a33; padding: 0.5rem 0.75rem; border-radius: 6px; margin-bottom: 1rem; display: none; font-size: 0.85rem; }
  tr[data-id] { cursor: pointer; }
  #drawer-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.3); display: none; z-index: 40; }
  #drawer-overlay.open { display: block; }
  #drawer { position: fixed; top: 0; right: 0; height: 100vh; width: 480px; max-width: 90vw; background: white; box-shadow: -2px 0 8px rgba(0,0,0,0.15); transform: translateX(100%); transition: transform 0.2s ease; z-index: 50; overflow-y: auto; padding: 1.25rem 1.5rem; box-sizing: border-box; }
  #drawer.open { transform: translateX(0); }
  #drawer-close { position: absolute; top: 0.75rem; right: 1rem; font-size: 1.5rem; line-height: 1; background: none; border: none; cursor: pointer; color: #666; }
  #drawer-close:hover { color: #222; }
  #drawer h2 { font-size: 1.15rem; margin: 0 0 0.5rem; padding-right: 1.5rem; }
  #drawer .drawer-meta { color: #666; font-size: 0.8rem; margin-bottom: 1rem; }
  #drawer .drawer-section { margin-bottom: 1.25rem; }
  #drawer .drawer-section h3 { font-size: 0.8rem; text-transform: uppercase; color: #666; margin: 0 0 0.4rem; letter-spacing: 0.03em; }
  #drawer .drawer-section p, #drawer .drawer-section li { font-size: 0.85rem; line-height: 1.5; margin: 0; word-break: break-word; white-space: pre-wrap; }
  #drawer .drawer-section ul { margin: 0; padding-left: 1.2rem; }
  #drawer .drawer-empty { color: #999; font-style: italic; font-size: 0.85rem; }
  #drawer .drawer-loading { color: #666; font-size: 0.85rem; }
  #drawer .drawer-error { color: #a33; font-size: 0.85rem; }
  #drawer .kv { display: grid; grid-template-columns: 7rem 1fr; gap: 0.25rem 0.5rem; font-size: 0.85rem; }
  #drawer .kv dt { color: #666; }
  #drawer .kv dd { margin: 0; word-break: break-word; }
  .filters { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; margin-bottom: 1rem; font-size: 0.85rem; color: #555; }
  .filters select { padding: 0.25rem 0.4rem; border: 1px solid #ccc; border-radius: 5px; background: white; max-width: 22rem; }
  tr.hidden-by-filter { display: none; }
  td.status-en-cours, td.status-actif { color: #2a7; font-weight: 600; }
  td.status-interrompu { color: #c33; font-weight: 600; }
"""

# Conversation thread page styles (``/conversation/<id>``, serve mode only).
_CONV_STYLE = """
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; margin: 0; background: #f8f9fa; color: #222; }
  .conv-header { background: white; border-bottom: 1px solid #eee; padding: 1rem 2rem; position: sticky; top: 0; z-index: 10; }
  .conv-header h1 { font-size: 1.2rem; margin: 0 0 0.35rem; }
  .conv-header .meta { color: #666; font-size: 0.8rem; display: flex; gap: 1.25rem; flex-wrap: wrap; }
  .conv-header .meta b { color: #444; font-weight: 600; }
  .conv-header a.back { color: #06c; text-decoration: none; font-size: 0.85rem; }
  .thread { max-width: 60rem; margin: 1.5rem auto; padding: 0 1rem 4rem; }
  .msg { background: white; border: 1px solid #eee; border-radius: 8px; padding: 0.75rem 1rem; margin-bottom: 0.75rem; }
  .msg .head { display: flex; gap: 0.75rem; align-items: baseline; font-size: 0.75rem; color: #888; margin-bottom: 0.4rem; }
  .msg .role { font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; }
  .msg.role-user .role { color: #06c; }
  .msg.role-assistant .role { color: #2a7; }
  .msg.role-system .role { color: #a60; }
  .msg.role-tool .role { color: #888; }
  .msg.branch { border-left: 3px solid #c9a; }
  .msg .body { font-size: 0.88rem; line-height: 1.55; white-space: pre-wrap; word-break: break-word; }
  .msg details { margin-top: 0.5rem; font-size: 0.8rem; }
  .msg details summary { cursor: pointer; color: #666; }
  .msg details pre, .msg .toolcall { background: #f6f8fa; border-radius: 6px; padding: 0.5rem 0.75rem; overflow-x: auto; font-size: 0.78rem; margin-top: 0.35rem; white-space: pre-wrap; word-break: break-word; }
  .toolcall .tname { font-weight: 600; color: #555; }
  .toolcall .targs { color: #777; }
"""

# Sort script shared by both modes (clickable column headers).
_SORT_SCRIPT = """
  document.querySelectorAll('th').forEach((th, i) => {
    th.onclick = () => {
      const table = th.closest('table');
      const tbody = table.querySelector('tbody');
      const rows = Array.from(tbody.querySelectorAll('tr'));
      const dir = th.dataset.dir === 'asc' ? -1 : 1;
      th.dataset.dir = dir === 1 ? 'asc' : 'desc';
      rows.sort((a, b) => {
        const ca = a.children[i].getAttribute('data-sort');
        const cb = b.children[i].getAttribute('data-sort');
        if (ca !== null && cb !== null) {
          return (parseFloat(ca) - parseFloat(cb)) * dir;
        }
        const va = a.children[i].textContent.trim();
        const vb = b.children[i].textContent.trim();
        const na = parseFloat(va), nb = parseFloat(vb);
        if (!isNaN(na) && !isNaN(nb)) return (na - nb) * dir;
        return va.localeCompare(vb) * dir;
      });
      rows.forEach(r => tbody.appendChild(r));
    };
  });
"""

# Refresh + fetch script, only embedded when ``with_refresh_button=True``.
# Rebuilds <tbody> from /api/conversations JSON. Tri is reset to the server
# default order (created_at DESC) on each refresh (clarify Q1).
_REFRESH_SCRIPT = """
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
  function _pathMatches(path, filter) {
    const f = (filter || '').replace(/\\/+$/, '');
    return path === f || path.startsWith(f + '/');
  }
  function _rowWorkspaces(tr) {
    try { return JSON.parse(tr.getAttribute('data-workspaces') || '[]'); }
    catch (e) { return []; }
  }
  function _applyConversationFilters() {
    const typeSel = document.getElementById('filter-type');
    const projectSel = document.getElementById('filter-project');
    const originSel = document.getElementById('filter-origin');
    if (!typeSel || !projectSel || !originSel) return;
    const type = typeSel.value;
    const project = projectSel.value;
    const origin = originSel.value;
    document.querySelectorAll('table tbody tr[data-id]').forEach(tr => {
      const kindOk = !type || tr.getAttribute('data-kind') === type;
      const projectOk = !project || _rowWorkspaces(tr).some(d => _pathMatches(d, project));
      const originOk = !origin || tr.getAttribute('data-origin') === origin;
      tr.classList.toggle('hidden-by-filter', !(kindOk && projectOk && originOk));
    });
  }
  function _setFilterOptions(sel, values, allLabel) {
    const current = sel.value;
    sel.innerHTML = '<option value="">' + _esc(allLabel) + '</option>'
      + values.map(v => '<option value="' + _esc(v) + '">' + _esc(_shortenHome(v)) + '</option>').join('');
    sel.value = values.includes(current) ? current : '';
  }
  function _rebuildFilterOptions(convs) {
    const projectSel = document.getElementById('filter-project');
    const originSel = document.getElementById('filter-origin');
    if (!projectSel || !originSel) return;
    const projects = new Set();
    const origins = new Set();
    convs.forEach(c => {
      _workspaceList(c).forEach(d => projects.add(d));
      if (c.session_origin) origins.add(c.session_origin);
    });
    _setFilterOptions(projectSel, Array.from(projects).sort(), 'Tous les projets');
    _setFilterOptions(originSel, Array.from(origins).sort(), 'Toutes les origines');
  }
  ['filter-type', 'filter-project', 'filter-origin'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.addEventListener('change', _applyConversationFilters);
  });
  _applyConversationFilters();
  const btn = document.getElementById('refresh-btn');
  const status = document.getElementById('refresh-status');
  const banner = document.getElementById('error-banner');
  btn.addEventListener('click', async () => {
    btn.disabled = true;
    status.textContent = 'Syncing...';
    banner.style.display = 'none';
    try {
      const resp = await fetch('/api/conversations', { headers: { 'Accept': 'application/json' } });
      if (!resp.ok) {
        throw new Error('HTTP ' + resp.status);
      }
      const data = await resp.json();
      const convs = data.conversations || [];
      const tbody = document.querySelector('table tbody');
      tbody.innerHTML = convs.map(_buildRow).join('');
      _resetSortState();
      _rebuildFilterOptions(convs);
      _applyConversationFilters();
      const meta = document.querySelector('.meta');
      if (meta) {
        meta.textContent = 'Generated ' + (data.generated_at || '') + ' — ' + convs.length + ' conversations';
      }
      status.textContent = 'Refreshed (' + convs.length + ' conversations)';
    } catch (err) {
      banner.textContent = 'Refresh failed: ' + (err.message || err);
      banner.style.display = 'block';
      status.textContent = 'Refresh failed';
    } finally {
      btn.disabled = false;
    }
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
        + ' — <a href="/conversation/' + c.id + '" target="_blank" style="color:#06c">voir la conversation ↗</a></div>');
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


def _filter_bar_html(convs: Sequence[dict[str, Any]]) -> str:
    """Render the serve-mode filter bar (type/project/origin)."""
    projects = sorted({d for c in convs for d in _workspace_dirs(c)})
    origins = sorted({c.get("session_origin") for c in convs if c.get("session_origin")})

    def options(values: list[str]) -> str:
        return "".join(
            f'<option value="{html_mod.escape(v, quote=True)}">'
            f'{html_mod.escape(v.replace(_HOME_PREFIX, _HOME_REPLACEMENT))}</option>'
            for v in values
        )

    return (
        '<div class="filters">\n'
        '  <label>Type <select id="filter-type">'
        '<option value="">Tous</option>'
        '<option value="desktop">desktop</option>'
        '<option value="cli">cli</option>'
        '<option value="acp">acp</option>'
        '<option value="cascade">cascade</option>'
        '</select></label>\n'
        f'  <label>Projet <select id="filter-project"><option value="">Tous les projets</option>{options(projects)}</select></label>\n'
        f'  <label>Origin <select id="filter-origin"><option value="">Toutes les origines</option>{options(origins)}</select></label>\n'
        '</div>\n'
    )


def render_overview_html(
    convs: Sequence[dict[str, Any]],
    *,
    with_refresh_button: bool = False,
) -> str:
    """Render the overview fragment (stats + table + scripts).

    Args:
        convs: List of conversation dicts (as returned by
            :meth:`dcr.indexer.Indexer.list_conversations`).
        with_refresh_button: If True, include a Refresh button bar and the
            JS fetch logic that rebuilds the table from ``/api/conversations``.
            Used by ``dcr serve``. If False (``dcr html``), only the sort
            script is embedded.

    Returns:
        An HTML fragment (no ``<!DOCTYPE>``/``<html>`` wrapper) containing
        the stats summary, the conversations table, and the relevant scripts.
    """
    n_convs = len(convs)
    n_steps = sum(c.get("step_count", 0) or 0 for c in convs)
    n_rounds = sum(c.get("round_count", 0) or 0 for c in convs)
    n_projects = len({d for c in convs for d in _workspace_dirs(c)})
    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows_html = "\n".join(_row_html(c) for c in convs)

    toolbar = ""
    filter_bar = ""
    if with_refresh_button:
        toolbar = (
            '<div class="toolbar">\n'
            '    <button id="refresh-btn">Refresh</button>\n'
            '    <span id="refresh-status"></span>\n'
            '  </div>\n'
            '  <div id="error-banner"></div>\n'
        )
        filter_bar = _filter_bar_html(convs)

    # Side drawer (phase 2) — only in serve mode. The drawer markup is
    # static; its content is populated by the drawer script on row click.
    drawer = ""
    if with_refresh_button:
        drawer = (
            '<div id="drawer-overlay"></div>\n'
            '<aside id="drawer" aria-hidden="true">\n'
            '  <button id="drawer-close" aria-label="Fermer">×</button>\n'
            '  <div id="drawer-content"></div>\n'
            '</aside>\n'
        )

    fragment = f"""<h1>Conversations Overview</h1>
<div class="meta">Generated {generated_at} — {n_convs} conversations</div>
{toolbar}{filter_bar}<div class="summary">
  <div class="stat"><div class="val">{n_convs}</div><div class="label">Conversations</div></div>
  <div class="stat"><div class="val">{n_steps}</div><div class="label">Steps</div></div>
  <div class="stat"><div class="val">{n_rounds}</div><div class="label">Rounds</div></div>
  <div class="stat"><div class="val">{n_projects}</div><div class="label">Projects</div></div>
</div>
<table>
<thead><tr>
  <th>ID</th><th>Title</th><th>Project</th><th>Branch</th><th>Model</th><th>Type</th><th>Origin</th><th>Statut</th>
  <th>Created</th><th>Updated</th><th>Steps</th><th>Rounds</th><th>CPs</th><th>Cascade</th>
</tr></thead>
<tbody>
{rows_html}
</tbody>
</table>
{drawer}<script>
{_SORT_SCRIPT}
{_REFRESH_SCRIPT if with_refresh_button else ''}
{_DRAWER_SCRIPT if with_refresh_button else ''}
</script>"""
    return fragment


def render_overview_page(
    convs: Sequence[dict[str, Any]],
    *,
    with_refresh_button: bool = False,
    title: str = "DCR — Conversations Overview",
) -> str:
    """Render a full HTML document wrapping the overview fragment.

    Args:
        convs: List of conversation dicts.
        with_refresh_button: If True, embed the Refresh button + fetch JS.
        title: Page ``<title>``.

    Returns:
        A complete HTML document (``<!DOCTYPE html>`` ... ``</html>``).
    """
    fragment = render_overview_html(convs, with_refresh_button=with_refresh_button)
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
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


def _render_step_msg(step: dict[str, Any], *, full: bool) -> str:
    """Render one step as a ``.msg`` block (role head + body + details)."""
    role = step.get("role") or step.get("type") or "?"
    content = step.get("content_text") or ""
    thinking = step.get("thinking") or ""
    on_main = step.get("on_main_chain")
    branch_cls = "" if (full or on_main in (1, None)) else " branch"
    branch_tag = "" if on_main in (1, None) else " · branche"

    parts = [
        f'<div class="msg role-{html_mod.escape(str(role))}{branch_cls}">',
        '<div class="head"><span class="role">' + html_mod.escape(str(role)) + "</span>",
    ]
    idx = step.get("step_index")
    if idx is not None:
        parts.append(f'<span>#{idx}</span>')
    ts = _fmt_hms(step.get("timestamp"))
    if ts:
        parts.append(f'<span>{ts}</span>')
    if branch_tag:
        parts.append(f'<span>{branch_tag}</span>')
    parts.append("</div>")

    tool_html = _render_tool_calls(step.get("tool_calls_json"))
    body_parts = []
    if content:
        body_parts.append('<div class="body">' + html_mod.escape(content) + "</div>")
    if thinking:
        body_parts.append(
            "<details><summary>thinking</summary><pre>"
            + html_mod.escape(thinking) + "</pre></details>"
        )
    if tool_html:
        body_parts.append(tool_html)
    if not body_parts:
        body_parts.append('<div class="body" style="color:#999">(vide)</div>')
    parts.extend(body_parts)
    parts.append("</div>")
    return "".join(parts)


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
    if not full:
        steps = [s for s in steps if s.get("on_main_chain") in (1, None)]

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
    msgs = "\n".join(_render_step_msg(s, full=full) for s in steps) or (
        '<p style="color:#999;text-align:center">Aucun step.</p>'
    )

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>DCR — {title}</title>
<style>
{_CONV_STYLE}
</style>
</head>
<body>
<div class="conv-header">
  <a class="back" href="/">← Overview</a>
  <h1>{title}</h1>
  <div class="meta">{''.join(meta_items)}<span>{full_link}</span></div>
</div>
<div class="thread">
{msgs}
</div>
</body>
</html>"""
