/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Alpha-transparent geometric HUD grid pulsing on kick and snare",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Overlay", "Music"],
  "INPUTS": [
    { "NAME": "mu_kick", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_snare", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_beat_phase", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "cells", "LABEL": "Grid Density", "TYPE": "float", "DEFAULT": 8.0, "MIN": 3.0, "MAX": 20.0 },
    { "NAME": "thickness", "LABEL": "Line Width", "TYPE": "float", "DEFAULT": 0.08, "MIN": 0.02, "MAX": 0.25 },
    { "NAME": "gridColor", "LABEL": "Grid Color", "TYPE": "color", "DEFAULT": [0.0, 0.92, 1.0, 1.0] }
  ]
}*/

void main() {
  vec2 uv = isf_FragNormCoord;
  vec2 aspect = vec2(RENDERSIZE.x / max(RENDERSIZE.y, 1.0), 1.0);
  vec2 p = uv * aspect * floor(cells);
  vec2 f = abs(fract(p) - 0.5);

  float line = smoothstep(thickness, 0.0, 0.5 - max(f.x, f.y));
  vec2 cellId = floor(p);
  float checker = mod(cellId.x + cellId.y, 2.0);
  float flash = mix(mu_kick, mu_snare, checker);
  float diag = 0.5 + 0.5 * sin((cellId.x - cellId.y) * 0.7 - mu_beat_phase * 6.28318);
  float alpha = line * clamp(0.28 + 0.72 * flash + 0.25 * diag, 0.0, 1.0);

  vec3 col = mix(gridColor.rgb, vec3(1.0), flash * 0.5);
  gl_FragColor = vec4(col, alpha);
}
