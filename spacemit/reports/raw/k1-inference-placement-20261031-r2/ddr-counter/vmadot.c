/* Raw vmadot throughput probe: does the IME unit behave the same on all cores? */
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

int main(int argc, char **argv) {
    long iterations = argc > 1 ? strtol(argv[1], NULL, 10) : 1000000;
    double t0 = now_s();
    long done = 0;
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
    double el = now_s() - t0;
    printf("vmadot_M_per_s=%.4f  total=%ld elapsed=%.4f\n",
           (double)iterations * 8.0 / el / 1e6, done, el);
    return 0;
}
