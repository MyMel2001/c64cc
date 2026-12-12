#include <c64.h>
int total;
int squares[10];

int square(int x) { return x * x; }

int main(void) {
    int i;
    total = 0;
    for (i = 0; i < 10; i++) {
        squares[i] = square(i);
        total += squares[i];
    }
    cls();
    print("TOTAL OF SQUARES: ", total);
    border(COLOR_BLUE);
    if (total > 100 && total % 2 == 1) {
        sid_volume(15);
        sid_hz(1, 440);
        sid_ctrl(1, SID_TRIANGLE + SID_GATE);
    }
    while (!getkey()) { wait(10); }
    c64_save_array("SQ", 8, squares, 10);
    return 0;
}
