/*{
  "ISFVSN": "2",
  "DESCRIPTION": "LED matrix / chunky mosaic pixelator",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Effect", "Stylize"],
  "INPUTS": [
    { "NAME": "inputImage", "TYPE": "image" },
    { "NAME": "mu_bass", "TYPE": "float", "DEFAULT": 0.3, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "blockSize", "LABEL": "Block Size", "TYPE": "float", "DEFAULT": 16.0, "MIN": 4.0, "MAX": 48.0 },
    { "NAME": "roundDots", "LABEL": "LED Dots", "TYPE": "bool", "DEFAULT": true },
    { "NAME": "bassReact", "LABEL": "Bass React", "TYPE": "bool", "DEFAULT": false }
  ]
}*/

void main() {
  vec2 uv = isf_FragNormCoord;
  float bs = max(4.0, blockSize * (bassReact ? (1.0 + mu_bass * 0.6) : 1.0));
  vec2 cells = RENDERSIZE / bs;
  vec2 cellUv = (floor(uv * cells) + 0.5) / cells;
  vec4 src = IMG_NORM_PIXEL(inputImage, cellUv);

  if (roundDots) {
    vec2 local = fract(uv * cells) - 0.5;
    float d = length(local);
    float mask = smoothstep(0.46, 0.28, d);
    gl_FragColor = vec4(src.rgb * mask, src.a);
  } else {
    gl_FragColor = src;
  }
}
