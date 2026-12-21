/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Synthwave perspective grid with live FFT mountain horizon",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Generator", "Music"],
  "INPUTS": [
    { "NAME": "audioFFT", "TYPE": "audioFFT", "SIZE": 64 },
    { "NAME": "mu_bass", "TYPE": "float", "DEFAULT": 0.3, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_energy", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_kick", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "gridSpeed", "LABEL": "Grid Speed", "TYPE": "float", "DEFAULT": 1.2, "MIN": 0.1, "MAX": 4.0 },
    { "NAME": "horizonHeight", "LABEL": "Horizon", "TYPE": "float", "DEFAULT": 0.48, "MIN": 0.25, "MAX": 0.72 },
    { "NAME": "glowColor", "LABEL": "Grid Color", "TYPE": "color", "DEFAULT": [0.0, 0.9, 1.0, 1.0] },
    { "NAME": "sunColor", "LABEL": "Sun Color", "TYPE": "color", "DEFAULT": [1.0, 0.22, 0.55, 1.0] }
  ]
}*/

void main() {
  vec2 uv = isf_FragNormCoord;
  vec3 col = vec3(0.02, 0.015, 0.06);

  if (uv.y < horizonHeight) {
    // Perspective floor grid
    float depth = horizonHeight - uv.y + 0.015;
    float z = 0.22 / depth;
    float x = (uv.x - 0.5) * z * 2.2;
    float scrollZ = z + TIME * gridSpeed * (1.0 + mu_energy);
    float gx = abs(fract(x) - 0.5);
    float gz = abs(fract(scrollZ) - 0.5);
    float line = smoothstep(0.055, 0.0, min(gx, gz));
    float fade = smoothstep(0.0, 0.22, depth);
    col = mix(col, glowColor.rgb * (0.9 + 0.6 * mu_kick), line * fade);
    col += sunColor.rgb * exp(-depth * 18.0) * (0.35 + 0.45 * mu_bass);
  } else {
    // Retro sliced sun
    vec2 sp = vec2((uv.x - 0.5) * (RENDERSIZE.x / max(RENDERSIZE.y, 1.0)), uv.y - horizonHeight - 0.04);
    float sr = length(sp);
    float sun = smoothstep(0.28 + 0.05 * mu_bass, 0.26 + 0.05 * mu_bass, sr);
    float stripes = step(0.25, fract(uv.y * 28.0 - TIME * 0.25)) + step(horizonHeight + 0.20, uv.y);
    vec3 sunGrad = mix(sunColor.rgb, vec3(1.0, 0.78, 0.15), clamp(sp.y * 3.5 + 0.4, 0.0, 1.0));
    col += sunGrad * sun * clamp(stripes, 0.0, 1.0);

    // Live FFT skyline
    float fft = IMG_NORM_PIXEL(audioFFT, vec2(abs(uv.x - 0.5) * 2.0, 0.5)).r;
    float barH = horizonHeight + fft * 0.34 * (0.65 + 0.55 * mu_energy);
    float edge = smoothstep(0.018, 0.0, abs(uv.y - barH));
    if (uv.y < barH) {
      col = mix(col, vec3(0.08, 0.03, 0.16), 0.75);
    }
    col += glowColor.rgb * edge * 1.1;
  }

  float hLine = exp(-abs(uv.y - horizonHeight) * 65.0);
  col += mix(glowColor.rgb, sunColor.rgb, 0.5) * hLine * (0.7 + 0.8 * mu_kick);
  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
