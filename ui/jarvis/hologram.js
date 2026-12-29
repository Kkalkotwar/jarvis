/* The monitor's hologram: the build as a 3D object (skills/monitor.py).

   A machined core; around it a drum of light where every bar is one real line
   of the file being written, at its real indent and length; every step a node
   on a rising spiral, joined to the core by a beam; round the foot, a ring with
   one arc per step, as long as the step took.

   Motion shows something: the drum turns with the speed of the writing, a new
   line is white before it cools, a finished step sends a ring outwards. With
   nothing going on, drawing stops and the last frame stays.

   Needs THREE and its bloom files (ui/vendor, "THREE.EffectComposer"). */
(function () {
  "use strict";
  const COLORS = { running: 0xffffff, done: 0x2fd4ff, failed: 0xff4d63, stopped: 0xffb020, waiting: 0xffb020 };
  const CYAN = 0x2fd4ff, ROWS = 46, COLS = 40, MAX_LINES = 12000;
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const NOISE = `
    float hash(vec3 p){ p = fract(p*.3183099+.1); p *= 17.; return fract(p.x*p.y*p.z*(p.x+p.y+p.z)); }
    float noise(vec3 x){ vec3 i=floor(x), f=fract(x); f=f*f*(3.-2.*f);
      return mix(mix(mix(hash(i),hash(i+vec3(1,0,0)),f.x),mix(hash(i+vec3(0,1,0)),hash(i+vec3(1,1,0)),f.x),f.y),
                 mix(mix(hash(i+vec3(0,0,1)),hash(i+vec3(1,0,1)),f.x),mix(hash(i+vec3(0,1,1)),hash(i+vec3(1,1,1)),f.x),f.y),f.z); }`;

  function Hologram(el, { effects = "auto", onPick, onEffects } = {}) {
    const T = window.THREE;
    const renderer = new T.WebGLRenderer({ antialias: effects === "light", powerPreference: "high-performance" });
    renderer.setClearColor(0x010a12, 1);
    el.appendChild(renderer.domElement);
    const scene = new T.Scene();
    scene.fog = new T.FogExp2(0x010a12, 0.052);
    const camera = new T.PerspectiveCamera(36, 1, 0.1, 80);
    const time = { value: 0 };
    const rig = new T.Group();
    scene.add(rig);

    // ------------------------------------------------ the light metal reflects
    (function environment() {
      const s = new T.Scene(), box = new T.BoxGeometry(1, 1, 1);
      const lamp = (x, y, z, w, h, d, c, k) => {
        const m = new T.Mesh(box, new T.MeshBasicMaterial({ color: new T.Color(c).multiplyScalar(k) }));
        m.position.set(x, y, z); m.scale.set(w, h, d); s.add(m);
      };
      lamp(0, 0, 0, 40, 40, 40, 0x02080c, 1); s.children[0].material.side = T.BackSide;
      lamp(0, 14, 0, 12, 0.3, 4, 0xbfefff, 7); lamp(-14, 2, 5, 0.3, 9, 2, 0x2fd4ff, 6);
      lamp(14, 4, -4, 0.3, 7, 3, 0x7fb8ff, 5); lamp(0, -12, 6, 16, 0.3, 2, 0x0a6f9a, 3); lamp(4, 3, 15, 3, 1, 0.3, 0xffffff, 6);
      const pm = new T.PMREMGenerator(renderer);
      scene.environment = pm.fromScene(s, 0.03).texture;
      pm.dispose();
    })();

    const metal = (color, rough, more) => new T.MeshStandardMaterial(
      Object.assign({ color, metalness: 1, roughness: rough, envMapIntensity: 1.25 }, more));
    const light = (color, opacity) => new T.MeshBasicMaterial({
      color, transparent: true, opacity, blending: T.AdditiveBlending, depthWrite: false, side: T.DoubleSide });

    // ------------------------------------------------------------- the core
    const core = new T.Group();
    rig.add(core);
    const heat = { value: 0.25 };             // how hard it's working, 0..1
    const plasma = new T.Mesh(new T.SphereGeometry(0.5, 48, 32), new T.ShaderMaterial({
      uniforms: { time, heat }, transparent: true,
      vertexShader: "varying vec3 n,v,p; void main(){ p=position; n=normalize(normalMatrix*normal); vec4 m=modelViewMatrix*vec4(position,1.); v=normalize(-m.xyz); gl_Position=projectionMatrix*m; }",
      fragmentShader: NOISE + `uniform float time,heat; varying vec3 n,v,p;
        void main(){ float f=dot(n,v); float a=noise(p*6.+vec3(0.,time*.7,0.)), b=noise(p*15.-vec3(time*.9));
          float veins=pow(clamp(1.-abs(a*2.-1.),0.,1.),6.)*1.1+pow(clamp(1.-abs(b*2.-1.),0.,1.),9.)*.7;
          vec3 c=mix(vec3(.0,.10,.20),vec3(.42,.90,1.),clamp(veins*.75,0.,1.));
          float rim=pow(clamp(1.-f,0.,1.),2.5);
          gl_FragColor=vec4(c*(.38+heat*.75)+vec3(.12,.62,.85)*rim*(.5+heat),1.); }` }));
    core.add(plasma);

    // a housing turned from dark metal, with coil blocks let into it
    const profile = [[0.62, -0.15], [0.66, -0.2], [0.94, -0.2], [1.0, -0.14], [1.0, -0.05], [0.96, -0.02], [0.96, 0.02],
      [1.0, 0.05], [1.0, 0.14], [0.94, 0.2], [0.66, 0.2], [0.62, 0.15], [0.62, -0.15]].map(p => new T.Vector2(p[0], p[1]));
    const housing = new T.Group(), face = new T.Group();      // tilted, so its machined face shows
    face.rotation.x = 0.95; face.add(housing); core.add(face);
    housing.add(new T.Mesh(new T.LatheGeometry(profile, 128), metal(0x6d7a83, 0.26)));
    const seam = new T.Mesh(new T.TorusGeometry(0.975, 0.008, 8, 160), light(CYAN, 1));
    seam.rotation.x = Math.PI / 2;
    housing.add(seam);
    const blocks = new T.InstancedMesh(new T.BoxGeometry(0.17, 0.075, 0.13), metal(0xb5662c, 0.3), 20);
    const slots = new T.InstancedMesh(new T.BoxGeometry(0.15, 0.012, 0.045), light(0x4fd0f5, 0.9), 40);
    const o = new T.Object3D();
    for (let i = 0; i < 20; i++) {
      for (const [mesh, k, y, turn] of [[blocks, i, 0.215, 0], [slots, i * 2, 0.212, 0.5], [slots, i * 2 + 1, -0.212, 0.5]]) {
        const a = (i + turn) / 20 * Math.PI * 2;
        o.position.set(Math.cos(a) * 0.8, y, Math.sin(a) * 0.8); o.rotation.set(0, -a, 0); o.updateMatrix();
        mesh.setMatrixAt(k, o.matrix);
      }
    }
    housing.add(blocks, slots);
    // two thin gimbals of polished metal
    const gimbals = [1.2, 1.36].map((r, i) => {
      const g = new T.Group();
      g.add(new T.Mesh(new T.TorusGeometry(r, 0.018, 12, 200), metal(0x8fa3ad, 0.16)));
      for (let k = 0; k < 4; k++) {
        const b = new T.Mesh(new T.CylinderGeometry(0.035, 0.035, 0.09, 20), metal(0xc6d3da, 0.22));
        const a = k * Math.PI / 2 + i * 0.6; b.position.set(Math.cos(a) * r, Math.sin(a) * r, 0); b.rotation.x = Math.PI / 2;
        g.add(b);
      }
      g.rotation.set(1.1 - i * 0.5, i * 0.9, 0);
      core.add(g);
      return g;
    });
    const lamp = new T.PointLight(0x5fdcff, 2.2, 7, 2);
    core.add(lamp);

    // ------------------------------------------- the drum: one bar, one line
    const bars = new T.InstancedBufferGeometry();
    const quad = new T.PlaneGeometry(1, 1);
    bars.index = quad.index; bars.setAttribute("position", quad.attributes.position); bars.setAttribute("uv", quad.attributes.uv);
    const slot = new Float32Array(MAX_LINES), shape = new Float32Array(MAX_LINES * 2), born = new Float32Array(MAX_LINES), kind = new Float32Array(MAX_LINES);
    for (let i = 0; i < MAX_LINES; i++) slot[i] = i;
    const attr = (name, data, n) => { const a = new T.InstancedBufferAttribute(data, n); a.setUsage(T.DynamicDrawUsage); bars.setAttribute(name, a); return a; };
    attr("slot", slot, 1);
    const aShape = attr("shape", shape, 2), aBorn = attr("born", born, 1), aKind = attr("kind", kind, 1);
    bars.instanceCount = 0;
    const layout = { rows: { value: ROWS }, cols: { value: COLS }, height: { value: 2.9 }, radius: { value: 2.05 } };
    const drum = new T.Mesh(bars, new T.ShaderMaterial({
      uniforms: Object.assign({ time }, layout), transparent: true, depthWrite: false, side: T.DoubleSide, blending: T.AdditiveBlending,
      vertexShader: `attribute float slot,born,kind; attribute vec2 shape; uniform float time,rows,cols,height,radius;
        varying vec3 c; varying vec2 w; varying float len;
        void main(){ float col=floor(slot/rows), row=slot-col*rows, cw=6.2831853/cols*.88; len=shape.y;
          float a=col/cols*6.2831853+(shape.x+(uv.x)*shape.y)*cw; float rh=height/rows;
          float age=max(0.,time-born), fresh=exp(-age*1.6), pop=smoothstep(0.,.16,age);
          float r=radius+(1.-pop)*.35+fresh*.03;
          vec3 p=vec3(sin(a)*r,height*.5-(row+.5)*rh+position.y*rh*(.34+fresh*.4),cos(a)*r);
          vec4 m=modelViewMatrix*vec4(p,1.); float depth=smoothstep(-1.,1.,(m.z-modelViewMatrix[3].z)/radius);
          float flick=.92+.08*sin(time*23.+slot*1.7);
          vec3 base=mix(vec3(.05,.5,.72),vec3(.24,.83,1.),fract(shape.y*7.3));
          if(kind>1.5) base=vec3(1.,.27,.35); else if(kind>.5) base=vec3(.15,1.,.6);
          c=(base*(kind>.5?.95:.5)*mix(.14,1.,depth)+vec3(1.)*fresh*1.3)*pop*flick; w=uv; gl_Position=projectionMatrix*m; }`,
      fragmentShader: `varying vec3 c; varying vec2 w; varying float len;
        void main(){ float e=smoothstep(0.,.25,w.y)*smoothstep(1.,.75,w.y); float x=.02/max(len,.05);
          e*=smoothstep(0.,x,w.x)*smoothstep(1.,1.-x,w.x); gl_FragColor=vec4(c*e,1.); }` }));
    drum.frustumCulled = false;
    rig.add(drum);
    // the glass the drum is written on, seen by its rims
    const glass = new T.Mesh(new T.CylinderGeometry(2.02, 2.02, 3.1, 96, 1, true), new T.ShaderMaterial({
      uniforms: { time }, transparent: true, depthWrite: false, side: T.DoubleSide, blending: T.AdditiveBlending,
      vertexShader: "varying vec3 n,v; varying vec2 w; void main(){ w=uv; n=normalize(normalMatrix*normal); vec4 m=modelViewMatrix*vec4(position,1.); v=normalize(-m.xyz); gl_Position=projectionMatrix*m; }",
      fragmentShader: "uniform float time; varying vec3 n,v; varying vec2 w; void main(){ float f=pow(clamp(1.-abs(dot(n,v)),0.,1.),3.5); float rim=smoothstep(.02,.0,min(w.y,1.-w.y)); float scan=smoothstep(.03,.0,abs(fract(time*.11)-w.y)); gl_FragColor=vec4(vec3(.06,.42,.62)*(f*.22+rim*.5+scan*.07),1.); }" }));
    rig.add(glass);

    // ------------------------------------------------------ the foot: steps' time
    const foot = new T.Group();
    foot.position.y = -1.95;
    rig.add(foot);
    const ticks = [];
    for (let i = 0; i < 180; i++) {
      const a = i / 180 * Math.PI * 2, r = i % 15 ? (i % 5 ? 2.62 : 2.58) : 2.5;
      ticks.push(Math.cos(a) * r, 0, Math.sin(a) * r, Math.cos(a) * 2.68, 0, Math.sin(a) * 2.68);
    }
    const tickGeo = new T.BufferGeometry(); tickGeo.setAttribute("position", new T.Float32BufferAttribute(ticks, 3));
    foot.add(new T.LineSegments(tickGeo, new T.LineBasicMaterial({ color: 0x2a9fc4, transparent: true, opacity: 0.55, blending: T.AdditiveBlending, depthWrite: false })));
    const base = new T.Mesh(new T.LatheGeometry([[2.4, -0.13], [2.47, -0.08], [2.47, -0.03], [2.44, 0.0], [2.2, 0.02], [2.15, -0.02], [2.15, -0.13], [2.4, -0.13]].map(p => new T.Vector2(p[0], p[1])), 160), metal(0x59656d, 0.3));
    foot.add(base);
    const beamUp = new T.Mesh(new T.CylinderGeometry(2.02, 2.26, 0.5, 96, 1, true), new T.ShaderMaterial({
      transparent: true, depthWrite: false, side: T.DoubleSide, blending: T.AdditiveBlending,
      vertexShader: "varying vec2 w; void main(){ w=uv; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
      fragmentShader: "varying vec2 w; void main(){ gl_FragColor=vec4(vec3(.02,.24,.38)*pow(clamp(1.-w.y,0.,1.),1.8)*.55,1.); }" }));
    beamUp.position.y = 0.27;
    foot.add(beamUp);
    const arcs = new T.Group();
    foot.add(arcs);
    // floor: faint polar grid that fades out
    const floor = new T.Mesh(new T.PlaneGeometry(30, 30), new T.ShaderMaterial({
      uniforms: { time }, transparent: true, depthWrite: false, blending: T.AdditiveBlending,
      vertexShader: "varying vec2 p; void main(){ p=position.xy; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
      fragmentShader: `varying vec2 p; float line(float x,float w){ float f=abs(fract(x-.5)-.5)/fwidth(x); return 1.-min(f/w,1.); }
        void main(){ float r=length(p), a=atan(p.y,p.x)/6.2831853*48.; float g=line(r*1.1,1.1)*.5+line(a,1.1)*.28*step(3.,r);
          float glow=exp(-r*r*.16)*.10; gl_FragColor=vec4(vec3(.02,.26,.40)*(g*exp(-max(r-2.6,0.)*.42)*.42+glow),1.); }`,
      extensions: { derivatives: true } }));
    floor.rotation.x = -Math.PI / 2; floor.position.y = -2.1;
    scene.add(floor);

    // --------------------------------------------------------------- the dust
    const dust = (function () {
      const n = 420, p = new Float32Array(n * 3);
      for (let i = 0; i < n; i++) { p[i * 3] = (Math.random() - 0.5) * 15; p[i * 3 + 1] = (Math.random() - 0.4) * 8; p[i * 3 + 2] = (Math.random() - 0.5) * 15; }
      const g = new T.BufferGeometry(); g.setAttribute("position", new T.BufferAttribute(p, 3));
      const m = new T.ShaderMaterial({ uniforms: { time, px: { value: 1 } }, transparent: true, depthWrite: false, blending: T.AdditiveBlending,
        // out of focus away from the middle: larger and fainter
        vertexShader: `uniform float time,px; varying float k; void main(){ vec3 q=position; q.y+=sin(time*.12+position.x*3.)*.25; q.x+=sin(time*.09+position.z*2.)*.2;
          vec4 m=modelViewMatrix*vec4(q,1.); float off=abs(-m.z-10.); float s=1.6+off*1.5; k=.5/(1.+off*off*.35); gl_PointSize=min(s*px*10./-m.z,34.); gl_Position=projectionMatrix*m; }`,
        fragmentShader: "varying float k; void main(){ float d=length(gl_PointCoord-.5)*2.; gl_FragColor=vec4(vec3(.35,.8,1.)*k*smoothstep(1.,.6,d),1.); }" });
      const pts = new T.Points(g, m); scene.add(pts); return pts;
    })();

    // -------------------------------------------------------------- the steps
    const nodes = new Map();                  // id -> {step, group, at, ...}
    const order = [];
    const hexGeo = new T.CylinderGeometry(0.085, 0.085, 0.035, 6), rimGeo = new T.TorusGeometry(0.125, 0.006, 6, 6);
    const pickGeo = new T.SphereGeometry(0.24, 8, 6), pickMat = new T.MeshBasicMaterial({ visible: false });
    const waves = [];
    function place() {                        // a rising spiral, tighter with more steps
      const n = Math.max(order.length, 8);
      order.forEach((node, i) => {
        const k = i / (n - 1), a = -0.9 + k * Math.PI * 2 * Math.min(2.2, 0.75 + n / 30), r = 2.95 + 0.25 * Math.sin(i * 1.9);
        node.goal.set(Math.sin(a) * r, -1.45 + k * 3.1, Math.cos(a) * r);
      });
    }
    function beamTo(node) {
      const from = new T.Vector3(0, 0, 0), to = node.goal, mid = to.clone().multiplyScalar(0.55); mid.y += 0.55;
      const start = to.clone().setY(to.y * 0.2).normalize().multiplyScalar(1.02);
      const geo = new T.TubeGeometry(new T.QuadraticBezierCurve3(start.lengthSq() ? start : from, mid, to), 28, 0.0075, 5);
      if (node.beam) { node.beam.geometry.dispose(); node.beam.geometry = geo; return; }
      node.beam = new T.Mesh(geo, new T.ShaderMaterial({ uniforms: { time, col: { value: new T.Color(CYAN) }, busy: { value: 0 }, grow: { value: 0 }, dim: { value: 1 } },
        transparent: true, depthWrite: false, blending: T.AdditiveBlending,
        vertexShader: "varying float x; void main(){ x=uv.x; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
        fragmentShader: "uniform float time,busy,grow,dim; uniform vec3 col; varying float x; void main(){ if(x>grow) discard; float p=smoothstep(.12,0.,abs(fract(x-time*.55)-.5))*busy; gl_FragColor=vec4(col*(.22*dim+p*1.5+busy*.25)*(.35+.65*x),1.); }" }));
      rig.add(node.beam);
    }
    function paint(node) {
      const s = node.step, c = new T.Color(COLORS[s.status] || CYAN), busy = s.status === "running";
      node.hex.material.emissive.copy(c); node.hex.material.emissiveIntensity = busy ? 1.6 : 0.75;
      node.rim.material.color.copy(c); node.beam.material.uniforms.col.value.copy(busy ? new T.Color(0x9beaff) : c);
      node.beam.material.uniforms.busy.value = busy ? 1 : 0;
    }
    function step(s) {
      let node = nodes.get(s.id);
      if (!node) {
        const group = new T.Group();
        const hex = new T.Mesh(hexGeo, metal(0x1c262c, 0.35, { emissive: 0xffffff }));
        const rim = new T.Mesh(rimGeo, light(CYAN, 0.9)), pick = new T.Mesh(pickGeo, pickMat);
        hex.rotation.x = Math.PI / 2; pick.userData.id = s.id;
        group.add(hex, rim, pick); rig.add(group);
        node = { step: s, group, hex, rim, pick, goal: new T.Vector3(), age: 0, beam: null };
        nodes.set(s.id, node); order.push(node);
        place(); order.forEach(beamTo);
        if (order.length === 1 || !nodes.has(s.id)) group.position.copy(node.goal); else group.position.copy(node.goal).multiplyScalar(0.35);
      }
      const ended = node.step.status === "running" && s.status !== "running";
      node.step = s; paint(node); drawArcs();
      if (ended || (s.status !== "running" && !node.told)) wave(COLORS[s.status]);
      node.told = s.status !== "running";
      wake(3);
    }
    function wave(color) {
      if (REDUCED || waves.length > 4) return;
      const m = new T.Mesh(new T.RingGeometry(0.985, 1, 128), light(color, 0.6));
      m.rotation.x = -Math.PI / 2; m.position.y = -1.93; m.userData.t = 0; scene.add(m); waves.push(m);
    }
    function drawArcs() {
      const now = clock();
      const total = order.reduce((t, n) => t + Math.max(0.4, (n.step.ended || now) - n.step.started), 0);
      if (!total) return;
      let at = -Math.PI / 2;
      order.forEach((n, i) => {
        const span = Math.max(0.4, (n.step.ended || now) - n.step.started) / total * Math.PI * 2 * 0.985;
        const len = Math.max(0.006, span - 0.012), geo = new T.RingGeometry(2.78, 2.92, Math.max(2, Math.ceil(len * 40)), 1, at, len);
        let mesh = arcs.children[i];
        if (!mesh) { mesh = new T.Mesh(geo, light(CYAN, 0.5)); mesh.rotation.x = -Math.PI / 2; arcs.add(mesh); }
        else { mesh.geometry.dispose(); mesh.geometry = geo; }
        mesh.material.color.setHex(n.step.status === "running" ? 0xcff6ff : COLORS[n.step.status] || CYAN);
        mesh.material.opacity = n.step.status === "running" ? 0.55 : 0.3;
        at += span;
      });
      arcs.userData.at = now;
    }

    // --------------------------------------------------------------- the code
    let lines = 0, open = "", opened = false, writing = 0;
    const measure = text => {
      const t = text.replace(/\t/g, "  "), indent = t.length - t.trimStart().length;
      return [Math.min(indent, 40) / 100, Math.min(Math.max(t.trim().length, 0), 100 - Math.min(indent, 40)) / 100];
    };
    function put(i, text, mark, still) {
      if (i >= MAX_LINES) return;
      const [a, b] = measure(text);
      shape[i * 2] = a; shape[i * 2 + 1] = b; if (!still) born[i] = time.value; kind[i] = mark || 0;
    }
    function upload() {
      aShape.needsUpdate = aBorn.needsUpdate = aKind.needsUpdate = true;
      bars.instanceCount = Math.min(lines + (opened ? 1 : 0), MAX_LINES);
      const n = bars.instanceCount, rows = Math.max(ROWS, Math.ceil(n / COLS));
      layout.rows.value = rows; layout.height.value = 2.9;
    }
    function code(text, fresh) {              // text typed now, or a whole new file
      if (fresh) { lines = 0; open = ""; opened = false; }
      if (!text) { upload(); return; }
      const parts = (open + text).split("\n");
      const bulk = parts.length > 60;         // opened late: the file fades in as one
      const was = opened;
      open = parts.pop();
      parts.forEach((p, k) => { put(lines, p, 0, k === 0 && was); if (bulk) born[lines] = time.value + (lines % 400) / 400 * 0.8; lines++; });
      put(lines, open, 0, opened && !parts.length); opened = true;
      upload(); writing = Math.min(1, writing + text.length / 260);
      wake(3);
    }
    function file(text) {                     // the file as it is now, already cool
      const all = text.split("\n"), was = lines;
      all.slice(0, MAX_LINES).forEach((p, i) => { put(i, p, 0, true); born[i] = was ? time.value - 9 : time.value + (i % 400) / 400 * 0.8; });
      lines = all.length; open = ""; opened = false; upload(); wake(3);
    }
    function mark(from, marks) {              // an edit: its lines light up green, or red where some went
      marks.forEach((m, k) => { const i = from + k; if (i < MAX_LINES) { kind[i] = m; born[i] = time.value; } });
      upload(); wake(3);
    }

    // --------------------------------------------------- drawing: bloom, film
    let composer = null, bloom = null, film = null, level = effects === "light" ? "light" : "full";
    let W = 1, H = 1, scale = 1, shift = 0;
    function build() {
      if (composer) { composer.renderTarget1.dispose(); composer.renderTarget2.dispose(); composer = null; }
      if (level !== "full" || !T.EffectComposer) { renderer.toneMapping = T.ACESFilmicToneMapping; renderer.outputEncoding = T.sRGBEncoding; return; }
      renderer.toneMapping = T.NoToneMapping; renderer.outputEncoding = T.LinearEncoding;
      const target = renderer.capabilities.isWebGL2 ? new T.WebGLMultisampleRenderTarget(W * scale, H * scale, { type: T.HalfFloatType, format: T.RGBAFormat }) : undefined;
      composer = new T.EffectComposer(renderer, target);
      composer.setPixelRatio(scale); composer.setSize(W, H);
      composer.addPass(new T.RenderPass(scene, camera));
      bloom = new T.UnrealBloomPass(new T.Vector2(W * scale / 2, H * scale / 2), 0.55, 0.6, 0.42);
      const full = bloom.setSize.bind(bloom);
      bloom.setSize = (w, h) => full(Math.round(w / 2), Math.round(h / 2));       // half size: half the work, softer light
      bloom.setSize(W * scale, H * scale);
      composer.addPass(bloom);
      film = new T.ShaderPass({ uniforms: { tDiffuse: { value: null }, time, mid: { value: new T.Vector2(0.5, 0.5) } },
        vertexShader: "varying vec2 w; void main(){ w=uv; gl_Position=vec4(position.xy,0.,1.); }",
        // a lens: colours part towards the edges, light falls off, fine grain, the projector's lines
        fragmentShader: `uniform sampler2D tDiffuse; uniform float time; uniform vec2 mid; varying vec2 w;
          vec3 aces(vec3 x){ return clamp((x*(2.51*x+.03))/(x*(2.43*x+.59)+.14),0.,1.); }
          float h(vec2 p){ return fract(sin(dot(p,vec2(12.9898,78.233))+time)*43758.5453); }
          void main(){ vec2 d=w-mid; float r2=dot(d,d); vec2 s=d*r2*.012;
            vec3 c=vec3(texture2D(tDiffuse,w-s).r,texture2D(tDiffuse,w).g,texture2D(tDiffuse,w+s).b);
            c*=1.-.03*step(.5,fract(gl_FragCoord.y*.25)); c*=1.-r2*.75;
            c=pow(aces(c*1.02),vec3(1./2.2)); c=mix(c,c*c*(3.-2.*c),.55); c+=(h(w*900.)-.5)*.018; gl_FragColor=vec4(c,1.); }` });
      film.renderToScreen = true;
      composer.addPass(film);
    }
    function fit() {
      W = el.clientWidth || 800; H = el.clientHeight || 600;
      scale = Math.min(1.25, devicePixelRatio || 1);
      renderer.setPixelRatio(scale); renderer.setSize(W, H, false);
      camera.aspect = W / H; frame();
      dust.material.uniforms.px.value = scale;
      build(); wake(1);
    }
    function frame() {                        // keep the hologram in the middle of the free space
      camera.setViewOffset(W, H, -shift, 0, W, H);
      camera.updateProjectionMatrix();
    }

    const HOME = { yaw: 0.35, pitch: 0.17, dist: 12.6, y: -0.55 };
    const view = { yaw: HOME.yaw, pitch: HOME.pitch, dist: HOME.dist, look: new T.Vector3(0, HOME.y, 0) }, aim = { yaw: HOME.yaw, pitch: HOME.pitch, dist: HOME.dist, look: new T.Vector3(0, HOME.y, 0) };
    let picked = null, awake = 0, last = 0, busy = false, turn = 0, idle = 0, slow = 0, frames = 0, spent = 0;
    let gap = 1 / 31;                         // seconds between frames; longer while JARVIS needs the machine
    const offset = { value: 0 };
    const clock = () => Date.now() / 1000 + offset.value;
    const wake = s => { awake = Math.max(awake, performance.now() / 1000 + s); };

    function draw(now) {
      requestAnimationFrame(draw);
      const t = now / 1000;
      if (document.hidden || (!busy && t > awake) || t - last < gap) return;
      const dt = Math.min(0.1, t - last || 0.016), began = performance.now();
      last = t; time.value += dt;
      writing = Math.max(0, writing - dt * 0.9);
      heat.value += ((busy ? 0.35 : 0.12) + writing * 0.65 - heat.value) * Math.min(1, dt * 3);
      lamp.intensity = 0.35 + heat.value * 1.1;
      core.rotation.y = view.yaw;
      const pace = REDUCED ? 0 : busy ? 0.05 + writing * 0.22 : 0.012;
      turn += (pace - turn) * Math.min(1, dt * 2);
      drum.rotation.y -= turn * dt * 2.2; housing.rotation.y += turn * dt * 1.4;
      gimbals[0].rotation.y += turn * dt * 3; gimbals[1].rotation.x += turn * dt * 2.1;
      if (!picked && !REDUCED) aim.yaw += (busy ? 0.022 : 0.006) * dt;
      for (const k of ["yaw", "pitch", "dist"]) view[k] += (aim[k] - view[k]) * Math.min(1, dt * 2.6);
      view.look.lerp(aim.look, Math.min(1, dt * 2.6));
      camera.position.set(Math.sin(view.yaw) * Math.cos(view.pitch), Math.sin(view.pitch), Math.cos(view.yaw) * Math.cos(view.pitch)).multiplyScalar(view.dist).add(view.look);
      camera.lookAt(view.look);
      for (const n of nodes.values()) {
        n.age += dt;
        n.group.position.lerp(n.goal, Math.min(1, dt * 4)); n.group.quaternion.copy(camera.quaternion);
        const b = n.step.status === "running", flick = n.age < 0.5 ? (Math.sin(n.age * 70) > -0.2 ? 1 : 0.35) : 1;
        n.group.scale.setScalar(Math.min(1, n.age * 3) * (b ? 1.35 + Math.sin(time.value * 5) * 0.12 : picked === n ? 1.5 : 1) * flick);
        n.rim.rotation.z += b ? dt * 1.6 : 0;
        n.beam.material.uniforms.grow.value = Math.min(1, n.age * 1.8);
        n.beam.material.uniforms.dim.value = picked && picked !== n ? 0.4 : 1;
      }
      for (let i = waves.length - 1; i >= 0; i--) {
        const m = waves[i]; m.userData.t += dt; m.scale.setScalar(2.3 + m.userData.t * 4.5); m.material.opacity = 0.55 * Math.max(0, 1 - m.userData.t / 1.4);
        if (m.userData.t > 1.4) { scene.remove(m); m.geometry.dispose(); waves.splice(i, 1); }
      }
      if (busy && clock() - (arcs.userData.at || 0) > 0.5) drawArcs();
      if (composer) composer.render(); else renderer.render(scene, camera);
      if (hologram.onframe) hologram.onframe();
      // the plainer look by itself when this machine falls behind
      frames++; spent += performance.now() - began;
      slow = gap > 0.04 ? slow : dt > 1 / 18 ? slow + 1 : Math.max(0, slow - 0.5);
      if (effects === "auto" && level === "full" && frames > 40 && slow > 25) { level = "light"; build(); if (onEffects) onEffects(level); }
    }

    // -------------------------------------------------------- looking around
    let drag = null;
    const canvas = renderer.domElement, ray = new T.Raycaster(), at = new T.Vector2();
    const under = e => {
      const r = canvas.getBoundingClientRect(); at.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1);
      ray.setFromCamera(at, camera);
      const hit = ray.intersectObjects(order.map(n => n.pick))[0];
      return hit ? hit.object.userData.id : null;
    };
    canvas.addEventListener("pointerdown", e => { drag = { x: e.clientX, y: e.clientY, moved: false }; canvas.setPointerCapture(e.pointerId); });
    canvas.addEventListener("pointermove", e => {
      wake(1.5);
      if (!drag) { canvas.style.cursor = under(e) != null ? "pointer" : "grab"; return; }
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      aim.yaw -= dx * 0.006; aim.pitch = Math.max(-0.15, Math.min(1.1, aim.pitch + dy * 0.004)); drag.x = e.clientX; drag.y = e.clientY;
    });
    canvas.addEventListener("pointerup", e => { const d = drag; drag = null; if (d && !d.moved && onPick) onPick(under(e)); });
    canvas.addEventListener("wheel", e => { e.preventDefault(); aim.dist = Math.max(5, Math.min(17, aim.dist * (1 + Math.sign(e.deltaY) * 0.08))); wake(2); }, { passive: false });

    const v = new T.Vector3();
    const hologram = {
      step, code, file, mark, clock, wake,
      get level() { return level; },
      get cost() { return frames ? spent / frames : 0; },
      get drawn() { return frames; },
      setEffects(want) { effects = want; level = want === "light" ? "light" : "full"; slow = 0; build(); wake(1); },
      setPace(fps) { gap = fps ? 1 / fps : 1e9; if (fps > 20) wake(0.5); },
      setBusy(on) { busy = !!on; wake(on ? 1 : 4); },
      setClock(server) { offset.value = server - Date.now() / 1000; },
      setShift(px) { shift = px; frame(); wake(1); },
      clear() { for (const n of order) { rig.remove(n.group, n.beam); n.beam.geometry.dispose(); } nodes.clear(); order.length = 0; while (arcs.children.length) arcs.remove(arcs.children[0]); code("", true); picked = null; wake(2); },
      pick(id) {
        picked = id != null ? nodes.get(id) || null : null;
        if (picked) { aim.yaw = Math.atan2(picked.goal.x, picked.goal.z); while (aim.yaw - view.yaw > Math.PI) aim.yaw -= 2 * Math.PI; while (aim.yaw - view.yaw < -Math.PI) aim.yaw += 2 * Math.PI;
          aim.pitch = 0.12; aim.dist = 7.4; aim.look.copy(picked.goal).multiplyScalar(0.45); }
        else { aim.dist = HOME.dist; aim.pitch = HOME.pitch; aim.look.set(0, HOME.y, 0); }
        wake(4);
      },
      /* where a step's node is on screen, and whether it's on the near side */
      where(id) {
        const n = nodes.get(id); if (!n) return null;
        v.copy(n.group.position).applyMatrix4(rig.matrixWorld); const depth = v.distanceTo(camera.position); v.project(camera);
        return { x: (v.x + 1) / 2 * W, y: (1 - v.y) / 2 * H, near: depth < view.dist + 0.4, age: n.age };
      },
      onframe: null,
    };
    new ResizeObserver(fit).observe(el);
    fit(); requestAnimationFrame(draw);
    return hologram;
  }
  window.JarvisHologram = Hologram;
})();
