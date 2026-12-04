// Shared UI components
/**
 * ClientIQ — Shared UI Components
 * Reusable DOM-building helpers for tables, badges, risk indicators, citations.
 */

// ── Risk Badge ────────────────────────────────────────────────────────────────

function riskBadge(level) {
  const map = {
    critical: ['badge-red',    '● Critical'],
    high:     ['badge-red',    '● High'],
    medium:   ['badge-amber',  '● Medium'],
    low:      ['badge-green',  '● Low'],
  };
  const [cls, label] = map[level?.toLowerCase()] || ['badge-gray', level || '—'];
  return `<span class="badge ${cls}">${label}</span>`;
}

// ── Sentiment Badge ───────────────────────────────────────────────────────────

function sentimentBadge(label, score) {
  const map = {
    positive: ['badge-green',  '▲'],
    neutral:  ['badge-gray',   '●'],
    negative: ['badge-red',    '▼'],
  };
  const [cls, icon] = map[label?.toLowerCase()] || ['badge-gray', '●'];
  const scoreStr = score !== undefined ? ` (${Number(score).toFixed(2)})` : '';
  return `<span class="badge ${cls}">${icon} ${label || '—'}${scoreStr}</span>`;
}

// ── Health Score Bar ──────────────────────────────────────────────────────────

function healthBar(score) {
  const s = Number(score) || 0;
  const color = s >= 70 ? 'var(--accent-green)' : s >= 40 ? 'var(--accent-amber)' : 'var(--accent-red)';
  return `
    <div style="display:flex;align-items:center;gap:8px;">
      <div class="progress-bar" style="width:80px;flex-shrink:0">
        <div class="progress-fill" style="width:${s}%;background:${color}"></div>
      </div>
      <span class="text-sm" style="color:${color};font-weight:600">${s.toFixed(0)}</span>
    </div>`;
}

// ── Churn Risk Display ────────────────────────────────────────────────────────

function churnRiskDisplay(prob) {
  const p = Number(prob) || 0;
  const pct = (p * 100).toFixed(1);
  const level = p >= 0.75 ? 'critical' : p >= 0.50 ? 'high' : p >= 0.25 ? 'medium' : 'low';
  return `${riskBadge(level)} <span class="text-sm text-muted">${pct}%</span>`;
}

// ── Tier Badge ────────────────────────────────────────────────────────────────

function tierBadge(tier) {
  const map = {
    platinum: 'badge-purple',
    gold:     'badge-amber',
    silver:   'badge-blue',
    bronze:   'badge-gray',
  };
  return `<span class="badge ${map[tier] || 'badge-gray'}">${(tier || '—').toUpperCase()}</span>`;
}

// ── Status Badge ──────────────────────────────────────────────────────────────

function statusBadge(status) {
  const map = {
    active:       'badge-green',
    open:         'badge-red',
    in_progress:  'badge-amber',
    resolved:     'badge-teal',
    closed:       'badge-gray',
    expired:      'badge-gray',
    terminated:   'badge-red',
    pending_customer: 'badge-blue',
  };
  return `<span class="badge ${map[status?.toLowerCase()] || 'badge-gray'}">${(status || '—').replace('_', ' ')}</span>`;
}

// ── Priority Badge ────────────────────────────────────────────────────────────

function priorityBadge(priority) {
  const map = { critical: 'badge-red', high: 'badge-amber', medium: 'badge-blue', low: 'badge-gray' };
  return `<span class="badge ${map[priority?.toLowerCase()] || 'badge-gray'}">${priority || '—'}</span>`;
}

// ── Currency Format ───────────────────────────────────────────────────────────

function formatCurrency(amount, compact = true) {
  const n = Number(amount) || 0;
  if (compact) {
    if (n >= 1e9) return `$${(n / 1e9).toFixed(1)}B`;
    if (n >= 1e6) return `$${(n / 1e6).toFixed(1)}M`;
    if (n >= 1e3) return `$${(n / 1e3).toFixed(0)}K`;
  }
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(n);
}

// ── Date Format ───────────────────────────────────────────────────────────────

function formatDate(isoStr, opts = {}) {
  if (!isoStr) return '—';
  const d = new Date(isoStr);
  if (isNaN(d)) return '—';
  return d.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric', ...opts });
}

function timeAgo(isoStr) {
  if (!isoStr) return '—';
  const diff = Date.now() - new Date(isoStr).getTime();
  const d = Math.floor(diff / 86400000);
  if (d === 0) return 'Today';
  if (d === 1) return 'Yesterday';
  if (d < 30) return `${d}d ago`;
  if (d < 365) return `${Math.floor(d / 30)}mo ago`;
  return `${Math.floor(d / 365)}yr ago`;
}

// ── Citation Card ─────────────────────────────────────────────────────────────

function citationCard(citation, index) {
  const score = Number(citation.score || 0);
  const pct = (score * 100).toFixed(0);
  const typeIcons = { email: '✉', meeting: '👥', call: '📞', contract: '📄', ticket: '🎫' };
  const icon = typeIcons[citation.source_type] || '📄';
  return `
    <div class="card" style="margin-bottom:10px;padding:14px">
      <div class="flex items-center justify-between mb-2">
        <span class="text-sm" style="font-weight:600">${icon} ${citation.source || 'Source ' + (index + 1)}</span>
        <span class="badge badge-blue">${pct}% match</span>
      </div>
      <p class="text-sm text-muted" style="line-height:1.5;font-style:italic">"${citation.excerpt || '—'}"</p>
    </div>`;
}

// ── Recommendation Card ───────────────────────────────────────────────────────

function recommendationCard(text, priority = 'medium') {
  const icons = { critical: '🚨', high: '⚠️', medium: '💡', low: '📌' };
  const icon = icons[priority] || '💡';
  return `
    <div style="display:flex;gap:10px;padding:10px 0;border-bottom:1px solid var(--border)">
      <span style="font-size:16px;flex-shrink:0">${icon}</span>
      <p class="text-sm" style="line-height:1.5">${text}</p>
    </div>`;
}

// ── Empty State ───────────────────────────────────────────────────────────────

function emptyState(icon, title, subtitle) {
  return `
    <div style="text-align:center;padding:48px 24px;color:var(--text-secondary)">
      <div style="font-size:40px;margin-bottom:12px">${icon}</div>
      <p style="font-weight:600;color:var(--text-primary);margin-bottom:4px">${title}</p>
      <p class="text-sm">${subtitle}</p>
    </div>`;
}

// ── Loading Skeleton ──────────────────────────────────────────────────────────

function loadingSkeleton(rows = 5, cols = 4) {
  const style = 'background:var(--bg-elevated);border-radius:4px;height:14px;animation:shimmer 1.5s infinite';
  const widths = ['60%', '45%', '30%', '20%', '50%'];
  let html = '';
  for (let r = 0; r < rows; r++) {
    html += '<tr>';
    for (let c = 0; c < cols; c++) {
      html += `<td><div style="${style};width:${widths[(r+c)%5]}"></div></td>`;
    }
    html += '</tr>';
  }
  return html;
}

// ── Sidebar Active Link ───────────────────────────────────────────────────────

function highlightActiveNav() {
  const current = window.location.pathname.split('/').pop() || 'dashboard.html';
  document.querySelectorAll('.nav-item[href]').forEach(el => {
    el.classList.toggle('active', el.getAttribute('href') === current);
  });
}

function initNavigationPanel() {
  const shell = document.querySelector('.app-shell');
  const sidebar = shell?.querySelector('.sidebar');
  const topbar = shell?.querySelector('.topbar');
  if (!shell || !sidebar || !topbar) return;

  const WIDTH_KEY = 'clientiq-sidebar-width';
  const COLLAPSED_KEY = 'clientiq-sidebar-collapsed';
  const SIDE_KEY = 'clientiq-sidebar-side';
  const mobileQuery = window.matchMedia('(max-width: 900px)');
  let width = 240;
  let collapsed = false;
  let side = 'left';
  try {
    const storedWidth = Number(localStorage.getItem(WIDTH_KEY));
    if (Number.isFinite(storedWidth) && storedWidth > 0) width = storedWidth;
    collapsed = localStorage.getItem(COLLAPSED_KEY) === 'true';
    side = localStorage.getItem(SIDE_KEY) === 'right' ? 'right' : 'left';
  } catch (_) {}

  if (!sidebar.id) sidebar.id = 'app-navigation';
  const toggle = document.createElement('button');
  toggle.type = 'button';
  toggle.className = 'topbar-btn nav-toggle';
  toggle.textContent = '☰';
  toggle.setAttribute('aria-controls', sidebar.id);
  topbar.insertBefore(toggle, topbar.firstChild);

  const sideToggle = document.createElement('button');
  sideToggle.type = 'button';
  sideToggle.className = 'topbar-btn nav-side-toggle';
  sideToggle.textContent = '⇄';
  sideToggle.setAttribute('aria-pressed', 'false');
  topbar.insertBefore(sideToggle, toggle.nextSibling);

  const handle = document.createElement('div');
  handle.className = 'sidebar-resize-handle';
  handle.setAttribute('role', 'separator');
  handle.setAttribute('aria-label', 'Resize navigation panel');
  handle.setAttribute('aria-orientation', 'vertical');
  handle.tabIndex = 0;
  sidebar.appendChild(handle);

  const backdrop = document.createElement('button');
  backdrop.type = 'button';
  backdrop.className = 'sidebar-backdrop';
  backdrop.setAttribute('aria-label', 'Close navigation');
  document.body.appendChild(backdrop);

  function save(key, value) {
    try { localStorage.setItem(key, String(value)); } catch (_) {}
  }

  function setSide(value, persist = false) {
    side = value === 'right' ? 'right' : 'left';
    shell.classList.toggle('sidebar-right', side === 'right');
    const nextSide = side === 'left' ? 'right' : 'left';
    sideToggle.setAttribute('aria-label', `Move navigation to the ${nextSide} side`);
    sideToggle.setAttribute('title', `Move navigation to the ${nextSide} side`);
    sideToggle.setAttribute('aria-pressed', String(side === 'right'));
    if (persist) save(SIDE_KEY, side);
  }

  function setWidth(value, persist = false) {
    const max = Math.max(240, Math.min(360, window.innerWidth - 520));
    width = Math.round(Math.max(180, Math.min(max, value)));
    shell.style.setProperty('--sidebar-w', `${width}px`);
    handle.setAttribute('aria-valuemin', '180');
    handle.setAttribute('aria-valuemax', String(max));
    handle.setAttribute('aria-valuenow', String(width));
    handle.setAttribute('aria-valuetext', `Navigation panel width ${width} pixels`);
    if (persist) save(WIDTH_KEY, width);
  }

  function closeMobile() {
    sidebar.classList.remove('open');
    document.body.classList.remove('sidebar-open');
    toggle.setAttribute('aria-expanded', 'false');
  }

  function syncMode() {
    const isMobile = mobileQuery.matches;
    shell.classList.toggle('sidebar-collapsed', collapsed && !isMobile);
    if (!isMobile) closeMobile();
    toggle.setAttribute('aria-label', isMobile
      ? (sidebar.classList.contains('open') ? 'Close navigation' : 'Open navigation')
      : (collapsed ? 'Expand navigation' : 'Collapse navigation'));
    toggle.setAttribute('aria-expanded', String(isMobile ? sidebar.classList.contains('open') : !collapsed));
  }

  setSide(side);
  setWidth(width);
  syncMode();
  sideToggle.addEventListener('click', () => setSide(side === 'left' ? 'right' : 'left', true));
  toggle.addEventListener('click', () => {
    if (mobileQuery.matches) {
      const open = !sidebar.classList.contains('open');
      sidebar.classList.toggle('open', open);
      document.body.classList.toggle('sidebar-open', open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
    } else {
      collapsed = !collapsed;
      save(COLLAPSED_KEY, collapsed);
      syncMode();
    }
  });
  backdrop.addEventListener('click', closeMobile);
  sidebar.querySelectorAll('.nav-item').forEach(link => link.addEventListener('click', closeMobile));
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && mobileQuery.matches) closeMobile();
  });
  mobileQuery.addEventListener?.('change', syncMode);

  let resizing = false;
  handle.addEventListener('pointerdown', event => {
    if (event.button !== 0 || (mobileQuery.matches && !sidebar.classList.contains('open'))) return;
    resizing = true;
    handle.classList.add('dragging');
    document.body.classList.add('sidebar-resizing');
    handle.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  handle.addEventListener('pointermove', event => {
    if (!resizing) return;
    const bounds = shell.getBoundingClientRect();
    setWidth(side === 'right' ? bounds.right - event.clientX : event.clientX - bounds.left);
  });
  function finishResize() {
    if (!resizing) return;
    resizing = false;
    handle.classList.remove('dragging');
    document.body.classList.remove('sidebar-resizing');
    save(WIDTH_KEY, width);
  }
  handle.addEventListener('pointerup', finishResize);
  handle.addEventListener('pointercancel', finishResize);
  handle.addEventListener('lostpointercapture', finishResize);
  handle.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const max = Number(handle.getAttribute('aria-valuemax'));
    const next = event.key === 'Home' ? 180
      : event.key === 'End' ? max
        : width + (event.key === 'ArrowRight' ? 16 : -16);
    setWidth(next, true);
  });
  window.addEventListener('resize', () => setWidth(width));
}

highlightActiveNav();
initNavigationPanel();

// ── Metric Card Builder ───────────────────────────────────────────────────────

function setMetric(id, value, delta, deltaUp) {
  const el = document.getElementById(id);
  if (!el) return;
  el.querySelector('[data-value]').textContent = value;
  if (delta !== undefined) {
    const deltaEl = el.querySelector('[data-delta]');
    if (deltaEl) {
      deltaEl.textContent = delta;
      deltaEl.className = `metric-delta ${deltaUp ? 'up' : 'down'}`;
    }
  }
}
