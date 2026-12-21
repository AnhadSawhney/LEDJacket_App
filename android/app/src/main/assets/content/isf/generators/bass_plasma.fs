/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Domain-warped liquid plasma driven by bass level and bar phase",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Generator", "Music"],
  "INPUTS": [
    { "NAME": "mu_bass", "TYPE": "float", "DEFAULT": 0.4, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_energy", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_bar_phase", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "scale", "LABEL": "Scale", "TYPE": "float", "DEFAULT": 3.5, "MIN": 1.0, "MAX": 8.0 },
    { "NAME": "warp", "LABEL": "Warp", "TYPE": "float", "DEFAULT": 1.4, "MIN": 0.2, "MAX": 3.0 },
    { "NAME": "colorA", "LABEL": "Color A", "TYPE": "color", "DEFAULT": [0.45, 0.1, 1.0, 1.0] },
    { "NAME": "colorB", "LABEL": "Color B", "TYPE": "color", "DEFAULT": [0.0, 0.9, 1.0, 1.0] }
  ]
}*/

void main() {
  vec2 uv = (isf_FragNormCoord * 2.0 - 1.0);
  uv.x *= RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
  vec2 p = uv * scale;

  float t = TIME * (0.6 + mu_energy * 0.8);
  float w = warp * (0.7 + mu_bass * 0.9);
  for (int i = 0; i < 3; i++) {
    p += vec2(sin(p.y * 1.15 + t), cos(p.x * 1.05 - t * 0.8)) * (0.45 * w);
  }

  float v = 0.5 + 0.5 * sin(p.x + p.y + mu_bar_phase * 6.28318);
  vec3 col = mix(colorA.rgb, colorB.rgb, smoothstep(0.15, 0.85, v));
  float peak = smoothstep(0.75, 1.0, v) * (0.4 + 0.6 * mu_bass);
  col = col * (0.28 + 0.85 * pow(v, 1.6)) + vec3(peak * 0.5);
  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
