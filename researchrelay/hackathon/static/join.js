'use strict';
(() => {
  const { h, clear, get, post, md, local, LEVELS, icon, codeInput } = HK;
  const $ = (id) => document.getElementById(id);
  const STEPS = { 'step-code': 'code', 'step-resume': 'code', 'step-profile': 'profile', 'step-done': 'done' };
  let code = '';

  function show(step) {
    for (const id of Object.keys(STEPS)) $(id).hidden = id !== step;
    const order = ['code', 'profile', 'done'];
    const at = order.indexOf(STEPS[step]);
    order.forEach((name, i) => { $(`dot-${name}`).className = i < at ? 'done' : i === at ? 'on' : ''; });
    $('features').hidden = step === 'step-done';
  }

  function fail(id, error) {
    $(id).textContent = error.message;
    $(id).hidden = false;
  }

  function renderEvent(event) {
    const start = event.schedule[0], end = event.schedule[event.schedule.length - 1];
    clear($('event-card'),
      h('div', { class: 'card-head' }, h('div', {}, h('p', { class: 'eyebrow', text: event.type_label }), h('h2', { text: event.name }))),
      h('p', { class: 'muted row' }, icon('clock'), `${local(start.start, event.timezone)} – ${local(end.end, event.timezone)} (${event.timezone})`),
      event.description ? md(event.description) : null,
      event.joining_open ? null : h('p', { class: 'notice warn', text: 'Joining is closed right now. Ask the organizers.' }));
    $('email-optional').hidden = event.require_email;
    $('email').required = event.require_email;
    clear($('levels'), Object.entries(LEVELS).map(([value, [title, hint]], index) =>
      h('label', { class: 'choice-card' }, h('input', { type: 'radio', name: 'level', value, checked: index === 0 }),
        h('span', {}, h('strong', { text: title }), h('small', { class: 'muted', text: hint })))));
    $('track-field').hidden = !event.tracks.length;
    clear($('track'), h('option', { value: '', text: 'No preference' }), event.tracks.map((t) => h('option', { value: t.id, text: t.title })));
  }

  $('code-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('code-error').hidden = true;
    code = $('code').value.trim();
    if (!code) { fail('code-error', new Error('Enter the event code first.')); return; }
    try {
      renderEvent(await post('/api/join/check', { code }));
      show('step-profile');
      $('name').focus();
    } catch (error) { fail('code-error', error); }
  });

  $('join-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('join-error').hidden = true;
    const level = document.querySelector('input[name=level]:checked');
    try {
      const result = await post('/api/join', { code, name: $('name').value, email: $('email').value, level: level ? level.value : '',
        goals: $('goals').value, track_pref: $('track').value });
      $('resume-display').textContent = result.resume_code;
      show('step-done');
    } catch (error) { fail('join-error', error); }
  });

  $('resume-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    $('resume-error').hidden = true;
    try {
      await post('/api/resume', { code: $('resume-event').value, resume_code: $('resume-code').value });
      window.location.href = '/learn';
    } catch (error) { fail('resume-error', error); }
  });

  $('copy-resume').addEventListener('click', () => HK.copy($('resume-display').textContent));
  $('show-resume').addEventListener('click', () => { $('resume-event').value = $('code').value; show('step-resume'); $('resume-code').focus(); });
  $('hide-resume').addEventListener('click', () => show('step-code'));
  $('back').addEventListener('click', () => show('step-code'));
  ['code', 'resume-event', 'resume-code'].forEach((id) => codeInput($(id)));
  document.querySelectorAll('[data-icon]').forEach((node) => node.appendChild(icon(node.dataset.icon)));

  // Someone who already joined from this browser gets a way straight back in.
  get('/api/session').then((session) => {
    if (!session.participant || ['ended', 'archived'].includes(session.event.status)) return;
    clear($('already'), h('span', {}, 'You joined ', h('strong', { text: session.event.name }), ` as ${session.participant.name}.`),
      h('a', { class: 'btn primary small', href: '/learn' }, 'Continue', icon('right')));
    $('already').hidden = false;
  }).catch(() => {});

  const preset = new URLSearchParams(window.location.search).get('code');
  if (preset) { $('code').value = preset; $('code').dispatchEvent(new Event('input')); }
  show('step-code');
  $('code').focus();
})();
