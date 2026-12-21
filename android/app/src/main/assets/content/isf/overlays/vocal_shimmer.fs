/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Alpha-transparent rising bokeh particles driven by vocals and hi-hats",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Overlay", "Music"],
  "INPUTS": [
    { "NAME": "mu_vocals", "TYPE": "float", "DEFAULT": 0.4, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_hat", "TYPE": "float", "DEFAULT": 0.2, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "density", "LABEL": "Density", "TYPE": "float", "DEFAULT": 10.0, "MIN": 4.0, "MAX": 22.0 },
    { "NAME": "sparkle", "LABEL": "Sparkle", "TYPE": "float", "DEFAULT": 0.75, "MIN": 0.1, "MAX": 1.5 },
    { "NAME": "tintColor", "LABEL": "Color", "TYPE": "color", "DEFAULT": [1.0, 0.28, 0.62, 1.0] }
  ]
}*/

float hash21(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

void main() {
  vec2 uv = isf_FragNormCoord;
  uv.x *= RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
  uv.y -= TIME * 0.22;

  vec2 grid = uv * density;
  vec2 id = floor(grid);
  vec2 f = fract(grid) - 0.5;
  float h = hash21(id);

  vec2 offset = vec2(sin(TIME * 1.3 + h * 6.28), cos(TIME * 1.1 + h * 12.5)) * 0.22;
  float d = length(f - offset);
  float r = 0.08 + 0.18 * fract(h * 7.1) * (0.6 + 0.7 * mu_hat);
  float lit = step(0.55 - 0.35 * mu_vocals, fract(h * 13.7));
  float glow = smoothstep(r, 0.0, d) * lit;
  float alpha = clamp(glow * sparkle * (0.5 + 0.8 * max(mu_vocals, mu_hat)), 0.0, 1.0);

  vec3 col = mix(tintColor.rgb, vec3(1.0, 0.92, 0.65), fract(h * 3.1));
  gl_FragColor = vec4(col, alpha);
}
