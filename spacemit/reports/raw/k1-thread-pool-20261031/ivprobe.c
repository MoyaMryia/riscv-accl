/* RVV integer throughput probe: int8 widening MAC and same-width MAC rate. */
#include <riscv_vector.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double) ts.tv_sec + (double) ts.tv_nsec * 1e-9;
}

static void probe_wmacc(void) {
    const size_t n = 1u << 18;
    int8_t *a = aligned_alloc(64, n);
    int8_t *b = aligned_alloc(64, n);
    for (size_t i = 0; i < n; i++) {
        a[i] = (int8_t) (i % 7);
        b[i] = (int8_t) (i % 5);
    }
    double t0 = now_s(), t1;
    long passes = 0;
    int64_t acc = 0;
    do {
        for (size_t i = 0; i < n; i += 64) {
            size_t vl = __riscv_vsetvl_e8m1(n - i);
            vint8m1_t va = __riscv_vle8_v_i8m1(a + i, vl);
            vint8m1_t vb = __riscv_vle8_v_i8m1(b + i, vl);
            vint16m2_t s0 = __riscv_vwmacc_vv_i16m2(__riscv_vmv_v_x_i16m2(0, vl), va, vb, vl);
            vint16m2_t s1 = __riscv_vwmacc_vv_i16m2(s0, va, vb, vl);
            vint16m2_t s2 = __riscv_vwmacc_vv_i16m2(s1, va, vb, vl);
            vint16m2_t s3 = __riscv_vwmacc_vv_i16m2(s2, va, vb, vl);
            vint16m2_t s4 = __riscv_vwmacc_vv_i16m2(s3, va, vb, vl);
            vint16m2_t s5 = __riscv_vwmacc_vv_i16m2(s4, va, vb, vl);
            vint16m2_t s6 = __riscv_vwmacc_vv_i16m2(s5, va, vb, vl);
            vint16m2_t s7 = __riscv_vwmacc_vv_i16m2(s6, va, vb, vl);
            vint16m1_t red = __riscv_vredsum_vs_i16m2_i16m1(s7, __riscv_vmv_s_x_i16m1(0, 1), vl);
            acc += __riscv_vmv_x_s_i16m1_i16(red);
        }
        passes++;
        t1 = now_s();
    } while (t1 - t0 < 0.5);
    printf("{\"check\":\"wmacc\",\"gop_per_s\":%.3f,\"passes\":%ld,\"checksum\":%lld}\n",
           (double) passes * (double) n * 8.0 / (t1 - t0) / 1e9, passes, (long long) acc);
    free(a);
    free(b);
}

static void probe_macc(void) {
    const size_t n = 1u << 18;
    int8_t *a = aligned_alloc(64, n);
    int8_t *b = aligned_alloc(64, n);
    for (size_t i = 0; i < n; i++) {
        a[i] = (int8_t) (i % 7);
        b[i] = (int8_t) (i % 5);
    }
    double t0 = now_s(), t1;
    long passes = 0;
    int64_t acc = 0;
    do {
        for (size_t i = 0; i < n; i += 64) {
            size_t vl = __riscv_vsetvl_e8m2(n - i);
            vint8m2_t va = __riscv_vle8_v_i8m2(a + i, vl);
            vint8m2_t vb = __riscv_vle8_v_i8m2(b + i, vl);
            vint8m2_t s = __riscv_vmv_v_x_i8m2(0, vl);
            for (int r = 0; r < 16; r++) {
                s = __riscv_vmacc_vv_i8m2(s, va, vb, vl);
            }
            vint8m1_t red = __riscv_vredsum_vs_i8m2_i8m1(s, __riscv_vmv_s_x_i8m1(0, 1), vl);
            acc += __riscv_vmv_x_s_i8m1_i8(red);
        }
        passes++;
        t1 = now_s();
    } while (t1 - t0 < 0.5);
    printf("{\"check\":\"macc\",\"gop_per_s\":%.3f,\"passes\":%ld,\"checksum\":%lld}\n",
           (double) passes * (double) n * 16.0 / (t1 - t0) / 1e9, passes, (long long) acc);
    free(a);
    free(b);
}

int main(int argc, char **argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: %s <wmacc|macc>\n", argv[0]);
        return 2;
    }
    if (strcmp(argv[1], "wmacc") == 0) {
        probe_wmacc();
        return 0;
    }
    if (strcmp(argv[1], "macc") == 0) {
        probe_macc();
        return 0;
    }
    fprintf(stderr, "unknown check %s\n", argv[1]);
    return 2;
}
