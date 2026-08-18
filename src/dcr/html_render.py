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
  td.title { font-weight: 500; max-width: 300px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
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
  function _buildRow(c) {
    const createdTs = c.created_at || 0;
    const updatedTs = c.updated_at || 0;
    return '<tr>'
      + '<td>' + c.id + '</td>'
      + '<td class="title">' + _esc(c.title || '—') + '</td>'
      + '<td>' + _esc(_shortenHome(c.project_path)) + '</td>'
      + '<td>' + _esc(c.git_branch || '—') + '</td>'
      + '<td>' + _esc(c.model || '—') + '</td>'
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


def _fmt_ts(ts: float | None) -> str:
    """Format a Unix timestamp as YYYY-MM-DD HH:MM."""
    if ts is None:
        return "—"
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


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
    return (
        f"<tr>\n"
        f"      <td>{c['id']}</td>\n"
        f"      <td class=\"title\">{title}</td>\n"
        f"      <td>{project}</td>\n"
        f"      <td>{branch}</td>\n"
        f"      <td>{model}</td>\n"
        f"      <td data-sort=\"{created_ts}\">{created}</td>\n"
        f"      <td data-sort=\"{updated_ts}\">{updated}</td>\n"
        f"      <td class=\"num\">{c.get('step_count', 0)}</td>\n"
        f"      <td class=\"num\">{c.get('round_count', 0)}</td>\n"
        f"      <td class=\"num\">{c.get('checkpoint_count', 0)}</td>\n"
        f"      <td><code>{html_mod.escape(c.get('cascade_id') or '')}</code></td>\n"
        f"    </tr>"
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
    n_projects = len({c.get("project_path") for c in convs if c.get("project_path")})
    generated_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows_html = "\n".join(_row_html(c) for c in convs)

    toolbar = ""
    if with_refresh_button:
        toolbar = (
            '<div class="toolbar">\n'
            '    <button id="refresh-btn">Refresh</button>\n'
            '    <span id="refresh-status"></span>\n'
            '  </div>\n'
            '  <div id="error-banner"></div>\n'
        )

    fragment = f"""<h1>Conversations Overview</h1>
<div class="meta">Generated {generated_at} — {n_convs} conversations</div>
{toolbar}<div class="summary">
  <div class="stat"><div class="val">{n_convs}</div><div class="label">Conversations</div></div>
  <div class="stat"><div class="val">{n_steps}</div><div class="label">Steps</div></div>
  <div class="stat"><div class="val">{n_rounds}</div><div class="label">Rounds</div></div>
  <div class="stat"><div class="val">{n_projects}</div><div class="label">Projects</div></div>
</div>
<table>
<thead><tr>
  <th>ID</th><th>Title</th><th>Project</th><th>Branch</th><th>Model</th>
  <th>Created</th><th>Updated</th><th>Steps</th><th>Rounds</th><th>CPs</th><th>Cascade</th>
</tr></thead>
<tbody>
{rows_html}
</tbody>
</table>
<script>
{_SORT_SCRIPT}
{_REFRESH_SCRIPT if with_refresh_button else ''}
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
