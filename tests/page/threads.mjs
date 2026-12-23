// node threads.mjs <threads.html>. Opens comment A, then B before A's answer has arrived, and replies to what is shown.
import fs from 'node:fs';

const html = fs.readFileSync(process.argv[2], 'utf8');
const els = {};
const make = () => ({style: {}, dataset: {}, children: [], value: '', innerHTML: '', textContent: '', setAttribute() {},
  appendChild(c) { this.children.push(c); }, querySelector: () => make(), querySelectorAll: () => []});
globalThis.document = {getElementById: i => els[i] ||= make(), querySelectorAll: () => [], createElement: make};
globalThis.setInterval = () => 0;

let answerA;
const slow = new Promise(r => { answerA = r; });
const comment = (id, part) => ({id, part, said: 'too long', state: 'new', kind: 'move', stage: 'parts', thread: [],
  change: {move_len_mm: 0, turn_deg: 0, scale: 2, scale_xyz: [1, 2, 1], scale_axes: [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}});
const all = {A: comment('A', 'arm'), B: comment('B', 'wheel')};
const sent = [];
globalThis.fetch = async (u, o) => {
  if (o?.method === 'POST') { sent.push(JSON.parse(o.body).id); return {json: async () => ({ok: true})}; }
  if (u === '/api/threads') return {json: async () => ({threads: []})};
  if (u.endsWith('/A')) await slow;
  return {json: async () => all[u.split('/').pop()]};
};
const tick = () => new Promise(r => setTimeout(r, 20));
const js = html.slice(html.indexOf('<script>') + 8, html.lastIndexOf('</script>'));
(0, eval)(js + '\nglobalThis.page = {open, send};');
page.open('A'); await tick();
page.open('B'); await tick();
answerA(); await tick();
const shown = /<h2>([^:<]*)/.exec(els.detail.innerHTML)[1], numbers = /<pre class="nums">([^<]*)/.exec(els.detail.innerHTML)[1];
els.say = {value: 'yes, do that'};
await page.send();
console.log(JSON.stringify({shown, sent: sent.map(i => all[i].part), numbers}));
