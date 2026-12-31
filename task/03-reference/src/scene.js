/*
 * 可调臂台灯展示台 —— 场景、联动与读数（自写）
 * 依赖：vendor/three.min.js（three.js 0.149.0）、src/scene-data.js（tools/gen_data.py 生成）
 * 坐标：Y 向上，展台台面为 y = 0，长度单位 cm；两段臂在 x–y 平面内摆动，+x 为前伸方向。
 */
(function () {
  'use strict';

  var DATA = window.LAMP_DATA;
  var C = DATA.constants;
  var DEG = Math.PI / 180;

  var parts = {};
  DATA.parts.forEach(function (p) { parts[p.id] = p; });
  var poseList = DATA.poses;
  var paletteList = DATA.palettes;

  function clamp(v, lo, hi) { return Math.min(hi, Math.max(lo, v)); }
  function findPose(id) {
    for (var i = 0; i < poseList.length; i++) { if (poseList[i].id === id) return poseList[i]; }
    return null;
  }
  function findPalette(id) {
    for (var i = 0; i < paletteList.length; i++) { if (paletteList[i].id === id) return paletteList[i]; }
    return null;
  }

  // ---- 读数：由臂长与关节角算出灯头高度、照射半径、照度估计 ----
  function computeReadings(shoulderDeg, elbowDeg, dimPct) {
    var a1 = shoulderDeg * DEG;                    // 下臂与竖直方向的夹角
    var a2 = (shoulderDeg + elbowDeg) * DEG;       // 上臂与竖直方向的夹角 = 肩角 + 肘角
    var heightCm = parts.column.lengthCm
      + parts.lower_arm.lengthCm * Math.cos(a1)
      + parts.upper_arm.lengthCm * Math.cos(a2);
    var radiusCm = heightCm * Math.tan(C.halfConeDeg * DEG);
    var hM = heightCm / 100;
    var lux = (dimPct / 100) * C.baseIntensityCd / (hM * hM);
    return { heightCm: heightCm, radiusCm: radiusCm, lux: lux };
  }

  var state = {
    shoulderDeg: poseList[0].shoulderDeg,
    elbowDeg: poseList[0].elbowDeg,
    dimPct: poseList[0].dimPct,
    paletteId: paletteList[0].id
  };

  // ---- 渲染器、场景、相机 ----
  var stage = document.getElementById('stage');
  var canvas = document.getElementById('view');
  var renderer = new THREE.WebGLRenderer({ canvas: canvas, antialias: true });
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.physicallyCorrectLights = true;      // 点光源按平方反比衰减，亮度随灯头高度变化
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.0;
  renderer.shadowMap.enabled = true;            // 灯罩挡住点光源：桌面只亮在照射锥内
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.shadowMap.autoUpdate = false;

  var scene = new THREE.Scene();
  scene.background = new THREE.Color(C.backgroundColor);

  var camera = new THREE.PerspectiveCamera(38, 1, 1, 2000);

  // ---- 材质：全部 MeshStandardMaterial；配色改金属件、旋钮、灯罩三处 ----
  var materials = {
    metal: new THREE.MeshStandardMaterial({ color: paletteList[0].metal, metalness: 0.2, roughness: 0.45 }),
    accent: new THREE.MeshStandardMaterial({ color: paletteList[0].accent, metalness: 0.25, roughness: 0.5 }),
    shade: new THREE.MeshStandardMaterial({
      color: paletteList[0].shade, metalness: 0.05, roughness: 0.8,
      emissive: new THREE.Color(C.emissiveColor), emissiveIntensity: 0, side: THREE.DoubleSide
    }),
    stand: new THREE.MeshStandardMaterial({ color: C.standColor, metalness: 0.05, roughness: 0.85 })
  };

  // ---- 八个部件：每个部件一个网格 ----
  var meshes = {};
  function register(id, mesh) {
    mesh.userData.partId = id;
    mesh.userData.partName = parts[id].name;
    mesh.userData.geometryType = mesh.geometry.type;
    mesh.userData.materialKey = parts[id].material;
    meshes[id] = mesh;
    return mesh;
  }

  var lamp = new THREE.Group();
  scene.add(lamp);

  // 展台：带倒角的圆台，台面在 y = 0
  var standR = parts.stand.radiusCm;
  var standH = parts.stand.lengthCm;
  var standProfile = [
    new THREE.Vector2(0, -standH),
    new THREE.Vector2(standR - 1.5, -standH),
    new THREE.Vector2(standR, -standH + 1.5),
    new THREE.Vector2(standR, -1.2),
    new THREE.Vector2(standR - 1.2, 0),
    new THREE.Vector2(0, 0)
  ];
  register('stand', new THREE.Mesh(new THREE.LatheGeometry(standProfile, 96), materials.stand));
  scene.add(meshes.stand);

  // 底座、立柱
  register('base', new THREE.Mesh(
    new THREE.CylinderGeometry(parts.base.radiusCm, parts.base.radiusCm, parts.base.lengthCm, 64), materials.metal));
  meshes.base.position.set(0, parts.base.lengthCm / 2, 0);
  lamp.add(meshes.base);

  register('column', new THREE.Mesh(
    new THREE.CylinderGeometry(parts.column.radiusCm, parts.column.radiusCm, parts.column.lengthCm, 32), materials.metal));
  meshes.column.position.set(0, parts.column.lengthCm / 2, 0);
  lamp.add(meshes.column);

  // 肩关节 → 下臂 → 肘关节 → 上臂 → 灯头关节
  var shoulderPivot = new THREE.Group();
  shoulderPivot.position.set(0, parts.column.lengthCm, 0);
  lamp.add(shoulderPivot);

  register('lower_arm', new THREE.Mesh(
    new THREE.BoxGeometry(parts.lower_arm.widthCm, parts.lower_arm.lengthCm, parts.lower_arm.heightCm), materials.metal));
  meshes.lower_arm.position.set(0, parts.lower_arm.lengthCm / 2, 0);
  shoulderPivot.add(meshes.lower_arm);

  var elbowPivot = new THREE.Group();
  elbowPivot.position.set(0, parts.lower_arm.lengthCm, 0);
  shoulderPivot.add(elbowPivot);

  register('upper_arm', new THREE.Mesh(
    new THREE.BoxGeometry(parts.upper_arm.widthCm, parts.upper_arm.lengthCm, parts.upper_arm.heightCm), materials.metal));
  meshes.upper_arm.position.set(0, parts.upper_arm.lengthCm / 2, 0);
  elbowPivot.add(meshes.upper_arm);

  // 灯头：前伸的悬臂灯头座 + 吊在前端下方的灯罩；灯头关节处装点光源
  var headPivot = new THREE.Group();
  headPivot.position.set(0, parts.upper_arm.lengthCm, 0);
  elbowPivot.add(headPivot);

  var neck = C.headNeckCm;
  var lift = C.headLiftCm;                      // 灯头座底面高出关节的量，点光源在关节高度
  register('head', new THREE.Mesh(
    new THREE.BoxGeometry(parts.head.lengthCm, parts.head.heightCm, parts.head.widthCm), materials.metal));
  meshes.head.position.set(neck + parts.head.widthCm / 2 - parts.head.lengthCm / 2, lift + parts.head.heightCm / 2, 0);
  headPivot.add(meshes.head);

  var shadeDepth = parts.shade.lengthCm;
  var shadeTop = parts.shade.widthCm;
  var shadeRim = parts.shade.radiusCm;
  var shadeProfile = [
    new THREE.Vector2(shadeRim, -shadeDepth),
    new THREE.Vector2(shadeTop, lift)
  ];
  register('shade', new THREE.Mesh(new THREE.LatheGeometry(shadeProfile, 64), materials.shade));
  meshes.shade.position.set(neck, 0, 0);
  headPivot.add(meshes.shade);

  // 关节旋钮：肩、肘两处同一个网格的两个实例
  register('knob', new THREE.InstancedMesh(
    new THREE.TorusGeometry(parts.knob.radiusCm, parts.knob.widthCm, 16, 48), materials.accent, 2));
  meshes.knob.frustumCulled = false;
  scene.add(meshes.knob);
  var knobMatrix = new THREE.Matrix4();
  var shoulderWorld = new THREE.Vector3();
  var elbowWorld = new THREE.Vector3();

  // ---- 灯光：半球光 + 两盏平行光 + 灯头内一盏点光源 ----
  var hemiLight = new THREE.HemisphereLight(0xf0f1f4, 0x2a2f3a, 0.5);
  scene.add(hemiLight);
  var keyLight = new THREE.DirectionalLight(0xfff4e6, 1.4);
  keyLight.position.set(70, 130, 90);
  scene.add(keyLight);
  var fillLight = new THREE.DirectionalLight(0xbcd0ff, 0.25);
  fillLight.position.set(-90, 60, -70);
  scene.add(fillLight);
  var bulb = new THREE.PointLight(0xffd9a0, 0, 0, 2);
  bulb.position.set(neck, 0, 0);
  bulb.castShadow = true;
  bulb.shadow.mapSize.set(1024, 1024);
  bulb.shadow.camera.near = 0.3;
  bulb.shadow.camera.far = 400;
  bulb.shadow.bias = -0.0002;
  headPivot.add(bulb);

  meshes.head.castShadow = true;
  meshes.shade.castShadow = true;
  Object.keys(meshes).forEach(function (id) { meshes[id].receiveShadow = true; });

  // ---- 自写轨道相机：拖拽旋转、滚轮缩放，带限位 ----
  var orbit = {
    target: new THREE.Vector3(16, 34, 0),
    azimuth: 35 * DEG,
    polar: 70 * DEG,
    distance: 200,
    minPolar: 14 * DEG,
    maxPolar: 86 * DEG,
    minDistance: 90,
    maxDistance: 320
  };

  function updateCamera() {
    var sp = Math.sin(orbit.polar);
    camera.position.set(
      orbit.target.x + orbit.distance * sp * Math.sin(orbit.azimuth),
      orbit.target.y + orbit.distance * Math.cos(orbit.polar),
      orbit.target.z + orbit.distance * sp * Math.cos(orbit.azimuth));
    camera.lookAt(orbit.target);
  }

  var needsRender = true;
  function requestRender() { needsRender = true; }

  function renderNow() {
    updateCamera();
    renderer.render(scene, camera);
    needsRender = false;
  }

  function frame() {
    if (needsRender) { renderNow(); }
    window.requestAnimationFrame(frame);
  }

  function resize() {
    var w = stage.clientWidth;
    var h = stage.clientHeight;
    if (w < 2 || h < 2) { return; }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    requestRender();
  }

  var drag = null;
  canvas.addEventListener('pointerdown', function (e) {
    drag = { x: e.clientX, y: e.clientY, id: e.pointerId };
    canvas.classList.add('dragging');
    if (canvas.setPointerCapture) { canvas.setPointerCapture(e.pointerId); }
  });
  canvas.addEventListener('pointermove', function (e) {
    if (!drag || e.pointerId !== drag.id) { return; }
    var dx = e.clientX - drag.x;
    var dy = e.clientY - drag.y;
    drag.x = e.clientX;
    drag.y = e.clientY;
    orbit.azimuth -= dx * 0.008;
    orbit.polar = clamp(orbit.polar - dy * 0.006, orbit.minPolar, orbit.maxPolar);
    requestRender();
  });
  function endDrag(e) {
    if (!drag || e.pointerId !== drag.id) { return; }
    drag = null;
    canvas.classList.remove('dragging');
  }
  canvas.addEventListener('pointerup', endDrag);
  canvas.addEventListener('pointercancel', endDrag);
  canvas.addEventListener('wheel', function (e) {
    e.preventDefault();
    var delta = e.deltaMode === 1 ? e.deltaY * 32 : e.deltaY;
    orbit.distance = clamp(orbit.distance * Math.exp(delta * 0.0012), orbit.minDistance, orbit.maxDistance);
    requestRender();
  }, { passive: false });

  // ---- 面板控件 ----
  var el = {
    poses: document.getElementById('poses'),
    palettes: document.getElementById('palettes'),
    shoulder: document.getElementById('shoulder'),
    elbow: document.getElementById('elbow'),
    dim: document.getElementById('dim'),
    readShoulder: document.getElementById('read-shoulder'),
    readElbow: document.getElementById('read-elbow'),
    readDim: document.getElementById('read-dim'),
    readHeight: document.getElementById('read-height'),
    readRadius: document.getElementById('read-radius'),
    readLux: document.getElementById('read-lux'),
    statusPose: document.getElementById('status-pose'),
    statusPalette: document.getElementById('status-palette'),
    note: document.getElementById('formula-note')
  };

  el.shoulder.min = C.shoulderMinDeg; el.shoulder.max = C.shoulderMaxDeg;
  el.elbow.min = C.elbowMinDeg; el.elbow.max = C.elbowMaxDeg;
  el.dim.min = C.dimMinPct; el.dim.max = C.dimMaxPct;
  el.note.textContent = 'H = 立柱高 + 两段臂竖直投影；R = H·tan ' + C.halfConeDeg + '°；E = 调光 × '
    + C.baseIntensityCd + ' cd ÷ H²';

  poseList.forEach(function (pose) {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'pose-btn';
    btn.textContent = pose.name;
    btn.title = pose.note;
    btn.setAttribute('data-pose-id', pose.id);
    btn.setAttribute('aria-pressed', 'false');
    btn.addEventListener('click', function () { applyPose(pose.id); });
    el.poses.appendChild(btn);
  });

  paletteList.forEach(function (palette) {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'palette-btn';
    btn.setAttribute('data-palette-id', palette.id);
    btn.setAttribute('aria-pressed', 'false');
    var swatches = document.createElement('span');
    swatches.className = 'swatches';
    [palette.metal, palette.accent, palette.shade].forEach(function (hex) {
      var dot = document.createElement('i');
      dot.style.background = hex;
      swatches.appendChild(dot);
    });
    var name = document.createElement('span');
    name.textContent = palette.name;
    btn.appendChild(swatches);
    btn.appendChild(name);
    btn.addEventListener('click', function () { setPalette(palette.id); });
    el.palettes.appendChild(btn);
  });

  function currentPose() {
    for (var i = 0; i < poseList.length; i++) {
      var p = poseList[i];
      if (p.shoulderDeg === state.shoulderDeg && p.elbowDeg === state.elbowDeg && p.dimPct === state.dimPct) { return p; }
    }
    return null;
  }

  // ---- 状态 → 场景与面板 ----
  function syncAll() {
    var a1 = state.shoulderDeg * DEG;
    var a2 = (state.shoulderDeg + state.elbowDeg) * DEG;
    shoulderPivot.rotation.z = -a1;
    elbowPivot.rotation.z = -state.elbowDeg * DEG;
    headPivot.rotation.z = a2;                       // 灯头自平衡：始终水平前伸
    lamp.updateMatrixWorld(true);
    shoulderWorld.setFromMatrixPosition(shoulderPivot.matrixWorld);
    elbowWorld.setFromMatrixPosition(elbowPivot.matrixWorld);
    meshes.knob.setMatrixAt(0, knobMatrix.makeTranslation(shoulderWorld.x, shoulderWorld.y, shoulderWorld.z));
    meshes.knob.setMatrixAt(1, knobMatrix.makeTranslation(elbowWorld.x, elbowWorld.y, elbowWorld.z));
    meshes.knob.instanceMatrix.needsUpdate = true;

    var dim = state.dimPct / 100;
    bulb.intensity = dim * C.pointLightIntensity;
    materials.shade.emissiveIntensity = dim * C.shadeEmissiveMax;
    renderer.shadowMap.needsUpdate = true;

    var r = computeReadings(state.shoulderDeg, state.elbowDeg, state.dimPct);
    el.shoulder.value = state.shoulderDeg;
    el.elbow.value = state.elbowDeg;
    el.dim.value = state.dimPct;
    el.readShoulder.textContent = state.shoulderDeg + '°';
    el.readElbow.textContent = state.elbowDeg + '°';
    el.readDim.textContent = state.dimPct + '%';
    el.readHeight.textContent = r.heightCm.toFixed(1) + ' cm';
    el.readRadius.textContent = r.radiusCm.toFixed(1) + ' cm';
    el.readLux.textContent = r.lux.toFixed(1) + ' lx';

    var pose = currentPose();
    var palette = findPalette(state.paletteId);
    el.statusPose.textContent = pose ? pose.name : '自定义';
    el.statusPalette.textContent = palette ? palette.name : '–';
    var i;
    for (i = 0; i < el.poses.children.length; i++) {
      var pbtn = el.poses.children[i];
      pbtn.setAttribute('aria-pressed', pose && pbtn.getAttribute('data-pose-id') === pose.id ? 'true' : 'false');
    }
    for (i = 0; i < el.palettes.children.length; i++) {
      var cbtn = el.palettes.children[i];
      cbtn.setAttribute('aria-pressed', cbtn.getAttribute('data-palette-id') === state.paletteId ? 'true' : 'false');
    }
    requestRender();
  }

  // ---- 写状态：关节角夹在 0–90° 与 0–180°，调光夹在 0–100% ----
  function setJoint(name, deg) {
    var value = Number(deg);
    if (!isFinite(value)) { value = 0; }
    if (name === 'shoulder') {
      state.shoulderDeg = Math.round(clamp(value, C.shoulderMinDeg, C.shoulderMaxDeg));
    } else if (name === 'elbow') {
      state.elbowDeg = Math.round(clamp(value, C.elbowMinDeg, C.elbowMaxDeg));
    } else {
      return null;
    }
    syncAll();
    return name === 'shoulder' ? state.shoulderDeg : state.elbowDeg;
  }

  function setDim(pct) {
    var value = Number(pct);
    if (!isFinite(value)) { value = 0; }
    state.dimPct = Math.round(clamp(value, C.dimMinPct, C.dimMaxPct));
    syncAll();
    return state.dimPct;
  }

  function applyPose(id) {
    var pose = findPose(id);
    if (!pose) { return false; }
    state.shoulderDeg = pose.shoulderDeg;
    state.elbowDeg = pose.elbowDeg;
    state.dimPct = pose.dimPct;
    syncAll();
    return true;
  }

  function setPalette(id) {
    var palette = findPalette(id);
    if (!palette) { return false; }
    state.paletteId = palette.id;
    materials.metal.color.set(palette.metal);
    materials.accent.color.set(palette.accent);
    materials.shade.color.set(palette.shade);
    syncAll();
    return true;
  }

  el.shoulder.addEventListener('input', function () { setJoint('shoulder', el.shoulder.value); });
  el.elbow.addEventListener('input', function () { setJoint('elbow', el.elbow.value); });
  el.dim.addEventListener('input', function () { setDim(el.dim.value); });

  // ---- 供判定脚本使用的接口 ----
  function hex(color) { return '#' + color.getHexString(); }

  function readRegion(cx, cy, half) {
    renderNow();
    var gl = renderer.getContext();
    var bw = gl.drawingBufferWidth;
    var bh = gl.drawingBufferHeight;
    var sx = bw / canvas.clientWidth;
    var sy = bh / canvas.clientHeight;
    var x0 = clamp(Math.round((cx - half) * sx), 0, bw - 1);
    var x1 = clamp(Math.round((cx + half) * sx), x0 + 1, bw);
    var y0 = clamp(Math.round(bh - (cy + half) * sy), 0, bh - 1);
    var y1 = clamp(Math.round(bh - (cy - half) * sy), y0 + 1, bh);
    var w = x1 - x0;
    var h = y1 - y0;
    var buf = new Uint8Array(w * h * 4);
    gl.readPixels(x0, y0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
    return { buf: buf, count: w * h };
  }

  window.lampApp = {
    version: '1.0.0',
    data: DATA,
    scene: scene,
    camera: camera,
    renderer: renderer,
    orbit: orbit,
    meshes: meshes,
    materials: materials,
    state: state,
    computeReadings: computeReadings,
    setJoint: setJoint,
    setDim: setDim,
    applyPose: applyPose,
    setPalette: setPalette,
    renderNow: renderNow,
    getState: function () {
      var pose = currentPose();
      var palette = findPalette(state.paletteId);
      return {
        shoulderDeg: state.shoulderDeg,
        elbowDeg: state.elbowDeg,
        dimPct: state.dimPct,
        paletteId: state.paletteId,
        poseId: pose ? pose.id : null,
        poseName: pose ? pose.name : '自定义',
        paletteName: palette ? palette.name : null,
        readings: computeReadings(state.shoulderDeg, state.elbowDeg, state.dimPct)
      };
    },
    getMeshStats: function () {
      var list = [];
      scene.traverse(function (o) {
        if (o.isMesh) {
          list.push({
            partId: o.userData.partId,
            geometry: o.geometry.type,
            material: o.material.type,
            instances: o.isInstancedMesh ? o.count : 1
          });
        }
      });
      return list;
    },
    getLightStats: function () {
      var kinds = { hemisphere: 0, directional: 0, point: 0, other: 0 };
      var bulbWorld = new THREE.Vector3();
      scene.traverse(function (o) {
        if (o.isHemisphereLight) { kinds.hemisphere += 1; }
        else if (o.isDirectionalLight) { kinds.directional += 1; }
        else if (o.isPointLight) { kinds.point += 1; }
        else if (o.isLight) { kinds.other += 1; }
      });
      bulb.getWorldPosition(bulbWorld);
      return {
        kinds: kinds,
        bulbIntensity: bulb.intensity,
        bulbHeightCm: bulbWorld.y,
        shadeEmissiveIntensity: materials.shade.emissiveIntensity
      };
    },
    getMaterialColors: function () {
      return { metal: hex(materials.metal.color), accent: hex(materials.accent.color), shade: hex(materials.shade.color) };
    },
    getCameraState: function () {
      return { azimuthDeg: orbit.azimuth / DEG, polarDeg: orbit.polar / DEG, distance: orbit.distance };
    },
    projectToCanvas: function (x, y, z) {
      var v = new THREE.Vector3(x, y, z).project(camera);
      var rect = canvas.getBoundingClientRect();
      return {
        x: rect.left + (v.x * 0.5 + 0.5) * rect.width,
        y: rect.top + (-v.y * 0.5 + 0.5) * rect.height,
        ndcX: v.x, ndcY: v.y
      };
    },
    readLuma: function (cx, cy, half) {
      var region = readRegion(cx, cy, half);
      var sum = 0;
      for (var i = 0; i < region.buf.length; i += 4) {
        sum += 0.2126 * region.buf[i] + 0.7152 * region.buf[i + 1] + 0.0722 * region.buf[i + 2];
      }
      return sum / region.count;
    },
    readMeanColor: function (cx, cy, halfW, halfH) {
      renderNow();
      var gl = renderer.getContext();
      var bw = gl.drawingBufferWidth;
      var bh = gl.drawingBufferHeight;
      var x0 = 0, x1 = bw, y0 = 0, y1 = bh;
      if (typeof cx === 'number') {
        var sx = bw / canvas.clientWidth;
        var sy = bh / canvas.clientHeight;
        x0 = clamp(Math.round((cx - halfW) * sx), 0, bw - 1);
        x1 = clamp(Math.round((cx + halfW) * sx), x0 + 1, bw);
        y0 = clamp(Math.round(bh - (cy + halfH) * sy), 0, bh - 1);
        y1 = clamp(Math.round(bh - (cy - halfH) * sy), y0 + 1, bh);
      }
      var w = x1 - x0;
      var h = y1 - y0;
      var buf = new Uint8Array(w * h * 4);
      gl.readPixels(x0, y0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, buf);
      var r = 0, g = 0, b = 0, n = 0;
      for (var i = 0; i < buf.length; i += 16) {
        r += buf[i]; g += buf[i + 1]; b += buf[i + 2]; n += 1;
      }
      return { r: r / n, g: g / n, b: b / n };
    }
  };

  window.addEventListener('resize', resize);
  resize();
  syncAll();
  window.requestAnimationFrame(frame);
})();
