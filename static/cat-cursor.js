/*!
 * Cat Cursor — a chubby orange kitten replaces your pointer.
 * Web take on the visual style of brocketdesign/cat-cursor (desktop app, Swift/C#).
 * The small dot marks the exact click point. Self-contained, no dependencies.
 * Disable with ?catcursor=0 or CatCursor.disable().
 */
(function () {
  'use strict';

  var STORE_KEY = 'cc-enabled';
  var root = document.documentElement;
  if (window.__catCursor) return;
  var qs = new URLSearchParams(location.search);
  if (qs.get('catcursor') === '0' || qs.get('catcursor') === 'off') return;
  try { if (localStorage.getItem(STORE_KEY) === 'off') return; } catch (e) {}
  if (window.matchMedia && matchMedia('(hover: none), (pointer: coarse)').matches) return;
  if (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches) return;

  // viewBox 0 0 100 112 rendered at 68 x 76.16  => scale 0.68
  var W = 68, H = 76.16;
  var DOT_X = 17, DOT_Y = 99;                 // pointer hotspot in viewBox units
  var HOT_X = DOT_X * 0.68, HOT_Y = DOT_Y * 0.68;
  var TAIL_PATH = 'M67 88 C 80 88, 90 78, 90 64 C 90 46, 88 30, 84 16';

  var CSS = "" +
    "html.cc-on,html.cc-on *{cursor:none !important}" +
    "#cc-cat{position:fixed;left:0;top:0;width:" + W + "px;height:" + H + "px;z-index:2147483000;pointer-events:none;" +
      "opacity:0;transition:opacity .15s ease;will-change:transform}" +
    "#cc-cat.cc-vis{opacity:1}" +
    "#cc-cat .cc-bob{width:100%;height:100%;will-change:transform}" +
    "#cc-cat svg{display:block;width:100%;height:100%;overflow:visible;transform-origin:50% 88%;" +
      "filter:drop-shadow(0 2px 3px rgba(17,19,24,.16));animation:cc-breathe 3.6s ease-in-out infinite}" +
    /* tail */
    "#cc-cat .cc-tail{transform-box:view-box;transform-origin:67px 88px;animation:cc-tail 1.9s ease-in-out infinite}" +
    "#cc-cat.cc-walk .cc-tail{animation-duration:.85s}" +
    "#cc-cat.cc-hot .cc-tail{animation-duration:.5s}" +
    "#cc-cat.cc-sleep .cc-tail{animation-duration:4s}" +
    /* eyes */
    "#cc-cat .cc-blink{transform-box:fill-box;transform-origin:50% 42%;animation:cc-blink 5.4s infinite}" +
    "#cc-cat .cc-eyes{transform-box:fill-box;transform-origin:50% 50%;transition:transform .18s ease}" +
    "#cc-cat.cc-hot .cc-eyes{transform:scale(1.06)}" +
    "#cc-cat .cc-pupils{transform:translate(calc(var(--ex,0) * 1.5px),calc(var(--ey,0) * 1.2px))}" +
    "#cc-cat .cc-eyes-shut{opacity:0}" +
    "#cc-cat.cc-sleep .cc-eyes{opacity:0}" +
    "#cc-cat.cc-sleep .cc-eyes-shut{opacity:1}" +
    /* paws step while walking */
    "#cc-cat .cc-paw-a,#cc-cat .cc-paw-b{transform-box:fill-box;transform-origin:center}" +
    "#cc-cat.cc-walk .cc-paw-a{animation:cc-step .2s ease-in-out infinite}" +
    "#cc-cat.cc-walk .cc-paw-b{animation:cc-step .2s ease-in-out infinite;animation-delay:-.1s}" +
    /* ripple + stars on click */
    "#cc-cat .cc-ripple{transform-box:fill-box;transform-origin:center;opacity:0}" +
    "#cc-cat.cc-swat .cc-ripple{animation:cc-ripple .5s ease-out}" +
    "#cc-cat .cc-stars{opacity:0}" +
    "#cc-cat.cc-swat .cc-stars{animation:cc-stars .55s ease-out}" +
    /* states on svg */
    "#cc-cat.cc-shake svg{animation:cc-shake .26s ease-in-out}" +
    "#cc-cat.cc-swat svg{animation:cc-squash .34s cubic-bezier(.3,.7,.4,1)}" +
    /* meow bubble */
    "#cc-cat .cc-meow{position:absolute;left:44px;top:-6px;padding:1px 7px 2px;border-radius:999px;background:#fff;" +
      "border:1.5px solid #141311;color:#141311;font:700 10px/1.4 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;" +
      "white-space:nowrap;opacity:0;transform:translateY(3px) scale(.8);transform-origin:0 100%}" +
    "#cc-cat.cc-meow-on .cc-meow{animation:cc-meow .62s cubic-bezier(.3,1.4,.5,1)}" +
    /* zzz */
    "#cc-cat .cc-zzz{position:absolute;left:46px;top:-10px;width:24px;height:28px;opacity:0;transition:opacity .2s ease}" +
    "#cc-cat.cc-sleep .cc-zzz{opacity:1}" +
    "#cc-cat .cc-zzz i{position:absolute;left:4px;bottom:0;font:700 11px/1 Georgia,'Times New Roman',serif;color:#8a5a2b;font-style:normal}" +
    "#cc-cat .cc-zzz i:nth-child(1){animation:cc-z 2.6s linear infinite}" +
    "#cc-cat .cc-zzz i:nth-child(2){animation:cc-z 2.6s linear .85s infinite}" +
    "#cc-cat .cc-zzz i:nth-child(3){animation:cc-z 2.6s linear 1.7s infinite}" +
    "@keyframes cc-breathe{0%,100%{transform:scale(1)}50%{transform:scale(1.028)}}" +
    "@keyframes cc-tail{0%,100%{transform:rotate(-5deg)}50%{transform:rotate(9deg)}}" +
    "@keyframes cc-blink{0%,94%,100%{transform:scaleY(1)}96%,98%{transform:scaleY(.08)}}" +
    "@keyframes cc-step{0%,100%{transform:translateY(0)}50%{transform:translateY(-1.8px)}}" +
    "@keyframes cc-squash{0%{transform:scale(1) rotate(0)}35%{transform:scale(1.12,.89) rotate(-4deg)}70%{transform:scale(.96,1.05) rotate(2deg)}100%{transform:scale(1) rotate(0)}}" +
    "@keyframes cc-shake{0%,100%{transform:rotate(0)}25%{transform:rotate(-6deg)}75%{transform:rotate(6deg)}}" +
    "@keyframes cc-ripple{0%{opacity:.85;transform:scale(1)}100%{opacity:0;transform:scale(4.4)}}" +
    "@keyframes cc-stars{0%{opacity:0;transform:translate(0,0) scale(.5)}25%{opacity:1}100%{opacity:0;transform:translate(0,-10px) scale(1.1)}}" +
    "@keyframes cc-meow{0%{opacity:0;transform:translateY(3px) scale(.8)}22%{opacity:1;transform:translateY(0) scale(1.06)}70%{opacity:1;transform:translateY(-1px) scale(1)}100%{opacity:0;transform:translateY(-4px) scale(1)}}" +
    "@keyframes cc-z{0%{transform:translate(0,0) scale(.6);opacity:0}20%{opacity:1}100%{transform:translate(-10px,-16px) scale(1.05);opacity:0}}" +
    "@media (prefers-reduced-motion:reduce){#cc-cat{display:none !important}}";

  var SVG = "" +
    '<svg viewBox="0 0 100 112" aria-hidden="true" focusable="false">' +
      '<defs>' +
        '<linearGradient id="ccFur" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffbb6d"/><stop offset="1" stop-color="#ef8a2c"/></linearGradient>' +
        '<radialGradient id="ccBelly" cx="50%" cy="32%" r="75%"><stop offset="0" stop-color="#fffaf0"/><stop offset="1" stop-color="#ffe2bd"/></radialGradient>' +
        '<radialGradient id="ccIris" cx="38%" cy="32%" r="80%"><stop offset="0" stop-color="#ffd873"/><stop offset=".55" stop-color="#f5a12d"/><stop offset="1" stop-color="#c96a12"/></radialGradient>' +
      '</defs>' +
      '<ellipse cx="50" cy="103" rx="26" ry="5" fill="#141311" opacity=".13"/>' +
      /* white sticker silhouette */
      '<g fill="#fff" stroke="#fff" stroke-width="8" stroke-linejoin="round" stroke-linecap="round">' +
        '<path d="' + TAIL_PATH + '" fill="none" stroke-width="18"/>' +
        '<ellipse cx="50" cy="79" rx="21" ry="19"/>' +
        '<ellipse cx="35" cy="97.5" rx="7" ry="5"/>' +
        '<ellipse cx="65" cy="97.5" rx="7" ry="5"/>' +
        '<path d="M27.5 34 24 8.5c-.4-2.2 1.6-3.4 3.4-2.2L47 20.5z"/>' +
        '<path d="M72.5 34 76 8.5c.4-2.2-1.6-3.4-3.4-2.2L53 20.5z"/>' +
        '<circle cx="50" cy="46" r="27"/>' +
      '</g>' +
      /* tail */
      '<g class="cc-tail">' +
        '<path d="' + TAIL_PATH + '" fill="none" stroke="url(#ccFur)" stroke-width="10" stroke-linecap="round"/>' +
        '<path d="' + TAIL_PATH + '" fill="none" stroke="#d97a22" stroke-width="10" stroke-linecap="round" stroke-dasharray="5 12" opacity=".9"/>' +
        '<circle cx="84" cy="16" r="5.6" fill="#fff6e6"/>' +
      '</g>' +
      /* body */
      '<ellipse cx="50" cy="79" rx="21" ry="19" fill="url(#ccFur)"/>' +
      '<ellipse cx="50" cy="84" rx="12.5" ry="11.5" fill="url(#ccBelly)"/>' +
      '<ellipse cx="35" cy="97.5" rx="7" ry="5" fill="#fff6e6"/>' +
      '<ellipse cx="65" cy="97.5" rx="7" ry="5" fill="#fff6e6"/>' +
      '<g transform="translate(44 99)"><ellipse class="cc-paw-a" cx="0" cy="0" rx="5.2" ry="4.4" fill="#fff6e6"/></g>' +
      '<g transform="translate(56 99)"><ellipse class="cc-paw-b" cx="0" cy="0" rx="5.2" ry="4.4" fill="#fff6e6"/></g>' +
      '<path d="M42 99.8v2.2M46 99.8v2.2M54 99.8v2.2M58 99.8v2.2" stroke="#d9a877" stroke-width="1" stroke-linecap="round"/>' +
      /* ears */
      '<path d="M27.5 34 24 8.5c-.4-2.2 1.6-3.4 3.4-2.2L47 20.5z" fill="url(#ccFur)" stroke="url(#ccFur)" stroke-width="3" stroke-linejoin="round"/>' +
      '<path d="M72.5 34 76 8.5c.4-2.2-1.6-3.4-3.4-2.2L53 20.5z" fill="url(#ccFur)" stroke="url(#ccFur)" stroke-width="3" stroke-linejoin="round"/>' +
      '<path d="M30.5 30 28.4 14.6 40 23z" fill="#ffb0b0" opacity=".92"/>' +
      '<path d="M69.5 30 71.6 14.6 60 23z" fill="#ffb0b0" opacity=".92"/>' +
      /* head */
      '<circle cx="50" cy="46" r="27" fill="url(#ccFur)"/>' +
      '<path d="M50 20.5v7M43.5 21.6l-1.6 6.4M56.5 21.6l1.6 6.4" stroke="#d97a22" stroke-width="2.2" stroke-linecap="round" opacity=".85"/>' +
      '<path d="M24.4 43.5h6M23.8 48.6h5.6M75.6 43.5h-6M76.2 48.6h-5.6" stroke="#d97a22" stroke-width="2" stroke-linecap="round" opacity=".8"/>' +
      /* muzzle, blush */
      '<ellipse cx="50" cy="56" rx="14.5" ry="10.5" fill="url(#ccBelly)"/>' +
      '<ellipse cx="30.5" cy="55.2" rx="4.8" ry="3" fill="#ff7f5c" opacity=".3"/>' +
      '<ellipse cx="69.5" cy="55.2" rx="4.8" ry="3" fill="#ff7f5c" opacity=".3"/>' +
      /* eyes */
      '<g class="cc-eyes"><g class="cc-blink">' +
        '<circle cx="39.2" cy="45.5" r="7.6" fill="#3b2414"/>' +
        '<circle cx="39.2" cy="45.5" r="6.1" fill="url(#ccIris)"/>' +
        '<circle cx="60.8" cy="45.5" r="7.6" fill="#3b2414"/>' +
        '<circle cx="60.8" cy="45.5" r="6.1" fill="url(#ccIris)"/>' +
        '<g class="cc-pupils">' +
          '<circle cx="39.2" cy="45.7" r="3.4" fill="#231208"/>' +
          '<circle cx="36.8" cy="43" r="2.1" fill="#fff"/>' +
          '<circle cx="41.2" cy="48" r=".95" fill="#fff" opacity=".9"/>' +
          '<circle cx="60.8" cy="45.7" r="3.4" fill="#231208"/>' +
          '<circle cx="58.4" cy="43" r="2.1" fill="#fff"/>' +
          '<circle cx="62.8" cy="48" r=".95" fill="#fff" opacity=".9"/>' +
        '</g>' +
      '</g></g>' +
      '<g class="cc-eyes-shut" fill="none" stroke="#3b2414" stroke-width="2.6" stroke-linecap="round">' +
        '<path d="M32.2 45.6q7 5.2 14 0"/><path d="M53.8 45.6q7 5.2 14 0"/>' +
      '</g>' +
      /* nose + mouth */
      '<path d="M47.7 54.4q2.3-1.4 4.6 0-.8 2.2-2.3 2.5-1.5-.3-2.3-2.5z" fill="#f2807f"/>' +
      '<path d="M50 57.2q-2.4 3.1-4.6.6M50 57.2q2.4 3.1 4.6.6" fill="none" stroke="#6b3f1d" stroke-width="1.3" stroke-linecap="round"/>' +
      /* whiskers */
      '<path d="M31 54.6 20.4 52.6M31.6 57.6 21.2 59.4M69 54.6l10.6-2M68.4 57.6l10.4 1.8" stroke="#8a5a2b" stroke-width="1.2" stroke-linecap="round" opacity=".5"/>' +
      /* click stars */
      '<g class="cc-stars" fill="#ffc233" stroke="#d98a12" stroke-width=".8" stroke-linejoin="round">' +
        '<path d="M26 30l1.5 3 3 1.5-3 1.5-1.5 3-1.5-3-3-1.5 3-1.5z"/>' +
        '<path d="M74 24l1.2 2.4 2.4 1.2-2.4 1.2-1.2 2.4-1.2-2.4-2.4-1.2 2.4-1.2z"/>' +
      '</g>' +
      /* pointer dot */
      '<circle class="cc-ripple" cx="' + DOT_X + '" cy="' + DOT_Y + '" r="3.4" fill="none" stroke="#141311" stroke-width="1.7"/>' +
      '<circle cx="' + DOT_X + '" cy="' + DOT_Y + '" r="3.3" fill="#141311" stroke="#fff" stroke-width="2"/>' +
    '</svg>' +
    '<div class="cc-meow" aria-hidden="true">喵~</div>' +
    '<div class="cc-zzz" aria-hidden="true"><i>z</i><i>z</i><i>z</i></div>';

  var style = document.createElement('style');
  style.id = 'cc-cat-style';
  style.textContent = CSS;
  (document.head || root).appendChild(style);

  var el = document.createElement('div');
  el.id = 'cc-cat';
  el.setAttribute('aria-hidden', 'true');
  el.innerHTML = '<div class="cc-bob">' + SVG + '</div>';
  document.body.appendChild(el);

  var bobEl = el.firstChild;
  var tx = innerWidth / 2, ty = innerHeight / 2, px = tx, py = ty;
  var last = performance.now(), phase = 0, tilt = 0, ex = 0, ey = 0;
  var lastMove = performance.now();
  var sleeping = false, hot = false, walking = false, suppressed = false, visible = false, down = false;
  var swatTimer = 0, shakeTimer = 0, raf = 0, stopped = false;

  function cls(name, on) { el.classList.toggle(name, !!on); }
  function setSleep(v) {
    if (sleeping === v) return;
    sleeping = v; cls('cc-sleep', v);
    if (v) { hot = false; cls('cc-hot', false); cls('cc-walk', false); walking = false; }
  }
  function show(v) {
    if (visible === v) return;
    visible = v; cls('cc-vis', v);
    if (v) root.classList.add('cc-on'); else root.classList.remove('cc-on');
  }

  function frame(now) {
    if (stopped) return;
    var dt = Math.min(48, now - last) || 16;
    last = now;

    var dx = tx - px, dy = ty - py;
    px = tx; py = ty;
    var sp = Math.sqrt(dx * dx + dy * dy) / dt;
    var moving = sp > 0.05;

    if (moving !== walking) { walking = moving; cls('cc-walk', moving); }
    if (moving) {
      phase += dt * 0.026;
      if (sleeping) setSleep(false);
    }
    var bob = moving ? Math.abs(Math.sin(phase)) * 2.2 : 0;
    var tiltTarget = Math.max(-8, Math.min(8, dx / dt * 9));
    tilt += (tiltTarget - tilt) * 0.18;

    var exT = Math.max(-1, Math.min(1, dx / dt * 6));
    var eyT = Math.max(-1, Math.min(1, dy / dt * 6));
    ex += (exT - ex) * 0.26;
    ey += (eyT - ey) * 0.26;

    el.style.transform = 'translate3d(' + (tx - HOT_X).toFixed(1) + 'px,' + (ty - HOT_Y).toFixed(1) + 'px,0)';
    bobEl.style.transform = 'translateY(' + (-bob).toFixed(2) + 'px) rotate(' + tilt.toFixed(2) + 'deg)';
    el.style.setProperty('--ex', ex.toFixed(2));
    el.style.setProperty('--ey', ey.toFixed(2));

    if (!sleeping && !down && now - lastMove > 3000) setSleep(true);
    raf = requestAnimationFrame(frame);
  }

  var HOT_SEL = 'a,button,[role="button"],summary,label,.chip,.btn,.tchip,.tagchip,.toggle,.atlas-mini,.atlas-row,.atlas-pills button,.atlas-tabs button';
  var FIELD_SEL = 'input,textarea,select,option,[contenteditable="true"],[contenteditable=""]';

  function inField(t) {
    try { return !!(t && t.closest && t.closest(FIELD_SEL)); } catch (e) { return false; }
  }
  function hideAll() {
    root.classList.remove('cc-on');
    cls('cc-vis', false); visible = false;
  }

  function onMove(e) {
    if (e.pointerType === 'touch') return;
    tx = e.clientX; ty = e.clientY;
    lastMove = performance.now();
    var f = inField(e.target);
    if (f !== suppressed) {
      suppressed = f;
      if (f) hideAll();
      else show(true);
    }
    if (f) return;
    if (!visible) show(true);
    var h = false;
    try { h = !!(e.target && e.target.closest && e.target.closest(HOT_SEL)); } catch (err) {}
    if (h !== hot) { hot = h; cls('cc-hot', h); }
  }

  function swat() {
    if (suppressed || !visible) return;
    down = true;
    setSleep(false);
    cls('cc-swat', false);
    cls('cc-meow-on', false);
    void el.offsetWidth;
    cls('cc-swat', true);
    cls('cc-meow-on', true);
    clearTimeout(swatTimer);
    swatTimer = setTimeout(function () { cls('cc-swat', false); cls('cc-meow-on', false); down = false; }, 540);
  }
  function onDown(e) {
    if (e.pointerType === 'touch') return;
    tx = e.clientX; ty = e.clientY; lastMove = performance.now();
    var f = inField(e.target);
    suppressed = f;
    if (f) { hideAll(); down = false; return; }
    if (!visible) show(true);
    swat();
  }
  function onWheel() {
    if (suppressed || !visible) return;
    cls('cc-shake', false);
    void el.offsetWidth;
    cls('cc-shake', true);
    clearTimeout(shakeTimer);
    shakeTimer = setTimeout(function () { cls('cc-shake', false); }, 280);
  }
  function onLeaveDoc(e) { if (!e.relatedTarget) hideAll(); }
  function onEnter() { if (!suppressed) root.classList.add('cc-on'); }
  function onBlur() { hideAll(); }
  function onVis() { if (document.hidden) hideAll(); }

  window.addEventListener('pointermove', onMove, { passive: true });
  window.addEventListener('pointerdown', onDown, { passive: true });
  window.addEventListener('wheel', onWheel, { passive: true });
  document.addEventListener('mouseout', onLeaveDoc);
  document.addEventListener('mouseover', onEnter);
  window.addEventListener('blur', onBlur);
  document.addEventListener('visibilitychange', onVis);

  raf = requestAnimationFrame(frame);

  window.__catCursor = true;
  window.CatCursor = {
    el: el,
    enable: function () {
      if (!stopped) return;
      stopped = false;
      try { localStorage.removeItem(STORE_KEY); } catch (e) {}
      if (!el.isConnected) document.body.appendChild(el);
      last = performance.now();
      raf = requestAnimationFrame(frame);
    },
    disable: function () {
      stopped = true;
      cancelAnimationFrame(raf);
      try { localStorage.setItem(STORE_KEY, 'off'); } catch (e) {}
      hideAll();
      if (el.parentNode) el.parentNode.removeChild(el);
    }
  };
})();
