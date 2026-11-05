#include <stdio.h>

int main(void) {
    unsigned long vlenb = 0;
    __asm__ volatile("csrr %0, 0xc22" : "=r"(vlenb));
    printf("vlenb=%lu\n", vlenb);
    return 0;
}
