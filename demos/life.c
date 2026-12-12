#include <c64.h>
int grid[64];
int seed;

int rnd_next(int m) {
    seed = seed * 75 + 74;
    if (seed < 0) seed = 0 - seed;
    return seed % m;
}

int count_neighbours(int x, int y) {
    int n, dx, dy, nx, ny;
    n = 0;
    for (dy = -1; dy <= 1; dy++) {
        for (dx = -1; dx <= 1; dx++) {
            if (dx == 0 && dy == 0) continue;
            nx = x + dx;
            ny = y + dy;
            if (nx < 0 || nx > 7 || ny < 0 || ny > 7) continue;
            n += grid[ny * 8 + nx];
        }
    }
    return n;
}

int main(void) {
    int gen, x, y, alive, i;
    seed = 7;
    for (i = 0; i < 64; i++) grid[i] = rnd_next(2);
    for (gen = 0; gen < 30; gen++) {
        for (y = 0; y < 8; y++) {
            for (x = 0; x < 8; x++) {
                alive = count_neighbours(x, y);
                if (grid[y * 8 + x] && (alive < 2 || alive > 3)) {
                    grid[y * 8 + x] = 0;
                } else if (!grid[y * 8 + x] && alive == 3) {
                    grid[y * 8 + x] = 1;
                }
            }
        }
        cls();
        for (i = 0; i < 64; i++) {
            if (grid[i]) putchar(81); else putchar(46);
        }
        wait(30);
    }
    return 0;
}
