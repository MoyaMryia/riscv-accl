/* Measure effective integer-loop rate on the CPU the process is pinned to. */
#include <stdio.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

int main(void) {
    volatile unsigned long sink = 0;
    unsigned long acc = 1;
    double t0 = now_s(), t1;
    long n = 0;
    do {
        for (int i = 0; i < 1000000; i++) acc = acc * 6364136223846793005ul + 1442695040888963407ul;
        n++;
        t1 = now_s();
    } while (t1 - t0 < 1.0);
    sink = acc;
    printf("dep_chain_Miter_per_s=%.4f  (%.3f ns per iteration)  sink=%lu\n",
           (double)n, (t1 - t0) * 1e9 / ((double)n * 1e6), sink);
    return 0;
}
