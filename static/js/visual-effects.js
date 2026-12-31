(() => {
  const visual = document.querySelector(".hero-visual");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  if (!visual || reducedMotion.matches || !window.WebGLRenderingContext) return;

  const canvas = document.createElement("canvas");
  canvas.className = "hero-atmosphere";
  canvas.setAttribute("aria-hidden", "true");
  visual.prepend(canvas);

  const gl = canvas.getContext("webgl", {
    alpha: true,
    antialias: false,
    powerPreference: "low-power"
  });
  if (!gl) {
    canvas.remove();
    return;
  }

  const vertexSource = `
    attribute vec2 a_center;
    attribute float a_size;
    attribute float a_seed;
    uniform float u_time;
    uniform float u_pixel_ratio;
    varying float v_alpha;
    varying vec3 v_color;

    void main() {
      float phase = u_time * 0.2 + a_seed * 6.28318;
      vec2 center = a_center + vec2(sin(phase) * 0.012, cos(phase * 0.7) * 0.018);
      gl_Position = vec4(center, 0.0, 1.0);
      gl_PointSize = a_size * u_pixel_ratio * (0.9 + 0.1 * sin(phase));
      v_alpha = 0.14 + 0.18 * (0.5 + 0.5 * sin(phase * 1.6));
      v_color = mix(vec3(0.0, 0.79, 0.65), vec3(0.55, 0.5, 1.0), a_seed);
    }
  `;
  const fragmentSource = `
    precision mediump float;
    varying float v_alpha;
    varying vec3 v_color;

    void main() {
      vec2 point = gl_PointCoord * 2.0 - 1.0;
      float radius = dot(point, point);
      if (radius > 1.0) discard;
      vec3 normal = vec3(point, sqrt(1.0 - radius));
      vec3 light = normalize(vec3(-0.45, 0.65, 0.8));
      float diffuse = max(dot(normal, light), 0.0);
      float specular = pow(max(dot(reflect(-light, normal), vec3(0.0, 0.0, 1.0)), 0.0), 18.0);
      float edge = 1.0 - smoothstep(0.28, 1.0, sqrt(radius));
      float alpha = edge * v_alpha;
      vec3 color = v_color * (0.24 + 0.72 * diffuse) + vec3(0.8) * specular * 0.35;
      gl_FragColor = vec4(color, alpha);
    }
  `;

  function compileShader(type, source) {
    const shader = gl.createShader(type);
    if (!shader) {
      console.error("Could not create the homepage visual-effects shader.");
      return null;
    }
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      console.error("Homepage visual-effects shader failed to compile:", gl.getShaderInfoLog(shader));
      gl.deleteShader(shader);
      return null;
    }
    return shader;
  }

  const vertexShader = compileShader(gl.VERTEX_SHADER, vertexSource);
  const fragmentShader = compileShader(gl.FRAGMENT_SHADER, fragmentSource);
  if (!vertexShader || !fragmentShader) {
    canvas.remove();
    return;
  }

  const program = gl.createProgram();
  if (!program) {
    console.error("Could not create the homepage visual-effects program.");
    canvas.remove();
    return;
  }
  gl.attachShader(program, vertexShader);
  gl.attachShader(program, fragmentShader);
  gl.linkProgram(program);
  gl.deleteShader(vertexShader);
  gl.deleteShader(fragmentShader);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    console.error("Homepage visual-effects program failed to link:", gl.getProgramInfoLog(program));
    canvas.remove();
    return;
  }

  const count = window.innerWidth < 700 ? 36 : 72;
  const particles = new Float32Array(count * 4);
  for (let index = 0; index < count; index += 1) {
    const offset = index * 4;
    particles[offset] = Math.random() * 1.9 - 0.95;
    particles[offset + 1] = Math.random() * 1.9 - 0.95;
    particles[offset + 2] = 2 + Math.random() * 5;
    particles[offset + 3] = Math.random();
  }

  const buffer = gl.createBuffer();
  if (!buffer) {
    console.error("Could not create the homepage visual-effects buffer.");
    canvas.remove();
    return;
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
  gl.bufferData(gl.ARRAY_BUFFER, particles, gl.STATIC_DRAW);
  gl.useProgram(program);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.SRC_ALPHA, gl.ONE);

  const stride = 4 * Float32Array.BYTES_PER_ELEMENT;
  const attributes = [
    ["a_center", 2, 0],
    ["a_size", 1, 2 * Float32Array.BYTES_PER_ELEMENT],
    ["a_seed", 1, 3 * Float32Array.BYTES_PER_ELEMENT]
  ];
  for (const [name, size, offset] of attributes) {
    const location = gl.getAttribLocation(program, name);
    if (location < 0) {
      console.error(`Homepage visual-effects attribute is unavailable: ${name}`);
      canvas.remove();
      return;
    }
    gl.enableVertexAttribArray(location);
    gl.vertexAttribPointer(location, size, gl.FLOAT, false, stride, offset);
  }

  const timeLocation = gl.getUniformLocation(program, "u_time");
  const pixelRatioLocation = gl.getUniformLocation(program, "u_pixel_ratio");
  if (timeLocation === null || pixelRatioLocation === null) {
    console.error("Homepage visual-effects shader uniforms are unavailable.");
    canvas.remove();
    return;
  }

  let active = false;
  let animationFrame = 0;
  let startTime = 0;
  let lastFrame = 0;
  let pixelRatio = 1;

  function resize() {
    const bounds = visual.getBoundingClientRect();
    pixelRatio = Math.min(window.devicePixelRatio || 1, 1.5);
    canvas.width = Math.max(1, Math.round(bounds.width * pixelRatio));
    canvas.height = Math.max(1, Math.round(bounds.height * pixelRatio));
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.uniform1f(pixelRatioLocation, pixelRatio);
  }

  function draw(now) {
    animationFrame = 0;
    if (!active) return;
    if (now - lastFrame >= 1000 / 30) {
      if (!startTime) startTime = now;
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(timeLocation, (now - startTime) / 1000);
      gl.drawArrays(gl.POINTS, 0, count);
      lastFrame = now;
    }
    animationFrame = window.requestAnimationFrame(draw);
  }

  function stop() {
    active = false;
    if (animationFrame) window.cancelAnimationFrame(animationFrame);
    animationFrame = 0;
  }

  function start() {
    if (active || document.hidden || reducedMotion.matches) return;
    active = true;
    animationFrame = window.requestAnimationFrame(draw);
  }

  resize();
  if ("ResizeObserver" in window) {
    new ResizeObserver(resize).observe(visual);
  } else {
    window.addEventListener("resize", resize);
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else start();
  });
  reducedMotion.addEventListener?.("change", event => {
    if (event.matches) stop();
    else start();
  });
  canvas.addEventListener("webglcontextlost", event => {
    event.preventDefault();
    stop();
    canvas.remove();
  });

  if ("IntersectionObserver" in window) {
    new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) start();
      else stop();
    }).observe(visual);
  } else {
    start();
  }
})();
