/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Concentric rings that pulse with kicks and tighten as tension builds",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Generator", "Music"],
  "INPUTS": [
    { "NAME": "audioFFT", "TYPE": "audioFFT", "SIZE": 64 },
    { "NAME": "mu_beat_phase", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_kick", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_tension", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_energy", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "ringCount", "LABEL": "Ring Count", "TYPE": "float", "DEFAULT": 6.0, "MIN": 2.0, "MAX": 14.0 },
    { "NAME": "ringWidth", "LABEL": "Ring Width", "TYPE": "float", "DEFAULT": 0.28, "MIN": 0.05, "MAX": 0.8 },
    { "NAME": "primaryColor", "LABEL": "Primary", "TYPE": "color", "DEFAULT": [0.0, 0.9, 1.0, 1.0] },
    { "NAME": "accentColor", "LABEL": "Accent", "TYPE": "color", "DEFAULT": [1.0, 0.18, 0.47, 1.0] }
  ]
}*/

void main() {
  vec2 uv = isf_FragNormCoord;
  vec2 p = uv * 2.0 - 1.0;
  p.x *= RENDERSIZE.x / max(RENDERSIZE.y, 1.0);

  float r = length(p);
  float angle = atan(p.y, p.x);
  float fftBin = clamp(abs(angle) / 3.14159265, 0.0, 1.0);
  float fft = IMG_NORM_PIXEL(audioFFT, vec2(fftBin, 0.5)).r;

  float freq = ringCount * (1.0 + mu_tension * 0.85);
  float travel = mu_beat_phase * 2.0 + TIME * (0.4 + mu_energy * 0.5);
  float warp = fft * 0.22 * (0.5 + mu_kick);
  float wave = fract(r * freq * 0.5 - travel + warp);

  float ring = smoothstep(ringWidth, 0.0, abs(wave - 0.5));
  float center = exp(-r * (2.8 - mu_kick * 1.4)) * (0.4 + 0.9 * mu_kick);
  float glow = smoothstep(0.95, 0.0, r) * 0.25;

  vec3 col = primaryColor.rgb * (ring * (0.75 + 0.75 * mu_energy) + glow);
  col += accentColor.rgb * (center + ring * fft * 0.9 * (0.4 + 0.6 * mu_kick));
  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
