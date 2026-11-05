/* Long vector-load probe: prints the per-second rate so that a rate drop is visible. */
#include <riscv_vector.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double) ts.tv_sec + (double) ts.tv_nsec * 1e-9;
}

int main(int argc, char **argv) {
    int seconds = argc > 1 ? atoi(argv[1]) : 30;
    const size_t n = 1u << 18;
    float *a = aligned_alloc(64, n * sizeof(float));
    for (size_t i = 0; i < n; i++) {
        a[i] = (float) (i % 17) * 0.5f;
    }
    float acc0 = 0.0f;
    double start = now_s();
    double slice = start;
    long passes_in_slice = 0;
    long total = 0;
    for (;;) {
        for (size_t i = 0; i < n; i += 16) {
            size_t vl = __riscv_vsetvl_e32m4(n - i);
            vfloat32m4_t v = __riscv_vle32_v_f32m4(a + i, vl);
            vfloat32m4_t s = __riscv_vfmv_v_f_f32m4(0.5f, vl);
            for (int r = 0; r < 32; r++) {
                s = __riscv_vfmacc_vf_f32m4(s, 1.0000001f, v, vl);
            }
            vfloat32m1_t red = __riscv_vfredusum_vs_f32m4_f32m1(s, __riscv_vfmv_s_f_f32m1(0.0f, 1), vl);
            acc0 += __riscv_vfmv_f_s_f32m1_f32(red);
        }
        passes_in_slice++;
        total++;
        double now = now_s();
        if (now - slice >= 1.0) {
            printf("t=%4.1f gflop_per_s=%.3f\n", now - start,
                   (double) passes_in_slice * (double) n * 32.0 * 2.0 / (now - slice) / 1e9);
            fflush(stdout);
            slice = now;
            passes_in_slice = 0;
        }
        if (now - start >= seconds) {
            break;
        }
    }
    printf("done passes=%ld checksum=%.3f\n", total, acc0);
    free(a);
    return 0;
}
