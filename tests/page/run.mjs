// node run.mjs <case> <bench url> <twist.html> <an empty folder>. Prints what the case saw, as one JSON line.
import {openPage, wait} from './page.mjs';

const [name, base, page, modules] = process.argv.slice(2);
let release, hold = null;
const gate = new Promise(r => { release = r; });
const P = await openPage(base, page, modules, url => hold && url.includes(hold) ? gate : null);
const {T, ids} = P;

const cases = {
  async 'moved with the parts together'() {
    P.slide(0); P.tap('lid');
    const drawn = [T.boxCentre(P.part('lid')), T.boxCentre(T.ghostMain)];
    P.move(3, 0, 0); await T.submit();
    return {drawn};
  },
  async 'picked one, marked another'() { P.tap('lid'); P.press('m', 'mark'); P.tap('case'); await T.submit(); return {}; },
  async 'moved one, marked another'() {
    P.tap('lid'); P.move(3, 0, 0); P.press('m', 'mark'); P.tap('case'); await T.submit(); return {};
  },
  async 'marked, then changed the stage'() {
    P.press('m', 'mark'); P.tap('case');
    P.choose('assembled'); await P.until(() => T.stage === 'assembled', 'the stage'); P.frame();
    await T.submit();
    return {submit_off: ids.send.disabled, circles: T.marks.children.length};
  },
  async 'marked, then slid the parts together'() {
    P.press('m', 'mark'); P.tap('lid'); P.slide(0);
    const out = {lid: T.boxCentre(P.part('lid')), circle: T.marks.children[0].position.toArray()};
    await T.submit();
    return out;
  },
  async 'stretched along one axis'() {
    P.tap('lid'); P.press('m', 'scale');
    const before = P.size(T.ghostMain); P.drag('Y', 1.5);
    const out = {before, after: P.size(T.ghostMain), panel: ids.delta.textContent};
    await T.submit();
    return out;
  },
  async 'made bigger all round'() {
    P.tap('lid'); T.ghost.scale.setScalar(1.5); P.move(0, 0, 0);
    const panel = ids.delta.textContent; await T.submit();
    return {panel};
  },
  async 'names'() {
    const names = T.picks.map(p => p.userData.partName);
    P.tap('arm.1'); P.move(5, 0, 0); await T.submit();
    return {names};
  },
  async 'changed the stage twice quickly'() {
    hold = 'assembled.glb'; P.choose('assembled'); await wait(20);
    P.choose('printed'); await P.until(() => T.stage === 'printed' && T.picks.length, 'the second stage');
    release(); await wait(300); P.frame();
    return {stage: T.stage, parts: T.picks.map(p => p.userData.partName), chosen: ids.stage.value};
  },
  async 'stages rebuilt while the page is open'() {
    await fetch('/rebuild'); P.choose('parts'); await P.until(() => T.picks.length, 'the stage'); P.frame();
    P.tap('lid');
    return {lid: T.boxCentre(P.part('lid')), turns_about: T.ghost.position.toArray()};
  },
  async 'moved a part that carries another'() {
    P.tap('hand'); P.move(50, 0, 0);
    const shots = [];
    T.renderer.onRender = s => {
      const seen = [];
      s.traverseVisible(o => { if (o.isMesh && o.userData.partName) seen.push(o.userData.partName); });
      shots.push(seen.sort());
    };
    await T.submit();
    return {before: shots[0], after: shots[1]};
  },
};

const seen = await cases[name]();
console.log(JSON.stringify(seen));
process.exit(0);
