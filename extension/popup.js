// The toolbar popup and options page: how the connection stands, the port, and which browser this is.
const api = globalThis.browser ?? globalThis.chrome;
const $ = (id) => document.getElementById(id);

const TEXT = {
  connected: ['Connected to DPAD', ''],
  off: ['DPAD is not running', 'Start DPAD on this PC, and check that the port matches.'],
  waiting: ['Waiting for you to allow it', 'Open the DPAD editor on this PC and allow'],
  denied: ['DPAD did not allow this browser', 'Restart DPAD to be asked again.'],
};

async function show() {
  const s = await api.runtime.sendMessage({ t: 'status' }).catch(() => null);
  const [status, help] = TEXT[s?.state] || TEXT.off;
  $('status').textContent = status;
  $('help').textContent = s?.state === 'waiting' ? `${help} "Firefox add-on ${s.code}".` : help;
  $('which').hidden = !!s?.code;    // Firefox knows what it is
}

api.storage.local.get(['port', 'browser']).then((v) => {
  $('port').value = v.port || '';
  $('browser').value = v.browser || '';
});
$('port').addEventListener('change', () => {
  const port = Number($('port').value);
  if (!$('port').value) api.storage.local.remove('port');
  else if (Number.isInteger(port) && port >= 1024 && port <= 65535) api.storage.local.set({ port });
  else $('help').textContent = 'The port is a number from 1024 to 65535.';
});
$('browser').addEventListener('change', () => api.storage.local.set({ browser: $('browser').value }));

show();
setInterval(show, 1000);
