/* Host unit test for requantize_per_channel() in Mesa Teflon (mesa-npu tree).
 * testing/test_mesa_npu.py extracts the function into rq_fn.c and builds this file. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>
#define MAX2(a,b) ((a)>(b)?(a):(b))
#define MIN2(a,b) ((a)<(b)?(a):(b))
#define CLAMP(x,lo,hi) ((x)<(lo)?(lo):((x)>(hi)?(hi):(x)))
#define teflon_debug(...) do {} while (0)
struct pipe_tensor { uint8_t *data; unsigned index; unsigned dims[4]; float scale; float *scales; int zero_point; int *zero_points; bool is_signed; uint8_t type_size; };
#include "rq_fn.c"
static int run(bool dw) {
   unsigned C = 16, H = 3, W = 3, I = dw ? 1 : 8, n = C*H*W*I;
   struct pipe_tensor w = {0}, b = {0};
   if (dw) { w.dims[0]=1; w.dims[1]=H; w.dims[2]=W; w.dims[3]=C; } else { w.dims[0]=C; w.dims[1]=H; w.dims[2]=W; w.dims[3]=I; }
   w.data = malloc(n); w.is_signed = true; w.type_size = 1;
   w.scales = malloc(C*sizeof(float)); w.zero_points = calloc(C,sizeof(int));
   float *orig = malloc(n*sizeof(float));
   srand(1);
   for (unsigned c = 0; c < C; c++) w.scales[c] = 0.01f * (1 + c % 7);
   float smax = 0.07f, in_scale = 0.05f;
   for (unsigned i = 0; i < n; i++) {
      unsigned c = dw ? i % C : i / (n / C);
      int v = (rand() % 255) - 127; w.data[i] = (uint8_t)(int8_t)v; orig[i] = v * w.scales[c];
   }
   int32_t bias[16]; double borig[16];
   for (unsigned c = 0; c < C; c++) { bias[c] = (rand() % 2001) - 1000; borig[c] = bias[c] * in_scale * w.scales[c]; }
   b.data = (uint8_t *)bias; b.type_size = 4; b.scales = malloc(C*sizeof(float)); b.zero_points = calloc(C,sizeof(int));
   for (unsigned c = 0; c < C; c++) b.scales[c] = in_scale * w.scales[c];
   b.scale = b.scales[0];
   requantize_per_channel(&w, &b, C, dw);
   int bad = 0; float maxerr = 0;
   if (w.scales || fabsf(w.scale - smax) > 1e-7 || b.scales || fabsf(b.scale - in_scale*smax) > 1e-9) { printf("FAIL: quant params\n"); return 1; }
   for (unsigned i = 0; i < n; i++) {
      unsigned c = dw ? i % C : i / (n / C);
      float now = (int8_t)w.data[i] * w.scale, err = fabsf(now - orig[i]);
      maxerr = fmaxf(maxerr, err);
      if (err > smax/2 + 1e-6) bad++;
      if (c % 7 == 6 && err > 1e-6) bad++;   /* largest-scale channels must stay exact */
   }
   for (unsigned c = 0; c < C; c++)
      if (fabs(bias[c] * (double)b.scale - borig[c]) > b.scale/2 + 1e-9) bad++;
   printf("%s: %u weights, max error %.5f (limit %.5f), bad=%d\n", dw ? "depthwise" : "conv", n, maxerr, smax/2, bad);
   return bad != 0;
}
int main(void) { return run(false) | run(true); }
