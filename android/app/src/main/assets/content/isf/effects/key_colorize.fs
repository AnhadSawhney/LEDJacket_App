/*{
  "ISFVSN": "2",
  "DESCRIPTION": "Hue rotation and duotone tint synchronized to detected musical key",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Effect", "Color"],
  "INPUTS": [
    { "NAME": "inputImage", "TYPE": "image" },
    { "NAME": "mu_key", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 11.0 },
    { "NAME": "mu_energy", "TYPE": "float", "DEFAULT": 0.5, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "hueShift", "LABEL": "Hue Shift", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "saturation", "LABEL": "Saturation", "TYPE": "float", "DEFAULT": 1.25, "MIN": 0.0, "MAX": 2.0 },
    { "NAME": "duotoneMix", "LABEL": "Duotone Mix", "TYPE": "float", "DEFAULT": 0.35, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "followKey", "LABEL": "Follow Key", "TYPE": "bool", "DEFAULT": true }
  ]
}*/

vec3 rgb2hsv(vec3 c) {
  vec4 K = vec4(0.0, -1.0/3.0, 2.0/3.0, -1.0);
  vec4 p = mix(vec4(c.bg, K.wz), vec4(c.gb, K.xy), step(c.b, c.g));
  vec4 q = mix(vec4(p.xyw, c.r), vec4(c.r, p.yzx), step(p.x, c.r));
  float d = q.x - min(q.w, q.y);
  float e = 1.0e-10;
  return vec3(abs(q.z + (q.w - q.y) / (6.0 * d + e)), d / (q.x + e), q.x);
}

vec3 hsv2rgb(vec3 c) {
  vec3 p = abs(fract(c.xxx + vec3(0.0, 2.0/3.0, 1.0/3.0)) * 6.0 - 3.0);
  return c.z * mix(vec3(1.0), clamp(p - 1.0, 0.0, 1.0), c.y);
}

void main() {
  vec4 src = IMG_NORM_PIXEL(inputImage, isf_FragNormCoord);
  vec3 hsv = rgb2hsv(src.rgb);
  float keyHue = followKey ? (mu_key / 12.0) : 0.0;
  hsv.x = fract(hsv.x + hueShift + keyHue * 0.5);
  hsv.y = clamp(hsv.y * saturation, 0.0, 1.0);
  vec3 shifted = hsv2rgb(hsv);

  float lum = dot(src.rgb, vec3(0.299, 0.587, 0.114));
  vec3 darkTone = hsv2rgb(vec3(fract(keyHue + 0.55), 0.85, 0.18));
  vec3 lightTone = hsv2rgb(vec3(fract(keyHue + 0.05), 0.9, 1.0));
  vec3 duo = mix(darkTone, lightTone, clamp(lum * (1.1 + 0.35 * mu_energy), 0.0, 1.0));

  gl_FragColor = vec4(mix(shifted, duo, duotoneMix), src.a);
}
