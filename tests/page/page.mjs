// Runs the script of twist.html under node, with the three.js the bench ships. The screen is a stand-in, so nothing is
// drawn: a test reads what the page would show, and what it sends to a real bench server.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgAAIAAAUAAUqnfgAAAAAASUVORK5CYII=';

class El {
  constructor(tag) {
    Object.assign(this, {tagName: tag, listeners: {}, attrs: {}, dataset: {}, style: {}, children: [],
      value: '', disabled: false, hidden: false, text: '', html: ''});
  }
  addEventListener(t, f) { (this.listeners[t] ||= []).push(f); }
  removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter(x => x !== f); }
  dispatch(t, e = {}) {
    e.type = t; e.preventDefault ||= () => {}; e.stopPropagation ||= () => {}; e.target ||= this;
    for (const f of [...(this.listeners[t] || [])]) f(e);
    if (this['on' + t]) return this['on' + t](e);
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  appendChild(c) { this.children.push(c); return c; }
  get lastChild() { return this.children.at(-1) || (this.children[0] = new El('span')); }
  set textContent(v) { this.text = String(v); this.html = ''; }
  get textContent() { return this.text; }
  set innerHTML(v) { this.html = String(v); this.text = this.html.replace(/<[^>]*>/g, ''); this.children = []; }
  get innerHTML() { return this.html; }
  getBoundingClientRect() { return {left: 0, top: 0, width: 1000, height: 800}; }
  get clientWidth() { return 1000; }
  get clientHeight() { return 800; }
  setPointerCapture() {}
  releasePointerCapture() {}
  getRootNode() { return globalThis.document; }
  get ownerDocument() { return globalThis.document; }
  toDataURL() { return PNG; }
}

export const wait = ms => new Promise(r => setTimeout(r, ms));

/* `modules` is an empty folder for the script and the vendored files it imports. `held(url)` may answer a promise, and
   the page's request for that url waits for it. */
export async function openPage(base, page, modules, held = () => null) {
  const html = fs.readFileSync(page, 'utf8');
  const vendor = path.join(path.dirname(page), 'vendor');
  const ids = {}, all = [];
  for (const m of html.slice(html.indexOf('<canvas'), html.indexOf('<script')).matchAll(/<(\w+)([^>]*)>/g)) {
    const e = new El(m[1]);
    all.push(e);
    for (const a of m[2].matchAll(/([\w-]+)="([^"]*)"/g)) {
      e.attrs[a[1]] = a[2];
      if (a[1].startsWith('data-')) e.dataset[a[1].slice(5)] = a[2];
    }
    if (e.attrs.value !== undefined) e.value = e.attrs.value;
    if (/\bdisabled\b/.test(m[2])) e.disabled = true;
    if (e.attrs.id) ids[e.attrs.id] = e;
  }
  const document = new El('document');
  document.getElementById = i => ids[i];
  document.createElement = t => new El(t);
  document.createElementNS = (n, t) => new El(t);
  const lists = {'#bar button[data-m]': 'm', '#space button': 's', '#axis button': 'a'};
  document.querySelectorAll = q => all.filter(e => e.dataset[lists[q]]);
  const frames = [];
  Object.assign(globalThis, {document, window: globalThis, self: globalThis, innerWidth: 1000, innerHeight: 800,
    devicePixelRatio: 1, addEventListener() {}, removeEventListener() {},
    requestAnimationFrame: f => frames.push(f), cancelAnimationFrame() {},
    ProgressEvent: class { constructor(t, o) { Object.assign(this, o); } }});
  const net = globalThis.fetch;
  globalThis.Request = class { constructor(u) { this.url = u; } };
  globalThis.fetch = async (u, o) => {
    const url = new URL(typeof u === 'string' ? u : u.url, base + '/twist.html').href;
    await held(url);
    return net(url, o && {method: o.method, headers: o.headers, body: o.body});
  };

  const canvas = ids.view, shots = [];
  globalThis.Screen = class {
    constructor() { this.domElement = canvas; canvas.width = 1000; canvas.height = 800; }
    setPixelRatio() {}
    setSize() {}
    render(scene, camera) { scene.updateMatrixWorld(); camera.updateMatrixWorld(); this.onRender?.(scene); }
  };
  fs.mkdirSync(path.join(modules, 'node_modules'), {recursive: true});
  fs.cpSync(vendor, path.join(modules, 'node_modules', 'three'), {recursive: true});
  fs.writeFileSync(path.join(modules, 'node_modules', 'three', 'package.json'), JSON.stringify(
    {name: 'three', type: 'module', exports: {'.': './three.module.js', './addons/*': './jsm/*'}}));
  let js = html.slice(html.indexOf('<script type="module">') + 22, html.lastIndexOf('</script>'));
  js = js.replace("import * as THREE from 'three';",
    "import * as T3 from 'three'; const THREE = {...T3, WebGLRenderer: globalThis.Screen};");
  js += `\nglobalThis.page = {THREE, picks, marks, camera, gizmo, renderer, change, boxCentre, submit,
    get ghost() { return ghost; }, get ghostMain() { return ghostMain; }, get stage() { return stage; }};`;
  const file = path.join(modules, 'twist.mjs');
  fs.writeFileSync(file, js);
  await import(pathToFileURL(file));

  const T = globalThis.page;
  const P = {T, ids, canvas,
    frame() { for (const f of frames.splice(0)) f(); },
    async until(ok, what) {
      for (const t = Date.now(); !ok(); await wait(5)) {
        if (Date.now() - t > 60000) throw new Error('waited a minute for ' + what);
        this.frame();
      }
    },
    part: n => T.picks.find(p => p.userData.partName === n),
    at(v) { const p = v.clone().project(T.camera); return [(p.x + 1) * 500, (1 - p.y) * 400]; },
    pointer(type, [x, y], button = 0) {
      canvas.dispatch(type, {clientX: x, clientY: y, button, pointerId: 1, pointerType: 'mouse'});
    },
    /* tap the middle of a part as it is drawn */
    tap(n) {
      this.frame();
      const p = this.at(new T.THREE.Vector3(...T.boxCentre(this.part(n))));
      this.pointer('pointerdown', p); this.pointer('pointerup', p); this.frame();
    },
    press(key, val) { all.find(e => e.dataset[key] === val).onclick(); this.frame(); },
    choose(stage) { ids.stage.value = stage; ids.stage.dispatch('change'); },
    slide(v) { ids.ex.value = String(v); ids.ex.dispatch('input'); this.frame(); },
    move(...by) { T.ghost.position.add(new T.THREE.Vector3(...by)); T.gizmo.dispatchEvent({type: 'objectChange'}); this.frame(); },
    /* drag one handle of the gizmo outward to `k` times its distance from the middle */
    drag(handle, k) {
      let from = null;
      for (let y = 0; y < 800 && !from; y += 4) for (let x = 0; x < 1000 && !from; x += 4) {
        T.gizmo.pointerHover({x: x / 500 - 1, y: 1 - y / 400, button: 0});
        if (T.gizmo.axis === handle) from = [x, y];
      }
      if (!from) throw new Error('no handle ' + handle);
      const c = this.at(T.ghost.position), to = from.map((v, i) => c[i] + (v - c[i]) * k);
      this.pointer('pointermove', from); this.pointer('pointerdown', from);
      this.pointer('pointermove', to, -1); this.pointer('pointerup', to); this.frame();
    },
    size(o) { const s = new T.THREE.Box3().setFromObject(o).getSize(new T.THREE.Vector3()); return s.toArray(); },
  };
  await P.until(() => T.picks.length > 0, 'the first stage');
  P.frame();
  return P;
}
