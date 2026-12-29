/* Parametrischer EQ: 16 Baender je Stereopaar. Formeln: Audio EQ Cookbook (R. Bristow-Johnson). */
#pragma once
#include <math.h>
#include <string.h>

enum { BANDS = 16 };
typedef struct { double b0, b1, b2, a1, a2; } Coef;
typedef struct { Coef now[BANDS], target[BANDS]; double z[BANDS][2][2]; } Eq;
static const Coef FLAT = {1, 0, 0, 0, 0};

/* typ: 0 aus, 1 Glocke, 2 Tiefen-Shelf, 3 Hoehen-Shelf, 4 Hochpass, 5 Tiefpass, 6 Kerbe */
static Coef eq_coef(int typ, double f, double db, double q, double rate) {
    double A = pow(10, db / 40), w = 2 * M_PI * f / rate, c = cos(w), al = sin(w) / (2 * q), s = 2 * sqrt(A) * al;
    double b0, b1, b2, a0 = 1 + al, a1 = -2 * c, a2 = 1 - al;
    switch (typ) {
    case 1: b0 = 1 + al * A; b1 = -2 * c; b2 = 1 - al * A; a0 = 1 + al / A; a2 = 1 - al / A; break;
    case 2: b0 = A * (A + 1 - (A - 1) * c + s); b1 = 2 * A * (A - 1 - (A + 1) * c); b2 = A * (A + 1 - (A - 1) * c - s);
            a0 = A + 1 + (A - 1) * c + s; a1 = -2 * (A - 1 + (A + 1) * c); a2 = A + 1 + (A - 1) * c - s; break;
    case 3: b0 = A * (A + 1 + (A - 1) * c + s); b1 = -2 * A * (A - 1 + (A + 1) * c); b2 = A * (A + 1 + (A - 1) * c - s);
            a0 = A + 1 - (A - 1) * c + s; a1 = 2 * (A - 1 - (A + 1) * c); a2 = A + 1 - (A - 1) * c - s; break;
    case 4: b0 = b2 = (1 + c) / 2; b1 = -(1 + c); break;
    case 5: b0 = b2 = (1 - c) / 2; b1 = 1 - c; break;
    case 6: b0 = b2 = 1; b1 = -2 * c; break;
    default: return FLAT;
    }
    return (Coef){b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0};
}

static void eq_init(Eq *e) {
    memset(e, 0, sizeof *e);
    for (int b = 0; b < BANDS; b++) e->now[b] = e->target[b] = FLAT;
}

static void eq_block(Eq *e, float *const x[2], int n) {
    for (int b = 0; b < BANDS; b++) {
        Coef c = e->now[b], t = e->target[b], d = {0, 0, 0, 0, 0};
        int moving = memcmp(&c, &t, sizeof c) != 0;
        if (!moving && !memcmp(&c, &FLAT, sizeof c)) continue;
        /* Werte gleiten ueber einen Block zum Ziel, damit nichts knackst. */
        if (moving) d = (Coef){(t.b0 - c.b0) / n, (t.b1 - c.b1) / n, (t.b2 - c.b2) / n, (t.a1 - c.a1) / n, (t.a2 - c.a2) / n};
        for (int i = 0; i < n; i++) {
            if (moving) { c.b0 += d.b0; c.b1 += d.b1; c.b2 += d.b2; c.a1 += d.a1; c.a2 += d.a2; }
            for (int s = 0; s < 2; s++) {
                double *z = e->z[b][s], in = x[s][i], y = c.b0 * in + z[0];
                z[0] = c.b1 * in - c.a1 * y + z[1];
                z[1] = c.b2 * in - c.a2 * y;
                x[s][i] = (float)y;
            }
        }
        e->now[b] = t;
        for (int s = 0; s < 2; s++) for (int k = 0; k < 2; k++)
            if (!isfinite(e->z[b][s][k]) || fabs(e->z[b][s][k]) < 1e-20 || !memcmp(&t, &FLAT, sizeof t)) e->z[b][s][k] = 0;
    }
}
