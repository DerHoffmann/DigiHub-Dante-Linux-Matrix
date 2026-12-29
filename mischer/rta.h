/* Spektrum fuer die Live-Anzeige: 60 Baender zu je 1/6 Oktave ab 20 Hz, ein Sinus mit -20 dBFS zeigt -20. */
#pragma once
#include <math.h>
#include <string.h>

enum { RTA_N = 8192, RTA_BANDS = 60 };
typedef struct { float ring[2][RTA_N]; int pos; } Rta;

static float rta_win[RTA_N], rta_cos[RTA_N / 2], rta_sin[RTA_N / 2];
static int rta_rev[RTA_N];

static void rta_init(void) {
    for (int i = 0, bits = 13; i < RTA_N; i++) {
        rta_win[i] = (float)(0.5 - 0.5 * cos(2 * M_PI * i / RTA_N));
        int r = 0;
        for (int b = 0; b < bits; b++) r |= ((i >> b) & 1) << (bits - 1 - b);
        rta_rev[i] = r;
    }
    for (int i = 0; i < RTA_N / 2; i++) {
        rta_cos[i] = (float)cos(2 * M_PI * i / RTA_N);
        rta_sin[i] = (float)-sin(2 * M_PI * i / RTA_N);
    }
}

static void rta_add(Rta *r, float *const x[2], int n) {
    for (int i = 0; i < n; i++, r->pos = (r->pos + 1) % RTA_N)
        for (int s = 0; s < 2; s++) r->ring[s][r->pos] = x[s][i];
}

/* Links als Realteil, rechts als Imaginaerteil: |Z(k)|^2 + |Z(N-k)|^2 = 2 (|L|^2 + |R|^2) */
static void rta_bands(const Rta *r, double rate, float db[RTA_BANDS]) {
    static float re[RTA_N], im[RTA_N];
    for (int i = 0; i < RTA_N; i++) {
        int p = (r->pos + i) % RTA_N, t = rta_rev[i];
        re[t] = r->ring[0][p] * rta_win[i];
        im[t] = r->ring[1][p] * rta_win[i];
    }
    for (int len = 2; len <= RTA_N; len *= 2)
        for (int h = len / 2, step = RTA_N / len, i = 0; i < RTA_N; i += len)
            for (int k = 0; k < h; k++) {
                float c = rta_cos[k * step], s = rta_sin[k * step];
                float a = re[i + k + h] * c - im[i + k + h] * s, b = re[i + k + h] * s + im[i + k + h] * c;
                re[i + k + h] = re[i + k] - a; im[i + k + h] = im[i + k] - b;
                re[i + k] += a; im[i + k] += b;
            }
    for (int b = 0; b < RTA_BANDS; b++) {
        double mid = 20 * pow(2, b / 6.0), lo = mid * pow(2, -1 / 12.0) * RTA_N / rate, hi = mid * pow(2, 1 / 12.0) * RTA_N / rate, sum = 0;
        if (hi - lo < 1) { double m = (lo + hi) / 2; lo = m - 0.5; hi = m + 0.5; }
        for (int k = (int)floor(lo + 0.5); k <= (int)floor(hi + 0.5) && k < RTA_N / 2; k++) {
            double part = fmin(hi, k + 0.5) - fmax(lo, k - 0.5); /* Anteil des Bins im Band */
            if (k < 1 || part <= 0) continue;
            int m = RTA_N - k;
            sum += part * ((double)re[k] * re[k] + (double)im[k] * im[k] + (double)re[m] * re[m] + (double)im[m] * im[m]) / 4; /* Mittel aus L und R */
        }
        db[b] = (float)(10 * log10(4 * sum / ((double)RTA_N * RTA_N * 0.375) + 1e-14));
    }
}
