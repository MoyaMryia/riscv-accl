/* RVV throughput probe: per-core vector FMA rate and effective clock. */
#define __STDC_WANT_LIB_EXT1__ 1
#include <riscv_vector.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

int main(void) {
    const size_t n = 1u << 18; /* 1 MiB of f32 */
    float *a = aligned_alloc(64, n * sizeof(float));
    for (size_t i = 0; i < n; i++) a[i] = (float)(i % 17) * 0.5f;
    double t0 = now_s(), t1;
    long passes = 0;
    float acc0 = 0.0f;
    do {
        for (size_t i = 0; i < n; i += 16) {
            size_t vl = __riscv_vsetvl_e32m4(n - i);
            vfloat32m4_t v = __riscv_vle32_v_f32m4(a + i, vl);
            vfloat32m4_t s = __riscv_vfmv_v_f_f32m4(0.5f, vl);
            for (int r = 0; r < 32; r++) s = __riscv_vfmacc_vf_f32m4(s, 1.0000001f, v, vl);
            vfloat32m1_t red = __riscv_vfredusum_vs_f32m4_f32m1(s, __riscv_vfmv_s_f_f32m1(0.0f, 1), vl);
            acc0 += __riscv_vfmv_f_s_f32m1_f32(red);
        }
        passes++;
        t1 = now_s();
    } while (t1 - t0 < 1.0);
    double el = t1 - t0;
    double flops = (double)passes * (double)n * 32.0 * 2.0;
    printf("vfma_GFLOP_per_s=%.2f passes=%ld acc=%f\n", flops / el / 1e9, passes, acc0);
    free(a);
    return 0;
}
