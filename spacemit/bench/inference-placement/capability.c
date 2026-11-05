/* Core capability probe for the K1 clusters.
 *
 * Subcommands: vlen, clock, vfma, vmadot.
 *
 * The vmadot subcommand installs no signal handler.  A core without the IME
 * extension dies with SIGILL, and the caller reads exit status 132.
 */
#include <riscv_vector.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double) ts.tv_sec + (double) ts.tv_nsec * 1e-9;
}

static int report_vlen(void) {
    unsigned long vlenb = 0;
    __asm__ volatile("csrr %0, 0xc22" : "=r"(vlenb));
    printf("{\"check\":\"vlen\",\"vlenb\":%lu,\"bits\":%lu}\n", vlenb, vlenb * 8);
    return 0;
}

static int report_clock(void) {
    volatile unsigned long sink = 0;
    unsigned long acc = 1;
    double t0 = now_s(), t1;
    long passes = 0;
    do {
        for (int i = 0; i < 1000000; i++) {
            acc = acc * 6364136223846793005ul + 1442695040888963407ul;
        }
        passes++;
        t1 = now_s();
    } while (t1 - t0 < 0.5);
    sink = acc;
    printf("{\"check\":\"clock\",\"ns_per_dependent_mul\":%.4f,\"passes\":%ld,\"sink\":%lu}\n",
           (t1 - t0) * 1e9 / ((double) passes * 1e6), passes, sink);
    return 0;
}

static int report_vfma(void) {
    const size_t n = 1u << 18;
    float *a = aligned_alloc(64, n * sizeof(float));
    if (a == NULL) {
        return 1;
    }
    for (size_t i = 0; i < n; i++) {
        a[i] = (float) (i % 17) * 0.5f;
    }
    double t0 = now_s(), t1;
    long passes = 0;
    float acc0 = 0.0f;
    do {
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
        passes++;
        t1 = now_s();
    } while (t1 - t0 < 0.5);
    printf("{\"check\":\"vfma\",\"gflop_per_s\":%.3f,\"passes\":%ld,\"checksum\":%.6f}\n",
           (double) passes * (double) n * 32.0 * 2.0 / (t1 - t0) / 1e9, passes, acc0);
    free(a);
    return 0;
}

static int report_vmadot(void) {
    long iterations = 200000;
    long done = 0;
    double t0 = now_s();
    /* This block clobbers v0, v1, v14-v22 and the vl/vtype state.  RISC-V GCC
       has no vector clobber, so keep the surrounding function free of live
       vector values. */
    __asm__ volatile(
        "vsetvli  zero, zero, e8, m1        \n\t"
        "vmv.v.i  v0, 1                     \n\t"
        "vmv.v.i  v1, 2                     \n\t"
        "vmv.v.i  v14, 3                    \n\t"
        "vmv.v.i  v15, 4                    \n\t"
        "vmv.v.i  v16, 0                    \n\t"
        "vmv.v.i  v18, 0                    \n\t"
        "vmv.v.i  v20, 0                    \n\t"
        "vmv.v.i  v22, 0                    \n\t"
        "1:                                 \n\t"
        "vmadot   v16, v14, v0              \n\t"
        "vmadot   v18, v14, v1              \n\t"
        "vmadot   v20, v15, v0              \n\t"
        "vmadot   v22, v15, v1              \n\t"
        "vmadot   v16, v15, v0              \n\t"
        "vmadot   v18, v15, v1              \n\t"
        "vmadot   v20, v14, v0              \n\t"
        "vmadot   v22, v14, v1              \n\t"
        "addi    %[done], %[done], 1        \n\t"
        "blt     %[done], %[iterations], 1b \n\t"
        : [done] "+r"(done)
        : [iterations] "r"(iterations)
        : "cc", "t0");
    double elapsed = now_s() - t0;
    printf("{\"check\":\"vmadot\",\"supported\":true,\"mops_per_s\":%.3f}\n",
           (double) iterations * 8.0 / elapsed / 1e6);
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: %s <vlen|clock|vfma|vmadot>\n", argv[0]);
        return 2;
    }
    if (strcmp(argv[1], "vlen") == 0) {
        return report_vlen();
    }
    if (strcmp(argv[1], "clock") == 0) {
        return report_clock();
    }
    if (strcmp(argv[1], "vfma") == 0) {
        return report_vfma();
    }
    if (strcmp(argv[1], "vmadot") == 0) {
        return report_vmadot();
    }
    fprintf(stderr, "unknown check %s\n", argv[1]);
    return 2;
}
