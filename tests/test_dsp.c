/* Prueft EQ gegen die Theorie und die Pegel des RTA:  gcc -O2 -Imischer tests/test_dsp.c -lm -o test_dsp && ./test_dsp */
#include <complex.h>
#include <stdio.h>
#include "eq.h"
#include "rta.h"

enum { N = 480, RATE = 48000 };
static int bad;
static void check(const char *what, double got, double want, double tol) {
    int ok = fabs(got - want) <= tol;
    if (!ok) bad++;
    printf("%-4s %-24s %8.2f (soll %8.2f)\n", ok ? "ok" : "FALSCH", what, got, want);
}

int main(void) {
    static float a[2][RTA_N];
    double gain[] = {0, 6, 6, -6, 0, 0}, freq[] = {100, 1000, 8000};
    for (int typ = 1; typ <= 5; typ++)
        for (int k = 0; k < 3; k++) {
            Eq e;
            eq_init(&e);
            e.target[5] = eq_coef(typ, 1000, gain[typ], 1, RATE);
            double re = 0, im = 0;
            long n = 0;
            for (int b = 0; b < 200; b++) {
                for (int i = 0; i < N; i++) a[0][i] = a[1][i] = (float)(0.1 * sin(2 * M_PI * freq[k] * (b * N + i) / RATE));
                eq_block(&e, (float *const[2]){a[0], a[1]}, N);
                for (int i = 0; b >= 100 && i < N; i++, n++) {
                    re += a[1][i] * cos(2 * M_PI * freq[k] * n / RATE);
                    im += a[1][i] * sin(2 * M_PI * freq[k] * n / RATE);
                }
            }
            Coef c = e.now[5];
            double complex z = cexp(-I * 2 * M_PI * freq[k] / RATE);
            char name[40];
            snprintf(name, sizeof name, "EQ Typ %d, %.0f Hz", typ, freq[k]);
            check(name, 20 * log10(2 * hypot(re, im) / n / 0.1),
                  20 * log10(cabs((c.b0 + c.b1 * z + c.b2 * z * z) / (1 + c.a1 * z + c.a2 * z * z))), 0.05);
        }
    static Rta r;
    rta_init();
    for (int k = 0; k < 3; k++) {
        float db[RTA_BANDS], top = -200;
        for (int i = 0; i < RTA_N; i++) a[0][i] = a[1][i] = (float)(0.1 * sin(2 * M_PI * freq[k] * i / RATE));
        rta_add(&r, (float *const[2]){a[0], a[1]}, RTA_N);
        rta_bands(&r, RATE, db);
        for (int b = 0; b < RTA_BANDS; b++) top = fmaxf(top, db[b]);
        check("RTA Sinus -20 dBFS", top, -20, 1.5);
    }
    return bad != 0;
}
