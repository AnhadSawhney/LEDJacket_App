/*{
  "ISFVSN": "2",
  "DESCRIPTION": "RGB chromatic aberration and horizontal slice glitch driven by drums",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Effect", "Glitch"],
  "INPUTS": [
    { "NAME": "inputImage", "TYPE": "image" },
    { "NAME": "mu_kick", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "mu_snare", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "amount", "LABEL": "Amount", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "slices", "LABEL": "Slices", "TYPE": "float", "DEFAULT": 18.0, "MIN": 4.0, "MAX": 48.0 },
    { "NAME": "audioDrive", "LABEL": "Audio Drive", "TYPE": "bool", "DEFAULT": true }
  ]
}*/

float hash(float n) { return fract(sin(n) * 43758.5453123); }

void main() {
  vec2 uv = isf_FragNormCoord;
  float drive = audioDrive ? max(mu_kick, mu_snare * 1.2) : 0.6;
  float strength = amount * (0.22 + 0.95 * drive);

  float row = floor(uv.y * slices);
  float tBucket = floor(TIME * 14.0);
  float rnd = hash(row * 17.3 + tBucket * 31.7) * 2.0 - 1.0;
  float jitter = step(0.58 - 0.35 * drive, abs(rnd)) * rnd * 0.065 * strength;

  vec2 shifted = vec2(fract(uv.x + jitter), uv.y);
  float rgbOff = 0.018 * strength;
  float r = IMG_NORM_PIXEL(inputImage, vec2(clamp(shifted.x + rgbOff, 0.0, 1.0), shifted.y)).r;
  float g = IMG_NORM_PIXEL(inputImage, shifted).g;
  float b = IMG_NORM_PIXEL(inputImage, vec2(clamp(shifted.x - rgbOff, 0.0, 1.0), shifted.y)).b;
  float a = IMG_NORM_PIXEL(inputImage, shifted).a;

  // Subtle scanline
  float scan = 0.92 + 0.08 * sin(uv.y * RENDERSIZE.y * 1.5);
  gl_FragColor = vec4(vec3(r, g, b) * scan, a);
}
