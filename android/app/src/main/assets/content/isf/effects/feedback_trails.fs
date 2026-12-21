/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Multi-pass persistent feedback trails with subtle zoom",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Effect", "Feedback"],
  "INPUTS": [
    { "NAME": "inputImage", "TYPE": "image" },
    { "NAME": "mu_kick", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "decay", "LABEL": "Trail Decay", "TYPE": "float", "DEFAULT": 0.86, "MIN": 0.3, "MAX": 0.97 },
    { "NAME": "zoom", "LABEL": "Zoom Drift", "TYPE": "float", "DEFAULT": 0.015, "MIN": -0.05, "MAX": 0.05 },
    { "NAME": "glow", "LABEL": "Boost", "TYPE": "float", "DEFAULT": 1.0, "MIN": 0.5, "MAX": 1.6 }
  ],
  "PASSES": [
    { "TARGET": "feedbackBuf", "PERSISTENT": true },
    {}
  ]
}*/

void main() {
  vec2 uv = isf_FragNormCoord;
  if (PASSINDEX == 0) {
    vec2 centered = (uv - 0.5) * (1.0 - zoom - mu_kick * 0.015) + 0.5;
    vec4 prev = IMG_NORM_PIXEL(feedbackBuf, clamp(centered, 0.0, 1.0));
    vec4 curr = IMG_NORM_PIXEL(inputImage, uv);
    gl_FragColor = vec4(max(curr.rgb, prev.rgb * decay), max(curr.a, prev.a * decay));
  } else {
    vec4 fb = IMG_NORM_PIXEL(feedbackBuf, uv);
    gl_FragColor = vec4(clamp(fb.rgb * glow, 0.0, 1.0), fb.a);
  }
}
