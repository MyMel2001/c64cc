#include <c64.h>
#define LIMIT 20
int data[] = {3, 1, 4, 1, 5};
int counter;

int clamp(int v, int lo, int hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

int main(void) {
    int i, n, s;
    s = 0;
    for (i = 0; i < LIMIT; i++) {
        if (i % 3 == 0) continue;
        if (i > 15) break;
        s += clamp(i, 2, 9);
    }
    n = 0;
    do {
        n++;
    } while (n < 5);
    counter = (s > 50) ? s / 2 : -s / 3;
    counter = counter ^ 5;
    counter = (counter << 2) | (s & 7);
    counter = ~s + (-7 % 4);
    if (s > 0 && data[2] == 4 || n == 0) {
        poke(C64_BORDER, COLOR_RED);
    }
    putchar(65);
    return 0;
}
