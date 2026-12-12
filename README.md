# c64cc

A GCC-style translator that compiles a subset of **C, C++, JavaScript, and Python** into **Commodore 64 BASIC V2** source code.

- Pure Python standard library, no dependencies
- Runs on Windows, macOS, and Linux (Python 3.8+)
- GCC-like command line
- Adds C64-specific built-ins: screen, colour, POKE/PEEK/SYS, SID sound, joystick/keyboard input, and tape/floppy save and load

> **Status:** The translator has been tested on the included examples, and its BASIC output has been checked automatically (line lengths, jump targets, parentheses). It has **not** yet been run on a real C64 or in VICE, so expect some bugs when you first run a generated program on hardware or in an emulator.

---

## Contents

- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Command line](#command-line)
- [Languages](#languages)
- [C64 built-in functions](#c64-built-in-functions)
- [Tape and floppy](#tape-and-floppy)
- [Optimisation](#optimisation)
- [Limitations](#limitations)
- [Examples](#examples)
- [How it works](#how-it-works)
- [Troubleshooting](#troubleshooting)

---

## Requirements

- Python 3.8 or newer
- *Optional but recommended:* [VICE](https://vice-emu.sourceforge.io/), which includes `petcat` for converting the output to a runnable `.prg` file

No packages need to be installed.

---

## Quick start

```bash
python3 c64cc.py -o demo.bas examples/demo.c
petcat -w2 -o demo.prg -- demo.bas        # convert to a C64 program file (VICE)
```

Then load `demo.prg` in VICE (or copy it to a disk or to a `.prg` file on a cartridge/SD2IEC setup) and run it with `RUN`.

On Windows, use `python c64cc.py ...` if `python3` is not available.

---

## Command line

```
c64cc [options] file
```

| Option | Meaning |
|---|---|
| `-o FILE` | Write the output to `FILE` (default: `<input>.bas`) |
| `-x LANG` | Treat the input as `c`, `c++`, `js`, or `py` (default: chosen from the file extension) |
| `-D NAME[=VALUE]` | Define a C preprocessor macro |
| `-I DIR` | Add a directory to the `#include` search path |
| `-O0` | No optimisation (no `FOR`/`NEXT` conversion, no inline `IF`) |
| `-O1`, `-O2`, `-Os` | Optimise (default) |
| `-mint16` | C `int` uses BASIC 16-bit integer variables (see [Limitations](#limitations)) |
| `-Wall`, `-Wextra` | Accept warning flags (currently no extra warnings beyond the defaults) |
| `-w` | Suppress warnings |
| `-Werror` | Treat warnings as errors |
| `-v`, `--version` | Show the version |
| `-h`, `--help` | Show help |

Recognised file extensions: `.c` (C), `.cc`, `.cpp`, `.cxx`, `.c++` (C++), `.js`, `.mjs`, `.cjs` (JavaScript), and `.py` (Python).

Output is a plain-text BASIC listing with line numbers in steps of 10, using only ASCII. Convert it to a `.prg` with `petcat -w2`.

---

## Languages

### C (`.c`)

Supported:

- `int`, `char`, `short`, `long`, `unsigned`, `bool` (all treated as C `int`), `float`, `double`, `void`
- Global and local variables, initialised or not
- One-dimensional arrays, with optional initialiser lists: `int a[10];` or `int a[] = {1, 2, 3};`
- Functions with parameters and return values (`int f(int x) { ... }`, `void g(void) { ... }`)
- `if`/`else`, `while`, `do`/`while`, `for`, `break`, `continue`, `return`
- All arithmetic, comparison, logical (`&&`, `||`, `!`), bitwise, shift, ternary (`?:`), and compound assignment operators, plus `++`/`--`
- Character literals (`'A'`) and string literals (in `print()` only)
- Preprocessor: `#define`, `#undef`, `#ifdef`, `#ifndef`, `#else`, `#endif`, `#include "file.h"`, `#include <c64.h>`, `#error`
- Standard headers such as `<stdio.h>` and `<stdlib.h>` are accepted but ignored

`#include <c64.h>` defines these constants:

- Colours: `COLOR_BLACK`, `COLOR_WHITE`, `COLOR_RED`, `COLOR_CYAN`, `COLOR_PURPLE`, `COLOR_GREEN`, `COLOR_BLUE`, `COLOR_YELLOW`, `COLOR_ORANGE`, `COLOR_BROWN`, `COLOR_LIGHTRED`, `COLOR_DARKGRAY`, `COLOR_GRAY`, `COLOR_LIGHTGREEN`, `COLOR_LIGHTBLUE`, `COLOR_LIGHTGRAY`
- Hardware addresses: `C64_BORDER` (53280), `C64_BACKGROUND` (53281), `C64_TEXTCOLOR` (646), `C64_SCREEN` (1024), `C64_COLORRAM` (55296), `C64_SID` (54272), `C64_KEYCOUNT` (198)
- SID waveforms: `SID_TRIANGLE`, `SID_SAWTOOTH`, `SID_PULSE`, `SID_NOISE`, `SID_GATE`
- `TRUE`, `FALSE`, `NULL`

### C++ (`.cc`, `.cpp`, ...)

Everything in C, plus:

- `std::` prefixes are ignored, and `using namespace std;` is dropped
- `bool`, `auto`, `true`, `false`, and `nullptr` are mapped to C equivalents
- `cout << a << b << endl;` becomes `print(a, b)`; without `endl`, it becomes `write(a, b)`

### JavaScript (`.js`, `.mjs`, `.cjs`)

Supported:

- `let`, `const`, `var` declarations
- `function name(args) { ... }` and `return`
- `if`/`else`, `while`, `for (...)`, `do`/`while`, `break`, `continue`
- `===` and `!==` (treated as `==` and `!=`), `true`, `false`, `null`, `undefined`
- `console.log(...)`, which becomes `print(...)`
- All numbers are floating point, so `/` gives a fractional result, as in JavaScript

### Python (`.py`)

Supported:

- Indentation-based blocks, `if`/`elif`/`else`, `while`, `pass`
- `def name(args):` with `return`
- `for NAME in range(n):` and `for NAME in range(start, stop):`
- `print(...)`, `and`, `or`, `not`, `True`, `False`, `None`
- `//` (truncating integer division) and `/` (float division)
- All numbers are floating point

Not supported: lists, dictionaries, strings other than in `print()`, classes, `import`, and `range()` with a step argument.

---

## C64 built-in functions

These functions are available in every language. Arguments are written the same way as ordinary function calls.

### Screen and text

| Function | Does |
|---|---|
| `print(a, b, ...)` | Prints the values and a newline |
| `write(a, b, ...)` | Prints the values without a newline |
| `putchar(c)` | Prints one character by PETSCII code |
| `cls()` | Clears the screen |
| `border(c)` | Sets the border colour |
| `background(c)` | Sets the background colour |
| `textcolor(c)` | Sets the text colour |

### Memory and machine code

| Function | Does |
|---|---|
| `poke(addr, value)` | Writes a byte to memory (`POKE`) |
| `peek(addr)` | Reads a byte from memory (`PEEK`) |
| `sys(addr)` | Calls machine code at `addr` (`SYS`) |

### Keyboard and timing

| Function | Does |
|---|---|
| `getkey()` | Returns the code of the key pressed, or 0 if none (non-blocking) |
| `wait(frames)` | Pauses for `frames` jiffies (60 per second on NTSC, 50 on PAL) |
| `rnd(n)` | Returns a random integer from 0 to `n-1` |
| `seed()` | Re-seeds the random number generator from the clock |

### Sound (SID chip)

| Function | Does |
|---|---|
| `sid_volume(v)` | Sets the master volume, 0 to 15 |
| `sid_hz(voice, hz)` | Sets the frequency of `voice` (1 to 3) in hertz (PAL clock) |
| `sid_freq(voice, value)` | Sets the raw SID frequency register value |
| `sid_ctrl(voice, value)` | Sets the control register: a waveform constant plus `SID_GATE` to start the note |
| `sid_adsr(voice, ad, sr)` | Sets the attack/decay and sustain/release registers |

A simple note: `sid_volume(15); sid_hz(1, 440); sid_ctrl(1, SID_TRIANGLE + SID_GATE);`. To stop the note, call `sid_ctrl(1, SID_TRIANGLE);`.

### Maths

| Function | Does |
|---|---|
| `abs(x)`, `sqrt(x)`, `sin(x)`, `cos(x)` | The usual maths functions |
| `int(x)` | Truncates a value toward zero |
| `float(x)` | Converts to floating point |

---

## Tape and floppy

Device numbers: `1` is the tape drive, `8` is the first disk drive.

| Function | Does |
|---|---|
| `c64_save_array("NAME", device, array, count)` | Saves the first `count` elements of `array` as a data file |
| `c64_load_array("NAME", device, array, count)` | Loads `count` elements from a data file into `array` |
| `c64_save_program("NAME", device)` | Saves the BASIC program as a program file (`SAVE`) |
| `c64_load_program("NAME", device)` | Loads a BASIC program file (`LOAD`) |

Example:

```c
#include <c64.h>
int scores[10];

int main(void) {
    int i;
    for (i = 0; i < 10; i++) scores[i] = rnd(100);
    c64_save_array("SCORES", 8, scores, 10);   // floppy
    c64_load_array("SCORES", 1, scores, 10);   // tape
    return 0;
}
```

For tape, press **RECORD** and **PLAY** on the datasette when prompted (the C64 prints `PRESS RECORD & PLAY ON TAPE`).

File names are limited to 16 characters, and only letters and digits are kept.

---

## Optimisation

With the default `-O1`:

- **Constant folding:** `2 * 3 + 1` is computed at compile time.
- **FOR/NEXT loops:** a C loop of the form `for (i = a; i < b; i++)` (or `<=`, `>`, `>=`, and `+=`/`-=` with a constant step) becomes a BASIC `FOR`/`NEXT`, provided the body does not change `i` or the limit, and does not use `break`, `continue`, or `return`. The counter's final value is copied back, so the loop variable behaves as it does in C.
- **Inline IF:** `if (c) x = 1;` becomes `IF c THEN X=1` on one line when it fits.
- **Short-circuit operators:** `&&` and `||` become BASIC `AND`/`OR` unless the right-hand side needs statements of its own.

Use `-O0` to turn these off when debugging.

---

## Limitations

**Language**

- **Recursion is rejected at compile time**, since BASIC subroutines have no per-call local variables.
- No `switch`, `goto`, pointers, structs, classes, multi-dimensional arrays, or general string handling.
- Function-like macros (`#define F(x) ...`) are not supported; only object-like macros are.
- Arrays are one-dimensional and cannot be passed as function arguments.
- `printf` and `scanf` are not implemented. Use `print`, `write`, and `putchar` instead.

**Numbers**

- By default, C `int` values are stored as floating point. This avoids crashes from overflow, but it means results can be fractional where C would wrap around, and overflow never wraps.
- `-mint16` stores `int` values in BASIC 16-bit integer variables (named with `%`). These are faster and use less memory, but any value outside -32768 to 32767 stops the program with `?ILLEGAL QUANTITY`. Bitwise operators (`&`, `|`, `^`) only work within the 16-bit range in both modes.

**Resources**

- The translator has about 900 variable names. Large programs can run out, and the error says so.
- The C64 has about 38 KB free for BASIC. The translator warns when the output is likely to be too large.
- Each BASIC line is limited to 80 characters, so very long expressions produce an error. Split them into several statements.
- A `FOR` loop uses one of the C64's limited FOR/NEXT stack slots; deeply nested loops can run out of memory (`?OUT OF MEMORY`).

---

## Examples

The `examples/` folder contains:

| File | Shows |
|---|---|
| `demo.c` | Arrays, functions, SID sound, keyboard input, and saving an array to tape or disk |
| `life.c` | Conway's Game of Life on an 8x8 grid |
| `language_features.c` | `break`, `continue`, `do`/`while`, ternaries, bit operators, and constant folding |
| `demo.js` | JavaScript loops, `let`, `console.log`, and `===` |
| `demo.py` | Python functions, `for ... in range`, and `if`/`elif`/`else` |
| `demo.cpp` | C++ `cout` and `endl` |

Translate any of them with:

```bash
python3 c64cc.py -o life.bas examples/life.c
petcat -w2 -o life.prg -- life.bas
```

---

## How it works

1. **Front end.** The source is tokenised. C and C++ go through the preprocessor, and C++ `cout` statements are rewritten. JavaScript and Python are converted to the same token stream as C (Python indentation becomes braces).
2. **Parser.** A recursive-descent parser builds a syntax tree.
3. **Code generator.** The tree is turned into BASIC statements. Expressions are compiled with BASIC's operator precedence, and temporaries are used where BASIC cannot express the operation directly (for example, C's integer division truncating toward zero).
4. **Layout.** Statements are packed into numbered lines (step 10, up to 80 characters each) and jump labels are replaced with line numbers.

Source layout:

```
c64cc.py          the whole translator (single file)
examples/         sample programs
```

---

## Troubleshooting

**`error: 'x' was not declared in this scope`**
Declare the variable first. For C64 constants such as `C64_BORDER`, add `#include <c64.h>`.

**`error: recursive call to 'f'`**
Rewrite the recursion as a loop, or use an explicit stack in an array.

**`?ILLEGAL QUANTITY ERROR` at run time**
Either a value is outside the 16-bit range while using `-mint16`, or a `POKE` or `SYS` address is out of range. Use the default mode or check the values.

**`?OUT OF MEMORY` at run time**
The program is too large, or too many FOR loops are nested. Reduce the number of nested loops or split the program.

**`?SYNTAX ERROR` after `petcat`**
Open the `.bas` file and look at the reported line. Please report the source snippet that produced it.

**Warnings about constants**
Use `-w` to hide them or `-Werror` to treat them as errors.

---

## Licence

Provided as-is, with no warranty. Commodore 64 and BASIC are trademarks of their respective owners; this project is not affiliated with them.