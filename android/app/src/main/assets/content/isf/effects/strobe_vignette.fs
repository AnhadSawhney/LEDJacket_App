/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Beat-synced shutter strobe and edge vignette",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Effect", "Rhythm"],
  "INPUTS": [
    { "NAME": "inputImage", "TYPE": "image" },
    { "NAME": "mu_beat_phase", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_tension", "TYPE": "float", "DEFAULT": 0.3, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "strobeDepth", "LABEL": "Strobe Depth", "TYPE": "float", "DEFAULT": 0.65, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "vignette", "LABEL": "Vignette", "TYPE": "float", "DEFAULT": 0.4, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "beatSync", "LABEL": "Beat Sync", "TYPE": "bool", "DEFAULT": true }
  ]
}*/

void main() {
  vec2 uv = isf_FragNormCoord;
  vec4 src = IMG_NORM_PIXEL(inputImage, uv);

  float rate = 1.0 + step(0.5, mu_tension) * 2.0;
  float gate = beatSync ? smoothstep(0.0, 0.2, abs(fract(mu_beat_phase * rate) - 0.5)) : 1.0;
  float strobe = mix(1.0, gate, strobeDepth);

  float d = length((uv - 0.5) * 1.414);
  float vig = mix(1.0, smoothstep(1.25, 0.35, d), vignette);

  gl_FragColor = vec4(src.rgb * strobe * vig, src.a);
}
