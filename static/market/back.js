/* The arrow that goes back, at the top left of the window.

   Streamlit writes one address per step of a navigation, some of them of pages that never
   existed, and on the way back it asks for the old page with the question of the one being
   left.  Here every visit is one step, and going back opens what the address says. */
const main = () => document.querySelector('[data-testid="stMain"]');
const here = () => location.pathname + location.search;

/* The part of Streamlit that listens to the arrow. */
function streamlit() {
  const root = document.getElementById('root'), key = root && Object.keys(root).find(k => k.startsWith('__reactContainer$')), left = key ? [root[key]] : [];
  for (let n = 0; left.length && n < 4000; n++) {
    const part = left.pop();
    if (typeof part?.stateNode?.onHistoryChange === 'function' && part.stateNode.setState) return part.stateNode;
    if (part?.sibling) left.push(part.sibling);
    if (part?.child) left.push(part.child);
  }
  return null;
}

function install() {
  const push = history.pushState.bind(history), swap = history.replaceState.bind(history), app = streamlit();
  const me = { at: history.state?.step ?? 0, shown: here(), touched: false, when: 0, scroll: {}, timer: 0 };
  swap({ ...history.state, step: me.at }, '');
  if (app) removeEventListener('popstate', app.onHistoryChange, false);
  const write = always => (state, title, url) => {
    const to = new URL(url ?? location.href, location.href);
    if (!always && to.pathname + to.search === here()) return;                              // the reader has just come back to it
    if (!always && me.touched && Date.now() - me.when > 700) { me.at++; me.when = Date.now(); me.touched = false; push({ ...state, step: me.at }, '', to); } else swap({ ...state, step: me.at }, '', to);
    me.shown = here();
  };
  history.pushState = write(false); history.replaceState = write(true);
  for (const kind of ['pointerdown', 'keydown', 'click']) addEventListener(kind, e => { if (!e.isTrusted) return; me.touched = true; clearInterval(me.timer); me.scroll[me.at] = main()?.scrollTop || 0; }, true);
  addEventListener('wheel', () => clearInterval(me.timer), { capture: true, passive: true });
  addEventListener('popstate', e => {
    if (here() === me.shown) return;                                                        // a jump inside the same page
    me.scroll[me.at] = main()?.scrollTop || 0; me.at = e.state?.step ?? 0; me.touched = false; me.shown = here();
    if (!app) { location.reload(); return; }                                                // slower, and just as right
    app.setState({ queryParams: location.search.slice(1) }, app.onHistoryChange);
    settle(me, me.scroll[me.at] || 0);
  });
  return me;
}

/* Back where the reader was, as soon as the page is long enough again. */
function settle(me, want) {
  clearInterval(me.timer);
  if (!want) return;
  let held = 0, left = 60;
  me.timer = setInterval(() => {
    const el = main();
    if (!el || --left < 0 || held > 5) { clearInterval(me.timer); return; }
    if (el.scrollHeight - el.clientHeight < want - 4) return;
    if (Math.abs(el.scrollTop - want) < 4) held++; else { held = 0; el.scrollTop = want; }
  }, 150);
}

export function mount() { window.analyzerBack ||= install(); return () => {}; }
