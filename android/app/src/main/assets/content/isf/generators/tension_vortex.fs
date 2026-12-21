/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Converging spiral vortex that winds up with tension and bursts on release",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Generator", "Music"],
  "INPUTS": [
    { "NAME": "mu_tension", "TYPE": "float", "DEFAULT": 0.3, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_release", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_kick", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "arms", "LABEL": "Spiral Arms", "TYPE": "float", "DEFAULT": 6.0, "MIN": 2.0, "MAX": 16.0 },
    { "NAME": "twist", "LABEL": "Twist", "TYPE": "float", "DEFAULT": 4.0, "MIN": 0.5, "MAX": 10.0 },
    { "NAME": "vortexColor", "LABEL": "Color", "TYPE": "color", "DEFAULT": [1.0, 0.68, 0.0, 1.0] }
  ]
}*/

void main() {
  vec2 p = isf_FragNormCoord * 2.0 - 1.0;
  p.x *= RENDERSIZE.x / max(RENDERSIZE.y, 1.0);

  float r = max(length(p), 0.001);
  float a = atan(p.y, p.x);

  float t = TIME * (1.2 + mu_tension * 2.5);
  float swirl = a * floor(arms) + log(r) * twist * (0.7 + mu_tension * 1.1) - t;
  float bands = 0.5 + 0.5 * sin(swirl);
  float spokes = pow(bands, 2.2 + mu_tension * 1.5);

  float depthFade = smoothstep(0.02, 0.35, r) * smoothstep(1.8, 0.25, r);
  float burst = exp(-r * 3.5) * (mu_release * 1.6 + mu_kick * 0.7);
  vec3 col = mix(vec3(0.18, 0.04, 0.35), vortexColor.rgb, spokes) * spokes * (0.5 + depthFade);
  col += vec3(1.0, 0.9, 0.7) * burst;
  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}
