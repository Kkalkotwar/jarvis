/* A build round JARVIS's brain (skills/monitor.py): a drum of light where every bar is
   one real line of the file being written, at its real indent and length; every step a
   node on a rising spiral, joined to the core by a beam; round the foot, a ring with one
   arc per step, as long as the step took.

   Motion shows something: the drum turns with the speed of the writing, a new line is
   white before it cools, a finished step sends a ring outwards.

   It lives in the brain's own scene (brain.js draws it): one picture, one drawing. */
(function () {
  "use strict";
  const own = () => parseInt(getComputedStyle(document.body).getPropertyValue("--cyan").split(",").map(x => (+x).toString(16).padStart(2, "0")).join(""), 16);      // the theme's
  const COLORS = { running: 0xffffff, get done() { return own(); }, failed: 0xff4d63, stopped: 0xffb020, waiting: 0xffb020 };
  const CYAN = own(), ROWS = 46, COLS = 40, MAX_LINES = 12000, SCALE = .76;
  const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;

  window.JarvisHologram = function (brain, { onPick } = {}) {
    const T = window.THREE, rig = new T.Group(), time = { value: 0 };
    rig.scale.setScalar(SCALE); rig.visible = false; brain.extras.add(rig);
    const light = (color, opacity) => new T.MeshBasicMaterial({ color, transparent: true, opacity, blending: T.AdditiveBlending, depthWrite: false, depthTest: false, side: T.DoubleSide });
    const glow = (vertexShader, fragmentShader, uniforms = {}, more = {}) => new T.ShaderMaterial(Object.assign({ uniforms: Object.assign({ time }, uniforms), transparent: true, depthWrite: false, depthTest: false, side: T.DoubleSide, blending: T.AdditiveBlending, vertexShader, fragmentShader }, more));

    // ------------------------------------------- the drum: one bar, one line
    const bars = new T.InstancedBufferGeometry(), quad = new T.PlaneGeometry(1, 1);
    bars.index = quad.index; bars.setAttribute("position", quad.attributes.position); bars.setAttribute("uv", quad.attributes.uv);
    const slot = new Float32Array(MAX_LINES), shape = new Float32Array(MAX_LINES * 2), born = new Float32Array(MAX_LINES), kind = new Float32Array(MAX_LINES);
    for (let i = 0; i < MAX_LINES; i++) slot[i] = i;
    const attr = (name, data, n) => { const a = new T.InstancedBufferAttribute(data, n); a.setUsage(T.DynamicDrawUsage); bars.setAttribute(name, a); return a; };
    attr("slot", slot, 1);
    const aShape = attr("shape", shape, 2), aBorn = attr("born", born, 1), aKind = attr("kind", kind, 1);
    bars.instanceCount = 0;
    const layout = { rows: { value: ROWS }, cols: { value: COLS }, height: { value: 2.9 }, radius: { value: 2.05 } };
    const drum = new T.Mesh(bars, glow(`attribute float slot,born,kind; attribute vec2 shape; uniform float time,rows,cols,height,radius;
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
          c=(base*(kind>.5?.9:.36)*mix(.12,1.,depth)+vec3(1.)*fresh)*pop*flick; w=uv; gl_Position=projectionMatrix*m; }`,
      `varying vec3 c; varying vec2 w; varying float len;
        void main(){ float e=smoothstep(0.,.25,w.y)*smoothstep(1.,.75,w.y); float x=.02/max(len,.05);
          e*=smoothstep(0.,x,w.x)*smoothstep(1.,1.-x,w.x); gl_FragColor=vec4(c*e,1.); }`, layout));
    drum.frustumCulled = false; rig.add(drum);
    // the glass the drum is written on, seen by its rims
    rig.add(new T.Mesh(new T.CylinderGeometry(2.02, 2.02, 3.1, 96, 1, true), glow(
      "varying vec3 n,v; varying vec2 w; void main(){ w=uv; n=normalize(normalMatrix*normal); vec4 m=modelViewMatrix*vec4(position,1.); v=normalize(-m.xyz); gl_Position=projectionMatrix*m; }",
      "uniform float time; varying vec3 n,v; varying vec2 w; void main(){ float f=pow(clamp(1.-abs(dot(n,v)),0.,1.),3.5); float rim=smoothstep(.02,.0,min(w.y,1.-w.y)); float scan=smoothstep(.03,.0,abs(fract(time*.11)-w.y)); gl_FragColor=vec4(vec3(.06,.42,.62)*(f*.18+rim*.5+scan*.07),1.); }")));

    // ------------------------------------------------------ the foot: steps' time
    const foot = new T.Group(), ticks = []; foot.position.y = -1.95; rig.add(foot);
    for (let i = 0; i < 180; i++) { const a = i / 180 * Math.PI * 2, r = i % 15 ? (i % 5 ? 2.62 : 2.58) : 2.5; ticks.push(Math.cos(a) * r, 0, Math.sin(a) * r, Math.cos(a) * 2.68, 0, Math.sin(a) * 2.68); }
    const tickGeo = new T.BufferGeometry(); tickGeo.setAttribute("position", new T.Float32BufferAttribute(ticks, 3));
    foot.add(new T.LineSegments(tickGeo, new T.LineBasicMaterial({ color: 0x2a9fc4, transparent: true, opacity: .4, blending: T.AdditiveBlending, depthWrite: false, depthTest: false })));
    const arcs = new T.Group(); foot.add(arcs);

    // -------------------------------------------------------------- the steps
    const nodes = new Map(), order = [], waves = [];
    const hexGeo = new T.CylinderGeometry(0.085, 0.085, 0.035, 6), rimGeo = new T.TorusGeometry(0.125, 0.006, 6, 6), pickGeo = new T.SphereGeometry(0.24, 8, 6), pickMat = new T.MeshBasicMaterial({ visible: false });
    function place() {                        // a rising spiral, tighter with more steps
      const n = Math.max(order.length, 8);
      order.forEach((node, i) => { const k = i / (n - 1), a = -0.9 + k * Math.PI * 2 * Math.min(2.2, 0.75 + n / 30), r = 2.95 + 0.25 * Math.sin(i * 1.9); node.goal.set(Math.sin(a) * r, -1.45 + k * 3.1, Math.cos(a) * r); });
    }
    function beamTo(node) {
      const to = node.goal, mid = to.clone().multiplyScalar(0.55); mid.y += 0.55;
      const start = to.clone().setY(to.y * 0.2).normalize().multiplyScalar(.45), geo = new T.TubeGeometry(new T.QuadraticBezierCurve3(start, mid, to), 28, 0.0065, 5);
      if (node.beam) { node.beam.geometry.dispose(); node.beam.geometry = geo; return; }
      node.beam = new T.Mesh(geo, glow("varying float x; void main(){ x=uv.x; gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.); }",
        "uniform float time,busy,grow,dim; uniform vec3 col; varying float x; void main(){ if(x>grow) discard; float p=smoothstep(.12,0.,abs(fract(x-time*.55)-.5))*busy; gl_FragColor=vec4(col*(.16*dim+p*1.5+busy*.25)*(.35+.65*x),1.); }",
        { col: { value: new T.Color(CYAN) }, busy: { value: 0 }, grow: { value: 0 }, dim: { value: 1 } }));
      rig.add(node.beam);
    }
    function paint(node) {
      const busy = node.step.status === "running", c = new T.Color(COLORS[node.step.status] || CYAN);
      node.hex.material.color.copy(c); node.rim.material.color.copy(c);
      node.beam.material.uniforms.col.value.copy(busy ? new T.Color(0x9beaff) : c); node.beam.material.uniforms.busy.value = busy ? 1 : 0;
    }
    function step(s) {
      let node = nodes.get(s.id);
      if (!node) {
        const group = new T.Group(), hex = new T.Mesh(hexGeo, light(CYAN, .85)), rim = new T.Mesh(rimGeo, light(CYAN, 0.9)), hit = new T.Mesh(pickGeo, pickMat);
        hex.rotation.x = Math.PI / 2; hit.userData.id = s.id; group.add(hex, rim, hit); rig.add(group);
        node = { step: s, group, hex, rim, pick: hit, goal: new T.Vector3(), age: 0, beam: null };
        nodes.set(s.id, node); order.push(node); place(); order.forEach(beamTo); group.position.copy(node.goal).multiplyScalar(0.35);
      }
      const ended = node.step.status === "running" && s.status !== "running";
      node.step = s; paint(node); drawArcs();
      if (ended || (s.status !== "running" && !node.told)) wave(COLORS[s.status]);
      node.told = s.status !== "running"; brain.wake();
    }
    function wave(color) {
      if (REDUCED || waves.length > 4) return;
      const m = new T.Mesh(new T.RingGeometry(0.985, 1, 128), light(color, 0.6)); m.rotation.x = -Math.PI / 2; m.position.y = -1.93; m.userData.t = 0; rig.add(m); waves.push(m);
    }
    function drawArcs() {
      const now = clock(), total = order.reduce((t, n) => t + Math.max(0.4, (n.step.ended || now) - n.step.started), 0);
      if (!total) return;
      let at = -Math.PI / 2;
      order.forEach((n, i) => {
        const span = Math.max(0.4, (n.step.ended || now) - n.step.started) / total * Math.PI * 2 * 0.985, len = Math.max(0.006, span - 0.012), geo = new T.RingGeometry(2.78, 2.92, Math.max(2, Math.ceil(len * 40)), 1, at, len);
        let mesh = arcs.children[i];
        if (!mesh) { mesh = new T.Mesh(geo, light(CYAN, 0.5)); mesh.rotation.x = -Math.PI / 2; arcs.add(mesh); } else { mesh.geometry.dispose(); mesh.geometry = geo; }
        const busy = n.step.status === "running"; mesh.material.color.setHex(busy ? 0xcff6ff : COLORS[n.step.status] || CYAN); mesh.material.opacity = busy ? 0.55 : 0.3; at += span;
      });
      arcs.userData.at = now;
    }

    // --------------------------------------------------------------- the code
    let lines = 0, open = "", opened = false, writing = 0;
    const measure = text => { const t = text.replace(/\t/g, "  "), indent = t.length - t.trimStart().length; return [Math.min(indent, 40) / 100, Math.min(t.trim().length, 100 - Math.min(indent, 40)) / 100]; };
    function put(i, text, mark, still) { if (i >= MAX_LINES) return; const [a, b] = measure(text); shape[i * 2] = a; shape[i * 2 + 1] = b; if (!still) born[i] = time.value; kind[i] = mark || 0; }
    function upload() {
      aShape.needsUpdate = aBorn.needsUpdate = aKind.needsUpdate = true; bars.instanceCount = Math.min(lines + (opened ? 1 : 0), MAX_LINES);
      layout.rows.value = Math.max(ROWS, Math.ceil(bars.instanceCount / COLS)); brain.wake();
    }
    function code(text, fresh) {              // text typed now, or a whole new file
      if (fresh) { lines = 0; open = ""; opened = false; }
      if (!text) { upload(); return; }
      const parts = (open + text).split("\n"), bulk = parts.length > 60, was = opened;      // opened late: the file fades in as one
      open = parts.pop();
      parts.forEach((p, k) => { put(lines, p, 0, k === 0 && was); if (bulk) born[lines] = time.value + (lines % 400) / 400 * 0.8; lines++; });
      put(lines, open, 0, opened && !parts.length); opened = true; upload(); writing = Math.min(1, writing + text.length / 260);
    }
    function file(text) {                     // the file as it is now, already cool
      const all = text.split("\n"), was = lines;
      all.slice(0, MAX_LINES).forEach((p, i) => { put(i, p, 0, true); born[i] = was ? time.value - 9 : time.value + (i % 400) / 400 * 0.8; });
      lines = all.length; open = ""; opened = false; upload();
    }
    function mark(from, marks) {              // an edit: its lines light up green, or red where some went
      marks.forEach((m, k) => { const i = from + k; if (i < MAX_LINES) { kind[i] = m; born[i] = time.value; } }); upload();
    }

    // ------------------------------------------------------------ every picture
    let picked = null, busy = false, turn = 0, offset = 0; const clock = () => Date.now() / 1000 + offset, facing = new T.Quaternion();
    brain.onframe = dt => {
      if (!rig.visible) return;
      time.value += dt; writing = Math.max(0, writing - dt * 0.9); turn += ((REDUCED ? 0 : busy ? 0.05 + writing * 0.22 : 0.012) - turn) * Math.min(1, dt * 2); drum.rotation.y -= turn * dt * 2.2;
      rig.getWorldQuaternion(facing).invert().multiply(brain.cam.quaternion);
      for (const n of nodes.values()) {
        n.age += dt; n.group.position.lerp(n.goal, Math.min(1, dt * 4)); n.group.quaternion.copy(facing);
        const b = n.step.status === "running", flick = n.age < 0.5 ? (Math.sin(n.age * 70) > -0.2 ? 1 : 0.35) : 1;
        n.group.scale.setScalar(Math.min(1, n.age * 3) * (b ? 1.35 + Math.sin(time.value * 5) * 0.12 : picked === n ? 1.5 : 1) * flick); n.rim.rotation.z += b ? dt * 1.6 : 0;
        n.beam.material.uniforms.grow.value = Math.min(1, n.age * 1.8); n.beam.material.uniforms.dim.value = picked && picked !== n ? 0.4 : 1;
      }
      for (let i = waves.length - 1; i >= 0; i--) {
        const m = waves[i]; m.userData.t += dt; m.scale.setScalar(2.3 + m.userData.t * 4.5); m.material.opacity = 0.55 * Math.max(0, 1 - m.userData.t / 1.4);
        if (m.userData.t > 1.4) { rig.remove(m); m.geometry.dispose(); waves.splice(i, 1); }
      }
      if (busy && clock() - (arcs.userData.at || 0) > 0.5) drawArcs();
    };
    const ray = new T.Raycaster(), at = new T.Vector2();
    const under = e => {
      if (!rig.visible) return null;
      const r = brain.canvas.getBoundingClientRect(); at.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1); ray.setFromCamera(at, brain.cam);
      const hit = ray.intersectObjects(order.map(n => n.pick))[0]; return hit ? hit.object.userData.id : null;
    };
    brain.hover = e => under(e) != null; brain.click = e => { if (rig.visible && onPick) onPick(under(e)); };

    return {
      step, code, file, mark,
      /* only a build has a drum; JARVIS's own work is in the brain itself */
      show(on) { if (rig.visible !== !!on) { rig.visible = !!on; brain.around(on ? [5.1, 3.7] : null); if (!on) brain.face(null); } },
      setBusy(on) { busy = !!on; brain.wake(); },
      setClock(server) { offset = server - Date.now() / 1000; },
      clear() { for (const n of order) { rig.remove(n.group, n.beam); n.beam.geometry.dispose(); } nodes.clear(); order.length = 0; while (arcs.children.length) arcs.remove(arcs.children[0]); code("", true); picked = null; },
      pick(id) { picked = id != null ? nodes.get(id) || null : null; brain.face(picked ? Math.atan2(.88, .43) - Math.atan2(picked.goal.x, picked.goal.z) : null); },
    };
  };
})();
