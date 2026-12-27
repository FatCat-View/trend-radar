/*!
 * Cat Cursor — a black cat that replaces your pointer (catcursor.space style).
 * Web adaptation inspired by catcursor.space (desktop app by Bitan).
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

  // geometry: viewBox 0 0 80 80 rendered at 64px => scale 0.8
  var S = 0.8;
  var DOT_X = 22, DOT_Y = 60;               // pointer hotspot in viewBox units
  var HOT_X = DOT_X * S, HOT_Y = DOT_Y * S; // 17.6, 48

  var INK = '#141311';
  var EYE = '#ffc233';

  var CSS = "" +
    "html.cc-on,html.cc-on *{cursor:none !important}" +
    "#cc-cat{position:fixed;left:0;top:0;width:64px;height:64px;z-index:2147483000;pointer-events:none;" +
      "opacity:0;transition:opacity .15s ease;will-change:transform}" +
    "#cc-cat.cc-vis{opacity:1}" +
    "#cc-cat .cc-bob{width:100%;height:100%;will-change:transform}" +
    "#cc-cat svg{display:block;width:100%;height:100%;overflow:visible;transform-origin:56% 84%;" +
      "filter:drop-shadow(0 3px 4px rgba(17,19,24,.20))}" +
    /* tail */
    "#cc-cat .cc-tail{transform-box:view-box;transform-origin:56px 60px;animation:cc-tail 1.5s ease-in-out infinite}" +
    "#cc-cat.cc-hot .cc-tail{animation-duration:.45s}" +
    "#cc-cat.cc-sleep .cc-tail{animation-duration:3.6s}" +
    /* eyes */
    "#cc-cat .cc-eyes{filter:drop-shadow(0 0 2.6px rgba(255,186,40,.8))}" +
    "#cc-cat .cc-pupils{transform:translate(calc(var(--ex,0) * 1.6px),calc(var(--ey,0) * 1.3px))}" +
    "#cc-cat .cc-eyes-shut{opacity:0}" +
    "#cc-cat.cc-sleep .cc-eyes{opacity:0}" +
    "#cc-cat.cc-sleep .cc-eyes-shut{opacity:1}" +
    /* ripple on the dot */
    "#cc-cat .cc-ripple{transform-box:fill-box;transform-origin:center;opacity:0}" +
    "#cc-cat.cc-swat .cc-ripple{animation:cc-ripple .5s ease-out}" +
    /* paws step while walking */
    "#cc-cat .cc-paw-a,#cc-cat .cc-paw-b{transform-box:fill-box;transform-origin:center}" +
    "#cc-cat.cc-walk .cc-paw-a{animation:cc-step .22s ease-in-out infinite}" +
    "#cc-cat.cc-walk .cc-paw-b{animation:cc-step .22s ease-in-out infinite;animation-delay:-.11s}" +
    /* states on svg */
    "#cc-cat.cc-sleep svg{animation:cc-breathe 2.9s ease-in-out infinite}" +
    "#cc-cat.cc-shake svg{animation:cc-shake .26s ease-in-out}" +
    "#cc-cat.cc-swat svg{animation:cc-squash .34s cubic-bezier(.3,.7,.4,1)}" +
    /* meow bubble */
    "#cc-cat .cc-meow{position:absolute;left:46px;top:-4px;padding:1px 7px 2px;border-radius:999px;background:#fff;" +
      "border:1.5px solid " + INK + ";color:" + INK + ";font:700 10px/1.35 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;" +
      "white-space:nowrap;opacity:0;transform:translateY(3px) scale(.8);transform-origin:0 100%}" +
    "#cc-cat.cc-meow-on .cc-meow{animation:cc-meow .62s cubic-bezier(.3,1.4,.5,1)}" +
    /* zzz */
    "#cc-cat .cc-zzz{position:absolute;left:52px;top:-8px;width:22px;height:26px;opacity:0;transition:opacity .2s ease}" +
    "#cc-cat.cc-sleep .cc-zzz{opacity:1}" +
    "#cc-cat .cc-zzz i{position:absolute;left:4px;bottom:0;font:700 11px/1 Georgia,'Times New Roman',serif;color:" + INK + ";font-style:normal}" +
    "#cc-cat .cc-zzz i:nth-child(1){animation:cc-z 2.6s linear infinite}" +
    "#cc-cat .cc-zzz i:nth-child(2){animation:cc-z 2.6s linear .85s infinite}" +
    "#cc-cat .cc-zzz i:nth-child(3){animation:cc-z 2.6s linear 1.7s infinite}" +
    "@keyframes cc-tail{0%,100%{transform:rotate(-9deg)}50%{transform:rotate(12deg)}}" +
    "@keyframes cc-step{0%,100%{transform:translateY(0)}50%{transform:translateY(-2.4px)}}" +
    "@keyframes cc-breathe{0%,100%{transform:scale(1)}50%{transform:scale(1.04)}}" +
    "@keyframes cc-squash{0%{transform:scale(1) rotate(0)}35%{transform:scale(1.13,.88) rotate(-4deg)}70%{transform:scale(.95,1.06) rotate(2deg)}100%{transform:scale(1) rotate(0)}}" +
    "@keyframes cc-shake{0%,100%{transform:rotate(0)}25%{transform:rotate(-6deg)}75%{transform:rotate(6deg)}}" +
    "@keyframes cc-ripple{0%{opacity:.85;transform:scale(1)}100%{opacity:0;transform:scale(4.6)}}" +
    "@keyframes cc-meow{0%{opacity:0;transform:translateY(3px) scale(.8)}22%{opacity:1;transform:translateY(0) scale(1.06)}70%{opacity:1;transform:translateY(-1px) scale(1)}100%{opacity:0;transform:translateY(-4px) scale(1)}}" +
    "@keyframes cc-z{0%{transform:translate(0,0) scale(.6);opacity:0}20%{opacity:1}100%{transform:translate(-10px,-16px) scale(1.05);opacity:0}}" +
    "@media (prefers-reduced-motion:reduce){#cc-cat{display:none !important}}";

  var WHITE_G = "" +
    '<g fill="#fff" stroke="#fff" stroke-width="7" stroke-linejoin="round" stroke-linecap="round">' +
      '<path d="M56 60c7 .6 12-3.6 12.4-10.5" fill="none"/>' +
      '<path d="M46 33c8.5 0 13.5 6.6 13.5 15 0 8.6-5.6 15-13.5 15s-13.5-6.4-13.5-15c0-8.4 5-15 13.5-15z"/>' +
      '<path d="M34.5 18.5 32.5 5.5l12 6.2z"/>' +
      '<path d="M57.5 18.5 59.5 5.5l-12 6.2z"/>' +
      '<circle cx="46" cy="25.5" r="13.5"/>' +
    '</g>';

  var SVG = "" +
    '<svg viewBox="0 0 80 80" aria-hidden="true" focusable="false">' +
      '<circle class="cc-ripple" cx="' + DOT_X + '" cy="' + DOT_Y + '" r="3.4" fill="none" stroke="' + INK + '" stroke-width="1.7"/>' +
      WHITE_G +
      '<g fill="' + INK + '">' +
        '<path class="cc-tail" d="M56 60c7 .6 12-3.6 12.4-10.5" fill="none" stroke="' + INK + '" stroke-width="5" stroke-linecap="round"/>' +
        '<path d="M46 33c8.5 0 13.5 6.6 13.5 15 0 8.6-5.6 15-13.5 15s-13.5-6.4-13.5-15c0-8.4 5-15 13.5-15z"/>' +
        '<g transform="translate(41 63)"><ellipse class="cc-paw-a" cx="0" cy="0" rx="4.4" ry="2.6"/></g>' +
        '<g transform="translate(51 63)"><ellipse class="cc-paw-b" cx="0" cy="0" rx="4.4" ry="2.6"/></g>' +
        '<path d="M34.5 18.5 32.5 5.5l12 6.2z"/>' +
        '<path d="M57.5 18.5 59.5 5.5l-12 6.2z"/>' +
        '<circle cx="46" cy="25.5" r="13.5"/>' +
      '</g>' +
      '<g class="cc-eyes" fill="' + EYE + '">' +
        '<circle cx="40.4" cy="25.8" r="3.5"/><circle cx="51.6" cy="25.8" r="3.5"/>' +
        '<g class="cc-pupils" fill="' + INK + '">' +
          '<circle cx="40.4" cy="25.8" r="1.45"/><circle cx="51.6" cy="25.8" r="1.45"/>' +
        '</g>' +
      '</g>' +
      '<g class="cc-eyes-shut" fill="none" stroke="' + EYE + '" stroke-width="2" stroke-linecap="round">' +
        '<path d="M37.2 25.8q3.2 2.5 6.4 0"/><path d="M48.4 25.8q3.2 2.5 6.4 0"/>' +
      '</g>' +
      '<circle cx="' + DOT_X + '" cy="' + DOT_Y + '" r="3.3" fill="' + INK + '" stroke="#fff" stroke-width="2"/>' +
    '</svg>' +
    '<div class="cc-meow" aria-hidden="true">喵!</div>' +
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
  var swatTimer = 0, shakeTimer = 0, bubbleTimer = 0, raf = 0, stopped = false;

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

    // exact tracking (the dot must mark the true click point)
    var dx = tx - px, dy = ty - py;
    px = tx; py = ty;
    var sp = Math.sqrt(dx * dx + dy * dy) / dt; // px per ms
    var moving = sp > 0.05;

    if (moving !== walking) { walking = moving; cls('cc-walk', moving); }
    if (moving) {
      phase += dt * 0.023;
      if (sleeping) setSleep(false);
    }
    var bob = moving ? Math.sin(phase) * 1.7 : 0;
    var tiltTarget = Math.max(-9, Math.min(9, dx / dt * 10));
    tilt += (tiltTarget - tilt) * 0.18;

    var exT = Math.max(-1, Math.min(1, dx / dt * 6));
    var eyT = Math.max(-1, Math.min(1, dy / dt * 6));
    ex += (exT - ex) * 0.24;
    ey += (eyT - ey) * 0.24;

    el.style.transform = 'translate3d(' + (tx - HOT_X).toFixed(1) + 'px,' + (ty - HOT_Y).toFixed(1) + 'px,0)';
    bobEl.style.transform = 'translateY(' + bob.toFixed(2) + 'px) rotate(' + tilt.toFixed(2) + 'deg)';
    el.style.setProperty('--ex', ex.toFixed(2));
    el.style.setProperty('--ey', ey.toFixed(2));

    if (!sleeping && !down && now - lastMove > 2800) setSleep(true);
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
    void el.offsetWidth;
    cls('cc-swat', true);
    cls('cc-meow-on', false);
    void el.offsetWidth;
    cls('cc-meow-on', true);
    clearTimeout(swatTimer);
    swatTimer = setTimeout(function () { cls('cc-swat', false); cls('cc-meow-on', false); down = false; }, 520);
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
