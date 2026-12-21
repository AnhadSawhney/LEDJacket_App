/*{
  "ISFVSN": "2",
  "DESCRIPTION": "N-fold radial kaleidoscope mirror effect",
  "CREDIT": "LEDJacket",
  "CATEGORIES": ["Effect", "Geometry"],
  "INPUTS": [
    { "NAME": "inputImage", "TYPE": "image" },
    { "NAME": "mu_energy", "TYPE": "float", "DEFAULT": 0.4, "MIN": 0.0, "MAX": 1.0 },
    { "NAME": "segments", "LABEL": "Segments", "TYPE": "float", "DEFAULT": 6.0, "MIN": 2.0, "MAX": 16.0 },
    { "NAME": "rotation", "LABEL": "Rotation", "TYPE": "float", "DEFAULT": 0.0, "MIN": 0.0, "MAX": 6.28318 },
    { "NAME": "zoom", "LABEL": "Zoom", "TYPE": "float", "DEFAULT": 1.15, "MIN": 0.5, "MAX": 2.5 },
    { "NAME": "musicSpin", "LABEL": "Music Spin", "TYPE": "bool", "DEFAULT": true }
  ]
}*/

void main() {
  vec2 p = isf_FragNormCoord - 0.5;
  float aspect = RENDERSIZE.x / max(RENDERSIZE.y, 1.0);
  p.x *= aspect;

  float r = length(p) / max(zoom, 0.1);
  float a = atan(p.y, p.x);
  float spin = musicSpin ? (TIME * (0.25 + mu_energy * 0.5)) : 0.0;
  float seg = 6.2831853 / max(floor(segments), 2.0);
  a = mod(a + rotation + spin, seg);
  a = abs(a - seg * 0.5);

  vec2 uv = vec2(cos(a), sin(a)) * r;
  uv.x /= aspect;
  uv += 0.5;
  uv = abs(mod(uv + 1.0, 2.0) - 1.0);

  gl_FragColor = IMG_NORM_PIXEL(inputImage, uv);
}
