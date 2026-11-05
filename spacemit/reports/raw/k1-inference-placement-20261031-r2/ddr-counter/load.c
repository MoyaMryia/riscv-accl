/* Known-byte-count DDR load generator for counter calibration.
 * Dense streaming: every element is read or written.
 */
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

struct task {
    const char *mode;
    uint64_t *a;
    uint64_t *b;
    size_t begin;
    size_t end;
    double stop;
    uint64_t acc;
    long passes;
};

static void *worker(void *arg) {
    struct task *t = arg;
    uint64_t acc = 0;
    long passes = 0;
    for (;;) {
        if (strcmp(t->mode, "spin") == 0) {
            for (int i = 0; i < 1000000; i++) acc += (uint64_t)i * 2654435761u;
        } else if (strcmp(t->mode, "read") == 0) {
            for (size_t i = t->begin; i < t->end; i++) acc += t->a[i];
        } else if (strcmp(t->mode, "write") == 0) {
            for (size_t i = t->begin; i < t->end; i++) t->a[i] = acc + i;
        } else if (strcmp(t->mode, "copy") == 0) {
            for (size_t i = t->begin; i < t->end; i++) t->b[i] = t->a[i];
        } else if (strcmp(t->mode, "triad") == 0) {
            for (size_t i = t->begin; i < t->end; i++) t->b[i] = t->a[i] * 3u + i;
        }
        passes++;
        if (now_s() >= t->stop) break;
    }
    t->acc = acc;
    t->passes = passes;
    return NULL;
}

int main(int argc, char **argv) {
    if (argc != 6) {
        fprintf(stderr, "usage: %s <read|write|copy|triad|spin> <MiB> <seconds> <threads> <seed>\n", argv[0]);
        return 2;
    }
    const char *mode = argv[1];
    long mib = strtol(argv[2], NULL, 10);
    double seconds = strtod(argv[3], NULL);
    int threads = (int)strtol(argv[4], NULL, 10);
    uint64_t seed = strtoull(argv[5], NULL, 10);
    if (mib < 1 || seconds <= 0.0 || threads < 1 || threads > 8) {
        fprintf(stderr, "invalid arguments\n");
        return 2;
    }
    size_t bytes = (size_t)mib * 1024u * 1024u;
    size_t n = bytes / sizeof(uint64_t);
    uint64_t *a = aligned_alloc(64, bytes);
    uint64_t *b = aligned_alloc(64, bytes);
    if (a == NULL || b == NULL) {
        fprintf(stderr, "allocation failed\n");
        return 1;
    }
    for (size_t i = 0; i < n; i++) {
        a[i] = seed + i;
        b[i] = seed ^ i;
    }
    double start = now_s();
    double stop = start + seconds;
    pthread_t tid[8];
    struct task t[8];
    double factor = 1.0;
    if (strcmp(mode, "copy") == 0) factor = 2.0;
    if (strcmp(mode, "triad") == 0) factor = 3.0;
    if (strcmp(mode, "spin") == 0) factor = 0.0;
    for (int k = 0; k < threads; k++) {
        t[k] = (struct task){mode, a, b, n * (size_t)k / (size_t)threads,
                             n * (size_t)(k + 1) / (size_t)threads, stop, 0, 0};
        if (pthread_create(&tid[k], NULL, worker, &t[k]) != 0) {
            fprintf(stderr, "thread create failed\n");
            return 1;
        }
    }
    uint64_t acc = 0;
    long passes = 1L << 30;
    for (int k = 0; k < threads; k++) {
        pthread_join(tid[k], NULL);
        acc += t[k].acc;
        if (t[k].passes < passes) passes = t[k].passes;
    }
    double elapsed = now_s() - start;
    double payload = (double)bytes * factor * (double)passes;
    printf("{\"mode\":\"%s\",\"mib\":%ld,\"threads\":%d,\"seconds\":%.6f,"
           "\"passes\":%ld,\"payload_bytes\":%.0f,\"GB_per_s\":%.4f,\"checksum\":%llu}\n",
           mode, mib, threads, elapsed, passes, payload, payload / elapsed / 1e9,
           (unsigned long long)acc);
    free(a);
    free(b);
    return 0;
}
