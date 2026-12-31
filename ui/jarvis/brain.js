/* JARVIS's living brain (Phase 14): a glowing core in a web of neurons, shaped like a
   brain, in the middle of the opened window.

   Each part (Voice, Memory, Weather ...) has a fixed circuit: the same neurons every
   time, and a bundle of fibres to the core. Which parts are lit comes from what JARVIS
   really does (core/mindmap.py); while it works, sparks and light are only there. At
   rest a few sparks wander: that's only the look, and it says nothing.

   Too heavy for the machine means fewer neurons, never another look: when pictures come
   too slowly for five seconds it drops one level (LEVELS) and stays there.

   JarvisBrain(host, {parts, neurons, fps, bloom}) -> state, light, level, mood, alert,
   memories, theme, pace, place, info. Needs THREE and its bloom files (ui/vendor). */
(function () {
  "use strict";
  const LEVELS = [[1500, 62, 1.25], [800, 34, 1], [400, 17, .8]];      // neurons, those of one part, sharpness
  const FIBRES = 11, SPARKS = 300, TRAIL = 5, SPARE = 40;
  // where each part sits: x across, y up, z to the front
  const AT = { voice: [.1, -.62, -.78], memory: [.45, -.28, .12], search: [.55, .62, .5], weather: [.5, .8, -.15], calendar: [-.5, .7, -.1], mail: [-.5, .15, 1.05],
    files: [.5, .45, -.72], documents: [-.5, .45, -.72], maps: [-.52, .6, .5], screens: [.75, .22, .28], data: [-.45, 0, -1.02], builds: [.5, .05, .98], people: [-.75, .12, -.2], eyes: [.45, .02, -1.05], laptop: [-.48, -.3, .45] };
  const LOOK = { cyan: { cool: [.06, .5, .85], hot: [1, .66, .32], hi: [.75, .93, 1] }, red: { cool: [.72, .1, .05], hot: [1, .76, .32], hi: [1, .88, .66] }, calm: { cool: [.2, .4, .5], hot: [.78, .84, .84], hi: [.86, .94, .97] },
    alert: { cool: [.9, .3, .02], hot: [1, .52, .12], hi: [1, .8, .4] } };
  const MOOD = { gold: { cool: [.5, .42, .24], hot: [1, .88, .55], hi: [1, .96, .82], pace: 1.25 }, blue: { cool: [.03, .15, .66], hot: [.42, .56, 1], hi: [.58, .7, 1], pace: .55 },
    violet: { cool: [.33, .2, .78], hot: [.84, .62, 1], hi: [.9, .82, 1], pace: .9 }, red: { core: [.95, .07, .05], pace: 1 } };       // anger: the core alone
  // n: sparks on their way, s: how fast, core: how busy the core itself is
  const MODE = { rest: { n: 16, s: .4, core: 0 }, listen: { n: 70, s: 1, core: .15, lean: 1 }, understand: { n: 26, s: 1, core: 1 }, work: { n: 120, s: 1.35, core: .45 }, speak: { n: 80, s: 1.1, core: .35, talk: 1 } };
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const lerp = (a, b, k) => a + (b - a) * k, cl = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), pick = a => a[Math.floor(Math.random() * a.length)];

  // ------------------------------------------- the web: where everything is (no drawing)
  function weave(count, own, names) {
    let seed = 7; const R = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const P = [], part = [], size = [], part_of = names.map(n => AT[n] || [0, .5, 0]), adj = [], edges = [];
    const put = (p, r, s) => { P.push(p); part.push(r); size.push(s); adj.push([]); return P.length - 1; };
    const d2 = (a, b) => { const x = a[0] - b[0], y = a[1] - b[1], z = a[2] - b[2]; return x * x + y * y + z * z; };
    const cells = new Map(), C = .16, cell = p => [Math.floor(p[0] / C), Math.floor(p[1] / C), Math.floor(p[2] / C)];
    const around = (p, r, f) => { const [a, b, c] = cell(p); for (let x = a - r; x <= a + r; x++) for (let y = b - r; y <= b + r; y++) for (let z = c - r; z <= c + r; z++) (cells.get(x + "," + y + "," + z) || []).forEach(f); };
    const apart = .0014 * 1500 / count;
    // two folded halves, the small brain at the back, the stem
    for (let tries = 0; P.length < count && tries < 9e4; tries++) {
      const k = R(), a = R() * 6.2832, c = R() * 2 - 1, s = Math.sqrt(1 - c * c); let p;
      if (k < .87) {
        const side = R() < .5 ? -1 : 1, r = Math.pow(R(), .27), q = [s * Math.cos(a), c, s * Math.sin(a)];
        const f = r * (1 + .055 * Math.sin(q[2] * 11 + 3 * Math.sin(q[1] * 5)) + .045 * Math.sin(q[1] * 13 + q[0] * 5));
        p = [q[0] * .52 * f + side * .4, q[1] * .8 * f, q[2] * 1.18 * f];
        if (p[0] * side < .045) continue; if (p[1] < -.3) p[1] = -.3 + (p[1] + .3) * .5; if (p[2] > .5) p[1] -= (p[2] - .5) * .12; p[1] += .12;
      } else if (k < .96) { const r = Math.pow(R(), .3); p = [s * Math.cos(a) * .5 * r, c * .26 * r - .52, s * Math.sin(a) * .34 * r - .78]; }
      else p = [(R() - .5) * .16, -.4 - R() * .62, -.34 - R() * .14];
      if (d2(p, [0, 0, 0]) < .1936) continue;
      let close = false; around(p, 1, i => { close = close || d2(P[i], p) < apart; }); if (close) continue;
      const i = put(p, 0, R() < .09 ? 2.3 : .7 + R() * .7), key = cell(p).join(); cells.has(key) ? cells.get(key).push(i) : cells.set(key, [i]);
    }
    const real = P.length, link = (a, b, kind = 0) => {
      const L = Math.sqrt(d2(P[a], P[b])), j = () => (R() - .5) * L * .55, A = P[a], B = P[b];
      edges.push({ a, b, kind, L, m: [(A[0] + B[0]) / 2 + j(), (A[1] + B[1]) / 2 + j(), (A[2] + B[2]) / 2 + j()] }); adj[a].push(edges.length - 1); adj[b].push(edges.length - 1); return edges[edges.length - 1];
    };
    const seen = new Set();
    for (let i = 0; i < real; i++) {
      let near = []; for (let r = 1; near.length < 10 && r < 6; r++) { near = []; around(P[i], r, j => { if (j !== i) near.push([d2(P[i], P[j]), j]); }); }
      near.sort((x, y) => x[0] - y[0]);
      for (const [, j] of near.slice(0, size[i] > 2 ? 9 : 4)) { const key = i < j ? i * 4096 + j : j * 4096 + i; if (!seen.has(key)) { seen.add(key); link(i, j); } }
    }
    const inner = [...Array(real).keys()].sort((a, b) => d2(P[a], [0, 0, 0]) - d2(P[b], [0, 0, 0])).slice(0, Math.round(real / 10));
    const from = (dir, spread) => { const v = dir.map(x => x + (R() - .5) * spread), l = Math.hypot(...v) || 1; return put(v.map(x => x / l * .3), -1, 0); };
    for (let i = 0; i < 72; i++) { const n = inner[Math.floor(R() * inner.length)]; link(from(P[n], 0), n); }     // fibres from the core

    // each part's own circuit: parts take turns choosing the neuron nearest their middle, so all get as many
    const depth = new Float32Array(P.length + 400).fill(9), mine = names.map(() => []), taken = new Uint8Array(real);
    const wish = part_of.map(c => [...Array(real).keys()].sort((a, b) => d2(P[a], c) - d2(P[b], c)));
    const at = names.map(() => 0);
    for (let k = 0; k < own; k++) names.forEach((_, r) => { while (at[r] < real && taken[wish[r][at[r]]]) at[r]++; const n = wish[r][at[r]]; if (n === undefined) return; taken[n] = 1; mine[r].push(n); depth[n] = k / own; });
    for (let i = 0; i < real; i++) part[i] = -1;
    mine.forEach((l, r) => l.forEach(n => { part[n] = r; }));
    const tract = mine.map((l, r) => l.filter((_, i) => i % Math.max(1, Math.floor(own / FIBRES)) === 0).slice(0, FIBRES).map(n => {
      const s = from(part_of[r].map(x => x / Math.hypot(...part_of[r])), .5), e = link(s, n, 1 + r), j = () => (R() - .5) * .09;
      e.m = [lerp(P[s][0], P[n][0], .55) + j(), lerp(P[s][1], P[n][1], .55) + .1 + j(), lerp(P[s][2], P[n][2], .55) + j()]; return edges.length - 1;
    }));
    const inside = i => { const e = edges[i]; return !e.kind && part[e.a] >= 0 && part[e.a] === part[e.b]; };
    const circuit = names.map((_, r) => edges.map((_e, i) => i).filter(i => inside(i) && part[edges[i].a] === r));
    // neurons still to come: one for each thing remembered
    const spare = [], m = names.indexOf("memory");
    if (m >= 0) for (let i = 0; i < SPARE; i++) { const c = part_of[m], p = [c[0] + .08 + R() * .4, c[1] + (R() - .5) * .52, c[2] + (R() - .5) * .66], g = put(p, m, 2.6); depth[g] = .2; mine[m].slice().sort((a, b) => d2(P[a], p) - d2(P[b], p)).slice(0, 5).forEach(n => link(g, n)); spare.push(g); }
    return { P, part, size, adj, edges, real, depth, mine, tract, circuit, spare, inside, middle: part_of };
  }

  window.JarvisBrain = function (host, { parts, neurons = 1500, fps = 30, bloom = true, onLevel } = {}) {
    const T = window.THREE, names = Object.keys(parts), G_ = names.length, V = (x, y, z) => new T.Vector3(x, y, z);
    const canvas = document.createElement("canvas"), words = document.createElement("div"); words.id = "names";
    const ren = new T.WebGLRenderer({ canvas, antialias: false, powerPreference: "high-performance" });
    host.append(canvas, words); ren.setClearColor(0x010508);
    const scene = new T.Scene(), cam = new T.PerspectiveCamera(36, 1, .1, 40), G = new T.Group(), extras = new T.Group(); scene.add(G); G.add(extras);
    const FAR = 4.35, U = { t: { value: 0 }, voice: { value: 0 }, lean: { value: 0 }, think: { value: 0 }, vd: { value: V(1, 0, 0) }, path: { value: names.map(() => 0) }, act: { value: null }, wide: { value: V(1, 1, 1) }, px: { value: 1 }, far: { value: FAR }, birth: { value: 1 },
      cool: { value: V(...LOOK.cyan.cool) }, hot: { value: V(...LOOK.cyan.hot) }, hi: { value: V(...LOOK.cyan.hi) }, core: { value: V(...LOOK.cyan.cool) } };
    const COMMON = `uniform float path[${G_}];uniform float t,voice,lean,think,px,far,birth;uniform vec3 vd,wide;uniform sampler2D act;
      vec4 A(float i){return texture2D(act,vec2((mod(i,wide.x)+.5)/wide.x,(floor(i/wide.x)+.5)/wide.y));}
      vec3 D(vec3 p){float d=length(p);vec3 n=p/max(d,.001);p*=clamp(birth*2.4-d,0.,1.);p+=n*(sin(d*10.-t*9.)*voice*.02+sin(t*.9)*.014);
       p+=.014*vec3(sin(p.y*4.+t*.8),sin(p.z*4.+t*.7),sin(p.x*4.+t*.9));return p+vd*lean*.2*smoothstep(-.6,1.,dot(n,vd));}`;
    const COL = "uniform vec3 cool,hot,hi,core;", DOT = "float d=length(gl_PointCoord-.5)*2.;if(d>1.)discard;";
    const mat = (vertexShader, fragmentShader) => new T.ShaderMaterial({ transparent: true, depthTest: false, depthWrite: false, blending: T.AdditiveBlending, uniforms: U, vertexShader, fragmentShader });
    const geo = (attrs, moving) => { const g = new T.BufferGeometry(); for (const [k, [a, n]] of Object.entries(attrs)) g.setAttribute(k, new T.BufferAttribute(a, n).setUsage(moving ? T.DynamicDrawUsage : T.StaticDrawUsage)); return g; };
    const add = (o, to = G) => { o.frustumCulled = false; to.add(o); return o; };
    const bez = (e, u, o) => { const a = web.P[e.a], b = web.P[e.b], m = e.m, v = 1 - u; for (let k = 0; k < 3; k++) o[k] = v * v * a[k] + 2 * v * u * m[k] + u * u * b[k]; return o; };

    // ------------------------------------------------ the web, drawn; again at another level
    const FIBRE = mat(COMMON + `attribute vec4 q;varying float g,v;void main(){vec4 a=A(q.x),b=A(q.y);g=mix(a.x,b.x,q.z);v=min(a.y,b.y);v*=step(q.z,v+.001);
        if(q.w>0.){float k=0.;for(int i=0;i<${G_};i++)if(abs(float(i)+1.-q.w)<.5)k=path[i];v=smoothstep(q.z-.02,q.z+.1,k*1.25)*k*.8;g=.62;}else v*=min(a.z,b.z);
        vec4 m=modelViewMatrix*vec4(D(position),1.);v*=smoothstep(-far-1.9,-far+1.1,m.z);gl_Position=projectionMatrix*m;}`,
      COL + "varying float g,v;void main(){gl_FragColor=vec4(mix(cool,hot,g*.8)*(.36+g*.68)*v,1.);}");
    const CELL = mat(COMMON + `attribute vec2 q;varying float g,v;void main(){vec4 a=A(q.x);g=a.x;v=a.y*a.z;vec4 m=modelViewMatrix*vec4(D(position),1.);v*=smoothstep(-far-2.,-far+1.2,m.z);gl_PointSize=q.y*a.y*px*(9.+g*9.)*3.6/-m.z;gl_Position=projectionMatrix*m;}`,
      COL + `varying float g,v;void main(){${DOT}float c=smoothstep(.42,.12,d),h=pow(1.-d,2.2);gl_FragColor=vec4((mix(cool,hot,g)*h*(.55+g*.8)+hi*c*(.5+g*.6))*v,1.);}`);
    let web = null, lines = null, cells = null, act, data, tex, level = Math.max(0, LEVELS.findIndex(l => l[0] <= neurons)), alive, born = [];
    function build() {
      for (const o of [lines, cells]) if (o) { G.remove(o); o.geometry.dispose(); } if (tex) tex.dispose();
      web = weave(LEVELS[level][0], LEVELS[level][1], names);
      const n = web.P.length, W = 64, H = Math.ceil(n / W); act = new Float32Array(n); alive = new Float32Array(n).fill(1); web.spare.forEach((g, i) => { alive[g] = i < known ? 1 : 0; }); born = [];
      data = new Float32Array(W * H * 4); tex = new T.DataTexture(data, W, H, T.RGBAFormat, T.FloatType); U.act.value = tex; U.wide.value.set(W, H, 0);
      const SEG = 6, k = web.edges.length * SEG * 2, P = new Float32Array(k * 3), Q = new Float32Array(k * 4), o = [0, 0, 0]; let i = 0;
      for (const e of web.edges) for (let s = 0; s < SEG; s++) for (const u of [s / SEG, (s + 1) / SEG]) { P.set(bez(e, u, o), i * 3); Q.set([e.a, e.b, u, e.kind], i * 4); i++; }
      lines = add(new T.LineSegments(geo({ position: [P, 3], q: [Q, 4] }), FIBRE));
      cells = add(new T.Points(geo({ position: [new Float32Array(web.P.flat()), 3], q: [new Float32Array(web.P.flatMap((_, j) => [j, web.size[j]])), 2] }), CELL));
      sparks.forEach(s => { s.life = 0; });
    }

    // ------------------------------ sparks that run from neuron to neuron and set them off
    const sparks = [], sP = new Float32Array(SPARKS * TRAIL * 3), sA = new Float32Array(SPARKS * TRAIL), sg = geo({ position: [sP, 3], a: [sA, 1] }, true);
    for (let i = 0; i < SPARKS; i++) sparks.push({ e: 0, d: 1, u: 1, v: 1, life: 0, r: 0, fire: 1 });
    add(new T.Points(sg, mat(COMMON + "attribute float a;varying float v;void main(){v=a;vec4 m=modelViewMatrix*vec4(D(position),1.);gl_PointSize=px*(4.+a*7.)*3.6/-m.z;gl_Position=projectionMatrix*m;}",
      COL + `varying float v;void main(){${DOT}gl_FragColor=vec4((hot*pow(1.-d,1.6)*1.15+smoothstep(.4,.0,d)*.55)*v,1.);}`)));

    // ------------------------------------------------------------------------- the core
    const core = new T.Group(); G.add(core);
    add(new T.Mesh(new T.IcosahedronGeometry(.235, 22), mat(`uniform float t,voice,think;varying vec3 n,p;varying float f;void main(){p=position*9.;float w=sin(p.x*2.+t*2.)*sin(p.y*2.3+t*1.6)*sin(p.z*2.1-t*1.9);
        vec3 q=position*(1.+w*(.045+voice*.2+think*.06));n=normalize(normalMatrix*normal);vec4 m=modelViewMatrix*vec4(q,1.);f=1.-abs(dot(normalize(-m.xyz),n));gl_Position=projectionMatrix*m;}`,
      COL + `uniform float t,voice,think;varying vec3 n,p;varying float f;void main(){float a=sin(p.x*3.+t*1.7+sin(p.y*4.+t))*sin(p.y*3.4-t*1.3+sin(p.z*3.))*sin(p.z*3.1+t);float vein=smoothstep(.16,.0,abs(a));
        gl_FragColor=vec4(core*(.1+pow(f,2.4)*1.25)+mix(core,hi,.5)*vein*(.5+voice*.55+think*.3)+core*pow(1.-f,2.5)*(.12+voice*.35),1.);}`)), core);
    const cage = [.31, .36].map((r, i) => add(new T.LineSegments(new T.EdgesGeometry(new T.IcosahedronGeometry(r, 1 + i)), new T.LineBasicMaterial({ transparent: true, opacity: .2 - .08 * i, blending: T.AdditiveBlending, depthTest: false })), core));
    {
      const n = 520, P = new Float32Array(n * 3);
      for (let i = 0; i < n; i++) { const c = Math.random() * 2 - 1, a = Math.random() * 6.28, s = Math.sqrt(1 - c * c), r = .27 + Math.random() ** 2 * .16; P.set([s * Math.cos(a) * r, c * r, s * Math.sin(a) * r], i * 3); }
      add(new T.Points(geo({ position: [P, 3] }), mat(`uniform float t,voice,think,px;varying float v;void main(){float a=t*(.35+think*.5)*(1.+.3*sin(position.y*20.));vec3 p=position*(1.+voice*.5);p.xz=mat2(cos(a),-sin(a),sin(a),cos(a))*p.xz;v=.5+.5*sin(t*3.+position.x*90.);vec4 m=modelViewMatrix*vec4(p,1.);gl_PointSize=px*2.6*3.6/-m.z;gl_Position=projectionMatrix*m;}`,
        COL + `varying float v;void main(){${DOT}gl_FragColor=vec4(mix(core,hi,.4)*(1.-d)*(.4+v),1.);}`)), core);
    }

    // ------------------------------------- the names round it, like a mind map; a line to each
    const lP = new Float32Array(G_ * 6), lA = new Float32Array(G_ * 2), lg = geo({ position: [lP, 3], a: [lA, 1] }, true);
    add(new T.LineSegments(lg, mat("attribute float a;varying float v;void main(){v=a;gl_Position=vec4(position.xy,0.,1.);}", COL + "varying float v;void main(){gl_FragColor=vec4(mix(cool,hot,step(.3,v)*.7)*v,1.);}")), scene);
    const labels = names.map(n => { const d = document.createElement("div"); d.textContent = parts[n]; words.append(d); return { d, w: 0, h: 0, x: null, y: null }; });

    // --------------------------------------------------------------------------- the picture
    let composer = null, W = 1, H = 1, room = null, known = 0, sparse = false, zoom = 1, near = 1, shape = null;
    function fit() {
      W = host.clientWidth || innerWidth; H = host.clientHeight || innerHeight; const r = Math.min(devicePixelRatio || 1, LEVELS[level][2]);
      ren.setPixelRatio(r); ren.setSize(W, H, false); canvas.style.width = W + "px"; canvas.style.height = H + "px";
      if (bloom && T.EffectComposer) {
        if (!composer) { composer = new T.EffectComposer(ren); composer.addPass(new T.RenderPass(scene, cam)); composer.addPass(new T.UnrealBloomPass(new T.Vector2(256, 256), .62, .6, .16)); }
        composer.setPixelRatio(r); composer.setSize(W, H); composer.passes[1].setSize(W * r * .5, H * r * .5);
      }
      cam.aspect = W / H; measure(); aim(); soon();
    }
    const measure = () => labels.forEach(l => { l.w = l.d.offsetWidth; l.h = l.d.offsetHeight; });
    function aim() {                            // the brain in the middle of the room it has, as large as fits
      const R = room || { left: 0, top: 0, right: W, bottom: H }, w = R.right - R.left, h = R.bottom - R.top;
      const [wide, tall] = shape || (sparse ? [2.7, 1.95] : [3.5, 2.35]), unit = Math.min(w / wide, h / tall);
      zoom = unit * .65 * FAR / H; const cx = (R.left + R.right) / 2, cy = (R.top + R.bottom) / 2;
      cam.setViewOffset(W, H, W / 2 - cx, H / 2 - cy, W, H);
    }

    // ------------------------------------------------------------------ what JARVIS is doing
    let mode = "rest", want = names.map(() => 0), flow = names.map(() => 1), glow = names.map(() => 0), cur = { n: REDUCED ? 0 : 16, s: .4 }, face = null, sound = 0, alarm = false, theme = "cyan", mood = null, battery = false;
    let yaw = 0, pitch = 0, turn = 0, dim = .8, drag = null, goal = null, pace = 1 / fps, still = false, last = 0, awake = 0, late = 0, drawn = 0, spent = 0, since = 0, count = 0, rate = 0;
    const mixed = k => { const b = alarm ? LOOK.alert : LOOK[theme], m = !alarm && mood && MOOD[mood[0]], s = m ? cl(.3 + mood[1] * .7) : 0, own = m && (k === "core" ? m.core || m.cool : m[k]), base = b[k === "core" ? "cool" : k]; return base.map((v, i) => own ? lerp(v, own[i], s) : v); };
    const soon = () => { awake = performance.now() / 1000 + 1.5; };
    const lit = () => { const l = []; glow.forEach((g, r) => { if (g > .12 && want[r] > .05) for (let k = 0; k < Math.ceil(want[r] * 5); k++) l.push(r); }); return l; };
    function spawn(s, on) {
      s.fire = 1; s.u = 0; s.d = 1;
      if (on.length) { const r = s.r = pick(on), out = flow[r] > 0; s.v = .9 + Math.random() * .5; s.e = pick(out ? web.tract[r] : web.circuit[r]); s.life = 2 + Math.floor(Math.random() * (out ? 4 : 3)); }
      else { s.r = Math.floor(Math.random() * G_); s.e = pick(web.circuit[s.r]); s.v = .5; s.life = 2; s.fire = .35; }
      if (s.e === undefined) { s.e = 0; s.life = 0; }
    }
    function onward(s, n) {
      const r = s.r;
      if (s.life <= 1 && flow[r] < 0 && want[r] > .05) { s.e = web.tract[r].find(x => web.edges[x].b === n) ?? pick(web.tract[r]); s.d = -1; s.u = 0; return; }
      const ways = web.adj[n].filter(x => web.inside(x) && alive[web.edges[x].a] >= 1 && alive[web.edges[x].b] >= 1);
      if (!ways.length) { s.life = 0; return; } s.e = pick(ways); s.d = web.edges[s.e].a === n ? 1 : -1; s.u = 0;
    }

    const v3 = V(), qi = new T.Quaternion(), o3 = [0, 0, 0], ease = (u, to, k) => { const v = u.value; v.set(lerp(v.x, to[0], k), lerp(v.y, to[1], k), lerp(v.z, to[2], k)); };
    function draw(now) {
      requestAnimationFrame(draw); now /= 1000;
      const resting = mode === "rest" && now > awake, gap = resting && battery ? Math.max(pace, 1 / 15) : pace;
      if (still || document.hidden || now - last < gap - .004) return;
      const began = performance.now(), passed = now - last, dt = Math.min(.1, passed); last = now; drawn++; count++;
      if (began - since > 1000) { rate = count * 1000 / (began - since); since = began; count = 0; }
      if (passed < 1) { late = passed > gap * 1.7 ? late + passed : Math.max(0, late - passed); if (late > 5) { late = 0; if (level < LEVELS.length - 1) { level++; build(); fit(); if (onLevel) onLevel(LEVELS[level][0]); } } }
      const m = MODE[mode], k = 1 - Math.exp(-dt * 3.2), calm = REDUCED ? 0 : (mood && MOOD[mood[0]].pace) || 1, t = U.t.value += dt * calm, soft = 1 - Math.exp(-dt * 1.8);
      cur.n = lerp(cur.n, REDUCED ? 0 : m.n, k); cur.s = lerp(cur.s, m.s * (calm || 1), k); if (U.birth.value < 1) U.birth.value = Math.min(1, U.birth.value + dt / birth);
      U.voice.value = lerp(U.voice.value, m.talk || m.lean ? sound * (m.talk || .3) : 0, 1 - Math.exp(-dt * 14)); U.lean.value = lerp(U.lean.value, m.lean || 0, k); U.think.value = lerp(U.think.value, m.core, k);
      for (const c of ["cool", "hot", "hi", "core"]) ease(U[c], mixed(c), alarm ? k : soft);
      const on = mode === "understand" ? [] : lit(), busy = want.some(x => x > 0) || mode === "understand";
      sparks.forEach((s, i) => {
        if (s.life <= 0 && i < cur.n && (on.length || mode === "rest" && !busy) && Math.random() < dt * 4) spawn(s, on);
        if (s.life > 0 && busy && want[s.r] < .05) s.life = 0;
        if (s.life > 0) {
          const e = web.edges[s.e]; s.u += dt * s.v * cur.s * .85 / Math.max(.16, e.L);
          if (s.u >= 1) { const n = s.d > 0 ? e.b : e.a; if (web.part[n] >= 0) act[n] = Math.max(act[n], s.fire * (.55 + .45 * (want[s.r] || 1))); s.life = web.part[n] < 0 ? 0 : s.life - 1; if (s.life > 0) onward(s, n); }
        }
        const e = web.edges[s.e];
        for (let j = 0; j < TRAIL; j++) { const z = i * TRAIL + j, u = s.u - j * .07; if (s.life > 0 && u > 0) { sP.set(bez(e, s.d > 0 ? u : 1 - u, o3), z * 3); sA[z] = (1 - j / TRAIL) * s.fire; } else sA[z] = 0; }
      });
      sg.attributes.position.needsUpdate = sg.attributes.a.needsUpdate = true;
      for (let r = 0; r < G_; r++) U.path.value[r] = glow[r] = lerp(glow[r], want[r], 1 - Math.exp(-dt * 2.4));
      dim = lerp(dim, busy ? .4 : .8, k); born = born.filter(b => (alive[b] = Math.min(1, alive[b] + dt * .45)) < 1);
      const fade = Math.exp(-dt * 2.8), voice = names.indexOf("voice");
      for (let i = 0; i < act.length; i++) {
        act[i] *= fade; const r = web.part[i], d = web.depth[i]; let g = 0, l = dim;
        if (r >= 0 && d < 1 && glow[r] > .01) { const reach = cl((glow[r] * 1.35 - d) / .3); g = reach * glow[r] * (r === voice && U.voice.value > .02 ? .34 + U.voice.value * .5 : .5 + .1 * Math.sin(t * 4 - d * 9)); l = Math.max(dim, reach * (.6 + .55 * glow[r])); }
        data[i * 4] = Math.max(act[i], g); data[i * 4 + 1] = alive[i]; data[i * 4 + 2] = l;
      }
      tex.needsUpdate = true;
      let a = 0; if (goal !== null) a = goal; else if (face !== null && !REDUCED) { a = Math.atan2(.88, .43) - Math.atan2(web.middle[face][0], web.middle[face][2]); a = cl(Math.atan2(Math.sin(a), Math.cos(a)) * .6, -.95, .95); }
      turn = lerp(turn, a, 1 - Math.exp(-dt * 1.5)); if (!drag && Math.abs(pitch) > .001) pitch *= 1 - dt * .3;
      G.rotation.set(pitch, yaw + turn + Math.sin(t * .16) * .16, 0);
      core.scale.setScalar((1 + Math.sin(t * 1.3) * .03 + U.voice.value * .3 + U.think.value * .06) * cl(U.birth.value * 5)); core.rotation.y = t * .2;
      cage[0].rotation.set(t * .4, t * .3 * (1 + U.think.value), 0); cage[1].rotation.set(-t * .2, 0, t * .35); cage.forEach(c => c.material.color.setRGB(U.core.value.x * 1.25, U.core.value.y * 1.25, U.core.value.z * 1.25));
      near = lerp(near, goal !== null ? 1.5 : 1, k); if (Math.abs(cam.zoom - zoom * near) > 1e-4) { cam.zoom = lerp(cam.zoom, zoom * near, drawn < 3 ? 1 : k); cam.updateProjectionMatrix(); } U.px.value = ren.getPixelRatio() * H * cam.zoom / 900;
      cam.position.set(.88, .2, .43).normalize().multiplyScalar(FAR - U.lean.value * .22); cam.lookAt(0, .02, 0); cam.updateMatrixWorld(); G.updateMatrixWorld();
      U.vd.value.copy(cam.position).normalize().applyQuaternion(qi.copy(G.quaternion).invert());
      place(dt); if (brain.onframe) brain.onframe(dt, now);
      if (composer) composer.render(); else ren.render(scene, cam);
      spent += performance.now() - began;
    }
    function place(dt) {
      const R = room || { left: 0, top: 0, right: W, bottom: H }, cx = (R.left + R.right) / 2, cy = (R.top + R.bottom) / 2, k = drawn < 3 ? 1 : 1 - Math.exp(-dt * 5), all = [];
      labels.forEach((l, i) => {
        const p = v3.set(...web.middle[i]).applyMatrix4(G.matrixWorld).project(cam); l.px = (p.x + 1) / 2 * W; l.py = (1 - p.y) / 2 * H; l.show = want[i] > .05 || !sparse;
        const dx = l.px - cx, dy = l.py - cy, d = Math.hypot(dx, dy) || 1, far = Math.max(d + 46, Math.min(R.right - R.left, (R.bottom - R.top) * 1.25) * .43);
        l.gx = cx + dx / d * far * 1.18; l.gy = cy + dy / d * far * .86; if (l.show) all.push(l);
      });
      labels.forEach(l => { l.x = lerp(l.x ?? l.gx, l.gx, k); l.y = lerp(l.y ?? l.gy, l.gy, k); });
      // never one over another: pushed apart where they stand, up and down unless they hardly touch
      const inside = l => { l.x = cl(l.x, R.left + l.w / 2 + 4, R.right - l.w / 2 - 4); l.y = cl(l.y, R.top + l.h / 2 + 2, R.bottom - l.h / 2 - 2); };
      for (let n = 0, hit = true; n < 40 && hit; n++) {
        hit = false; all.forEach(inside); all.sort((a, b) => a.y - b.y);
        for (let a = 0; a < all.length; a++) for (let b = a + 1; b < all.length; b++) {
          const A = all[a], B = all[b], x = (A.w + B.w) / 2 + 12 - Math.abs(A.x - B.x), y = (A.h + B.h) / 2 + 3 - (B.y - A.y); if (x <= .5 || y <= .5) continue;
          hit = true; if (x < 14 && n < 12) { const v = x / 2 * (A.x < B.x ? -1 : 1); A.x += v; B.x -= v; } else { A.y -= y / 2; B.y += y / 2; }
        }
      }
      all.forEach(inside);
      labels.forEach((l, i) => {
        l.d.style.transform = `translate(${l.x.toFixed(1)}px,${l.y.toFixed(1)}px) translate(-50%,-50%)`;
        const ex = l.x + (l.px > l.x ? 1 : -1) * (l.w / 2 + 6), bright = l.show ? (want[i] > .6 ? .8 : want[i] > .05 ? .35 : .1) * U.birth.value : 0;
        lP.set([ex / W * 2 - 1, 1 - l.y / H * 2, 0, l.px / W * 2 - 1, 1 - l.py / H * 2, 0], i * 6); lA[i * 2] = bright; lA[i * 2 + 1] = bright * .5;
      });
      lg.attributes.position.needsUpdate = lg.attributes.a.needsUpdate = true;
    }
    const name = () => labels.forEach((l, i) => { l.d.className = (want[i] > .6 ? "on" : want[i] > .05 ? "faint" : "") + (sparse && want[i] <= .05 ? " off" : ""); });

    // ------------------------------------------------------------------- looking around
    canvas.addEventListener("pointerdown", e => { drag = { x: e.clientX, y: e.clientY, far: 0 }; canvas.setPointerCapture(e.pointerId); });
    canvas.addEventListener("pointermove", e => {
      if (!drag) { if (brain.hover) canvas.style.cursor = brain.hover(e) ? "pointer" : "grab"; return; }
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.far += Math.abs(dx) + Math.abs(dy); drag.x = e.clientX; drag.y = e.clientY;
      yaw += dx * .006; pitch = cl(pitch + dy * .004, -.7, .7); soon();
    });
    canvas.addEventListener("pointerup", e => { const d = drag; drag = null; if (d && d.far < 4 && brain.click) brain.click(e); }); canvas.addEventListener("pointercancel", () => { drag = null; });

    let birth = 1;
    const brain = {
      canvas, cam, extras, uniforms: U, wake: soon, onframe: null, hover: null, click: null,
      state(name_) { if (MODE[name_] && name_ !== mode) { mode = name_; soon(); } },
      /* {part: 0..1}; `into`: the part whose sparks run in to the core */
      light(which, { into = "" } = {}) {
        want = names.map(n => cl(which[n] || 0)); flow = names.map(n => n === into ? -1 : 1); name(); soon();
        const main = names.map((n, i) => [want[i], i]).filter(([w, i]) => w > .6 && names[i] !== "voice").pop(); face = main ? main[1] : null;
      },
      level(v) { sound = cl(v); },
      alert(on) { alarm = !!on; soon(); },
      mood(m) { mood = m && MOOD[m[0]] ? m : null; soon(); },
      theme(n) { if (LOOK[n] && n !== "alert") { theme = n; soon(); } },
      battery(on) { battery = !!on; },
      /* one neuron for each thing remembered, up to a limit; a new one glows as it grows */
      memories(n) {
        const was = known, had = brain.counted; brain.counted = n; known = Math.min(SPARE, Math.round(SPARE * n / (n + 40)));
        web.spare.forEach((g, i) => { if (i < known && !alive[g] && i < was || had === undefined) alive[g] = i < known ? 1 : 0; else if (i >= known) alive[g] = 0; });
        if (had === undefined || n <= had) return;
        const g = web.spare[Math.min(SPARE, Math.max(known, 1)) - 1]; if (g === undefined) return; known = Math.max(known, 1); web.spare.slice(0, known).forEach(x => { if (x !== g) alive[x] = 1; }); alive[g] = .02; act[g] = 1; born.push(g); soon();
      },
      pace(f) { still = !f; if (f) { pace = 1 / f; since = performance.now(); count = 0; last = performance.now() / 1000 - pace; late = 0; } },
      place(r, few) { room = r; if (few !== undefined && !!few !== sparse) { sparse = !!few; name(); } measure(); aim(); soon(); },
      /* what else is round it (a build's drum of code), as [wide, tall]; none: null */
      around(s) { shape = s; aim(); soon(); },
      face(angle) { goal = angle; soon(); },
      setLevel(n) { const l = LEVELS.findIndex(x => x[0] <= n); if (l >= 0 && l !== level) { level = l; build(); fit(); } },
      grow(seconds) { if (!REDUCED) { birth = seconds; U.birth.value = 0; } }, grown() { birth = Math.min(birth, .6); },
      fit,
      info() {
        const all = {}, ids = []; for (let i = 0; i < act.length; i++) if (data[i * 4] > .2) { const n = names[web.part[i]] || "none"; all[n] = (all[n] || 0) + 1; ids.push(i); }
        const s = {}; sparks.forEach(x => { if (x.life > 0) s[names[x.r]] = (s[names[x.r]] || 0) + 1; });
        const strays = sparks.filter(x => x.life > 0 && (e => !(e.kind ? e.kind - 1 === x.r : web.part[e.a] === x.r && web.part[e.b] === x.r))(web.edges[x.e])).length;
        return { state: mode, neurons: LEVELS[level][0], each: web.mine.map(m => m.length), ways: web.circuit.map(c => c.length), lit: all, ids, sparks: s, strays, drawn, fps: rate, cost: drawn ? spent / drawn : 0, dim, named: labels.filter(l => /on/.test(l.d.className)).map(l => l.d.textContent), faint: labels.filter(l => /faint/.test(l.d.className)).map(l => l.d.textContent),
          alive: web.spare.filter(g => alive[g] > 0).length, colour: ["cool", "hot", "core"].map(c => U[c].value.toArray().map(x => +x.toFixed(3))), birth: U.birth.value, mood };
      },
    };
    build(); new ResizeObserver(fit).observe(host); fit(); requestAnimationFrame(draw);
    return brain;
  };
  window.JarvisBrain.weave = weave; window.JarvisBrain.PARTS = Object.keys(AT); window.JarvisBrain.LEVELS = LEVELS;
})();
