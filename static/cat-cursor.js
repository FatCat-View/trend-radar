/* CatCursor — a catcursor-style pointer companion for the web.
 * Self-contained (canvas 2D, no deps, no network). Behaviour modelled on the
 * "cat chases the pointer" idea: the cat's paws stop just behind the pointer,
 * it turns to face where it goes, walks, runs, sits, stretches, swats on click
 * and naps when you leave it alone.
 * API: CatCursor.enable() / .disable() / .setScale(0.6)
 * URL: ?catcursor=0 turns it off permanently (localStorage).
 */
(function () {
  'use strict';
  if (window.__catCursorLoaded) return;
  window.__catCursorLoaded = true;

  var STORE = 'catcursor.enabled';
  var reduce = false;
  try { reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches; } catch (e) {}
  var finePointer = true;
  try { finePointer = !window.matchMedia || window.matchMedia('(pointer: fine)').matches; } catch (e) {}
  var enabled = finePointer && !reduce;
  try { if (window.localStorage.getItem(STORE) === '0') enabled = false; } catch (e) {}
  try { if (/[?&]catcursor=0/.test(window.location.search)) enabled = false; } catch (e) {}

  var S = 0.60;                       // local units -> CSS px
  var TAU = Math.PI * 2;
  var clamp = function (v, a, b) { return v < a ? a : v > b ? b : v; };
  var lerp = function (a, b, t) { return a + (b - a) * t; };
  var approach = function (cur, target, rate, dt) { return cur + (target - cur) * (1 - Math.exp(-rate * dt)); };
  var smooth = function (x) { x = clamp(x, 0, 1); return x * x * (3 - 2 * x); };
  var rand = function (a, b) { return a + Math.random() * (b - a); };
  var rot = function (x, y, r) { var c = Math.cos(r), s = Math.sin(r); return [x * c - y * s, x * s + y * c]; };

  // ---------- state ----------
  var pointer = { x: window.innerWidth * 0.5, y: window.innerHeight * 0.5 };
  var hasPointer = false;
  var overInput = false;
  var pos = { x: pointer.x, y: pointer.y };
  var facing = 1;
  var time = 0, last = 0, raf = 0;
  var phase = 0, speed = 0, prevX = pos.x, prevY = pos.y, tilt = 0;
  var idleT = 0, nextStretch = rand(10, 15);
  var blinkAt = rand(1.5, 3), twitchAt = rand(2, 5);
  var sitAmt = 0, runAmt = 0, slpAmt = 0, strAmt = 0, swatT = 0, swatDur = 0.42;
  var lookX = 0, lookY = 0;

  // ---------- DOM ----------
  var canvas = null, ctx = null, dpr = 1;
  var sil, silc, wht, whtc, spr, sprc;   // sprite buffers (400x300, 2 px per local unit)

  function makeCanvas(w, h) { var c = document.createElement('canvas'); c.width = w; c.height = h; return c; }

  function setup() {
    canvas = document.createElement('canvas');
    canvas.id = 'cc-cursor-layer';
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;pointer-events:none;z-index:2147483647;';
    document.body.appendChild(canvas);
    ctx = canvas.getContext('2d');
    sil = makeCanvas(400, 300); silc = sil.getContext('2d');
    wht = makeCanvas(400, 300); whtc = wht.getContext('2d');
    spr = makeCanvas(400, 300); sprc = spr.getContext('2d');
    resize();
    window.addEventListener('resize', resize);
    var st = document.createElement('style');
    st.id = 'cc-cursor-style';
    st.textContent = 'html.cc-cursor,html.cc-cursor *{cursor:none !important;}';
    document.head.appendChild(st);
  }
  function resize() {
    dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(window.innerWidth * dpr);
    canvas.height = Math.round(window.innerHeight * dpr);
  }
  function setCursorHidden(on) {
    document.documentElement.classList.toggle('cc-cursor', !!on);
  }

  // ---------- input ----------
  function isField(t) {
    if (!t || !t.closest) return false;
    return !!t.closest('input,textarea,select,[contenteditable=""],[contenteditable="true"]');
  }
  function onMove(e) {
    var dx = e.clientX - pointer.x, dy = e.clientY - pointer.y;
    pointer.x = e.clientX; pointer.y = e.clientY;
    if (!hasPointer) {
      hasPointer = true;
      pos.x = pointer.x - 22 * S; pos.y = pointer.y;
      prevX = pos.x; prevY = pos.y;
    }
    if (Math.abs(dx) + Math.abs(dy) > 0.5) { idleT = 0; nextStretch = rand(10, 15); }
    overInput = isField(e.target);
    if (!overInput && pointer.y < 26 && pointer.x < 26) { /* corner */ }
  }
  function onDown(e) {
    idleT = 0; nextStretch = rand(10, 15);
    if (e.button === 0) { swatT = swatDur; }
  }
  function onWheel() { idleT = 0; }
  function onKey() { idleT = 0; nextStretch = rand(10, 15); }

  // ---------- pose & sprite ----------
  var pose = {};
  function foot(p, amp, lift) {
    p = p - Math.floor(p);
    if (p < 0.55) return [amp * (1 - 2 * p / 0.55), 0];
    var q = (p - 0.55) / 0.45, s = q * q * (3 - 2 * q);
    return [amp * (-1 + 2 * s), lift * Math.sin(Math.PI * q)];
  }

  function computePose() {
    var t = time, w = phase * TAU;
    var sit = sitAmt, slp = slpAmt, str = strAmt, run = runAmt;
    var breathe = Math.sin(t * 2.2);

    // --- standing / walking / running ---
    var amp = 12 + 9 * run, lift = 7 + 3 * run;
    var fFN = foot(phase, amp, lift);
    var fHF = foot(phase + 0.08, amp, lift);
    var fFF = foot(phase + 0.5, amp, lift);
    var fHN = foot(phase + 0.58, amp, lift);
    var bob = Math.sin(w * 2) * (1.5 + 2.3 * run);

    var st = {
      bx: 1.5 * run, by: -46 + bob, brot: -0.05 * run, brx: 41 + 2 * run, bry: 25 - 2 * run,
      hx: 46 + 2 * run + Math.sin(w * 2 + 0.6) * 0.9, hy: -68 + bob * 0.55 + Math.sin(w * 2 + 0.6) * 0.6, hrot: -0.02 + Math.sin(w) * 0.05 * run + Math.abs(Math.sin(w)) * 0.04 * run,
      fnx: 26 + fFN[0], fny: -fFN[1], ffx: 20 + fFF[0], ffy: -fFF[1],
      hnx: -22 + fHN[0], hny: -fHN[1], hfx: -16 + fHF[0], hfy: -fHF[1],
      hunch: 0, earBack: 0.32 * run
    };
    // --- sitting ---
    var s2 = Math.sin(t * 2.0);
    var si = {
      bx: -2, by: -40 + s2 * 0.4, brot: -0.50, brx: 27, bry: 24,
      hx: 22, hy: -75 + s2 * 0.7, hrot: -0.05 + Math.max(0, s2) * 0.015,
      fnx: 22, fny: 0, ffx: 18, ffy: 0,
      hnx: -3, hny: 0, hfx: -10, hfy: 0,
      hunch: 1, earBack: 0
    };
    // --- sleeping (loaf / lying) ---
    var s3 = Math.sin(t * 1.5);
    var li = {
      bx: 1, by: -19 + s3 * 0.6, brot: 0.04, brx: 45, bry: 20 + s3 * 0.6,
      hx: 41, hy: -26 + s3 * 0.5, hrot: 0.28,
      fnx: 47, fny: -1, ffx: 42, ffy: -1,
      hnx: -6, hny: 0, hfx: -13, hfy: 0,
      hunch: 1, earBack: 0.35
    };
    // --- play bow (stretch) ---
    var bo = {
      bx: 0, by: -39, brot: 0.34, brx: 40, bry: 24,
      hx: 52, hy: -41, hrot: 0.30,
      fnx: 45, fny: 0, ffx: 40, ffy: 0,
      hnx: -25, hny: 0, hfx: -20, hfy: 0,
      hunch: 0, earBack: 0.05
    };

    function blend(a, b, k) {
      var o = {};
      for (var key in a) o[key] = lerp(a[key], b[key], k);
      return o;
    }
    var p = blend(blend(blend(st, si, sit), li, slp), bo, str);

    // swat: near front paw lifts and slaps forward
    var swatU = 0;
    if (swatT > 0) {
      var sp = 1 - swatT / swatDur;
      swatU = Math.sin(Math.PI * clamp(sp * 1.05, 0, 1));
      p.fnx += 26 * swatU;
      p.fny = lerp(p.fny, -34 * swatU, swatU > 0.01 ? 1 : 0);
      p.bx += 3 * swatU; p.hx += 3 * swatU; p.hy += 1.5 * swatU; p.hrot += 0.12 * swatU;
    }

    // ear twitch
    var twitch = (time > twitchAt && time < twitchAt + 0.16) ? 0.35 : 0;
    if (time > twitchAt + 0.16) twitchAt = time + rand(2.5, 6);
    p.earBack += twitch;

    // breathing
    p.by -= breathe * 0.45; p.hy -= breathe * 0.5;

    // eyes
    var closed = 0;
    if (time > blinkAt && time < blinkAt + 0.14) closed = 1;
    if (time > blinkAt + 0.14) blinkAt = time + rand(1.8, 4.6);
    var eyeOpen = 1 - Math.max(closed, clamp((slp - 0.45) * 2, 0, 1), clamp((str - 0.5) * 2, 0, 1));
    p.eyeOpen = clamp(eyeOpen, 0, 1);

    // tail
    var tailAng = lerp(lerp(lerp(-2.05, -3.58, sit), -3.30, slp), -1.72, str);
    tailAng = lerp(tailAng, -2.70, run * (1 - sit) * 0.85);
    var tailCurl = lerp(lerp(lerp(0.095, -0.30, sit), -0.33, slp), 0.05, str);
    tailCurl = lerp(tailCurl, 0.035, run * (1 - sit));
    var tailWave = lerp(lerp(0.035 + 0.055 * run, 0.02, sit), 0, slp) * (1 - str);
    p.tailAng = tailAng; p.tailCurl = tailCurl; p.tailWave = tailWave;

    // joints on the torso
    var hipR = rot(-24, 2, p.brot), shR = rot(25, 2, p.brot), tbR = rot(-p.brx * 0.88, -3, p.brot);
    p.hipX = p.bx + hipR[0]; p.hipY = p.by + hipR[1];
    p.shX = p.bx + shR[0]; p.shY = p.by + shR[1];
    p.tbX = p.bx + tbR[0]; p.tbY = p.by + tbR[1];
    p.haunchRX = 17 + 4.5 * sit + 1.5 * slp;
    p.haunchRY = 20 + 5 * sit + 2 * slp;
    p.swatU = swatU;
    return p;
  }

  // draw silhouette in local units on a context already scaled so (0,0) = cat ground point
  function drawSil(c, p) {
    var BLK = '#141414';
    c.fillStyle = BLK; c.strokeStyle = BLK; c.lineCap = 'round'; c.lineJoin = 'round';

    // tail (behind everything)
    var tx = p.tbX, ty = p.tbY, ang = p.tailAng;
    var pts = [[tx, ty]], widths = [12.6, 12.2, 11.8, 11.2, 10.4, 9.4, 8.2, 6.9, 5.5, 4.0];
    for (var i = 0; i < 9; i++) {
      ang = p.tailAng + p.tailCurl * (i + 0.5) + p.tailWave * Math.sin(time * 5.2 - i * 0.8);
      tx += Math.cos(ang) * 7.0; ty += Math.sin(ang) * 7.0;
      pts.push([tx, ty]);
    }
    for (var j = 0; j < pts.length - 1; j++) {
      c.lineWidth = widths[j];
      c.beginPath(); c.moveTo(pts[j][0], pts[j][1]); c.lineTo(pts[j + 1][0], pts[j + 1][1]); c.stroke();
    }

    // far hind leg + far front leg (a touch thinner, tucked behind)
    limb(c, p.hipX - 8, p.hipY, p.hfx, p.hfy, 13, 9, -2);
    paw(c, p.hfx, p.hfy, 7.6, 4.9);
    limb(c, p.shX - 7, p.shY, p.ffx, p.ffy, 13.5, 9.5, -1);
    paw(c, p.ffx, p.ffy, 7.6, 4.9);

    // torso
    c.beginPath(); c.ellipse(p.bx, p.by, p.brx, p.bry, p.brot, 0, TAU); c.fill();

    // ears (far first), then head
    c.save();
    c.translate(p.hx, p.hy); c.rotate(p.hrot);
    var eb = p.earBack;
    c.save(); c.translate(3, -13); c.rotate(0.10 + eb * 0.85); ear(c, 0, 0, 19, -30, 21, -2); c.restore();
    c.save(); c.translate(-15, -10); c.rotate(-0.16 + eb * 0.75); ear(c, 0, 0, -11, -34, 14, -18); c.restore();
    c.beginPath(); c.arc(0, 0, 25, 0, TAU); c.fill();
    c.restore();

    // near hind leg (haunch + shin) and near front leg
    c.beginPath();
    c.ellipse(p.hipX + 1.5, p.hipY - 1.5, p.haunchRX, p.haunchRY, p.brot + 0.12, 0, TAU);
    c.fill();
    limb(c, p.hipX + 1, p.hipY + p.haunchRY * 0.28, p.hnx, p.hny, 14, 10, 1);
    paw(c, p.hnx, p.hny, 8.4, 5.4);
    limb(c, p.shX, p.shY, p.fnx, p.fny, 15.5, 10.5, 2);
    paw(c, p.fnx, p.fny, 8.4, 5.4);
  }
  // rounded ear: base from (0,0) to (bx,by), tip at (tipX,tipY), drawn with soft corners
  function ear(c, x0, y0, tipX, tipY, bx, by) {
    // local: base line along (bx,by); tip given in the same coords
    var mx = (x0 + bx) / 2, my = (y0 + by) / 2;
    c.beginPath();
    c.moveTo(x0, y0);
    c.quadraticCurveTo(tipX - (tipX - x0) * 0.15, tipY - 2, tipX, tipY);      // up one side
    c.quadraticCurveTo(tipX + (bx - tipX) * 0.25, tipY + 2, bx, by);          // down other side
    c.closePath(); c.fill(); c.strokeStyle = c.fillStyle; c.lineWidth = 6; c.stroke();
  }
  // tapered limb from joint (x0,y0) to paw (x1,y1)
  function limb(c, x0, y0, x1, y1, w0, w1, bend) {
    var mx = (x0 + x1) / 2 + bend, my = (y0 + y1) / 2;
    var n = 7, L = [], R = [], i, t, u, px, py, dx, dy, len, nx, ny, w;
    for (i = 0; i <= n; i++) {
      t = i / n; u = 1 - t;
      px = u * u * x0 + 2 * u * t * mx + t * t * x1;
      py = u * u * y0 + 2 * u * t * my + t * t * y1;
      dx = 2 * u * (mx - x0) + 2 * t * (x1 - mx);
      dy = 2 * u * (my - y0) + 2 * t * (y1 - my);
      len = Math.hypot(dx, dy) || 1; nx = -dy / len; ny = dx / len;
      w = (w0 + (w1 - w0) * t) / 2;
      L.push([px + nx * w, py + ny * w]); R.push([px - nx * w, py - ny * w]);
    }
    c.beginPath(); c.moveTo(L[0][0], L[0][1]);
    for (i = 1; i <= n; i++) c.lineTo(L[i][0], L[i][1]);
    for (i = n; i >= 0; i--) c.lineTo(R[i][0], R[i][1]);
    c.closePath(); c.fill();
  }
  function paw(c, x, y, rx, ry) {
    c.beginPath(); c.ellipse(x + 2.5, y - ry * 0.55, rx, ry, 0, 0, TAU); c.fill();
  }

  var OUT_R = 8; // outline radius in sprite pixels (4 local units)
  function buildSprite(p) {
    silc.setTransform(1, 0, 0, 1, 0, 0);
    silc.clearRect(0, 0, 400, 300);
    silc.setTransform(2, 0, 0, 2, 200, 260);
    drawSil(silc, p);

    whtc.setTransform(1, 0, 0, 1, 0, 0);
    whtc.globalCompositeOperation = 'source-over';
    whtc.clearRect(0, 0, 400, 300);
    whtc.drawImage(sil, 0, 0);
    whtc.globalCompositeOperation = 'source-in';
    whtc.fillStyle = '#ffffff';
    whtc.fillRect(0, 0, 400, 300);
    whtc.globalCompositeOperation = 'source-over';

    sprc.setTransform(1, 0, 0, 1, 0, 0);
    sprc.clearRect(0, 0, 400, 300);
    for (var i = 0; i < 16; i++) {
      var a = i / 16 * TAU;
      sprc.drawImage(wht, Math.cos(a) * OUT_R, Math.sin(a) * OUT_R);
    }
    sprc.drawImage(wht, 0, 0);
    sprc.drawImage(sil, 0, 0);
  }

  // details drawn on the main canvas in local coords (after the sprite)
  function drawDetails(c, p) {
    var YEL = '#ffb400';
    var hr = p.hrot;
    var near = rot(11, -3, hr), far = rot(-7, -4, hr);
    var nx = p.hx + near[0], ny = p.hy + near[1];
    var fx = p.hx + far[0], fy = p.hy + far[1];
    var lx = lookX, ly = lookY;

    // faint inner lines so the black body reads
    c.lineWidth = 1.3; c.strokeStyle = 'rgba(255,255,255,0.11)'; c.lineCap = 'round';
    c.beginPath(); c.ellipse(p.hipX + 2, p.hipY - 2, p.haunchRX - 1, p.haunchRY - 1, p.brot + 0.15, -1.9, -0.3); c.stroke();
    c.beginPath(); c.ellipse(p.bx, p.by, p.brx - 1.5, p.bry - 1.5, p.brot, -2.5, -1.1); c.stroke();

    // eyes: yellow rings
    c.strokeStyle = YEL; c.lineWidth = 3.6; c.lineCap = 'round';
    var o = p.eyeOpen;
    if (o < 0.22) {
      // closed: gentle smiling curve
      [ [fx + lx * 0.4, fy + ly * 0.4, 5.6], [nx + lx * 0.4, ny + ly * 0.4, 6.8] ].forEach(function (e) {
        c.beginPath(); c.arc(e[0], e[1] - 1, e[2], 0.18 * Math.PI, 0.82 * Math.PI); c.stroke();
      });
    } else {
      c.beginPath(); c.ellipse(fx + lx, fy + ly, 6.0, 6.0 * o, 0, 0, TAU); c.stroke();
      c.beginPath(); c.ellipse(nx + lx, ny + ly, 7.2, 7.2 * o, 0, 0, TAU); c.stroke();
    }

    // zzz while sleeping
    if (slpAmt > 0.55) {
      c.save();
      c.fillStyle = '#ffd34d';
      c.font = '700 12px system-ui, -apple-system, "Segoe UI", sans-serif';
      c.textAlign = 'center';
      for (var i = 0; i < 3; i++) {
        var pr = ((time * 0.42 + i / 3) % 1);
        var a = Math.sin(Math.PI * pr) * 0.95 * clamp((slpAmt - 0.55) * 4, 0, 1);
        if (a < 0.03) continue;
        c.globalAlpha = a;
        var zs = 8 + pr * 7;
        c.font = '700 ' + zs.toFixed(1) + 'px system-ui, -apple-system, "Segoe UI", sans-serif';
        c.fillText('z', p.hx + 16 + pr * 20, p.hy - 36 - pr * 34);
      }
      c.restore();
    }

    // swat spark
    if (p.swatU > 0.55) {
      var k = (p.swatU - 0.55) / 0.45;
      c.save();
      c.strokeStyle = 'rgba(255,205,70,' + (0.9 * (1 - k * 0.5)).toFixed(2) + ')';
      c.lineWidth = 2.2; c.lineCap = 'round';
      var cx = p.fnx + 10, cy = p.fny - 6;
      for (var q = 0; q < 3; q++) {
        var a2 = -0.9 + q * 0.75;
        c.beginPath();
        c.moveTo(cx + Math.cos(a2) * (5 + k * 6), cy + Math.sin(a2) * (5 + k * 6));
        c.lineTo(cx + Math.cos(a2) * (11 + k * 8), cy + Math.sin(a2) * (11 + k * 8));
        c.stroke();
      }
      c.restore();
    }
  }

  // ---------- main loop ----------
  function frame(ts) {
    if (!enabled) return;
    raf = requestAnimationFrame(frame);
    var now = ts / 1000;
    var dt = last ? Math.min(0.05, Math.max(0.001, now - last)) : 0.016;
    last = now;
    update(dt);
  }
  function update(dt) {
    time += dt;

    // ---- decide what the cat is doing ----
    idleT += dt;

    var reach = 24 * S;                         // paws stop just behind the pointer
    if (hasPointer && Math.abs(pointer.x - pos.x) * facing < -6 * S && Math.abs(pointer.x - pos.x) > 6 * S) {
      facing = -facing;                          // pointer slipped behind the cat: turn around
    }
    var tgtX = pointer.x - facing * reach, tgtY = pointer.y;
    var jump = Math.abs(tgtX - pos.x) + Math.abs(tgtY - pos.y) > Math.max(window.innerWidth, window.innerHeight) * 0.85;
    if (jump) { pos.x = tgtX; pos.y = tgtY; }
    var f = 1 - Math.exp(-11 * dt);
    pos.x += (tgtX - pos.x) * f;
    pos.y += (tgtY - pos.y) * f;

    var vx = (pos.x - prevX) / dt, vy = (pos.y - prevY) / dt;
    prevX = pos.x; prevY = pos.y;
    speed = Math.sqrt(vx * vx + vy * vy);
    var back = 1 - Math.exp(-10 * dt);
    tilt += (clamp(vy / 2600, -0.16, 0.16) - tilt) * back;

    var err = Math.hypot(tgtX - pos.x, tgtY - pos.y);
    var unit = speed / S;                         // local units per second
    var moving = unit > 24 || err > 8;
    var runT = moving && unit > 235;

    // gait
    if (moving) {
      var gait = runT ? clamp(unit / 120, 2.0, 3.4) : clamp(unit / 55, 1.1, 2.6);
      phase = (phase + gait * dt) % 1;
    }

    // sleep / stretch / swat timers
    var sleepT = idleT > 40 && !reduce ? 1 : 0;
    if (swatT > 0) swatT -= dt;
    if (idleT > nextStretch && !sleepT && swatT <= 0) { strAmt = Math.max(strAmt, 0.001); if (strHold <= 0) strHold = 1.3; nextStretch = idleT + rand(11, 18); }
    if (strHold > 0) strHold -= dt;

    var sitT = (idleT > 1.3 || sleepT) && !moving && swatT <= 0 && strHold <= 0 ? 1 : 0;
    var strT = strHold > 0 && !moving && !sleepT ? 1 : 0;

    sitAmt = approach(sitAmt, sitT, 8, dt);
    slpAmt = approach(slpAmt, sleepT, 6, dt);
    runAmt = approach(runAmt, runT ? 1 : 0, 8, dt);
    strAmt = approach(strAmt, strT, 11, dt);

    // eye look toward the pointer
    var lxT = clamp(((pointer.x - pos.x) * facing / S - 52) / 46, -1, 1) * 1.7;
    var lyT = clamp(((pointer.y - pos.y) / S + 70) / 46, -1, 1) * 1.7;
    lookX += (lxT - lookX) * (1 - Math.exp(-12 * dt));
    lookY += (lyT - lookY) * (1 - Math.exp(-12 * dt));

    // ---- draw ----
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);

    var hide = overInput || !hasPointer;
    setCursorHidden(!hide);
    if (hide) return;

    // pointer dot
    ctx.beginPath(); ctx.arc(pointer.x, pointer.y, 5.2, 0, TAU);
    ctx.fillStyle = '#141414'; ctx.fill();
    ctx.lineWidth = 2; ctx.strokeStyle = '#ffffff'; ctx.stroke();

    var p = computePose();
    buildSprite(p);

    ctx.save();
    ctx.translate(pos.x, pos.y);
    ctx.rotate(tilt);
    ctx.scale(facing * S, S);
    // ground shadow
    ctx.beginPath();
    ctx.ellipse(p.bx * 0.3, 1, p.brx * 1.03, 6.5 + 1.5 * slpAmt, 0, 0, TAU);
    ctx.fillStyle = 'rgba(0,0,0,0.10)'; ctx.fill();
    // sticker sprite (local box x -100..100, y -130..20)
    ctx.drawImage(spr, -100, -130, 200, 150);
    drawDetails(ctx, p);
    ctx.restore();
  }
  var strHold = 0;

  // ---------- lifecycle ----------
  function onMoveWrap(e) { onMove(e); }
  function onDownWrap(e) { onDown(e); }
  function onWheelWrap() { onWheel(); }
  function onKeyWrap() { onKey(); }

  function start() {
    if (!enabled || !document.body) return;
    if (!canvas) setup();
    window.addEventListener('mousemove', onMoveWrap, { passive: true });
    window.addEventListener('mousedown', onDownWrap, { passive: true });
    window.addEventListener('wheel', onWheelWrap, { passive: true });
    window.addEventListener('keydown', onKeyWrap, { passive: true });
    last = 0;
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(frame);
  }
  function stop() {
    cancelAnimationFrame(raf); raf = 0;
    window.removeEventListener('mousemove', onMoveWrap);
    window.removeEventListener('mousedown', onDownWrap);
    window.removeEventListener('wheel', onWheelWrap);
    window.removeEventListener('keydown', onKeyWrap);
    setCursorHidden(false);
    if (ctx) { ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, canvas.width, canvas.height); }
  }

  window.CatCursor = {
    enable: function () { try { localStorage.setItem(STORE, '1'); } catch (e) {} enabled = true; start(); },
    disable: function () { try { localStorage.setItem(STORE, '0'); } catch (e) {} enabled = false; stop(); },
    setScale: function (v) { S = clamp(Number(v) || 0.6, 0.35, 1.1); },
    get enabled() { return enabled; },
    _pump: function (n, dt) { if (!ctx) setup(); for (var i = 0; i < (n || 1); i++) update(dt || 1 / 60); },
    get state() { return { time: time, sit: sitAmt, run: runAmt, sleep: slpAmt, stretch: strAmt, swat: swatT, idle: idleT, moving: speed > 24 * S || Math.hypot(pointer.x - facing * 24 * S - pos.x, pointer.y - pos.y) > 8, x: pos.x, y: pos.y, face: facing, speed: speed }; }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { if (enabled) start(); });
  } else if (enabled) {
    start();
  }
})();
