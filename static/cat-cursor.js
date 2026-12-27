/*!
 * Cat Cursor — a little cat that lives on your pointer.
 * Web adaptation inspired by catcursor.space (desktop app by Bitan).
 * Self-contained, no dependencies. Disable with ?catcursor=0 or CatCursor.disable().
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

  var SIZE = 46;
  var HOT_X = 24, HOT_Y = 26; // pointer hotspot (between the eyes)

  var CSS = "" +
    "html.cc-on,html.cc-on *{cursor:none !important}" +
    "#cc-cat{position:fixed;left:0;top:0;width:" + SIZE + "px;height:" + SIZE + "px;z-index:2147483000;" +
      "pointer-events:none;opacity:0;transition:opacity .16s ease;will-change:transform}" +
    "#cc-cat.cc-vis{opacity:1}" +
    "#cc-cat .cc-bob{width:100%;height:100%;transform-origin:24px 26px;will-change:transform}" +
    "#cc-cat svg{display:block;width:100%;height:100%;overflow:visible;transform-origin:50% 56%;" +
      "filter:drop-shadow(0 3px 4px rgba(17,19,24,.22))}" +
    "#cc-cat .cc-stroke{stroke:#141311}" +
    "#cc-cat .cc-tail{transform-box:view-box;transform-origin:36.5px 35px;animation:cc-tail 1.7s ease-in-out infinite}" +
    "#cc-cat .cc-halo{opacity:0;transition:opacity .2s ease}" +
    "#cc-cat.cc-hot .cc-halo{opacity:.16}" +
    "#cc-cat.cc-hot .cc-tail{animation-duration:.5s}" +
    "#cc-cat .cc-eyes-open{transform:translate(calc(var(--ex,0) * 1.7px),calc(var(--ey,0) * 1.3px))}" +
    "#cc-cat .cc-eyes-sleep{opacity:0}" +
    "#cc-cat.cc-sleep .cc-eyes-open{opacity:0}" +
    "#cc-cat.cc-sleep .cc-eyes-sleep{opacity:1}" +
    "#cc-cat.cc-sleep svg{animation:cc-breathe 2.9s ease-in-out infinite}" +
    "#cc-cat.cc-sleep .cc-tail{animation-duration:3.4s}" +
    "#cc-cat .cc-paw{opacity:0}" +
    "#cc-cat.cc-swat .cc-paw{opacity:1}" +
    "#cc-cat.cc-swat .cc-paw-in{animation:cc-swatpaw .36s cubic-bezier(.3,.7,.4,1)}" +
    "#cc-cat.cc-swat svg{animation:cc-squash .36s cubic-bezier(.3,.7,.4,1)}" +
    "#cc-cat .cc-zzz{position:absolute;right:-4px;top:-14px;width:20px;height:24px;opacity:0;transition:opacity .2s ease}" +
    "#cc-cat.cc-sleep .cc-zzz{opacity:1}" +
    "#cc-cat .cc-zzz i{position:absolute;right:0;bottom:0;font:700 11px/1 Georgia,'Times New Roman',serif;color:#e0701c;font-style:normal}" +
    "#cc-cat .cc-zzz i:nth-child(1){animation:cc-z 2.6s linear infinite}" +
    "#cc-cat .cc-zzz i:nth-child(2){animation:cc-z 2.6s linear .85s infinite}" +
    "#cc-cat .cc-zzz i:nth-child(3){animation:cc-z 2.6s linear 1.7s infinite}" +
    "@keyframes cc-tail{0%,100%{transform:rotate(-7deg)}50%{transform:rotate(13deg)}}" +
    "@keyframes cc-breathe{0%,100%{transform:scale(1)}50%{transform:scale(1.045)}}" +
    "@keyframes cc-squash{0%{transform:scale(1) rotate(0)}35%{transform:scale(1.14,.9) rotate(-5deg)}70%{transform:scale(.96,1.05) rotate(2deg)}100%{transform:scale(1) rotate(0)}}" +
    "@keyframes cc-swatpaw{0%{transform:translate(0,0) rotate(0)}45%{transform:translate(-5px,-7px) rotate(-28deg) scale(1.1)}100%{transform:translate(0,0) rotate(0)}}" +
    "@keyframes cc-z{0%{transform:translate(0,0) scale(.6);opacity:0}20%{opacity:1}100%{transform:translate(-9px,-14px) scale(1.05);opacity:0}}" +
    "@media (prefers-reduced-motion:reduce){#cc-cat{display:none !important}}";

  var SVG = "" +
    '<svg viewBox="0 0 48 48" aria-hidden="true" focusable="false">' +
      '<circle class="cc-halo" cx="24" cy="26" r="20" fill="#e0701c"/>' +
      '<path class="cc-tail" d="M36.5 35c6 .4 8.4 5.4 5.2 9.8" fill="none" stroke="#e0701c" stroke-width="2.6" stroke-linecap="round"/>' +
      '<path class="cc-stroke" d="M10.8 20.4 9.6 8.4l9.6 6a15.6 15.6 0 0 1 9.6 0l9.6-6-1.2 12" fill="#e0701c" stroke-width="1.8" stroke-linejoin="round"/>' +
      '<ellipse cx="24" cy="26.5" rx="14.6" ry="12.6" fill="#fff3e8" stroke-width="1.8" class="cc-stroke"/>' +
      '<g class="cc-eyes-open">' +
        '<circle cx="18.6" cy="26.2" r="2" fill="#141311"/>' +
        '<circle cx="29.4" cy="26.2" r="2" fill="#141311"/>' +
        '<circle cx="19.3" cy="25.5" r=".6" fill="#fff"/>' +
        '<circle cx="30.1" cy="25.5" r=".6" fill="#fff"/>' +
      '</g>' +
      '<g class="cc-eyes-sleep" fill="none" stroke="#141311" stroke-width="1.7" stroke-linecap="round">' +
        '<path d="M16.2 26.2q2.4 2 4.8 0"/><path d="M27 26.2q2.4 2 4.8 0"/>' +
      '</g>' +
      '<path d="M22.3 30.9l1.7 1.4 1.7-1.4" fill="none" stroke="#e0701c" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>' +
      '<path class="cc-stroke" d="M9.8 28.6h-4M10.2 31.8l-3.8 1.2M38.2 28.6h4M37.8 31.8l3.8 1.2" fill="none" stroke-width="1.25" stroke-linecap="round"/>' +
      '<g class="cc-paw" transform="translate(37 34)"><g class="cc-paw-in">' +
        '<ellipse cx="0" cy="0" rx="5.4" ry="4.6" fill="#fff3e8" stroke="#141311" stroke-width="1.5"/>' +
        '<path d="M-2.4-.6-3.8-2M0-1.2V-3M2.4-.6 3.8-2" fill="none" stroke="#e0701c" stroke-width="1.2" stroke-linecap="round"/>' +
      '</g></g>' +
    '</svg>' +
    '<div class="cc-zzz" aria-hidden="true"><i>z</i><i>z</i><i>z</i></div>';

  var style = document.createElement('style');
  style.id = 'cc-cat-style';
  style.textContent = CSS;
  (document.head || root).appendChild(style);

  var el = document.createElement('div');
  el.id = 'cc-cat';
  el.setAttribute('aria-hidden', 'true');
  el.innerHTML = '<div class="cc-bob">' + SVG + '</div>';
  var bobEl = el.firstChild;
  document.body.appendChild(el);

  var tx = innerWidth / 2, ty = innerHeight / 2, cx = tx, cy = ty;
  var last = performance.now(), phase = 0, tilt = 0, ex = 0, ey = 0;
  var lastMove = performance.now(), lastShow = 0;
  var sleeping = false, hot = false, suppressed = false, visible = false, down = false;
  var swatTimer = 0, raf = 0, stopped = false;

  function setSleep(v) {
    if (sleeping === v) return;
    sleeping = v;
    el.classList.toggle('cc-sleep', v);
    if (v) { hot = false; el.classList.remove('cc-hot'); }
  }
  function show(v) {
    if (visible === v) return;
    visible = v;
    el.classList.toggle('cc-vis', v);
    if (v) root.classList.add('cc-on'); else root.classList.remove('cc-on');
  }

  function frame(now) {
    if (stopped) return;
    var dt = Math.min(48, now - last) || 16;
    last = now;
    var k = 1 - Math.exp(-dt / 55);
    var px = cx, py = cy;
    cx += (tx - cx) * k;
    cy += (ty - cy) * k;
    var vx = (cx - px) / dt, vy = (cy - py) / dt; // px per ms
    var sp = Math.sqrt(vx * vx + vy * vy);
    var moving = sp > 0.045;

    if (moving) phase += dt * 0.021;
    var bob = moving && !sleeping ? Math.sin(phase) * 1.9 : 0;

    var tiltTarget = Math.max(-11, Math.min(11, vx * 14));
    tilt += (tiltTarget - tilt) * 0.16;

    var exT = Math.max(-1, Math.min(1, vx * 7));
    var eyT = Math.max(-1, Math.min(1, vy * 7));
    ex += (exT - ex) * 0.22;
    ey += (eyT - ey) * 0.22;

    el.style.transform = 'translate3d(' + (cx - HOT_X).toFixed(2) + 'px,' + (cy - HOT_Y).toFixed(2) + 'px,0)';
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

  function onMove(e) {
    if (e.pointerType === 'touch') return;
    tx = e.clientX; ty = e.clientY;
    lastMove = performance.now();
    if (down) return;
    var f = inField(e.target);
    if (f !== suppressed) {
      suppressed = f;
      if (f) {
        root.classList.remove('cc-on');
        el.classList.remove('cc-vis');
        visible = false;
      } else if (!visible) {
        show(true);
      }
    }
    if (f) return;
    if (!visible) show(true);
    setSleep(false);
    var h = false;
    try { h = !!(e.target && e.target.closest && e.target.closest(HOT_SEL)); } catch (err) {}
    if (h !== hot) {
      hot = h;
      el.classList.toggle('cc-hot', h);
    }
  }

  function swat() {
    if (suppressed || !visible) return;
    down = true;
    setSleep(false);
    clearTimeout(swatTimer);
    el.classList.remove('cc-swat');
    void el.offsetWidth;
    el.classList.add('cc-swat');
    swatTimer = setTimeout(function () { el.classList.remove('cc-swat'); down = false; }, 380);
  }
  function onDown(e) {
    if (e.pointerType === 'touch') return;
    tx = e.clientX; ty = e.clientY; lastMove = performance.now();
    var f = inField(e.target);
    suppressed = f;
    if (f) { root.classList.remove('cc-on'); el.classList.remove('cc-vis'); visible = false; down = false; return; }
    if (!visible) show(true);
    swat();
  }
  function onLeaveDoc(e) {
    if (e.relatedTarget) return;
    hideAll();
  }
  function hideAll() {
    root.classList.remove('cc-on');
    el.classList.remove('cc-vis');
    visible = false;
  }
  function onEnter() {
    if (!suppressed) { root.classList.add('cc-on'); }
  }
  function onBlur() { hideAll(); }
  function onVis() { if (document.hidden) hideAll(); }

  window.addEventListener('pointermove', onMove, { passive: true });
  window.addEventListener('pointerdown', onDown, { passive: true });
  window.addEventListener('pointerup', function () { down = false; }, { passive: true });
  window.addEventListener('pointercancel', hideAll, { passive: true });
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
