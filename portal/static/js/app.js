/* =====================================================================
   UniPortal — app-like behaviour, no framework.

   1. Smooth navigation: links and forms load in the background and the
      page body is swapped in place (with a view transition), so moving
      around feels like an app instead of full page reloads.
   2. Small widgets wired up by data-attributes: modals, confirm dialogs,
      toasts, theme toggle, mobile drawer, live grade preview, GPA
      calculator, search filters, SQL console helpers.

   Everything uses event delegation on `document`, so it keeps working
   after the body is swapped.
   ===================================================================== */
(() => {
  'use strict';

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  /* ------------------------------------------------ progress bar */
  const bar = document.createElement('div');
  bar.className = 'nav-progress';
  document.documentElement.appendChild(bar);

  function progressStart() {
    bar.style.transition = 'none';
    bar.style.width = '0';
    bar.style.opacity = '1';
    requestAnimationFrame(() => {
      bar.style.transition = 'width 6s cubic-bezier(.1,.7,.1,1)';
      bar.style.width = '85%';
    });
  }
  function progressDone() {
    bar.style.transition = 'width .2s ease, opacity .35s ease .15s';
    bar.style.width = '100%';
    bar.style.opacity = '0';
  }

  /* ------------------------------------------------ page swapping */
  let inflight = null;

  async function visit(url, { method = 'GET', body = null, push = true } = {}) {
    if (inflight) inflight.abort();
    inflight = new AbortController();
    progressStart();

    let res;
    try {
      res = await fetch(url, {
        method, body, signal: inflight.signal, credentials: 'same-origin',
        headers: { 'X-Requested-With': 'fetch' },
      });
    } catch (err) {
      if (err.name === 'AbortError') return;
      window.location.href = url; // network trouble: fall back to a normal load
      return;
    }

    const type = res.headers.get('content-type') || '';
    if (!type.includes('text/html')) { window.location.href = res.url; return; }

    const html = await res.text();
    const doc = new DOMParser().parseFromString(html, 'text/html');
    const finalUrl = new URL(res.url);
    const samePage = finalUrl.pathname === window.location.pathname;
    const scrollY = window.scrollY;

    if (push && finalUrl.href !== window.location.href) history.pushState({}, '', finalUrl.href);
    else if (!push && finalUrl.href !== window.location.href) history.replaceState({}, '', finalUrl.href);

    const apply = () => {
      document.title = doc.title;
      document.body.className = doc.body.className;
      document.body.replaceChildren(...doc.body.childNodes);
      window.scrollTo(0, samePage ? scrollY : 0);
      hydrate();
    };

    if (document.startViewTransition && !reduceMotion && !samePage) {
      document.startViewTransition(apply);
    } else {
      apply();
    }
    progressDone();
    inflight = null;
  }

  function isBoostableLink(a, e) {
    if (!a || e.defaultPrevented || e.button !== 0) return false;
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return false;
    if ((a.target && a.target !== '_self') || a.hasAttribute('download') || 'noBoost' in a.dataset) return false;
    const url = new URL(a.href, window.location.href);
    if (url.origin !== window.location.origin) return false;
    if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) return false;
    return true;
  }

  function submitForm(form, submitter) {
    const data = new FormData(form);
    if (submitter && submitter.name) data.append(submitter.name, submitter.value);
    const action = (submitter && submitter.getAttribute('formaction')) || form.getAttribute('action') || window.location.href;
    const url = new URL(action, window.location.href);
    const method = (form.getAttribute('method') || 'get').toUpperCase();
    form.classList.add('is-submitting');
    if (submitter) submitter.setAttribute('aria-busy', 'true');
    if (method === 'GET') {
      url.search = new URLSearchParams(data).toString();
      return visit(url.href);
    }
    return visit(url.href, { method: 'POST', body: data });
  }

  document.addEventListener('click', (e) => {
    const a = e.target.closest('a[href]');
    if (!isBoostableLink(a, e)) return;
    e.preventDefault();
    closeDrawer();
    visit(a.href);
  });

  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (e.defaultPrevented) return;
    const method = (form.getAttribute('method') || 'get').toLowerCase();
    if (method === 'dialog' || 'noBoost' in form.dataset || (form.target && form.target !== '_self')) return;
    e.preventDefault();

    const submitter = e.submitter || null;
    const message = (submitter && submitter.dataset.confirmSubmit) || form.dataset.confirm;
    if (message) {
      const source = submitter && submitter.dataset.confirmSubmit ? submitter : form;
      confirmDialog(message, source.dataset.confirmDetail, source.dataset.confirmLabel || (submitter && submitter.dataset.confirmSubmit ? 'Publish' : 'Confirm'),
        !!(submitter && submitter.dataset.confirmSubmit))
        .then((ok) => { if (ok) submitForm(form, submitter); });
    } else {
      submitForm(form, submitter);
    }
  });

  window.addEventListener('popstate', () => visit(window.location.href, { push: false }));

  /* ------------------------------------------------ confirm dialog */
  const ICON_ALERT = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9.5v4M12 17h.01"/></svg>';
  const ICON_SEND = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5"/><path d="M5 20h14"/></svg>';

  function confirmDialog(message, detail, label, positive) {
    return new Promise((resolve) => {
      const dlg = document.createElement('dialog');
      dlg.className = 'modal modal-confirm';
      dlg.innerHTML =
        `<div class="confirm-inner"><div class="confirm-icon ${positive ? 'tone-primary' : ''}">${positive ? ICON_SEND : ICON_ALERT}</div>` +
        '<h3 class="modal-title"></h3><p class="modal-sub"></p></div>' +
        '<div class="modal-foot"><button type="button" class="btn btn-secondary" value="cancel">Cancel</button>' +
        `<button type="button" class="btn ${positive ? 'btn-primary' : 'btn-danger'}" value="ok"></button></div>`;
      $('.modal-title', dlg).textContent = message;
      const sub = $('.modal-sub', dlg);
      if (detail) sub.textContent = detail; else sub.remove();
      $('[value="ok"]', dlg).textContent = label || 'Confirm';
      dlg.addEventListener('click', (ev) => {
        const btn = ev.target.closest('button[value]');
        if (btn) dlg.close(btn.value);
        else if (ev.target === dlg) dlg.close('cancel');
      });
      dlg.addEventListener('close', () => { resolve(dlg.returnValue === 'ok'); dlg.remove(); });
      document.body.appendChild(dlg);
      dlg.showModal();
      $('[value="ok"]', dlg).focus();
    });
  }

  /* ------------------------------------------------ drawer & theme */
  function closeDrawer() { document.body.classList.remove('drawer-open'); }

  function toggleTheme() {
    const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
    const swap = () => {
      document.documentElement.setAttribute('data-theme', next);
      try { localStorage.setItem('theme', next); } catch (err) { /* private mode */ }
    };
    if (document.startViewTransition && !reduceMotion) document.startViewTransition(swap); else swap();
  }

  /* ------------------------------------------------ click widgets */
  document.addEventListener('click', (e) => {
    const t = e.target;
    let el;

    if ((el = t.closest('[data-open]'))) {
      const dlg = document.getElementById(el.dataset.open);
      if (dlg) {
        dlg.showModal();
        const first = $('input:not([type=hidden]):not([readonly]), select, textarea', dlg);
        if (first) setTimeout(() => first.focus(), 30);
      }
      return;
    }
    if ((el = t.closest('[data-close]'))) { const d = el.closest('dialog'); if (d) d.close(); return; }
    if (t.tagName === 'DIALOG' && t.classList.contains('modal') && !t.classList.contains('modal-confirm')) { t.close(); return; }

    if (t.closest('[data-theme-toggle]')) { toggleTheme(); return; }
    if (t.closest('[data-drawer-open]')) { document.body.classList.add('drawer-open'); return; }
    if (t.closest('[data-drawer-close]')) { closeDrawer(); return; }
    if (t.closest('[data-print]')) { window.print(); return; }
    if (t.closest('[data-back]')) { history.length > 1 ? history.back() : visit('/'); return; }

    if ((el = t.closest('[data-dismiss]'))) { dismissToast(el.closest('.toast')); return; }

    if ((el = t.closest('[data-toggle-password]'))) {
      const input = $('input', el.parentElement);
      const show = input.type === 'password';
      input.type = show ? 'text' : 'password';
      el.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      el.innerHTML = show
        ? '<svg class="icon" viewBox="0 0 24 24" style="width:18px;height:18px"><path d="M3 3l18 18"/><path d="M10.6 5.1A10.8 10.8 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-2.9 3.9M6.6 6.6C3.9 8.3 2 12 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>'
        : '<svg class="icon" viewBox="0 0 24 24" style="width:18px;height:18px"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
      return;
    }

    if ((el = t.closest('[data-fill-login]'))) {
      const form = $('#login-form');
      if (!form) return;
      form.username.value = el.dataset.fillLogin;
      form.password.value = el.dataset.fillPassword;
      form.requestSubmit();
      return;
    }

    if ((el = t.closest('[data-sql-sample]'))) {
      const editor = $('[data-sql-editor]');
      if (!editor) return;
      editor.value = el.dataset.sqlSample;
      $$('.sample.active').forEach((s) => s.classList.remove('active'));
      el.classList.add('active');
      editor.closest('form').requestSubmit();
      return;
    }

    if (t.closest('[data-add-row]')) {
      const calc = t.closest('[data-gpa-calc]');
      const tpl = $('[data-row-template]', calc);
      const row = tpl.content.firstElementChild.cloneNode(true);
      $('[data-rows]', calc).appendChild(row);
      $('input', row).focus();
      recalcGPA(calc);
      return;
    }
    if ((el = t.closest('[data-remove-row]'))) {
      const calc = el.closest('[data-gpa-calc]');
      el.closest('tr').remove();
      recalcGPA(calc);
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeDrawer();
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target.matches('[data-sql-editor]')) {
      e.preventDefault();
      e.target.closest('form').requestSubmit();
    }
  });

  /* ------------------------------------------------ input widgets */
  document.addEventListener('input', (e) => {
    const t = e.target;
    if (t.matches('.score-input')) updateScore(t);
    if (t.matches('[data-filter]')) applyFilter(t);
    if (t.matches('[data-strength]')) updateStrength(t);
    const calc = t.closest('[data-gpa-calc]');
    if (calc) recalcGPA(calc);
  });

  document.addEventListener('change', (e) => {
    const t = e.target;
    if (t.matches('[data-autosubmit]')) t.form.requestSubmit();
    const calc = t.closest('[data-gpa-calc]');
    if (calc) recalcGPA(calc);
  });

  // Gradebook: live letter grade + unsaved-change counter.
  function updateScore(input) {
    const book = input.closest('[data-gradebook]');
    if (!book) return;
    const scale = JSON.parse(book.dataset.scale);
    const row = input.closest('tr');
    const chip = $('[data-grade-chip]', row);
    const raw = input.value.trim();
    let letter = null;
    if (/^\d{1,3}$/.test(raw) && Number(raw) <= 100) {
      const n = Number(raw);
      const hit = scale.find((g) => n >= g.min && n <= g.max);
      letter = hit ? hit.letter : null;
    }
    const invalid = raw !== '' && !letter;
    chip.className = 'grade ' + (letter ? 'grade-' + letter : 'grade-none');
    chip.textContent = letter || (invalid ? '!' : '–');
    input.classList.toggle('is-invalid', invalid);
    row.classList.toggle('is-dirty', raw !== (input.dataset.initial || ''));

    const dirty = $$('tr.is-dirty', book).length;
    const counter = $('[data-dirty-count]', book);
    if (counter) {
      counter.classList.toggle('has-changes', dirty > 0);
      counter.lastChild.textContent = dirty ? ` ${dirty} unsaved change${dirty > 1 ? 's' : ''}` : ' No unsaved changes';
    }
  }

  // Client-side filter for lists and tables.
  function applyFilter(input) {
    const q = input.value.trim().toLowerCase();
    const items = $$(input.dataset.filter);
    let shown = 0;
    items.forEach((item) => {
      const text = (item.dataset.search || item.textContent).toLowerCase();
      const match = !q || text.includes(q);
      item.hidden = !match;
      if (match) shown += 1;
    });
    const scope = input.closest('.card') || document;
    const empty = $('[data-filter-empty]', scope);
    if (empty) empty.hidden = shown > 0 || items.length === 0;
  }

  function updateStrength(input) {
    const meter = $('[data-strength-meter]', input.closest('.field'));
    if (!meter) return;
    const v = input.value;
    let score = 0;
    if (v.length >= 8) score += 1;
    if (/[a-z]/.test(v) && /[A-Z]/.test(v)) score += 1;
    if (/\d/.test(v)) score += 1;
    if (/[^A-Za-z0-9]/.test(v) || v.length >= 12) score += 1;
    meter.dataset.score = v ? Math.max(1, score) : 0;
  }

  /* ------------------------------------------------ GPA calculator */
  function setRing(ring, value, max) {
    const bar = $('.ring-bar', ring);
    const c = parseFloat(bar.dataset.c);
    const pct = Math.max(0, Math.min(1, value / max));
    bar.style.strokeDashoffset = (c * (1 - pct)).toFixed(2);
  }

  function bandFor(bands, value) {
    for (const [floor, label] of bands) if (value >= floor) return label;
    return bands[bands.length - 1][1];
  }

  function recalcGPA(calc) {
    if (!calc) return;
    const points = JSON.parse(calc.dataset.points);
    const bands = JSON.parse(calc.dataset.bands);
    let units = 0;
    let qp = 0;
    $$('[data-gpa-row]', calc).forEach((row) => {
      const u = parseInt($('[name=units]', row).value, 10) || 0;
      const g = $('[name=grade]', row).value;
      const cell = $('[data-row-points]', row);
      row.classList.toggle('is-incomplete', !g);
      if (g && g in points) {
        units += u;
        qp += u * points[g];
        cell.textContent = u * points[g];
      } else {
        cell.textContent = '–';
      }
    });
    const gpa = units ? qp / units : 0;
    const out = (k) => $(`[data-out="${k}"]`, calc);
    const ring = $('[data-ring]', calc);
    if (ring) { setRing(ring, gpa, 5); $('[data-ring-label]', ring).textContent = gpa.toFixed(2); }
    out('units').textContent = units;
    out('qp').textContent = qp;
    out('class').textContent = units ? bandFor(bands, gpa) : 'Pick some grades';

    const include = $('[name=include_prior]', calc);
    const pu = parseInt($('[name=prior_units]', calc).value, 10) || 0;
    const pq = parseInt($('[name=prior_qp]', calc).value, 10) || 0;
    const on = include && include.checked;
    const tu = units + (on ? pu : 0);
    const tq = qp + (on ? pq : 0);
    const projection = out('cgpa').closest('.projection');
    projection.classList.toggle('is-off', !on);
    out('cgpa').textContent = tu ? (tq / tu).toFixed(2) : '—';
    out('cgpa-class').textContent = tu ? bandFor(bands, tq / tu) : '—';
  }

  /* ------------------------------------------------ toasts */
  function dismissToast(toast) {
    if (!toast || toast.classList.contains('leaving')) return;
    toast.classList.add('leaving');
    toast.addEventListener('animationend', () => toast.remove(), { once: true });
    setTimeout(() => toast.remove(), 600);
  }

  /* ------------------------------------------------ hydrate */
  function hydrate() {
    $$('.toast').forEach((toast, i) => {
      const ms = toast.classList.contains('toast-error') ? 7000 : 4500;
      setTimeout(() => dismissToast(toast), ms + i * 400);
    });
    $$('[data-gpa-calc]').forEach(recalcGPA);
    const focus = $('[autofocus]');
    if (focus && window.matchMedia('(min-width: 1024px)').matches) focus.focus();
  }

  hydrate();
})();
