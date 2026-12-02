'use strict';
(() => {
  const { h, clear, md, get, post, patch, local, until, ago, toast, run, field, stars, LEVELS, icon, ring, initials, autoGrow } = HK;
  const $ = (id) => document.getElementById(id);
  const S = { me: null, event: null, cursors: {}, tutorAfter: 0, pending: false, lesson: null, section: 0, offset: 0, unread: 0, seen: 0, body: null, celebrate: null };
  const burst = (node, pieces) => { if (HK.burst) HK.burst(node, pieces); };

  const TABS = [['home', 'Home'], ['lessons', 'Lessons'], ['ask', 'Ask'], ['team', 'Team'], ['results', 'Results'], ['resources', 'Resources'], ['feedback', 'Feedback']];
  const PHASE_HINTS = {
    registration: 'You are registered. Take a look at the first lesson while people arrive.',
    kickoff: 'Kickoff is on: listen in for the plan of the day.',
    learning: 'Work through your lessons and ask the tutor whenever you are stuck.',
    building: 'Build with your team. Answer the check-ins and submit before building ends.',
    judging: 'Submissions are being judged. Results appear here once they are published.',
    closing: 'Wrap-up: tell us how it went so the next event is better.',
  };

  const now = () => Date.now() / 1000 + S.offset;
  const seenKey = () => `hk:${S.me.participant.id}:announcement`;
  const storage = {
    get(key) { try { return Number(window.localStorage.getItem(key) || 0); } catch (error) { return 0; } },
    set(key, value) { try { window.localStorage.setItem(key, String(value)); } catch (error) { /* private mode */ } },
  };

  async function load() {
    try {
      S.me = await get('/api/me');
    } catch (error) {
      if (error.status === 401) { window.location.href = '/'; return; }
      clear($('view'), h('p', { class: 'notice err', text: error.message }));
      return;
    }
    S.event = S.me.event;
    S.offset = S.event.phase.now - Date.now() / 1000;
    S.seen = storage.get(seenKey());
    document.title = `${S.event.name} · ResearchRelay`;
    $('event-name').textContent = S.event.name;
    $('tutor-name').textContent = S.event.agent_name;
    $('tutor-avatar').appendChild(icon('spark'));
    header();
    tabs();
    route();
    loadTutor();
    poll();
  }

  /* ---------------- header and navigation ---------------- */
  function phaseLabel(phase) {
    return phase.phase ? phase.phase.title : { upcoming: 'Starts soon', between: 'Break', ended: 'Ended' }[phase.state];
  }

  function header() {
    const phase = S.event.phase;
    $('phase').textContent = phaseLabel(phase);
    let text = '';
    if (phase.phase) text = `ends in ${until(phase.phase.end, now())}`;
    else if (phase.next) text = `${phase.next.title} in ${until(phase.next.start, now())}`;
    $('countdown').textContent = text;
    $('avatar').textContent = initials(S.me.participant.name);
  }

  function tabs() {
    const visible = TABS.filter(([id]) => (id !== 'team' || S.event.features.teams) && (id !== 'results' || S.event.features.submissions)
      && (id !== 'resources' || S.me.resources.length));
    clear($('tabs'), visible.map(([id, label]) => h('a', { class: 'tab', role: 'tab', href: `#${id}`, id: `tab-${id}` }, label,
      id === 'home' && S.unread ? h('span', { class: 'count', 'aria-label': `${S.unread} new`, text: S.unread }) : null)));
    select(currentTab());
  }

  const currentTab = () => {
    const tab = (window.location.hash.slice(1) || 'home').split('/')[0];
    return tab === 'lesson' ? 'lessons' : tab;
  };

  function select(tab) {
    for (const node of $('tabs').children) node.setAttribute('aria-selected', String(node.id === `tab-${tab}`));
  }

  function route() {
    const [tab, arg, section] = (window.location.hash.slice(1) || 'home').split('/');
    select(currentTab());
    if (tab !== 'lesson') S.lesson = null;
    const views = { home, lessons, lesson: () => openLesson(arg, section === undefined ? null : Number(section)), ask, team, results, resources, feedback };
    (views[tab] || home)();
    tutorContext();
  }
  window.addEventListener('hashchange', route);

  /* ---------------- home ---------------- */
  function nextLesson(after) {
    const plan = S.me.plan;
    const start = after ? plan.findIndex((p) => p.id === after) + 1 : 0;
    const rest = plan.slice(start);
    return rest.find((p) => p.status !== 'completed' && p.recommended) || rest.find((p) => p.status !== 'completed') || null;
  }

  async function home() {
    const view = clear($('view'));
    const plan = S.me.plan;
    const core = plan.filter((p) => p.recommended);
    const done = core.filter((p) => p.status === 'completed').length;
    const next = nextLesson();
    const phase = S.event.phase;
    const remaining = phase.phase ? phase.phase.end - now() : phase.next ? phase.next.start - now() : 0;
    view.appendChild(h('div', { class: 'stack' },
      h('div', { class: 'card welcome' },
        ring(core.length ? done / core.length : 0, `${done}/${core.length}`),
        h('div', { class: 'grow' }, h('h1', { text: `Hi ${S.me.participant.name}` }),
          h('p', { class: 'muted' }, `${done} of ${core.length} core lessons done · `, h('span', { class: 'badge', text: LEVELS[S.me.participant.level][0] }))),
        next ? h('a', { class: 'btn primary large', href: `#lesson/${next.id}` }, `${next.status === 'not_started' ? 'Start' : 'Continue'}: ${next.title}`, icon('right'))
          : h('p', { class: 'notice ok', text: 'You have finished every lesson. Nice work!' })),
      h('div', { class: 'card now-card' },
        h('div', { class: 'row between' },
          h('div', { class: 'grow' }, h('p', { class: 'eyebrow', text: phase.phase ? 'Happening now' : phase.state === 'ended' ? 'The event' : 'Up next' }),
            h('h2', { text: phase.phase ? phase.phase.title : phase.next ? phase.next.title : 'Has ended' }),
            h('p', { class: 'muted', text: phase.phase ? PHASE_HINTS[phase.phase.kind] || '' : phase.next ? `Starts ${local(phase.next.start, S.event.timezone)}` : 'Thanks for taking part.' })),
          remaining > 0 ? h('div', {}, h('small', { text: phase.phase ? 'Time left' : 'Starts in' }), h('div', { class: 'countdown', id: 'home-countdown', text: until(remaining + now(), now()) })) : null)),
      h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'Announcements' })), h('div', { id: 'announcements' }, h('p', { class: 'muted', text: 'Loading…' }))),
      h('div', { class: 'card' }, h('h2', { text: 'Schedule' }), schedule()),
      S.event.info ? h('div', { class: 'card' }, h('h2', { text: 'Event information' }), md(S.event.info)) : null));
    refreshAnnouncements();
  }

  function schedule() {
    const t = now();
    return h('ol', { class: 'steps' }, S.event.schedule.map((p) => {
      const state = t >= p.end ? 'done' : p.start <= t ? 'now' : '';
      return h('li', { class: state }, h('span', { class: 'marker' }, state === 'done' ? icon('check') : null),
        h('div', {}, h('div', { class: 'step-title', text: p.title }), h('div', { class: 'step-when', text: `${local(p.start, S.event.timezone)} – ${local(p.end, S.event.timezone, false)}` })),
        state === 'now' ? h('span', { class: 'badge ok', text: 'now' }) : h('span'));
    }));
  }

  async function refreshAnnouncements() {
    const box = $('announcements');
    if (!box) return;
    const items = await get('/api/announcements');
    const newest = items.length ? items[0].id : 0;
    clear(box, items.length ? h('ul', { class: 'list' }, items.map((a) => h('li', { class: a.id > S.seen ? 'announcement new' : 'announcement' },
      h('div', { class: 'row between' }, h('strong', { text: a.title }),
        h('small', { class: 'muted', text: `${a.author === 'agent' ? S.event.agent_name : 'Organizers'} · ${ago(a.created_at)}` })),
      md(a.body)))) : h('p', { class: 'muted', text: 'Nothing yet. News from the organizers and the agent shows up here.' }));
    if (newest > S.seen) { S.seen = newest; storage.set(seenKey(), newest); }
    if (S.unread) { S.unread = 0; tabs(); }
  }

  async function countUnread() {
    const fresh = await get(`/api/announcements?after=${S.seen}`);
    S.unread = fresh.length;
    tabs();
  }

  /* ---------------- lessons ---------------- */
  function lessons() {
    const view = clear($('view'));
    const statusBadge = { completed: ['Done', 'ok'], in_progress: ['In progress', 'accent'], not_started: ['Not started', ''] };
    const core = S.me.plan.filter((p) => p.recommended);
    const done = core.filter((p) => p.status === 'completed').length;
    const bar = h('div', { class: 'progress' }, h('span'));
    bar.firstChild.style.width = `${core.length ? Math.round(100 * done / core.length) : 0}%`;
    view.appendChild(h('div', { class: 'stack' },
      h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('h2', { text: 'Your lesson plan' }), h('span', { class: 'muted', text: `${done} of ${core.length} core lessons done` })), bar,
        h('p', { class: 'muted', text: 'Ordered for this event and tuned to your level. Optional lessons are review for you; open them any time.' })),
      h('div', {}, S.me.plan.map((p, i) => {
        const item = h('a', { class: `plan-item enter ${p.status === 'completed' ? 'done' : p.status === 'in_progress' ? 'active' : ''}`, href: `#lesson/${p.id}` },
          h('span', { class: 'num' }, p.status === 'completed' ? icon('check') : String(i + 1)),
          h('span', { class: 'grow' }, h('strong', { text: p.title }), h('br'), h('small', { class: 'muted', text: `${p.minutes} min · ${p.level} · ${p.why}` }),
            p.visuals ? h('span', { class: 'plan-tags' }, h('span', { class: 'badge accent' }, icon('spark'), `${p.visuals} interactive`)) : null),
          h('span', { class: `badge ${statusBadge[p.status][1]}`, text: statusBadge[p.status][0] }));
        item.style.setProperty('--i', String(i));
        return item;
      }))));
  }

  async function openLesson(id, section) {
    let data;
    try { data = await get(`/api/modules/${encodeURIComponent(id)}`); } catch (error) { toast(error.message, 'err'); window.location.hash = 'lessons'; return; }
    const first = !S.lesson || S.lesson.module.id !== id;
    if (first) S.celebrate = null;
    S.lesson = data;
    const resume = section === null ? (data.progress.section || 0) : section;
    S.section = Math.max(0, Math.min(resume, data.module.sections.length - 1));
    renderLesson();
    tutorContext();
    if (first) {
      post(`/api/modules/${id}/progress`, { section: S.section }).then(markStarted).catch(() => {});
      post('/api/tutor', { mode: 'welcome', module_id: id, section: S.section }).then((r) => { if (r.pending) setPending(true); }).catch(() => {});
    }
  }

  function markStarted() {
    const item = S.me.plan.find((p) => S.lesson && p.id === S.lesson.module.id);
    if (item && item.status === 'not_started') item.status = 'in_progress';
  }

  function goSection(index) {
    const { module } = S.lesson;
    if (index < 0 || index >= module.sections.length) return;
    window.location.hash = `lesson/${module.id}/${index}`;
    post(`/api/modules/${module.id}/progress`, { section: index }).catch(() => {});
  }

  /* The section's content, kept across re-renders of the same section so interactive visuals keep their state. */
  function lessonBody(module, section) {
    const key = `${module.id}/${S.section}`;
    if (S.body && S.body.key === key) return { node: S.body.node, fresh: false };
    const node = h('div', { class: 'lesson-body' }, h('h2', { text: section.title }), md(section.body, { visuals: true }));
    if (S.body && S.body.module === module.id) node.classList.add(S.section > S.body.section ? 'enter-next' : 'enter-prev');
    S.body = { key, node, module: module.id, section: S.section };
    return { node, fresh: true };
  }

  function renderLesson() {
    const { module, checkpoints, progress } = S.lesson;
    const section = module.sections[S.section];
    const last = S.section === module.sections.length - 1;
    const furthest = Math.max(progress.section || 0, S.section);
    const passed = module.checkpoints.filter((c) => (checkpoints[c.id] || {}).status === 'passed').length;
    const upcoming = nextLesson(module.id);
    const body = lessonBody(module, section);
    const core = S.me.plan.filter((p) => p.recommended);
    const view = clear($('view'));
    view.appendChild(h('div', { class: 'card stack' },
      h('div', { class: 'card-head' },
        h('div', {}, h('a', { href: '#lessons', class: 'row' }, icon('left'), 'All lessons'), h('h1', { text: module.title })),
        h('span', { class: `badge ${passed === module.checkpoints.length && passed ? 'ok' : ''}`, text: `${passed}/${module.checkpoints.length} checkpoints` })),
      h('div', { class: 'stack tight' },
        h('div', { class: 'segments', 'aria-hidden': 'true' }, module.sections.map((s, i) => h('span', { class: `${i <= S.section ? 'on' : ''} ${i === S.section && body.fresh ? 'now' : ''}` }))),
        h('small', { class: 'muted', text: `Section ${S.section + 1} of ${module.sections.length}` })),
      S.section === 0 && module.objectives.length ? h('div', { class: 'notice' }, h('strong', { text: 'You will learn to' }),
        h('ul', {}, module.objectives.map((o) => h('li', { text: o })))) : null,
      h('nav', { class: 'lesson-nav', 'aria-label': 'Sections' }, module.sections.map((s, i) =>
        h('button', { type: 'button', class: i <= furthest ? 'seen' : '', 'aria-current': String(i === S.section), onclick: () => goSection(i),
          title: s.visuals ? 'Has an interactive visual' : null }, `${i + 1}. ${s.title}`, s.visuals ? icon('spark') : null))),
      body.node,
      module.checkpoints.filter((c) => c.section === section.index).map(checkpoint),
      S.celebrate === module.id ? h('div', { class: 'complete-banner', id: 'complete-banner', role: 'status' },
        h('span', { class: 'trophy' }, icon('trophy')),
        h('div', { class: 'grow' }, h('h2', { text: 'Lesson complete!' }),
          h('p', { class: 'muted', text: `${core.filter((p) => p.status === 'completed').length} of ${core.length} core lessons done.` })),
        upcoming ? h('a', { class: 'btn primary', href: `#lesson/${upcoming.id}` }, 'Next lesson', icon('right')) : h('a', { class: 'btn', href: '#lessons', text: 'All lessons' })) : null,
      h('div', { class: 'lesson-footer' },
        h('button', { class: 'btn', type: 'button', disabled: S.section === 0, onclick: () => goSection(S.section - 1) }, icon('left'), 'Previous'),
        h('button', { class: 'btn ghost', type: 'button', onclick: () => sendTutor('explain', '') }, icon('spark'), 'Explain this section'),
        last ? h('a', { class: 'btn primary', href: '#lessons' }, 'Back to lessons')
          : h('button', { class: 'btn primary', type: 'button', onclick: () => goSection(S.section + 1) }, 'Next', icon('right'))),
      last && upcoming ? h('div', { class: 'next-lesson' }, h('div', {}, h('p', { class: 'eyebrow', text: 'Up next' }), h('strong', { text: upcoming.title }),
        h('br'), h('small', { class: 'muted', text: `${upcoming.minutes} min · ${upcoming.why}` })),
      h('a', { class: 'btn primary', href: `#lesson/${upcoming.id}` }, 'Start next lesson', icon('right'))) : null,
      last ? rateModule(module) : null,
      h('p', { class: 'muted center' }, h('small', {}, 'Tip: use ', h('span', { class: 'kbd', text: '←' }), ' and ', h('span', { class: 'kbd', text: '→' }), ' to move between sections.'))));
    if (body.fresh) {  // a new section starts at the top; a refresh (say, after a checkpoint) stays where the learner is
      $('view').focus({ preventScroll: true });
      window.scrollTo({ top: 0 });
    }
  }

  document.addEventListener('keydown', (e) => {
    if (!S.lesson || !window.location.hash.startsWith('#lesson') || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.target.closest('input, textarea, select, [contenteditable], dialog')) return;
    if (e.key === 'ArrowRight') goSection(S.section + 1);
    if (e.key === 'ArrowLeft') goSection(S.section - 1);
  });

  function checkpoint(c) {
    const state = S.lesson.checkpoints[c.id] || { status: 'open', attempts: 0 };
    const last = state.last;
    const badge = { passed: ['Passed', 'ok'], failed: ['Try again', 'warn'], pending: ['Checking…', 'accent'], open: ['Checkpoint', ''] }[state.status] || ['Checkpoint', ''];
    let input;
    if (c.kind === 'choice') {
      input = h('div', { role: 'radiogroup', 'aria-label': c.question }, c.choices.map((choice, i) =>
        h('label', { class: 'choice-card' }, h('input', { type: 'radio', name: `cp-${c.id}`, value: String(i) }), h('span', { text: choice }))));
    } else {
      input = h('textarea', { maxlength: '3000', 'aria-label': c.question, placeholder: 'Answer in your own words' });
    }
    const button = h('button', { class: 'btn primary small', type: 'submit', text: 'Check' });
    const form = h('form', { class: `checkpoint ${state.status === 'passed' ? 'passed' : ''}`, 'data-id': c.id },
      h('div', { class: 'row between nowrap' }, h('strong', { text: c.question }), h('span', { class: `badge ${badge[1]}`, text: badge[0] })),
      state.status === 'passed' ? null : input,
      last && last.feedback ? h('p', { class: `notice ${last.status === 'passed' ? 'ok' : 'warn'}`, text: last.feedback }) : null,
      state.status === 'pending' || state.status === 'passed' ? null : h('div', { class: 'row' }, button,
        state.attempts ? h('small', { class: 'muted', text: `${state.attempts} attempt${state.attempts === 1 ? '' : 's'}` }) : null));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const answer = c.kind === 'choice' ? (form.querySelector('input:checked') || {}).value : input.value.trim();
      if (!answer) { toast('Choose or write an answer first', 'err'); return; }
      const result = await run(button, () => post(`/api/modules/${S.lesson.module.id}/checkpoints/${c.id}`, { answer }));
      if (result) await refreshLesson();
    });
    return form;
  }

  async function refreshLesson() {
    if (!S.lesson) return;
    const id = S.lesson.module.id;
    const before = S.lesson.checkpoints || {};
    const data = await get(`/api/modules/${id}`);
    if (!S.lesson || S.lesson.module.id !== id) return;  // the learner moved on while this was loading
    S.lesson = data;
    let completed = false;
    if (data.progress.status === 'completed') {
      const item = S.me.plan.find((p) => p.id === id);
      if (item && item.status !== 'completed') { item.status = 'completed'; completed = true; S.celebrate = id; }
    }
    renderLesson();
    for (const [cid, state] of Object.entries(data.checkpoints)) {  // show how each newly graded answer went
      const old = before[cid] || {};
      if (state.status === old.status && state.attempts === old.attempts) continue;
      const form = $('view').querySelector(`.checkpoint[data-id="${cid}"]`);
      if (!form) continue;
      if (state.status === 'passed' && old.status !== 'passed') { form.classList.add('just-passed'); burst(form, 18); }
      else if (state.status === 'failed') form.classList.add('just-failed');
    }
    if (completed) {
      const banner = $('complete-banner');
      if (banner) { burst(banner, 40); banner.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }
      toast(`Lesson complete: ${data.module.title}`);
    }
  }

  function rateModule(module) {
    let rating = 0;
    const comment = h('textarea', { maxlength: '2000', placeholder: 'What helped? What was confusing? (optional)' });
    const send = h('button', { class: 'btn small', type: 'button', text: 'Send feedback' });
    send.addEventListener('click', () => {
      if (!rating) { toast('Pick a star rating first', 'err'); return; }
      run(send, () => post('/api/feedback', { target_type: 'module', target_id: module.id, rating, comment: comment.value }), 'Thanks! The tutor learns from this.');
    });
    return h('div', { class: 'checkpoint' }, h('strong', { text: 'How was this lesson?' }), h('div', {}, stars(0, (n) => { rating = n; })),
      comment, h('div', { class: 'row end' }, send));
  }

  /* ---------------- tutor ---------------- */
  function inLesson() { return S.lesson && window.location.hash.startsWith('#lesson'); }

  function tutorContext() {
    $('tutor-context').textContent = inLesson()
      ? `About: ${S.lesson.module.title} › ${S.lesson.module.sections[S.section].title}` : 'Ask me anything about agents, tools, skills or MCP.';
    const prompts = inLesson()
      ? [['Explain this section', () => sendTutor('explain', '')], ['Give me an example', 'Can you give me a concrete example of this section?'],
        ['Quiz me', 'Ask me one question to check I understood this section.']]
      : [['What should I do next?', 'What should I do next at this event?'], ['What is MCP?', 'What is MCP, in plain words?'],
        ['Agent vs chatbot', 'What is the difference between an agent and a chatbot?']];
    clear($('tutor-chips'), prompts.map(([label, action]) => h('button', { type: 'button', class: 'chip', text: label,
      onclick: () => (typeof action === 'function' ? action() : sendTutor('ask', action)) })));
  }

  async function loadTutor() {
    const data = await get('/api/tutor?after=0');
    clear($('tutor-log'));
    if (!data.messages.length) {
      $('tutor-log').appendChild(h('div', { class: 'msg tutor' }, md(`Hi ${S.me.participant.name}! I'm ${S.event.agent_name}, your tutor. Open a lesson and I'll guide you, or ask me anything here.`)));
    }
    appendMessages(data.messages);
    setPending(data.pending);
  }

  function appendMessages(messages) {
    const log = $('tutor-log');
    const typing = $('typing');
    for (const m of messages) {
      S.tutorAfter = Math.max(S.tutorAfter, m.id);
      if (document.getElementById(`m-${m.id}`)) continue;
      const node = h('div', { class: `msg ${m.role === 'tutor' ? 'tutor' : 'learner'}`, id: `m-${m.id}` }, md(m.body));
      if (m.role === 'tutor' && m.source !== 'error') node.appendChild(rating(m));
      log.insertBefore(node, typing);
    }
    log.scrollTop = log.scrollHeight;
  }

  function rating(m) {
    const up = h('button', { type: 'button', 'aria-label': 'Helpful', class: m.rating === 1 ? 'on' : '', text: '👍' });
    const down = h('button', { type: 'button', 'aria-label': 'Not helpful', class: m.rating === -1 ? 'on' : '', text: '👎' });
    const send = async (value, comment) => {
      await run(null, () => post(`/api/tutor/${m.id}/rating`, { rating: value, comment: comment || '' }));
      up.classList.toggle('on', value === 1); down.classList.toggle('on', value === -1);
    };
    up.addEventListener('click', () => send(1));
    down.addEventListener('click', () => {
      const why = h('textarea', { maxlength: '2000', placeholder: 'What would have helped? (optional)' });
      const box = HK.dialog('What went wrong?', h('div', {}, h('p', { class: 'muted', text: 'Your note helps the tutor teach this better next time.' }), why),
        [h('button', { class: 'btn primary', text: 'Send', onclick: () => { send(-1, why.value); box.close(); } })]);
    });
    return h('div', { class: 'meta' }, m.source === 'rules' ? h('span', { text: 'built-in answer' }) : null, h('span', { class: 'grow' }), up, down);
  }

  function setPending(value) {
    S.pending = value;
    const existing = $('typing');
    if (value && !existing) {
      $('tutor-log').appendChild(h('div', { class: 'typing', id: 'typing', role: 'status', 'aria-label': `${S.event.agent_name} is thinking` },
        h('span'), h('span'), h('span')));
    }
    if (!value && existing) existing.remove();
    const log = $('tutor-log'); log.scrollTop = log.scrollHeight;
  }

  async function sendTutor(mode, text) {
    const body = { mode, text, module_id: inLesson() ? S.lesson.module.id : '', section: S.section };
    try {
      const result = await post('/api/tutor', body);
      if (result.message) appendMessages([result.message]);
      setPending(result.pending);
      schedulePoll(1200);
    } catch (error) { toast(error.message, 'err'); }
  }

  const fitTutor = autoGrow($('tutor-input'));
  $('tutor-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const text = $('tutor-input').value.trim();
    if (!text) return;
    $('tutor-input').value = '';
    fitTutor();
    sendTutor('ask', text);
  });
  $('tutor-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('tutor-form').requestSubmit(); }
  });
  $('tutor-fab').addEventListener('click', () => { $('tutor').scrollIntoView({ behavior: 'smooth' }); $('tutor-input').focus({ preventScroll: true }); });
  if ('IntersectionObserver' in window) {  // the phone-only shortcut hides once the tutor is on screen
    new IntersectionObserver(([entry]) => { $('tutor-fab').hidden = entry.isIntersecting; }).observe($('tutor'));
  }

  /* ---------------- ask ---------------- */
  async function ask() {
    const view = clear($('view'));
    const input = h('textarea', { maxlength: '3000', placeholder: 'Logistics, the schedule, a concept you are stuck on…' });
    const button = h('button', { class: 'btn primary', type: 'submit', text: 'Ask' });
    const form = h('form', { class: 'card stack' }, h('h2', { text: 'Ask a question' }),
      h('p', { class: 'muted', text: `${S.event.agent_name} answers right away and passes anything it can't answer to the organizers.` }), input, h('div', { class: 'row end' }, button));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!input.value.trim()) { toast('Write your question first', 'err'); return; }
      if (await run(button, () => post('/api/questions', { text: input.value }), 'Question sent')) ask();
    });
    const below = h('div', { class: 'stack' });
    view.appendChild(h('div', { class: 'stack' }, form, below));
    const data = await get('/api/questions');
    clear(below, h('div', { class: 'card' }, h('h2', { text: 'Your questions' }), data.mine.length ? h('ul', { class: 'list' }, data.mine.map(question)) : h('p', { class: 'muted', text: 'None yet.' })),
      data.faq.length ? h('div', { class: 'card' }, h('h2', { text: 'Frequently asked' }), h('ul', { class: 'list' }, data.faq.map((q) => h('li', {}, h('strong', { text: q.body }), md(q.answer))))) : null);
  }

  function question(q) {
    const status = { pending: ['Thinking…', 'accent'], answered: ['Answered', 'ok'], escalated: ['With the organizers', 'warn'], closed: ['Closed', ''] }[q.status];
    let rate = null;
    if (q.answered_by === 'agent' && q.status === 'answered') {
      rate = h('div', { class: 'row' }, h('small', { class: 'muted', text: 'Was this helpful?' }),
        h('button', { class: 'btn small ghost', text: '👍', 'aria-label': 'Helpful', onclick: () => run(null, () => post('/api/feedback', { target_type: 'answer', target_id: String(q.id), rating: 1 }), 'Thanks!') }),
        h('button', { class: 'btn small ghost', text: '👎', 'aria-label': 'Not helpful', onclick: () => run(null, () => post('/api/feedback', { target_type: 'answer', target_id: String(q.id), rating: -1 }), 'Thanks, noted.') }));
    }
    return h('li', { class: 'stack tight' }, h('div', { class: 'row between nowrap' }, h('strong', { text: q.body }), h('span', { class: `badge ${status[1]}`, text: status[0] })),
      q.answer ? h('div', { class: 'notice' }, h('small', { class: 'muted', text: q.answered_by === 'organizer' ? 'Organizers' : S.event.agent_name }), md(q.answer)) : null, rate);
  }

  /* ---------------- team ---------------- */
  async function team() {
    const view = clear($('view'));
    const data = await get('/api/team');
    if (!data.team) {
      const name = h('input', { type: 'text', maxlength: '40', placeholder: 'Leave empty for a generated name' });
      const track = h('select', {}, data.tracks.map((t) => h('option', { value: t.id, text: t.title, selected: t.id === S.me.participant.track_pref })));
      const code = h('input', { type: 'text', class: 'code-input', maxlength: '12', placeholder: 'ABC123' });
      const create = h('button', { class: 'btn primary', type: 'button', text: 'Create team' });
      const join = h('button', { class: 'btn', type: 'button', text: 'Join team' });
      create.addEventListener('click', async () => { if (await run(create, () => post('/api/team', { name: name.value, track_id: track.value }), 'Team created')) team(); });
      join.addEventListener('click', async () => { if (await run(join, () => post('/api/team/join', { code: code.value }), 'Joined')) team(); });
      view.appendChild(h('div', { class: 'stack' },
        h('p', { class: 'notice', text: `No team yet. Create one or join with a teammate's code. Anyone without a team when building starts is placed in one by ${S.event.agent_name}.` }),
        h('div', { class: 'grid two' },
          h('div', { class: 'card' }, h('h2', { text: 'Create a team' }), field('Team name', name), data.tracks.length ? field('Track', track) : null, create),
          h('div', { class: 'card' }, h('h2', { text: 'Join a team' }), field('Team code', code), join)),
        data.tracks.length ? h('div', { class: 'card' }, h('h2', { text: 'Tracks' }), h('ul', { class: 'list' }, data.tracks.map((t) => h('li', {}, h('h3', { text: t.title }), md(t.brief))))) : null));
      return;
    }
    const t = data.team;
    const leave = h('button', { class: 'btn small danger', type: 'button', text: 'Leave team' });
    leave.addEventListener('click', async () => { if (confirm('Leave this team?') && await run(leave, () => post('/api/team/leave'))) team(); });
    const building = S.event.phase.phase && S.event.phase.phase.kind === 'building';
    const update = h('textarea', { maxlength: '3000', placeholder: 'What works, what is next, anything blocking you?' });
    const send = h('button', { class: 'btn primary', type: 'submit', text: 'Send check-in' });
    const checkinForm = h('form', { class: 'stack' }, update, h('div', { class: 'row end' }, send));
    checkinForm.addEventListener('submit', async (e) => { e.preventDefault(); if (await run(send, () => post('/api/team/checkin', { text: update.value }), 'Check-in sent')) team(); });
    view.appendChild(h('div', { class: 'stack' },
      h('div', { class: 'card' }, h('div', { class: 'card-head' }, h('div', {}, h('p', { class: 'eyebrow', text: 'Your team' }), h('h2', { text: t.name })), leave),
        h('dl', { class: 'kv' }, h('dt', { text: 'Team code' }), h('dd', { class: 'row' }, h('span', { class: 'mono', text: t.code }),
          h('button', { class: 'btn small ghost', onclick: () => HK.copy(t.code) }, icon('copy'), 'Copy')),
          h('dt', { text: 'Track' }), h('dd', { text: t.track ? t.track.title : '—' }),
          h('dt', { text: 'Members' }), h('dd', {}, h('span', { class: 'row' }, t.members.map((m) => h('span', { class: 'badge', text: m.name }))))),
        t.track ? md(t.track.brief) : null),
      h('div', { class: 'card' }, h('h2', { text: 'Check-ins' }),
        building ? checkinForm : h('p', { class: 'muted', text: 'Check-ins open during building.' }),
        t.checkins.length ? h('ul', { class: 'list' }, t.checkins.map((c) => h('li', { class: 'stack tight' }, h('small', { class: 'muted', text: `${c.round ? `Round ${c.round} · ` : ''}${ago(c.created_at)}` }),
          md(c.body), c.reply ? h('div', { class: 'notice' }, h('strong', { text: `${S.event.agent_name}: ` }), md(c.reply)) : h('p', { class: 'typing-text', text: 'Waiting for a reply…' })))) : null),
      S.event.features.submissions ? submission(t) : null));
  }

  function submission(t) {
    const s = t.submission || {};
    const title = h('input', { type: 'text', maxlength: '120', value: s.title || '' });
    const repo = h('input', { type: 'url', maxlength: '500', value: s.repo_url || '', placeholder: 'https://github.com/you/project' });
    const demo = h('input', { type: 'url', maxlength: '500', value: s.demo_url || '', placeholder: 'https://… (optional)' });
    const summary = h('textarea', { maxlength: '5000', placeholder: 'What it does, who it is for, how to run it, what you would do next.' });
    summary.value = s.summary || '';
    const save = h('button', { class: 'btn primary', type: 'submit', text: t.submission ? 'Update submission' : 'Submit' });
    const form = h('form', { class: 'card' }, h('h2', { text: 'Submission' }),
      t.submission ? h('p', { class: 'notice ok', text: `Submitted ${ago(s.submitted_at)}. You can update it until building ends.` }) : null,
      field('Project title', title), field('Repository', repo, 'A public GitHub repository lets the judge read your README.'), field('Demo link', demo),
      field('Summary', summary), t.can_submit ? save : h('p', { class: 'muted', text: 'Submissions are open during building.' }));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (await run(save, () => post('/api/team/submission', { title: title.value, repo_url: repo.value, demo_url: demo.value, summary: summary.value }), 'Submission saved')) team();
    });
    return form;
  }

  /* ---------------- results, resources, feedback ---------------- */
  async function results() {
    const view = clear($('view'));
    const data = await get('/api/results');
    if (data.state !== 'published') {
      view.appendChild(h('div', { class: 'card empty' }, icon('trophy'), h('p', { text: 'Results will appear here once they are published.' })));
      return;
    }
    const mine = data.entries.find((e) => e.review);
    const table = (headings, rows) => h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, headings.map((x) => h('th', { text: x })))),
      h('tbody', {}, rows.map((cells) => h('tr', {}, cells.map((cell) => h('td', {}, cell)))))));
    const bullets = (title, items) => h('div', {}, h('h3', { text: title }), h('ul', {}, (items || []).map((x) => h('li', { text: x }))));
    let yours = null;
    if (mine) {
      const review = mine.review;
      yours = h('div', { class: 'card' },
        h('p', { class: 'eyebrow', text: 'Your team' }),
        h('h2', { text: `#${mine.rank} · ${mine.score ?? '—'} points` }),
        md(review.summary || ''),
        h('div', { class: 'grid two' }, bullets('Strengths', review.strengths), bullets('To improve', review.improvements)),
        table(['Criterion', 'Score', 'Comment'], (review.scores || []).map((c) => [c.label, `${c.score}/10`, c.comment])));
    }
    const ranking = table(['#', 'Team', 'Project', 'Track', 'Score'], data.entries.map((e) => [
      String(e.rank), e.team,
      e.repo_url ? h('a', { href: e.repo_url, target: '_blank', rel: 'noopener noreferrer', text: e.title }) : e.title,
      e.track, String(e.score ?? '—')]));
    view.appendChild(h('div', { class: 'stack' }, yours, h('div', { class: 'card' }, h('h2', { text: 'Ranking' }), ranking)));
  }

  function resources() {
    const view = clear($('view'));
    view.appendChild(h('div', { class: 'card' }, h('h2', { text: 'Resources from the organizers' }),
      h('p', { class: 'notice warn', text: 'Keep keys private: do not commit them to a repository or paste them into chats.' }),
      h('ul', { class: 'list' }, S.me.resources.map((r) => h('li', { class: 'stack tight' }, h('div', { class: 'row between' }, h('strong', { text: r.label }), h('span', { class: 'badge', text: r.kind.replace('_', ' ') })),
        r.note ? h('p', { class: 'muted', text: r.note }) : null,
        r.available ? (r.kind === 'link' ? h('a', { href: r.value, target: '_blank', rel: 'noopener noreferrer', text: r.value })
          : h('div', { class: 'row' }, h('code', { class: 'mono', text: r.value }), h('button', { class: 'btn small', onclick: () => HK.copy(r.value) }, icon('copy'), 'Copy')))
          : h('p', { class: 'muted', text: `Available from ${local(r.available_at, S.event.timezone)}` }))))));
  }

  function feedback() {
    const view = clear($('view'));
    let rating = 0;
    const comment = h('textarea', { maxlength: '2000', placeholder: 'What worked? What should change next time?' });
    const send = h('button', { class: 'btn primary', type: 'button', text: 'Send' });
    send.addEventListener('click', () => {
      if (!rating) { toast('Pick a star rating first', 'err'); return; }
      run(send, () => post('/api/feedback', { target_type: 'event', rating, comment: comment.value }), 'Thank you!');
    });
    view.appendChild(h('div', { class: 'stack' },
      h('div', { class: 'card stack' }, h('div', {}, h('h2', { text: 'Rate the event' }), h('p', { class: 'muted', text: `${S.event.agent_name} reads every rating and comment to improve how it teaches.` })),
        stars(0, (n) => { rating = n; }), comment, h('div', { class: 'row end' }, send)),
      h('div', { class: 'card' }, h('h2', { text: 'Rate a lesson' }), h('p', { class: 'muted', text: 'Each lesson has a rating on its last section.' }),
        h('ul', { class: 'list compact' }, S.me.plan.map((p) => h('li', { class: 'row between' }, h('span', { text: p.title }),
          h('a', { class: 'btn small', href: `#lesson/${p.id}/99` }, p.status === 'completed' ? 'Rate it' : 'Open')))))));
  }

  /* ---------------- profile ---------------- */
  $('profile-button').addEventListener('click', () => {
    const p = S.me.participant;
    const name = h('input', { type: 'text', maxlength: '60', value: p.name });
    const level = h('select', {}, Object.entries(LEVELS).map(([v, [t]]) => h('option', { value: v, text: t, selected: v === p.level })));
    const goals = h('textarea', { maxlength: '500' }); goals.value = p.goals;
    const track = S.event.tracks.length ? h('select', {}, h('option', { value: '', text: 'No preference' }),
      S.event.tracks.map((t) => h('option', { value: t.id, text: t.title, selected: t.id === p.track_pref }))) : null;
    const save = h('button', { class: 'btn primary', text: 'Save' });
    const box = HK.dialog('Your profile', h('div', {}, field('Name', name), field('Experience', level, 'Changing it re-orders your lesson plan.'), field('Goals', goals),
      track ? field('Preferred track', track) : null,
      h('div', { class: 'notice' }, h('strong', { text: 'Personal code: ' }), h('span', { class: 'mono', text: p.resume_code }), ' ',
        h('button', { class: 'btn small ghost', onclick: () => HK.copy(p.resume_code) }, icon('copy'), 'Copy'),
        h('br'), h('small', { text: 'Use it with the event code to get back in from another device.' })),
      h('p', {}, h('br'), h('button', { class: 'btn small danger', text: 'Sign out on this device', onclick: async () => { await post('/api/logout'); window.location.href = '/'; } }))),
    [save]);
    save.addEventListener('click', async () => {
      const result = await run(save, () => patch('/api/me', { name: name.value, level: level.value, goals: goals.value, ...(track ? { track_pref: track.value } : {}) }), 'Saved');
      if (result) { S.me = result; box.close(); header(); route(); }
    });
  });

  /* ---------------- polling ---------------- */
  let timer = null;
  function schedulePoll(ms) { clearTimeout(timer); timer = setTimeout(poll, ms); }

  async function poll() {
    let pulse;
    try { pulse = await get('/api/pulse'); } catch (error) {
      if (error.status === 401) { window.location.href = '/'; return; }
      schedulePoll(10000); return;
    }
    const before = S.cursors;
    S.cursors = pulse;
    S.offset = pulse.phase.now - Date.now() / 1000;
    const phaseChanged = before.phase && JSON.stringify(before.phase.phase) !== JSON.stringify(pulse.phase.phase);
    S.event.phase = pulse.phase;
    header();
    const onHome = currentTab() === 'home';
    if (pulse.announcements > S.seen) {
      if (onHome) refreshAnnouncements(); else countUnread().catch(() => {});
      if (before.phase && pulse.announcements !== before.announcements) toast('New announcement');
    }
    if (before.phase) {
      if (pulse.questions !== before.questions && currentTab() === 'ask') ask();
      if (pulse.team !== before.team && currentTab() === 'team') team();
      if (pulse.attempts === 0 && before.attempts > 0) refreshLesson();
      if (pulse.results && !before.results) toast('Results are published!');
      if (phaseChanged) { S.me = await get('/api/me'); tabs(); if (currentTab() !== 'lessons') route(); }
    }
    if (pulse.tutor > S.tutorAfter) {
      const data = await get(`/api/tutor?after=${S.tutorAfter}`);
      appendMessages(data.messages);
    }
    setPending(pulse.tutor_pending);
    schedulePoll(pulse.tutor_pending || pulse.attempts ? 1500 : document.hidden ? 20000 : 5000);
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden) schedulePoll(200); });
  setInterval(() => {
    header();
    const box = $('home-countdown');
    const phase = S.event && S.event.phase;
    if (box && phase) box.textContent = until(phase.phase ? phase.phase.end : phase.next ? phase.next.start : now(), now());
  }, 30000);

  load();
})();
