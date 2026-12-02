'use strict';
(() => {
  const { h, clear, md, get, post, put, patch, del, local, until, ago, toast, run, field, copy, icon, clock } = HK;
  const $ = (id) => document.getElementById(id);
  const S = { meta: null, events: [], event: null, dashboard: null, timer: null, offset: 0 };
  const TABS = [['overview', 'Overview'], ['setup', 'Setup'], ['access', 'Access & keys'], ['people', 'People'], ['questions', 'Questions'],
    ['teams', 'Teams & judging'], ['learning', 'Learning'], ['activity', 'Activity']];
  const ZONES = ['UTC', 'America/Los_Angeles', 'America/Denver', 'America/Chicago', 'America/New_York', 'America/Sao_Paulo', 'Europe/London',
    'Europe/Berlin', 'Europe/Paris', 'Africa/Nairobi', 'Asia/Kolkata', 'Asia/Kathmandu', 'Asia/Singapore', 'Asia/Tokyo', 'Australia/Sydney'];
  const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const now = () => Date.now() / 1000 + S.offset;

  /* ---------------- sign-in ---------------- */
  // GitHub sign-in returns to /organize?signin=CODE when it did not sign anyone in.
  const SIGNIN_ERRORS = {
    'not-organizer': (login) => `The GitHub account ${login || 'you used'} is not an organizer on this server. An organizer can add it with: `
      + `researchrelay hackathon organizer add --github ${login || 'USERNAME'}`,
    cancelled: () => 'GitHub sign-in was cancelled.',
    expired: () => 'That sign-in expired or was started in another browser. Try again.',
    failed: () => "GitHub did not complete the sign-in. Try again; if it keeps failing, check this server's GitHub OAuth app settings.",
    unavailable: () => "Could not reach GitHub from the server. Check the server's internet connection and try again.",
    unconfigured: () => 'GitHub sign-in is not set up on this server. Use an organizer key.',
  };
  const query = new URLSearchParams(window.location.search);
  let signinError = SIGNIN_ERRORS[query.get('signin')] ? SIGNIN_ERRORS[query.get('signin')](query.get('login')) : '';
  if (query.has('signin')) history.replaceState(null, '', window.location.pathname + window.location.hash);
  let keyChosen = false;

  function showLogin(github, callback) {
    $('login').hidden = false;
    $('app').hidden = true;
    $('github-signin').hidden = !github;
    $('github-setup').hidden = github;
    $('github-setup-address').hidden = Boolean(callback);
    $('github-callback').textContent = callback || 'https://YOUR-ADDRESS/api/org/github/callback';
    $('login-form').hidden = github && !keyChosen;
    $('show-key').hidden = keyChosen;
    if (signinError) {
      $('login-error').textContent = signinError;
      $('login-error').hidden = false;
      signinError = '';
    }
    ($('login-form').hidden ? $('github-link') : $('key')).focus();
  }

  async function start() {
    let github = false, callback = '';
    try {
      const session = await get('/api/org/session');
      github = Boolean(session.github);
      callback = session.github_callback || '';
      const me = session.organizer;
      if (!me) throw new Error('signed out');
      S.meta = await get('/api/meta');
      $('who').textContent = me.name;
      $('logout').hidden = false;
      $('login').hidden = true;
      $('app').hidden = false;
      await loadEvents();
      route();
    } catch (error) {
      showLogin(github, callback);
    }
  }

  $('show-key').addEventListener('click', () => {
    keyChosen = true;
    $('login-form').hidden = false;
    $('show-key').hidden = true;
    $('key').focus();
  });

  $('login-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('login-error').hidden = true;
    try { await post('/api/org/login', { key: $('key').value }); $('key').value = ''; start(); }
    catch (error) { $('login-error').textContent = error.message; $('login-error').hidden = false; }
  });
  $('logout').addEventListener('click', async () => { await post('/api/org/logout'); window.location.reload(); });
  $('new-event').prepend(icon('plus'));
  $('new-event').addEventListener('click', newEvent);
  document.querySelectorAll('[data-route]').forEach((b) => b.addEventListener('click', () => { window.location.hash = b.dataset.route; }));
  document.addEventListener('click', (e) => {
    document.querySelectorAll('details.menu[open]').forEach((menu) => { if (!menu.contains(e.target)) menu.open = false; });
  });

  async function loadEvents() {
    S.events = await get('/api/org/events');
    const current = (window.location.hash.match(/^#event\/([^/]+)/) || [])[1];
    const view = window.location.hash.slice(1).split('/')[0];
    document.querySelectorAll('[data-route]').forEach((b) => b.setAttribute('aria-current', String(b.dataset.route === view)));
    clear($('event-list'), S.events.length ? S.events.map((e) => h('button', { type: 'button', class: 'nav-item', 'aria-current': String(e.id === current),
      onclick: () => { window.location.hash = `event/${e.id}/overview`; } },
    h('span', { class: `dot ${e.status}`, title: e.status }),
    h('span', { class: 'grow' }, h('strong', { text: e.name }), h('small', { class: 'muted', text: `${e.type_label} · ${plural(e.participants, 'person').replace('persons', 'people')}` })),
    e.escalated ? h('span', { class: 'count', title: 'Questions waiting for an organizer', text: e.escalated }) : null))
      : h('p', { class: 'muted', text: 'No events yet.' }));
    // Keep the open event's Questions tab count current as well.
    const tab = document.querySelector('#content .tabs a[href$="/questions"]');
    const listed = S.event && S.events.find((x) => x.id === S.event.id);
    if (tab && listed) {
      const badge = tab.querySelector('.count');
      if (badge) badge.remove();
      if (listed.escalated) tab.appendChild(h('span', { class: 'count', 'aria-label': `${listed.escalated} waiting`, text: listed.escalated }));
    }
  }

  function route() {
    clearInterval(S.timer);
    const [view, id, tab] = window.location.hash.slice(1).split('/');
    if (view === 'event' && id) openEvent(id, tab || 'overview');
    else if (view === 'library') library(id);
    else if (view === 'playbook') playbook();
    else if (S.events.length) window.location.hash = `event/${S.events[0].id}/overview`;
    else {
      clear($('content'), h('div', { class: 'card stack' }, h('p', { class: 'eyebrow', text: 'Welcome' }), h('h1', { text: 'Run your first event' }),
        h('p', { text: 'Create an event, choose what to teach and when, share the join code, and the agent runs the day: it teaches, answers questions, supervises, judges and learns from feedback.' }),
        h('ol', { class: 'steps' }, [['Set it up', 'Event type, lessons, schedule, tracks and the agent\'s model.'], ['Go live', 'Put the join code on the projector screen.'],
          ['Watch the agent work', 'Step in only for the questions it passes to you.']].map(([title, text]) =>
          h('li', {}, h('span', { class: 'marker' }), h('div', {}, h('div', { class: 'step-title', text: title }), h('div', { class: 'step-when', text })), h('span')))),
        h('div', {}, h('button', { class: 'btn primary large', onclick: newEvent }, icon('plus'), 'Create an event'))));
    }
  }
  window.addEventListener('hashchange', () => { loadEvents(); route(); });

  /* ---------------- new event ---------------- */
  function newEvent() {
    const name = h('input', { type: 'text', maxlength: '120', placeholder: 'Agents Hack Day' });
    const types = Object.entries(S.meta.event_types);
    const kind = h('div', { role: 'radiogroup' }, types.map(([id, t], i) => h('label', { class: 'choice-card' },
      h('input', { type: 'radio', name: 'kind', value: id, checked: id === 'hackathon' || (i === 0 && !S.meta.event_types.hackathon) }),
      h('span', {}, h('strong', { text: t.label }), h('small', { class: 'muted', text: t.description })))));
    const tomorrow = new Date(Date.now() + 86400000); tomorrow.setHours(9, 0, 0, 0);
    const pad = (n) => String(n).padStart(2, '0');
    const startValue = `${tomorrow.getFullYear()}-${pad(tomorrow.getMonth() + 1)}-${pad(tomorrow.getDate())}T09:00`;
    const startInput = h('input', { type: 'datetime-local', value: startValue });
    const zone = zoneInput(Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC');
    const description = h('textarea', { maxlength: '2000', placeholder: 'One or two sentences participants see when they join.' });
    const create = h('button', { class: 'btn primary', text: 'Create event' });
    const box = HK.dialog('New event', h('div', {}, field('Name', name), h('fieldset', {}, h('legend', {}, h('strong', { text: 'Event type' })), kind),
      h('div', { class: 'grid two' }, field('Starts (kickoff)', startInput, 'The default schedule is built around this time; edit it afterwards.'), field('Time zone', zone)),
      field('Description', description)), [create]);
    name.focus();
    create.addEventListener('click', async () => {
      const event = await run(create, () => post('/api/org/events', { name: name.value, kind: (kind.querySelector('input:checked') || {}).value,
        start: startInput.value, timezone: zoneValue(zone), description: description.value }), 'Event created');
      if (event) { box.close(); await loadEvents(); window.location.hash = `event/${event.id}/setup`; }
    });
  }

  function zoneInput(value) {
    const id = `zones-${Math.random().toString(36).slice(2, 7)}`;
    const input = h('input', { type: 'text', list: id, value });
    return h('span', {}, input, h('datalist', { id }, ZONES.map((z) => h('option', { value: z }))));
  }
  const zoneValue = (wrapper) => wrapper.querySelector('input').value;

  /* ---------------- event workspace ---------------- */
  async function openEvent(id, tab) {
    try { S.event = await get(`/api/org/events/${id}`); } catch (error) { toast(error.message, 'err'); window.location.hash = ''; return; }
    const e = S.event;
    S.offset = e.phase.now - Date.now() / 1000;
    const listed = S.events.find((x) => x.id === id) || {};
    const visible = TABS.filter(([t]) => t !== 'teams' || e.features.teams);
    const content = clear($('content'),
      h('div', { class: 'card-head' },
        h('div', { class: 'grow' }, h('p', { class: 'eyebrow', text: e.type_label }), h('h1', { text: e.name }),
          h('div', { class: 'row' }, statusBadge(e.status), e.paused ? h('span', { class: 'badge warn', text: 'automation paused' }) : null,
            h('small', { class: 'muted', text: phaseText(e.phase, e.status) }))),
        h('div', { class: 'row' },
          h('button', { class: 'btn', onclick: () => copy(joinUrl(e)), title: 'Copy the link participants open to join' }, icon('link'), 'Copy join link'),
          h('button', { class: 'btn primary', onclick: present, title: 'A full-screen join screen for the projector' }, icon('screen'), 'Present'))),
      h('nav', { class: 'tabs', role: 'tablist', 'aria-label': 'Event sections' }, visible.map(([t, label]) => h('a', { class: 'tab', role: 'tab', href: `#event/${id}/${t}`,
        'aria-selected': String(t === tab) }, label, t === 'questions' && listed.escalated ? h('span', { class: 'count', 'aria-label': `${listed.escalated} waiting`, text: listed.escalated }) : null))),
      h('div', { id: 'tab' }));
    content.focus({ preventScroll: true });
    const views = { overview, setup, access, people, questions, teams, learning: learningTab, activity };
    await (views[tab] || overview)();
  }

  const joinUrl = (e) => e.join_url || `${window.location.origin}/?code=${encodeURIComponent(e.join_code)}`;

  function statusBadge(status) {
    return h('span', { class: `badge ${{ live: 'ok', draft: '', ended: 'warn', archived: '' }[status]}` }, h('span', { class: `dot ${status}` }), status);
  }

  function phaseText(phase, status) {
    if (status === 'ended' || status === 'archived') return 'The event has ended';
    if (phase.phase) return `Now: ${phase.phase.title}, ends in ${until(phase.phase.end, phase.now)}`;
    if (phase.next) return `${phase.state === 'upcoming' ? 'Starts' : 'Next'}: ${phase.next.title} ${local(phase.next.start, S.event.timezone)}`;
    return 'Schedule finished';
  }

  const tabBox = () => $('tab');
  const base = () => `/api/org/events/${S.event.id}`;
  const card = (title, ...children) => h('div', { class: 'card' }, title ? h('h2', { text: title }) : null, ...children);

  /* ---------------- overview ----------------
     The page is built once; every few seconds only the live parts are repainted, so drafts in the announcement form survive. */
  async function overview() {
    const slots = {};
    for (const name of ['status', 'tiles', 'attention', 'timeline', 'lessons', 'activity', 'join', 'model', 'announcements']) slots[name] = h('div');
    const box = clear(tabBox(), h('div', { class: 'stack' }, slots.status, slots.tiles, slots.attention,
      h('div', { class: 'columns' },
        h('div', {}, slots.timeline, slots.lessons, slots.activity),
        h('div', {}, slots.join, slots.model, announceForm(), slots.announcements))));
    const eventId = S.event.id;
    const refresh = async () => {
      const [d, posted] = await Promise.all([get(`${base()}/dashboard`), get(`${base()}/announcements`)]);
      if (!S.event || S.event.id !== eventId) return;
      S.dashboard = d;
      paintOverview(slots, d, posted);
    };
    await refresh();
    clearInterval(S.timer);
    S.timer = setInterval(() => {
      if (document.hidden || !window.location.hash.endsWith('/overview') || document.querySelector('.present')) return;
      refresh().then(loadEvents).catch(() => {});
    }, 8000);
    return box;
  }

  function paintOverview(slots, d, posted) {
    const e = d.event;
    const c = d.counts;
    clear(slots.status, statusActions(e));
    clear(slots.tiles, h('div', { class: 'tiles' }, [['Participants', c.participants], ['Active now', c.active], ['Need an organizer', c.escalated, c.escalated > 0],
      ['Teams', c.teams], ['Submissions', c.submissions], ['Agent jobs waiting', c.jobs_waiting]].map(([label, value, warn]) =>
      h('div', { class: `tile ${warn ? 'warn' : ''}` }, h('div', { class: 'value', text: value }), h('div', { class: 'label', text: label })))));
    clear(slots.attention, alerts(d.alerts), insights(d.insights));
    clear(slots.timeline, timeline(d.timeline));
    clear(slots.lessons, lessonProgress(d.modules, c.participants));
    clear(slots.activity, card('Recent activity', activityList(d.activity.slice(0, 12))));
    clear(slots.join, h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'Join code' }),
      e.join_open ? h('span', { class: 'badge ok', text: 'joining open' }) : h('span', { class: 'badge warn', text: 'joining closed' })),
    h('p', { class: 'code-big', text: e.join_code }),
    h('div', { class: 'row' }, h('button', { class: 'btn small', onclick: () => copy(e.join_code) }, icon('copy'), 'Copy code'),
      h('button', { class: 'btn small', onclick: () => copy(joinUrl(e)) }, icon('link'), 'Copy join link'),
      h('button', { class: 'btn small', onclick: present }, icon('screen'), 'Present')),
    e.status === 'draft' ? h('p', { class: 'muted', text: 'Participants can join once the event is live.' }) : null));
    const usage = d.usage;
    const share = usage.budget_hour ? usage.calls_hour / usage.budget_hour : 0;
    const bar = h('div', { class: 'progress thin' }, h('span'));
    bar.firstChild.style.width = `${Math.min(100, Math.round(share * 100))}%`;
    clear(slots.model, h('div', { class: 'card stack tight' }, h('div', { class: 'card-head' }, h('h2', { text: 'Agent model' }),
      h('a', { class: 'btn small ghost', href: `#event/${e.id}/access` }, 'Change')),
    h('p', {}, h('strong', { text: S.meta.providers[e.model.provider].label }), e.model.model ? ` · ${e.model.model}` : ''),
    e.model.provider === 'offline' ? h('p', { class: 'notice warn', text: 'No model connected: the agent uses built-in rules. Connect one under Access & keys.' })
      : h('div', { class: 'stack tight' }, bar, h('small', { class: 'muted', text: `${usage.calls_hour} of ${usage.budget_hour} calls this hour · ${usage.calls_total} total · ${usage.failures_hour} failed this hour` }))));
    clear(slots.announcements, card('Posted announcements', posted.length ? h('ul', { class: 'list' }, posted.slice(0, 8).map((a) => h('li', { class: 'stack tight' },
      h('div', { class: 'row between nowrap' }, h('strong', { text: a.title }),
        h('button', { class: 'btn small ghost icon-only', 'aria-label': `Delete announcement ${a.title}`, title: 'Delete', onclick: async () => {
          if (confirm(`Delete the announcement "${a.title}"? Participants stop seeing it.`) && await run(null, () => del(`${base()}/announcements/${a.id}`), 'Deleted')) {
            overviewRefresh();
          }
        } }, icon('trash'))),
      h('small', { class: 'muted', text: `${a.author === 'agent' ? S.event.settings.agent_name : 'Organizers'} · ${ago(a.created_at)}` }), md(a.body))))
      : h('p', { class: 'muted', text: 'Nothing posted yet. The agent announces each phase as it starts.' })));
  }

  function overviewRefresh() {
    if (!window.location.hash.endsWith('/overview')) return;
    const scroll = window.scrollY;
    openEvent(S.event.id, 'overview').then(() => window.scrollTo(0, scroll));
  }

  function statusActions(e) {
    const actions = [];
    const set = (status, label, cls, confirmText, iconName) => {
      const b = h('button', { class: `btn ${cls || ''}` }, iconName ? icon(iconName) : null, label);
      b.addEventListener('click', async () => {
        if (confirmText && !confirm(confirmText)) return;
        if (await run(b, () => post(`${base()}/status`, { status }), `Event ${status}`)) { await loadEvents(); openEvent(e.id, 'overview'); }
      });
      return b;
    };
    if (e.status === 'draft') actions.push(set('live', 'Go live', 'primary', 'Go live? Participants can join with the code and the agent starts following the schedule.', 'play'));
    if (e.status === 'live') {
      const pause = h('button', { class: 'btn' }, icon(e.paused ? 'play' : 'pause'), e.paused ? 'Resume automation' : 'Pause automation');
      pause.addEventListener('click', async () => { if (await run(pause, () => post(`${base()}/pause`, { paused: !e.paused }))) openEvent(e.id, 'overview'); });
      actions.push(pause, set('ended', 'End event', 'danger', 'End the event now? Lessons become read-only for participants.'));
    }
    if (e.status === 'ended') actions.push(set('archived', 'Archive'));

    const more = [];
    const clone = h('button', { class: 'btn', type: 'button' }, icon('copy'), 'Create next edition');
    clone.addEventListener('click', () => {
      const name = h('input', { type: 'text', value: `${e.name} (next)` });
      const startInput = h('input', { type: 'datetime-local' });
      const go = h('button', { class: 'btn primary', text: 'Create' });
      const box = HK.dialog('Next edition', h('div', {}, h('p', { class: 'muted', text: 'Copies the schedule shape, lessons, tracks, settings, model, resources and this edition\'s FAQ.' }),
        field('Name', name), field(`Kickoff (${e.timezone})`, startInput)), [go]);
      go.addEventListener('click', async () => {
        const created = await run(go, () => post(`${base()}/clone`, { name: name.value, start: startInput.value }), 'Created');
        if (created) { box.close(); await loadEvents(); window.location.hash = `event/${created.id}/setup`; }
      });
    });
    more.push(clone, h('a', { class: 'btn', href: `${base()}/export`, download: `${e.id}.json` }, icon('download'), 'Export all data (JSON)'));
    if (e.status === 'archived' || e.status === 'draft') {
      const remove = h('button', { class: 'btn danger', type: 'button' }, icon('trash'), 'Delete event');
      remove.addEventListener('click', async () => {
        if (!confirm('Delete this event and all its data? This cannot be undone.')) return;
        if (await run(remove, () => del(base()), 'Deleted')) { window.location.hash = ''; loadEvents(); }
      });
      more.push(remove);
    }
    const menu = h('details', { class: 'menu' }, h('summary', { class: 'btn', 'aria-label': 'More actions' }, icon('more'), 'More'), h('div', { class: 'menu-items' }, more));
    const phase = e.phase;
    const over = e.status === 'ended' || e.status === 'archived';
    const live = !over && phase.phase ? `${phase.phase.title} · ends in ${until(phase.phase.end, phase.now)}` : phaseText(phase, e.status);
    const eyebrow = e.status === 'draft' ? 'Draft' : over ? 'Finished' : phase.phase ? 'Happening now' : 'Schedule';
    return h('div', { class: 'card row between' },
      h('div', { class: 'grow' }, h('p', { class: 'eyebrow', text: eyebrow }), h('strong', { text: live }),
        e.status === 'draft' ? h('p', { class: 'muted', text: 'Set it up under Setup and Access & keys, then go live.' }) : null),
      h('div', { class: 'row' }, actions, menu));
  }

  function alerts(items) {
    if (!items.length) return null;
    const ackAll = h('button', { class: 'btn small', text: 'Mark all read' });
    ackAll.addEventListener('click', async () => { if (await run(ackAll, () => post(`${base()}/alerts/ack`, {}))) overviewRefresh(); });
    return h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', {}, 'Needs attention ', h('span', { class: 'count', text: items.length })), ackAll),
      h('ul', { class: 'list' }, items.map((a) => h('li', { class: 'row between nowrap' }, h('span', { class: 'grow' }, h('span', { class: `badge ${a.level === 'error' ? 'err' : 'warn'}`, text: a.level }), ' ', a.summary),
        h('span', { class: 'row nowrap' }, h('small', { class: 'muted', text: ago(a.created_at) }),
          h('button', { class: 'btn small ghost', text: 'Dismiss', onclick: async () => { await post(`${base()}/alerts/ack`, { id: a.id }); overviewRefresh(); } }))))));
  }

  function insights(items) {
    if (!items.length) return null;
    return h('div', { class: 'card' }, h('h2', {}, icon('spark'), ' From the agent'), h('ul', { class: 'list' }, items.map((i) => {
      const body = i.body || {};
      const decide = (approve) => run(null, () => post(`${base()}/insights/${i.id}`, { approve }), approve ? 'Done' : 'Dismissed').then(overviewRefresh);
      return h('li', { class: 'stack tight' }, h('div', { class: 'row between' }, h('strong', { text: i.title }), h('span', { class: 'badge', text: i.kind })),
        body.summary ? md(body.summary) : null,
        body.suggestions ? h('ul', {}, body.suggestions.map((s) => h('li', { text: s }))) : null,
        i.kind === 'retrospective' ? retro(body) : null,
        i.status === 'open' ? h('div', { class: 'row' }, i.action && i.action.type ? h('button', { class: 'btn small primary', text: i.action.type === 'announce' ? 'Post it' : 'Send nudge', onclick: () => decide(true) }) : null,
          h('button', { class: 'btn small', text: i.action && i.action.type ? 'Dismiss' : 'Got it', onclick: () => decide(false) })) : null);
    })));
  }

  function retro(body) {
    const list = (title, items) => items && items.length ? h('div', {}, h('h4', { text: title }), h('ul', {}, items.map((x) => h('li', { text: x })))) : null;
    return h('div', { class: 'grid two' }, list('Went well', body.went_well), list('Improve', body.improve), list('Next time', body.next_time));
  }

  function timeline(items) {
    const t = now();
    const nextDue = items.findIndex((m) => m.status === 'scheduled');
    return h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'What the agent does, and when' }),
      h('small', { class: 'muted', text: `Times in ${S.event.timezone}` })),
    h('ol', { class: 'steps' }, items.map((m, index) => {
      const runNow = h('button', { class: 'btn small ghost', text: m.status === 'scheduled' ? 'Run now' : 'Run again' });
      runNow.addEventListener('click', async () => { if (confirm(`Run "${m.label}" now?`) && await run(runNow, () => post(`${base()}/milestones/${encodeURIComponent(m.key)}/run`), 'Started')) setTimeout(overviewRefresh, 1500); });
      const state = m.status === 'done' ? 'done' : m.status === 'skipped' ? 'skipped' : m.status === 'started' || (index === nextDue && m.due <= t + 600) ? 'now' : '';
      return h('li', { class: state }, h('span', { class: 'marker' }, m.status === 'done' ? icon('check') : null),
        h('div', {}, h('div', { class: 'step-title', text: m.label }),
          h('div', { class: 'step-when' }, local(m.due, S.event.timezone), m.status === 'scheduled' && m.due > t ? ` · in ${until(m.due, t)}` : '')),
        h('span', { class: 'row nowrap' }, m.status !== 'scheduled' ? h('span', { class: `badge ${{ done: 'ok', started: 'accent', skipped: 'warn' }[m.status] || ''}`, text: m.status }) : null,
          S.event.status === 'live' ? runNow : null),
        m.note ? h('div', { class: 'step-note', text: m.note }) : null);
    })));
  }

  function lessonProgress(modules, participants) {
    if (!modules.length) return card('Lessons', h('p', { class: 'muted', text: 'No lessons selected. Choose them under Setup.' }));
    return card('Lessons', h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, h('th', { text: 'Lesson' }), h('th', { text: 'Completed' }), h('th', { class: 'num', text: 'In progress' }), h('th', { class: 'num', text: 'Pass rate' }))),
      h('tbody', {}, modules.map((m) => {
        const bar = h('div', { class: 'progress thin' }, h('span'));
        bar.firstChild.style.width = `${participants ? Math.round(100 * m.completed / participants) : 0}%`;
        return h('tr', {}, h('td', { text: m.title }), h('td', {}, h('div', { class: 'bar-cell' }, bar, h('small', { class: 'muted', text: `${m.completed}/${participants}` }))),
          h('td', { class: 'num', text: m.active }), h('td', { class: 'num', text: m.pass_rate === null ? '—' : `${Math.round(m.pass_rate * 100)}%` }));
      })))));
  }

  function announceForm() {
    const title = h('input', { type: 'text', maxlength: '120', placeholder: 'Lunch is here' });
    const body = h('textarea', { maxlength: '5000', placeholder: 'Markdown is supported.' });
    const send = h('button', { class: 'btn primary', type: 'submit' }, icon('bell'), 'Post announcement');
    const form = h('form', { class: 'card' }, h('h2', { text: 'Announce to everyone' }), field('Title', title), field('Message', body), h('div', { class: 'row end' }, send));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (await run(send, () => post(`${base()}/announcements`, { title: title.value, body: body.value }), 'Posted')) { title.value = ''; body.value = ''; overviewRefresh(); }
    });
    return form;
  }

  function activityList(items) {
    return items.length ? h('ul', { class: 'list compact feed' }, items.map((a) => h('li', { class: a.level },
      h('span', { class: `who ${a.actor}`, text: a.actor }), h('span', { class: 'grow', text: a.summary }), h('span', { class: 'when', text: ago(a.created_at) }))))
      : h('p', { class: 'muted', text: 'Nothing yet.' });
  }

  /* ---------------- projector screen ---------------- */
  function present() {
    const e = S.event;
    if (!e || document.querySelector('.present')) return;
    const url = joinUrl(e);
    let shown;
    try { const parsed = new URL(url); shown = `${parsed.host}${parsed.pathname === '/' ? '' : parsed.pathname}`; } catch (error) { shown = url; }
    const qr = HKQR.svg(url, `QR code for ${url}`);
    const phaseBox = h('div', { class: 'big' });
    const phaseLabel = h('div', { class: 'label', text: 'Now' });
    const clockBox = h('div', { class: 'big', text: '—' });
    const clockLabel = h('div', { class: 'label', text: 'Time left' });
    const people = h('div', { class: 'big', text: '—' });
    const closedNote = h('p', { class: 'label' });
    const fullscreen = h('button', { class: 'btn', type: 'button' }, icon('expand'), 'Full screen');
    const close = h('button', { class: 'btn', type: 'button' }, icon('x'), 'Close');
    const overlay = h('div', { class: 'present', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Projector screen' },
      h('div', { class: 'present-top' }, h('div', { class: 'label', text: e.type_label }), h('div', { class: 'row' }, fullscreen, close)),
      h('div', { class: 'present-main' },
        h('div', {}, h('h1', { text: e.name }), h('div', { class: 'label', text: 'Join at' }), h('div', { class: 'url', text: shown }),
          h('div', { class: 'label', text: 'with the event code' }), h('div', { class: 'code', text: e.join_code }), closedNote),
        qr ? h('div', { class: 'qr' }, qr) : null),
      h('div', { class: 'present-bottom' }, h('div', {}, phaseLabel, phaseBox), h('div', {}, clockLabel, clockBox), h('div', {}, h('div', { class: 'label', text: 'People joined' }), people)));
    let phase = e.phase;
    const paint = () => {
      const t = now();
      phaseLabel.textContent = phase.phase ? 'Now' : phase.next ? 'Up next' : 'Schedule';
      phaseBox.textContent = phase.phase ? phase.phase.title : phase.next ? phase.next.title : 'Finished';
      const target = phase.phase ? phase.phase.end : phase.next ? phase.next.start : null;
      clockLabel.textContent = phase.phase ? 'Time left' : 'Starts in';
      clockBox.textContent = target ? clock(target - t) : '—';
    };
    const refresh = async () => {
      try {
        const d = await get(`${base()}/dashboard`);
        phase = d.event.phase;
        S.offset = phase.now - Date.now() / 1000;
        people.textContent = d.counts.participants;
        closedNote.textContent = d.event.status === 'draft' ? 'Joining opens when the event goes live' : d.event.join_open ? '' : 'Joining is closed';
      } catch (error) { /* keep showing the last values */ }
      paint();
    };
    const ticker = setInterval(paint, 1000);
    const poller = setInterval(refresh, 10000);
    const onKey = (event) => { if (event.key === 'Escape' && !document.fullscreenElement) shut(); };
    const shut = () => {
      clearInterval(ticker); clearInterval(poller);
      document.removeEventListener('keydown', onKey);
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      overlay.remove();
    };
    close.addEventListener('click', shut);
    fullscreen.addEventListener('click', () => {
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
      else if (overlay.requestFullscreen) overlay.requestFullscreen().catch(() => toast('Full screen is not available here', 'err'));
    });
    document.addEventListener('keydown', onKey);
    document.body.appendChild(overlay);
    close.focus();
    if (S.dashboard && S.dashboard.event.id === e.id) people.textContent = S.dashboard.counts.participants;
    paint();
    refresh();
  }

  /* ---------------- setup ---------------- */
  async function setup() {
    const e = S.event;
    const modules = await get('/api/org/modules');
    const sections = [['Basics', basics(e)], ['Schedule', scheduleEditor(e)], ['Lessons', curriculum(e, modules)],
      ['Tracks', e.features.submissions ? tracksEditor(e) : null], ['Information', infoEditor(e)], ['Agent', settingsEditor(e)]].filter(([, node]) => node);
    clear(tabBox(), h('div', { class: 'stack' },
      h('nav', { class: 'jump', 'aria-label': 'Setup sections' }, h('span', { text: 'Jump to' }), sections.map(([label, node]) =>
        h('button', { type: 'button', class: 'chip', text: label, onclick: () => node.scrollIntoView({ behavior: 'smooth', block: 'start' }) }))),
      sections.map(([, node]) => node)));
  }

  async function save(button, changes, message) {
    const updated = await run(button, () => patch(base(), changes), message || 'Saved');
    if (updated) { S.event = updated; await loadEvents(); }
    return updated;
  }

  function basics(e) {
    const name = h('input', { type: 'text', maxlength: '120', value: e.name });
    const description = h('textarea', { maxlength: '2000' }); description.value = e.description;
    const kind = h('select', { disabled: e.status !== 'draft' }, Object.entries(S.meta.event_types).map(([id, t]) => h('option', { value: id, text: t.label, selected: id === e.kind })));
    const zone = zoneInput(e.timezone);
    const button = h('button', { class: 'btn primary', text: 'Save basics' });
    button.addEventListener('click', async () => {
      const changes = { name: name.value, description: description.value, timezone: zoneValue(zone) };
      if (kind.value !== e.kind) {
        const anchor = e.schedule.find((p) => p.kind === 'kickoff') || e.schedule.find((p) => p.kind === 'learning') || e.schedule[0];
        changes.kind = kind.value;
        changes.regenerate_start = anchor.start_local;
      }
      if (await save(button, changes)) openEvent(e.id, 'setup');
    });
    return h('div', { class: 'card' }, h('h2', { text: 'Basics' }), field('Name', name), field('Description', description),
      h('div', { class: 'grid two' }, field('Event type', kind, e.status === 'draft' ? 'Changing the type rebuilds the schedule from the kickoff time.' : 'Fixed once the event is live.'),
        field('Time zone', zone, 'All times below are in this zone.')), h('div', { class: 'row end' }, button));
  }

  function scheduleEditor(e) {
    const rows = h('div', {});
    const kinds = Object.entries(S.meta.phase_kinds);
    const addRow = (p) => {
      const title = h('input', { type: 'text', maxlength: '80', value: p.title });
      const kind = h('select', {}, kinds.map(([k, label]) => h('option', { value: k, text: label, selected: k === p.kind })));
      const startInput = h('input', { type: 'datetime-local', value: p.start_local || '' });
      const endInput = h('input', { type: 'datetime-local', value: p.end_local || '' });
      const row = h('div', { class: 'phase-row' }, field('Title', title), field('Kind', kind), field('Starts', startInput), field('Ends', endInput),
        h('button', { class: 'btn small ghost icon-only', type: 'button', 'aria-label': 'Remove phase', title: 'Remove phase', onclick: () => row.remove() }, icon('x')));
      row.read = () => ({ id: p.id || kind.value, title: title.value, kind: kind.value, start_local: startInput.value, end_local: endInput.value });
      rows.appendChild(row);
    };
    e.schedule.forEach(addRow);
    const add = h('button', { class: 'btn small', type: 'button', onclick: () => addRow({ title: '', kind: 'learning', id: `phase-${Date.now() % 100000}` }) }, icon('plus'), 'Add phase');
    const button = h('button', { class: 'btn primary', text: 'Save schedule' });
    button.addEventListener('click', async () => { if (await save(button, { schedule: [...rows.children].map((r) => r.read()) })) openEvent(e.id, 'setup'); });
    const kickoff = h('input', { type: 'datetime-local' });
    const regen = h('button', { class: 'btn small', text: 'Rebuild from template' });
    regen.addEventListener('click', async () => {
      if (!kickoff.value) { toast('Pick a kickoff time first', 'err'); return; }
      if (await save(regen, { regenerate_start: kickoff.value }, 'Schedule rebuilt')) openEvent(e.id, 'setup');
    });
    return h('div', { class: 'card' }, h('h2', { text: 'Schedule' }),
      h('p', { class: 'muted', text: `Times are in ${e.timezone}. The agent announces each phase, forms teams when building starts, runs check-ins and judging, and closes the event at the end.` }),
      rows, h('div', { class: 'row between' }, add, button),
      h('hr', { class: 'divider' }),
      h('details', {}, h('summary', { text: 'Rebuild the schedule from the event type template' }), h('div', { class: 'row' }, field('Kickoff', kickoff), regen)));
  }

  function curriculum(e, all) {
    let selected = [...e.modules];
    const byId = Object.fromEntries(all.map((m) => [m.id, m]));
    const list = h('ol', { class: 'list' });
    const pool = h('ul', { class: 'list' });
    const minutes = h('small', { class: 'muted' });
    const render = () => {
      clear(list, selected.length ? selected.map((id, i) => h('li', { class: 'row between nowrap' }, h('span', { class: 'grow' }, h('strong', { text: `${i + 1}. ${byId[id] ? byId[id].title : id}` }), h('br'),
        h('small', { class: 'muted', text: byId[id] ? `${byId[id].level} · ${byId[id].minutes} min` : 'missing' })),
      h('span', { class: 'row nowrap' },
        h('button', { class: 'btn small ghost icon-only', 'aria-label': 'Move up', text: '↑', disabled: i === 0, onclick: () => { [selected[i - 1], selected[i]] = [selected[i], selected[i - 1]]; render(); } }),
        h('button', { class: 'btn small ghost icon-only', 'aria-label': 'Move down', text: '↓', disabled: i === selected.length - 1, onclick: () => { [selected[i + 1], selected[i]] = [selected[i], selected[i + 1]]; render(); } }),
        h('button', { class: 'btn small ghost', text: 'Preview', onclick: () => previewModule(id) }),
        h('button', { class: 'btn small ghost icon-only', 'aria-label': 'Remove', title: 'Remove', onclick: () => { selected = selected.filter((x) => x !== id); render(); } }, icon('x')))))
        : h('li', { class: 'muted', text: 'Add lessons from the list.' }));
      clear(pool, all.filter((m) => !selected.includes(m.id)).map((m) => h('li', { class: 'row between nowrap' }, h('span', { class: 'grow' }, h('strong', { text: m.title }), ' ',
        h('small', { class: 'muted', text: `${m.level} · ${m.minutes} min${m.source === 'custom' ? ' · custom' : ''}` }), h('br'), h('small', { class: 'muted', text: m.summary })),
      h('span', { class: 'row nowrap' }, h('button', { class: 'btn small ghost', text: 'Preview', onclick: () => previewModule(m.id) }),
        h('button', { class: 'btn small', onclick: () => { selected.push(m.id); render(); } }, icon('plus'), 'Add')))));
      const total = selected.reduce((sum, id) => sum + (byId[id] ? byId[id].minutes : 0), 0);
      minutes.textContent = `${plural(selected.length, 'lesson')} · about ${Math.round(total / 6) / 10} h of material`;
    };
    render();
    const button = h('button', { class: 'btn primary', text: 'Save lessons' });
    button.addEventListener('click', () => save(button, { modules: selected }));
    return h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'What to teach' }), minutes),
      h('p', { class: 'muted', text: 'Participants see these lessons in this order; each learner\'s plan marks lessons below their level as optional. Write your own in the Lesson library.' }),
      h('div', { class: 'grid two' }, h('div', {}, h('h3', { text: 'In this event' }), list), h('div', {}, h('h3', { text: 'Available' }), pool)), h('div', { class: 'row end' }, button));
  }

  async function previewModule(id) {
    const m = await get(`/api/org/modules/${id}`);
    HK.dialog(m.title, h('div', {}, h('p', { class: 'muted', text: `${m.level} · ${m.minutes} min · ${plural(m.checkpoints.length, 'checkpoint')}` }), md(m.summary),
      m.sections.map((s) => h('div', {}, h('h3', { text: `${s.index}. ${s.title}` }), md(s.body, { visuals: true }))),
      h('h3', { text: 'Checkpoints' }), h('ul', {}, m.checkpoints.map((c) => h('li', {}, h('strong', { text: c.question }), ' ',
        h('small', { class: 'muted', text: c.kind === 'choice' ? `answer: ${c.choices[c.answer]}` : `reference: ${c.reference}` }))))));
  }

  function tracksEditor(e) {
    const box = h('div', { class: 'stack' });
    const addTrack = (t) => {
      const title = h('input', { type: 'text', maxlength: '80', value: t.title || '' });
      const brief = h('textarea', { maxlength: '1000' }); brief.value = t.brief || '';
      const criteria = h('div', {});
      const total = h('small', { class: 'muted' });
      const sum = () => { total.textContent = `Weights add up to ${[...criteria.children].reduce((n, r) => n + (Number(r.read().weight) || 0), 0)}`; };
      const addCriterion = (c) => {
        const label = h('input', { type: 'text', maxlength: '40', value: c.label || '' });
        const weight = h('input', { type: 'number', min: '1', max: '100', value: String(c.weight || 10), oninput: () => sum() });
        const guide = h('input', { type: 'text', maxlength: '300', value: c.guide || '' });
        const row = h('div', { class: 'phase-row' }, field('Criterion', label), field('Weight', weight), field('What judges look for', guide), h('span'),
          h('button', { class: 'btn small ghost icon-only', type: 'button', 'aria-label': 'Remove criterion', title: 'Remove criterion', onclick: () => { row.remove(); sum(); } }, icon('x')));
        row.read = () => ({ id: c.id, label: label.value, weight: Number(weight.value), guide: guide.value });
        criteria.appendChild(row);
      };
      (t.rubric || []).forEach(addCriterion);
      sum();
      const heading = h('h3', { text: t.title || 'New track' });
      title.addEventListener('input', () => { heading.textContent = title.value || 'New track'; });
      const trackCard = h('details', { class: 'card flat', open: !t.id }, h('summary', {}, h('span', { class: 'grow' }, heading,
        h('small', { class: 'muted', text: `${plural((t.rubric || []).length, 'criterion').replace('criterions', 'criteria')} · ${t.brief ? t.brief.slice(0, 90) : 'no brief yet'}` }))),
      h('div', { class: 'row end' }, h('button', { class: 'btn small ghost', type: 'button', text: 'Remove track', onclick: () => trackCard.remove() })),
      field('Title', title), field('Brief', brief), h('div', { class: 'row between' }, h('h4', { text: 'Rubric' }), total), criteria,
      h('button', { class: 'btn small', type: 'button', onclick: () => { addCriterion({}); sum(); } }, icon('plus'), 'Criterion'));
      trackCard.read = () => ({ id: t.id, title: title.value, brief: brief.value, rubric: [...criteria.children].map((r) => r.read()) });
      box.appendChild(trackCard);
    };
    e.tracks.forEach(addTrack);
    const button = h('button', { class: 'btn primary', text: 'Save tracks' });
    button.addEventListener('click', async () => { if (await save(button, { tracks: [...box.children].map((c) => c.read()) })) openEvent(e.id, 'setup'); });
    return h('div', { class: 'card stack' }, h('h2', { text: 'Tracks and judging rubric' }), box,
      h('div', { class: 'row between' }, h('button', { class: 'btn small', onclick: () => addTrack({ rubric: [{ label: 'It works', weight: 40 }, { label: 'Usefulness', weight: 30 }, { label: 'Presentation', weight: 30 }] }) },
        icon('plus'), 'Add track'), button));
  }

  function infoEditor(e) {
    const info = h('textarea', { maxlength: '20000', placeholder: '## Logistics\n- Wi-Fi: …\n- Food: …\n\n## Rules\n- …\n\n## FAQ\n- **Can I work alone?** …' });
    info.value = e.info;
    const button = h('button', { class: 'btn primary', text: 'Save information' });
    button.addEventListener('click', () => save(button, { info: info.value }));
    return h('div', { class: 'card' }, h('h2', { text: 'Event information' }),
      h('p', { class: 'muted', text: 'Logistics, rules and FAQ in Markdown. Participants see it on their home page, and the agent answers questions from it, so the more you write here the fewer questions reach you.' }),
      info, h('div', { class: 'row end' }, h('button', { class: 'btn', text: 'Preview', onclick: () => HK.dialog('Event information', md(info.value)) }), button));
  }

  function settingsEditor(e) {
    const s = e.settings;
    const inputs = {};
    const text = (key, max) => (inputs[key] = h('input', { type: 'text', maxlength: String(max), value: s[key] }));
    const area = (key) => { inputs[key] = h('textarea', { maxlength: '600' }); inputs[key].value = s[key]; return inputs[key]; };
    const num = (key, min, max) => (inputs[key] = h('input', { type: 'number', min: String(min), max: String(max), value: String(s[key]) }));
    const flag = (key, label) => { inputs[key] = h('input', { type: 'checkbox', checked: s[key] }); return h('label', { class: 'check' }, inputs[key], h('span', { text: label })); };
    inputs.autonomy = h('select', {}, h('option', { value: 'auto', text: 'Acts on its own', selected: s.autonomy === 'auto' }),
      h('option', { value: 'review', text: 'Proposes; an organizer approves', selected: s.autonomy === 'review' }));
    const button = h('button', { class: 'btn primary', text: 'Save agent settings' });
    button.addEventListener('click', () => {
      const values = {};
      for (const [key, input] of Object.entries(inputs)) values[key] = input.type === 'checkbox' ? input.checked : input.type === 'number' ? Number(input.value) : input.value;
      save(button, { settings: values });
    });
    return h('div', { class: 'card' }, h('h2', { text: 'Agent settings' }),
      h('div', { class: 'grid two' }, field('Agent name', text('agent_name', 40)), field('Supervision actions', inputs.autonomy, 'Nudges and clarifying announcements during the event. Scheduled announcements, tutoring and answers always run.')),
      field('Persona and tone', area('persona')),
      h('div', { class: 'stack tight' },
        flag('learning', 'Learn from this event\'s feedback (updates the shared teaching playbook; worse changes are rolled back automatically)'),
        flag('supervision', 'Model-written supervision: a periodic summary for you and proposed actions'),
        flag('fetch_readme', 'Judging reads each team\'s public GitHub README (code is never run)'),
        flag('require_email', 'Ask participants for an email address'),
        flag('tutor_after_end', 'Keep the tutor and checkpoints open after the event ends')),
      h('hr', { class: 'divider' }),
      h('div', { class: 'grid form' }, field('Supervise every (min)', num('supervise_minutes', 5, 240)), field('Team size min', num('team_min', 1, 10)),
        field('Team size max', num('team_max', 1, 12)), field('Check-in rounds', num('checkin_rounds', 0, 6)), field('Veto window (min)', num('veto_minutes', 0, 1440)),
        field('Model calls / hour', num('budget_calls_per_hour', 0, 100000)), field('Model calls total', num('budget_calls_total', 0, 10000000)),
        field('Tutor messages / person / hour', num('participant_messages_per_hour', 1, 1000))),
      h('div', { class: 'row end' }, button));
  }

  /* ---------------- access & keys ---------------- */
  function access() {
    const e = S.event;
    const open = h('input', { type: 'checkbox', checked: e.join_open });
    const expires = h('input', { type: 'datetime-local', value: e.join_expires_local || '' });
    const max = h('input', { type: 'number', min: '1', value: e.max_participants ? String(e.max_participants) : '' });
    const saveAccess = h('button', { class: 'btn primary', text: 'Save access' });
    saveAccess.addEventListener('click', async () => {
      const updated = await run(saveAccess, () => put(`${base()}/access`, { join_open: open.checked, join_expires: expires.value || null, max_participants: max.value ? Number(max.value) : null }), 'Saved');
      if (updated) S.event = updated;
    });
    const rotate = h('button', { class: 'btn danger small' }, icon('refresh'), 'Generate a new code');
    rotate.addEventListener('click', async () => {
      if (!confirm('Generate a new join code? The current code stops working; people who already joined are not affected.')) return;
      if (await run(rotate, () => post(`${base()}/code/rotate`), 'New code generated')) openEvent(e.id, 'access');
    });

    const providers = S.meta.providers;
    const provider = h('select', {}, Object.entries(providers).map(([id, p]) => h('option', { value: id, text: p.label, selected: id === e.model.provider })));
    const model = h('input', { type: 'text', maxlength: '200', value: e.model.model || '', placeholder: 'claude-opus-5-5' });
    const baseUrl = h('input', { type: 'url', maxlength: '500', value: e.model.base_url || '' });
    const key = h('input', { type: 'password', maxlength: '4000', autocomplete: 'off', placeholder: e.model.has_key ? `stored: ${e.model.key_hint}` : 'paste the API key' });
    const clearKey = h('input', { type: 'checkbox' });
    const hints = h('p', { class: 'notice' });
    const modelField = field('Model', model), urlField = field('Endpoint URL', baseUrl), keyField = field('API key', key, 'Stored encrypted on this server; never shown to participants or sent anywhere except the provider.');
    const sync = () => {
      const p = providers[provider.value];
      urlField.hidden = !p.needs_url && provider.value !== 'anthropic';
      keyField.hidden = provider.value === 'offline' || provider.value === 'claude-cli';
      modelField.hidden = provider.value === 'offline';
      model.placeholder = { anthropic: 'claude-opus-5-5 (default)', 'azure-openai': 'your deployment name', openai: 'model id', 'openai-compatible': 'model name', 'claude-cli': 'optional model alias' }[provider.value] || '';
      baseUrl.placeholder = { 'azure-openai': 'https://YOUR-RESOURCE.openai.azure.com', 'openai-compatible': 'http://127.0.0.1:11434/v1', anthropic: 'optional; leave empty for the Anthropic API' }[provider.value] || '';
      hints.textContent = { offline: 'No model: the agent teaches from the lesson text and answers from the event information and FAQ, using built-in rules.',
        'claude-cli': 'Uses the Claude Code sign-in of the account running this server. Fine on your own machine; for a shared server prefer an API key.',
        'openai-compatible': 'Any server with an OpenAI-style /chat/completions endpoint, including local ones.',
        anthropic: 'Needs the anthropic Python package on the server: pip install -e ".[anthropic]" in the ResearchRelay folder.' }[provider.value] || '';
      hints.hidden = !hints.textContent;
    };
    provider.addEventListener('change', sync); sync();
    const saveModel = h('button', { class: 'btn primary', text: 'Save model' });
    const testModel = h('button', { class: 'btn', text: 'Test connection' });
    const testResult = h('p', { role: 'status' });
    saveModel.addEventListener('click', async () => {
      const result = await run(saveModel, () => put(`${base()}/model`, { provider: provider.value, model: model.value, base_url: baseUrl.value,
        api_key: key.value || null, clear_key: clearKey.checked }), 'Model saved');
      if (result) { key.value = ''; openEvent(e.id, 'access'); }
    });
    testModel.addEventListener('click', async () => {
      clear(testResult, 'Testing…');
      const result = await run(testModel, () => post(`${base()}/model/test`));
      if (result) clear(testResult, h('span', { class: `badge ${result.ok ? 'ok' : 'err'}`, text: result.ok ? 'connected' : 'failed' }), ' ',
        result.ok ? `${result.model || ''}${result.latency_ms ? ` · ${result.latency_ms} ms` : ''}` : result.error);
    });

    clear(tabBox(), h('div', { class: 'stack' },
      h('div', { class: 'grid two' },
        h('div', { class: 'card' }, h('h2', { text: 'Join code and access' }), h('p', { class: 'code-big', text: e.join_code }),
          h('div', { class: 'row' }, h('button', { class: 'btn small', onclick: () => copy(e.join_code) }, icon('copy'), 'Copy'),
            h('button', { class: 'btn small', onclick: present }, icon('screen'), 'Present'), rotate),
          h('hr', { class: 'divider' }),
          h('label', { class: 'check' }, open, h('span', { text: 'Joining is open' })),
          h('div', { class: 'grid two' }, field('Stop accepting new people at', expires, `Optional, ${e.timezone}`), field('Participant limit', max, 'Optional')),
          h('div', { class: 'row end' }, saveAccess)),
        h('div', { class: 'card' }, h('h2', { text: 'Agent model' }), field('Provider', provider), hints, modelField, urlField, keyField,
          e.model.has_key ? h('label', { class: 'check' }, clearKey, h('span', { text: 'Remove the stored key' })) : null,
          h('div', { class: 'row end' }, testModel, saveModel), testResult)),
      resourcesEditor(e)));
  }

  function resourcesEditor(e) {
    const rows = h('div', { class: 'stack tight' });
    const phases = [['join', 'As soon as they join'], ...e.schedule.map((p) => [p.kind, `When ${p.title} starts`])];
    const addRow = (r) => {
      const label = h('input', { type: 'text', maxlength: '80', value: r.label || '', placeholder: 'Event OpenAI key' });
      const kind = h('select', {}, [['api_key', 'API key'], ['link', 'Link'], ['text', 'Text']].map(([v, t]) => h('option', { value: v, text: t, selected: v === r.kind })));
      const value = h('input', { type: 'password', maxlength: '4000', autocomplete: 'off', placeholder: r.hint ? `stored: ${r.hint}` : 'value' });
      const note = h('input', { type: 'text', maxlength: '500', value: r.note || '', placeholder: 'For example: $5 limit, expires Sunday' });
      const reveal = h('select', {}, phases.map(([v, t]) => h('option', { value: v, text: t, selected: v === (r.reveal_phase || 'join') })));
      const show = r.id ? h('button', { class: 'btn small ghost', type: 'button', text: 'Show', onclick: async () => {
        const result = await run(null, () => post(`${base()}/resources/${r.id}/reveal`)); if (result) HK.dialog(r.label, h('code', { class: 'mono', text: result.value }));
      } }) : null;
      const row = h('div', { class: 'card flat' }, h('div', { class: 'grid form' }, field('Label', label), field('Kind', kind), field('Value', value), field('Shown to participants', reveal)),
        field('Note', note), h('div', { class: 'row end' }, show, h('button', { class: 'btn small ghost', type: 'button', onclick: () => row.remove() }, icon('trash'), 'Remove')));
      row.read = () => ({ id: r.id, label: label.value, kind: kind.value, value: value.value || undefined, note: note.value, reveal_phase: reveal.value });
      rows.appendChild(row);
    };
    e.resources.forEach(addRow);
    const button = h('button', { class: 'btn primary', text: 'Save resources' });
    button.addEventListener('click', async () => { if (await run(button, () => put(`${base()}/resources`, { resources: [...rows.children].map((r) => r.read()) }), 'Saved')) openEvent(e.id, 'access'); });
    return h('div', { class: 'card stack' }, h('h2', { text: 'Resources for participants' }),
      h('p', { class: 'muted', text: 'Shared API keys, credits, links or Wi-Fi details. Values are encrypted at rest and shown only to people who joined this event, from the time you choose.' }),
      rows, h('div', { class: 'row between' }, h('button', { class: 'btn small', onclick: () => addRow({ kind: 'api_key' }) }, icon('plus'), 'Add resource'), button));
  }

  /* ---------------- people ---------------- */
  const PEOPLE_COLUMNS = [['name', 'Name'], ['level', 'Level'], ['team', 'Team'], ['completed', 'Done'], ['current_module', 'Current lesson'],
    ['misses', 'Misses'], ['messages', 'Messages'], ['last_seen', 'Seen']];

  async function people() {
    const [list, teams, modules] = await Promise.all([get(`${base()}/participants`), S.event.features.teams ? get(`${base()}/teams`) : Promise.resolve([]), get('/api/org/modules')]);
    const titles = Object.fromEntries(modules.map((m) => [m.id, m.title]));
    const columns = PEOPLE_COLUMNS.filter(([key]) => key !== 'team' || S.event.features.teams);
    const sort = { key: 'joined_at', dir: 1 };
    const search = h('input', { type: 'search', class: 'search', placeholder: 'Filter by name, email or team', 'aria-label': 'Filter participants' });
    const onlyStuck = h('input', { type: 'checkbox' });
    const body = h('tbody');
    const head = h('tr');
    const t = now();
    const needsHelp = (p) => p.misses >= 3;
    const quiet = (p) => t - p.last_seen > 1800;
    const value = (p, key) => (key === 'current_module' ? titles[p[key]] || p[key] || '' : p[key] ?? '');
    const render = () => {
      const q = search.value.toLowerCase();
      const rows = list.filter((p) => (!q || `${p.name} ${p.email} ${p.team || ''}`.toLowerCase().includes(q)) && (!onlyStuck.checked || needsHelp(p)))
        .sort((a, b) => { const x = value(a, sort.key), y = value(b, sort.key); return (x > y ? 1 : x < y ? -1 : 0) * sort.dir; });
      clear(head, columns.map(([key, label]) => h('th', { class: ['completed', 'misses', 'messages'].includes(key) ? 'num' : '',
        'aria-sort': sort.key === key ? (sort.dir > 0 ? 'ascending' : 'descending') : null },
        h('button', { class: 'sort', type: 'button', onclick: () => { sort.dir = sort.key === key ? -sort.dir : (['completed', 'misses', 'messages', 'last_seen'].includes(key) ? -1 : 1); sort.key = key; render(); } }, label))), h('th'));
      clear(body, rows.length ? rows.map((p) => {
        const team = S.event.features.teams ? h('select', { 'aria-label': `Team for ${p.name}` }, h('option', { value: '', text: '—' }),
          teams.map((x) => h('option', { value: x.id, text: x.name, selected: x.id === p.team_id }))) : null;
        if (team) team.addEventListener('change', () => run(null, () => patch(`${base()}/participants/${p.id}`, { team_id: team.value || null }), 'Moved'));
        return h('tr', {}, h('td', {}, h('strong', { text: p.name }), needsHelp(p) ? h('span', { class: 'badge warn', text: 'needs help' }) : null, h('br'), h('small', { class: 'muted', text: p.email })),
          h('td', { text: p.level }), team ? h('td', {}, team) : null, h('td', { class: 'num', text: p.completed }), h('td', { text: value(p, 'current_module') || '—' }),
          h('td', { class: 'num', text: p.misses }), h('td', { class: 'num', text: p.messages }),
          h('td', { class: 'nowrap' }, h('span', { class: quiet(p) ? 'muted' : '', text: ago(p.last_seen) })),
          h('td', {}, h('button', { class: 'btn small ghost danger icon-only', 'aria-label': `Remove ${p.name}`, title: 'Remove from the event', onclick: async () => {
            if (confirm(`Remove ${p.name} from the event?`) && await run(null, () => del(`${base()}/participants/${p.id}`), 'Removed')) people();
          } }, icon('trash'))));
      }) : h('tr', {}, h('td', { colspan: String(columns.length + 1), class: 'muted center', text: list.length ? 'Nobody matches the filter.' : 'Nobody has joined yet. Share the join code.' })));
    };
    search.addEventListener('input', render);
    onlyStuck.addEventListener('change', render);
    render();
    const csv = () => {
      // Participants type their own names: keep spreadsheet apps from reading a cell as a formula.
      const cell = (x) => `"${String(x ?? '').replace(/^[=+\-@\t\r]/, "'$&").replace(/"/g, '""')}"`;
      const lines = [['name', 'email', 'level', 'team', 'lessons_completed', 'current_lesson', 'missed_checkpoints', 'tutor_messages', 'joined', 'last_seen'].join(',')]
        .concat(list.map((p) => [p.name, p.email, p.level, p.team, p.completed, value(p, 'current_module'), p.misses, p.messages,
          new Date(p.joined_at * 1000).toISOString(), new Date(p.last_seen * 1000).toISOString()].map(cell).join(',')));
      const link = h('a', { href: URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' })), download: `${S.event.id}-participants.csv` });
      document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    };
    const active = list.filter((p) => t - p.last_seen < 600).length;
    clear(tabBox(), h('div', { class: 'card' }, h('div', { class: 'card-head' },
      h('div', {}, h('h2', { text: plural(list.length, 'participant') }), h('small', { class: 'muted', text: `${active} active in the last 10 minutes · ${list.filter(needsHelp).length} need help` })),
      h('div', { class: 'row' }, h('label', { class: 'check' }, onlyStuck, h('span', { text: 'Needs help only' })), search,
        h('button', { class: 'btn small', onclick: csv, disabled: !list.length }, icon('download'), 'CSV'))),
    h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, head), body))));
  }

  /* ---------------- questions ---------------- */
  async function questions(filter) {
    const list = await get(`${base()}/questions`);
    const mode = filter || (list.some((q) => q.status === 'escalated') ? 'escalated' : 'all');
    const badge = { escalated: ['needs you', 'warn'], pending: ['agent answering', 'accent'], answered: ['answered', 'ok'], closed: ['closed', ''] };
    const shown = list.filter((q) => mode === 'all' || q.status === mode);
    const counts = { escalated: list.filter((q) => q.status === 'escalated').length, answered: list.filter((q) => q.status === 'answered').length };
    const filters = h('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Filter questions' }, [['escalated', 'Needs you'], ['answered', 'Answered'], ['all', 'All']].map(([key, label]) =>
      h('button', { type: 'button', class: 'tab', role: 'tab', 'aria-selected': String(key === mode), onclick: () => questions(key) }, label,
        key !== 'all' && counts[key] ? h('span', { class: `count ${key === 'escalated' ? '' : 'quiet'}`, text: counts[key] }) : null)));
    clear(tabBox(), h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'Questions' }), filters),
      shown.length ? h('ul', { class: 'list' }, shown.map((q) => {
        const answer = h('textarea', { maxlength: '5000', placeholder: 'Your answer (Markdown)' });
        const faq = h('input', { type: 'checkbox' });
        const send = h('button', { class: 'btn small primary', text: 'Answer' });
        send.addEventListener('click', async () => { if (await run(send, () => post(`${base()}/questions/${q.id}/answer`, { answer: answer.value, public: faq.checked }), 'Answered')) { await loadEvents(); openEvent(S.event.id, 'questions'); } });
        const close = h('button', { class: 'btn small', text: 'Close', onclick: async () => { await post(`${base()}/questions/${q.id}/close`); await loadEvents(); openEvent(S.event.id, 'questions'); } });
        return h('li', { class: 'stack tight' }, h('div', { class: 'row between nowrap' }, h('strong', { text: q.body }), h('span', { class: `badge ${badge[q.status][1]}`, text: badge[q.status][0] })),
          h('small', { class: 'muted', text: `${q.asker || 'participant'} · ${ago(q.created_at)}${q.public ? ' · in FAQ' : ''}` }),
          q.answer ? h('div', { class: 'notice' }, h('small', { class: 'muted', text: q.answered_by === 'organizer' ? 'Organizer' : 'Agent' }), md(q.answer)) : null,
          q.status === 'escalated' || q.status === 'answered' ? h('details', { open: q.status === 'escalated' }, h('summary', { text: q.status === 'escalated' ? 'Answer' : 'Answer again' }),
            h('div', { class: 'stack tight' }, answer, h('label', { class: 'check' }, faq, h('span', { text: 'Add to the FAQ (everyone sees it, and the agent uses it in future answers)' })),
              h('div', { class: 'row' }, send, close))) : null);
      })) : h('p', { class: 'empty', text: mode === 'escalated' ? 'Nothing waiting for you. The agent is handling the questions.' : 'No questions yet.' })));
    // New questions arrive while the tab is open; refresh unless the organizer is writing an answer.
    clearInterval(S.timer);
    S.timer = setInterval(() => {
      const busy = [...tabBox().querySelectorAll('textarea')].some((t) => t.value.trim() || t === document.activeElement);
      if (!document.hidden && !busy && window.location.hash.endsWith('/questions')) questions(mode).then(loadEvents).catch(() => {});
    }, 15000);
  }

  /* ---------------- teams & judging ---------------- */
  async function teams() {
    const [list, results] = await Promise.all([get(`${base()}/teams`), get(`${base()}/results`)]);
    const form = h('button', { class: 'btn', text: 'Place people without a team now' });
    form.addEventListener('click', async () => { if (await run(form, () => post(`${base()}/teams/form`), 'Teams formed')) teams(); });
    const act = (action, label, cls) => {
      const b = h('button', { class: `btn ${cls || ''}`, text: label });
      b.addEventListener('click', async () => { if (await run(b, () => post(`${base()}/results`, { action }), 'Done')) teams(); });
      return b;
    };
    const stateText = { none: 'Judging has not started', judging: 'The agent is judging', provisional: `Provisional: publishes ${results.due ? local(results.due, S.event.timezone) : 'after the veto window'} unless held`,
      held: 'Held: publish when ready', published: 'Published to participants' }[results.state];
    clear(tabBox(), h('div', { class: 'stack' },
      h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', {}, icon('trophy'), ' Results'), h('div', { class: 'row' },
        results.state !== 'published' ? act('hold', 'Hold') : null, act('rejudge', 'Judge again'), results.state !== 'published' ? act('publish', 'Publish now', 'primary') : null)),
      h('p', { class: `notice ${results.state === 'published' ? 'ok' : ''}`, text: stateText }),
      results.entries.length ? h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, h('tr', {}, ['#', 'Team', 'Project', 'Agent score', 'Final', 'Override'].map((x) => h('th', { text: x })))),
        h('tbody', {}, results.entries.map((r) => {
          const score = h('input', { type: 'number', min: '0', max: '100', step: '0.5', value: r.override_score ?? '', placeholder: 'score', 'aria-label': 'Override score' });
          const note = h('input', { type: 'text', maxlength: '1000', value: r.override_note || '', placeholder: 'reason', 'aria-label': 'Override reason' });
          const saveScore = h('button', { class: 'btn small', text: 'Save', onclick: async () => {
            if (await run(null, () => patch(`${base()}/submissions/${r.submission_id}`, { score: score.value === '' ? null : Number(score.value), note: note.value }), 'Saved')) teams();
          } });
          return h('tr', {}, h('td', { text: r.rank }), h('td', { text: r.team }), h('td', {}, r.repo_url ? h('a', { href: r.repo_url, target: '_blank', rel: 'noopener noreferrer', text: r.title }) : r.title,
            h('br'), h('button', { class: 'btn small ghost', text: 'Review', onclick: () => showReview(r) })),
          h('td', { text: r.agent_score ?? (r.status === 'reviewed' ? '—' : r.status) }), h('td', {}, h('strong', { text: r.score ?? '—' })), h('td', {}, h('div', { class: 'row nowrap' }, score, note, saveScore)));
        })))) : h('p', { class: 'empty', text: 'No submissions yet. Teams submit during building.' })),
      h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: plural(list.length, 'team') }), form),
        list.length ? h('ul', { class: 'list' }, list.map((t) => h('li', { class: 'stack tight' }, h('div', { class: 'row between' }, h('strong', { text: t.name }),
          h('span', { class: 'row' }, h('span', { class: 'badge', text: t.track_id || 'no track' }), h('span', { class: 'mono', text: t.code }))),
        h('span', { class: 'row' }, t.members.length ? t.members.map((m) => h('span', { class: 'badge', text: `${m.name} · ${m.level}` })) : h('small', { class: 'muted', text: 'no members' })),
        t.checkins.length ? h('details', {}, h('summary', { text: `${plural(t.checkins.length, 'check-in')}${t.checkins[0].status === 'blocked' ? ' · blocked' : ''}` }),
          h('div', { class: 'stack tight' }, t.checkins.map((c) => h('div', { class: 'notice' }, md(c.body), c.reply ? h('div', {}, h('strong', { text: 'Agent: ' }), md(c.reply)) : null)))) : null)))
          : h('p', { class: 'empty', text: 'No teams yet. The agent places everyone without a team when building starts.' }))));
  }

  function showReview(r) {
    const review = r.review || {};
    HK.dialog(`${r.team}: ${r.title}`, h('div', {}, r.description ? md(r.description) : null, h('h3', { text: 'Agent review' }),
      review.summary ? md(review.summary) : h('p', { class: 'muted', text: 'Not reviewed yet.' }),
      (review.concerns || []).length ? h('div', { class: 'notice warn' }, h('strong', { text: 'Concerns' }), h('ul', {}, review.concerns.map((c) => h('li', { text: c })))) : null,
      h('ul', {}, (review.scores || []).map((c) => h('li', {}, h('strong', { text: `${c.label}: ${c.score}/10 ` }), c.comment))),
      h('p', { class: 'muted', text: review.readme_fetched ? 'The judge read the repository README.' : 'No README was available to the judge.' })));
  }

  /* ---------------- learning ---------------- */
  async function learningTab() {
    const [data, dashboard] = await Promise.all([get(`${base()}/feedback`),
      S.dashboard && S.dashboard.event.id === S.event.id ? Promise.resolve(S.dashboard) : get(`${base()}/dashboard`)]);
    const stats = dashboard.stats;
    const scopes = ['general', ...S.event.modules];
    const byScope = Object.fromEntries(data.playbook.map((p) => [p.scope, p]));
    clear(tabBox(), h('div', { class: 'stack' },
      h('div', { class: 'tiles five' }, [['Event rating', stats.event_rating ?? '—'], ['Helpful replies', stats.reply_up], ['Unhelpful replies', stats.reply_down],
        ['Checkpoint pass rate', `${Math.round((stats.checkpoint_pass_rate || 0) * 100)}%`], ['Lessons completed', stats.modules_completed]].map(([label, value]) =>
        h('div', { class: 'tile' }, h('div', { class: 'value', text: value }), h('div', { class: 'label', text: label })))),
      h('div', { class: 'card' }, h('h2', { text: 'How the agent learns' }),
        h('p', { text: 'Participants rate tutor replies, answers, lessons and the event. When enough new feedback arrives for a lesson, the agent rewrites its teaching notes for that lesson. A new version stays only if its replies are rated at least as well as the previous version\'s; otherwise it is rolled back automatically. Notes are shared across your events.' }),
        S.event.settings.learning ? null : h('p', { class: 'notice warn', text: 'Learning is turned off for this event (Setup › Agent settings).' })),
      h('div', { class: 'card' }, h('h2', { text: 'Teaching notes' }), h('ul', { class: 'list' }, scopes.map((scope) => playbookRow(scope, byScope[scope])))),
      h('div', { class: 'card' }, h('h2', { text: 'Recent feedback' }), data.recent.length ? h('ul', { class: 'list' }, data.recent.slice(0, 60).map((f) => h('li', {},
        h('div', { class: 'row between' }, h('span', {}, h('span', { class: 'badge', text: f.target_type }), ' ', h('small', { class: 'muted', text: f.scope })),
          h('span', { class: `badge ${(f.target_type === 'message' || f.target_type === 'answer') ? (f.rating > 0 ? 'ok' : 'err') : f.rating >= 4 ? 'ok' : f.rating <= 2 ? 'err' : ''}`,
            text: (f.target_type === 'message' || f.target_type === 'answer') ? (f.rating > 0 ? '👍' : '👎') : `${f.rating}/5` })),
        f.comment ? h('p', { text: f.comment }) : null))) : h('p', { class: 'muted', text: 'No feedback yet.' }))));
  }

  function playbookRow(scope, info) {
    info = info || { notes: [], active_version: 0, pending_feedback: 0, verdict: '' };
    const reflect = h('button', { class: 'btn small', text: 'Reflect now' });
    reflect.addEventListener('click', () => run(reflect, () => post(`/api/org/playbook/${scope}/reflect`, { event_id: S.event.id }), 'Queued; check back in a minute'));
    return h('li', { class: 'stack tight' }, h('div', { class: 'row between' }, h('strong', { text: scope === 'general' ? 'All teaching' : scope }),
      h('span', { class: 'row' }, h('span', { class: 'badge', text: info.active_version ? `v${info.active_version}` : 'no notes' }),
        info.pending_feedback ? h('span', { class: 'badge accent', text: `${info.pending_feedback} new feedback` }) : null,
        info.verdict ? h('span', { class: `badge ${info.verdict.startsWith('kept') ? 'ok' : ''}`, text: info.verdict }) : null)),
    info.notes.length ? h('ul', {}, info.notes.map((n) => h('li', { text: n }))) : h('p', { class: 'muted', text: 'No notes yet.' }),
    h('div', { class: 'row' }, h('button', { class: 'btn small', text: 'History and edit', onclick: () => playbookDialog(scope) }), S.event ? reflect : null));
  }

  async function playbookDialog(scope) {
    const versions = await get(`/api/org/playbook/${scope}`);
    const current = versions.find((v) => v.status === 'active');
    const notes = h('textarea', { maxlength: '4000', placeholder: 'One note per line, for example: Use the USB-C analogy before naming hosts, clients and servers.' });
    notes.value = current ? current.notes.join('\n') : '';
    const saveNotes = h('button', { class: 'btn primary', text: 'Save as new version' });
    const box = HK.dialog(`Teaching notes: ${scope}`, h('div', { class: 'stack' }, field('Active notes', notes, 'Edits take effect immediately and are kept in the history.'),
      h('h3', { text: 'History' }), versions.length ? h('ul', { class: 'list' }, versions.map((v) => h('li', {},
        h('div', { class: 'row between' }, h('strong', { text: `v${v.version} · ${v.author}` }), h('span', { class: 'row' },
          h('span', { class: `badge ${v.status === 'active' ? 'ok' : v.status === 'rolled_back' ? 'err' : ''}`, text: v.status }),
          h('small', { class: 'muted', text: ago(v.created_at) }))),
        v.verdict ? h('small', { class: 'muted', text: v.verdict }) : null,
        h('small', { class: 'muted', text: `replies rated: ${v.ratings.n} (👍 ${v.ratings.up} / 👎 ${v.ratings.down})` }),
        v.rationale ? h('p', { text: v.rationale }) : null, h('ul', {}, v.notes.map((n) => h('li', { text: n }))),
        v.status !== 'active' ? h('button', { class: 'btn small', text: 'Restore this version', onclick: async () => {
          if (await run(null, () => post(`/api/org/playbook/${scope}/rollback`, { version: v.version }), 'Restored')) { box.close(); route(); }
        } }) : null))) : h('p', { class: 'muted', text: 'No versions yet.' })), [saveNotes]);
    saveNotes.addEventListener('click', async () => {
      const list = notes.value.split('\n').map((x) => x.trim()).filter(Boolean);
      if (await run(saveNotes, () => put(`/api/org/playbook/${scope}`, { notes: list }), 'Saved')) { box.close(); route(); }
    });
  }

  /* ---------------- activity ---------------- */
  async function activity() {
    const d = await get(`${base()}/dashboard`);
    clear(tabBox(), h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'Activity log' }),
      h('a', { class: 'btn small', href: `${base()}/export`, download: `${S.event.id}.json` }, icon('download'), 'Export all event data')), activityList(d.activity)));
  }

  /* ---------------- library ---------------- */
  const TEMPLATE = `---
id: my-lesson
title: My lesson
summary: One sentence about what learners get from it.
level: beginner
minutes: 20
topics: [agents]
objectives:
  - First thing learners will be able to do
checkpoints:
  - id: first-check
    section: 1
    kind: choice
    question: A question about section 1?
    choices: [Wrong answer, Right answer, Another wrong answer]
    answer: 1
    explanation: Why the right answer is right.
  - id: own-words
    section: 2
    kind: short
    question: Explain the main idea in your own words.
    reference: A model answer the grader compares against.
    key_points:
      - [first, idea, synonym]
      - [second, point]
    min_points: 1
---
## First section

Lesson text in Markdown.

## Second section

More lesson text.
`;

  async function library(moduleId) {
    S.event = null;
    const modules = await get('/api/org/modules');
    const custom = (m) => m.source === 'custom';
    const edit = async (m) => {
      const full = await get(`/api/org/modules/${m.id}`);
      if (custom(m)) editModule(m.id, full.content);
      else editModule(null, full.content.replace(/^id: .*$/m, `id: ${m.id}-custom`).replace(/^title: (.*)$/m, 'title: $1 (custom)'));
    };
    const remove = async (m) => {
      if (confirm(`Delete ${m.title}? Events using it will skip it.`) && await run(null, () => del(`/api/org/modules/${m.id}`), 'Deleted')) library();
    };
    const row = (m) => h('li', { class: 'row between' },
      h('span', { class: 'grow' },
        h('strong', { text: m.title }), ' ', h('span', { class: `badge ${custom(m) ? 'accent' : ''}`, text: m.source }), h('br'),
        h('small', { class: 'muted', text: `${m.level} · ${m.minutes} min · ${plural(m.sections, 'section')} · ${plural(m.checkpoints, 'checkpoint')}` })),
      h('span', { class: 'row nowrap' },
        h('button', { class: 'btn small ghost', text: 'Preview', onclick: () => previewModule(m.id) }),
        h('button', { class: 'btn small', text: custom(m) ? 'Edit' : 'Duplicate', onclick: () => edit(m) }),
        custom(m) ? h('button', { class: 'btn small ghost danger', text: 'Delete', onclick: () => remove(m) }) : null));
    const content = clear($('content'),
      h('div', { class: 'card-head' }, h('div', {}, h('p', { class: 'eyebrow', text: 'Agent' }), h('h1', { text: 'Lesson library' })),
        h('button', { class: 'btn primary', onclick: () => editModule(null, TEMPLATE) }, icon('plus'), 'New lesson')),
      h('p', { class: 'muted', text: 'Built-in lessons cover agents, tools, context, Agent Skills, MCP, OKF, multi-agent systems and evaluation. Duplicate one to adapt it, or write your own.' }),
      h('div', { class: 'card' }, h('ul', { class: 'list' }, modules.map(row))));
    if (moduleId) previewModule(moduleId);
    return content;
  }

  function editModule(existingId, text) {
    const area = h('textarea', { class: 'code', spellcheck: 'false' }); area.value = text;
    const status = h('div', { role: 'status' });
    const validate = h('button', { class: 'btn', text: 'Check' });
    const saveButton = h('button', { class: 'btn primary', text: 'Save lesson' });
    validate.addEventListener('click', async () => {
      const result = await run(validate, () => post('/api/org/modules/validate', { content: area.value }));
      if (result) clear(status, h('p', { class: `notice ${result.ok ? 'ok' : 'err'}`, text: result.ok ? `Looks good: ${plural(result.module.sections, 'section')}, ${plural(result.module.checkpoints, 'checkpoint')}.` : result.error }));
    });
    const box = HK.dialog(existingId ? `Edit ${existingId}` : 'New lesson', h('div', { class: 'stack tight' },
      h('p', { class: 'muted', text: 'YAML front matter declares the lesson and its checkpoints; each "## " heading starts a section. Short-answer checkpoints list key points (any listed word counts) so they can be graded even without a model.' }),
      area, status), [validate, saveButton]);
    saveButton.addEventListener('click', async () => {
      const result = await run(saveButton, () => existingId ? put(`/api/org/modules/${existingId}`, { content: area.value }) : post('/api/org/modules', { content: area.value }), 'Lesson saved');
      if (result) { box.close(); library(); }
    });
  }

  async function playbook() {
    const scopes = await get('/api/org/playbook');
    S.event = null;
    clear($('content'), h('p', { class: 'eyebrow', text: 'Agent' }), h('h1', { text: 'Teaching playbook' }),
      h('p', { class: 'muted', text: 'What the agent has learned from feedback across all your events: short notes it follows when teaching each lesson. Edit or restore any version.' }),
      h('div', { class: 'card' }, scopes.length ? h('ul', { class: 'list' }, scopes.map((s) => playbookRow(s.scope, s))) : h('p', { class: 'empty', text: 'Nothing learned yet. Notes appear after participants leave feedback.' })));
  }

  start();
})();
