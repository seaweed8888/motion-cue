let token;
let requestError = '';
let lastEffect;
let effectTimer;
const el = id => document.getElementById(id);
function render(state) {
  const event = state.history[0];
  const effectId = event ? `${event.seq}:${event.time}` : null;
  if (lastEffect !== undefined && effectId !== lastEffect && event?.gesture === '67' && event.outcome === 'effect') {
    const image = el('six-seven');
    image.hidden = false;
    image.getAnimations({subtree: true}).forEach(animation => animation.cancel());
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!reduced) [...image.children].forEach((digit, index) => digit.animate(
      Array.from({length: 65}, (_, step) => ({
        transform: `translateY(${(index ? -1 : 1) * 36 * Math.sin(step * Math.PI / 8)}px)`
      })), {duration: 800}));
    clearTimeout(effectTimer);
    effectTimer = setTimeout(() => { image.hidden = true; }, 800);
  }
  lastEffect = effectId;
  el('connection').textContent = state.error ? 'MQTT stopped' : state.online ? 'Controller connected' : state.broker ? 'Broker connected · waiting for controller' : 'Broker offline';
  el('error').textContent = requestError || state.mode_error || state.error || '';
  el('mode').textContent = state.online ? (state.armed ? 'Armed' : 'Disarmed') : 'Offline · disarmed';
  el('output').textContent = state.keyboard_enabled ? 'Keyboard output enabled' : 'Dry run · no keys will be sent';
  el('pending').textContent = state.pending ? `${state.pending.armed ? 'Arm' : 'Disarm'} awaiting device confirmation…` : '';
  el('arm').disabled = el('disarm').disabled = !token || !state.online;
  el('save').disabled = !token;
  el('empty').hidden = state.history.length > 0;
  el('history').replaceChildren(...state.history.map(item => {
    const row = document.createElement('li');
    for (const text of [item.time, item.gesture.replaceAll('_', ' '), item.outcome + (item.key ? ` · ${item.key}` : '')]) {
      const span = document.createElement('span'); span.textContent = text; row.append(span);
    }
    return row;
  }));
}
async function post(path, body) {
  const requestToken = token;
  if (!requestToken) return;
  try {
    const response = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json', 'X-MotionCue-Token':requestToken}, body:JSON.stringify(body)});
    const data = await response.json();
    if (requestToken !== token) return;
    if (!response.ok) throw new Error(data.error);
    requestError = ''; render(data);
  } catch (error) {
    if (requestToken === token) el('error').textContent = requestError = error.message;
  }
}
async function start() {
  const state = await (await fetch('/api/state')).json();
  for (const gesture of ['swipe_left','swipe_right']) {
    for (const key of state.keys) el(gesture).add(new Option(key, key));
    el(gesture).value = state.mappings[gesture];
  }
  render(state);
  const stream = new EventSource('/api/stream');
  stream.onmessage = event => {
    const state = JSON.parse(event.data);
    if (state.token) token = state.token;
    render(state);
  };
  stream.onerror = () => {
    token = undefined;
    requestError = '';
    el('error').textContent = 'Host connection lost. Reconnecting…';
    el('arm').disabled = el('disarm').disabled = el('save').disabled = true;
    el('mode').textContent = 'Host offline';
  };
}
el('arm').onclick = () => post('/api/mode', {armed:true});
el('disarm').onclick = () => post('/api/mode', {armed:false});
el('save').onclick = () => post('/api/mappings', {swipe_left:el('swipe_left').value,swipe_right:el('swipe_right').value});
start().catch(error => { el('error').textContent = error.message; });
