/* Audio-Teil des Inferno-Mischers: liest 8 Kanaele, mischt, gibt 8 Kanaele aus.
 *
 *   mischer [ALSA-Geraet]
 *
 * Weg: Eingang -> Echofilter -> Rauschfilter -> EQ -> Matrix -> EQ -> Ausgang
 * Echofilter und EQs arbeiten auf Stereopaaren (1/2, 3/4, 5/6, 7/8).
 *
 * stdin:  "G" + 64 lineare Faktoren (Eingang 1 -> Ausgang 1..8, Eingang 2 -> ...)
 *         "F" Paar(0-3) Echofilter(0/1) Rauschfilter(0/1)
 *         "E" EQ(0-3 Eingangspaare, 4-7 Ausgangspaare) + 16 x "Typ Frequenz dB Guete"
 *         "R" Bitmaske, fuer welche EQs (nach dem EQ) ein Spektrum gewuenscht ist
 * stdout: ausserdem "R" EQ + 60 Baender in dBFS
 * stdout: "M" + 8 Eingangsspitzen + 8 Ausgangsspitzen + Uebersteuert-Bitmaske + Neustarts
 * Endet stdin, endet auch das Programm.
 */
#include <alsa/asoundlib.h>
#include <math.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <rnnoise.h>
#include "aec.h"
#include "eq.h"
#include "rta.h"

/* BLOCK: 10 ms, so verlangen es Echo- und Rauschfilter */
enum { CH = 8, PAIRS = CH / 2, RATE = 48000, PERIOD = 256, BLOCK = 480, BUFFER = 16384, PREFILL = 1920 };

static _Atomic float target[CH * CH];
static _Atomic int want_aec[PAIRS], want_nr[PAIRS], want_rta;
static Coef new_coef[2 * PAIRS][BANDS]; /* geschuetzt durch eq_lock */
static int eq_changed;
static pthread_mutex_t eq_lock = PTHREAD_MUTEX_INITIALIZER;

static void die(const char *what, int err) {
    fprintf(stderr, "FEHLER %s: %s\n", what, snd_strerror(err));
    exit(1);
}

static void read_eq(const char *p) {
    char *end;
    long which = strtol(p, &end, 10);
    Coef c[BANDS];
    if (end == p || which < 0 || which >= 2 * PAIRS) goto bad;
    for (int b = 0; b < BANDS; b++) {
        double v[4];
        for (int k = 0; k < 4; k++) {
            p = end;
            v[k] = strtod(p, &end);
            if (end == p || !isfinite(v[k])) goto bad;
        }
        if (v[0] < 0 || v[0] > 6 || v[1] < 10 || v[1] > 22000 || fabs(v[2]) > 24 || v[3] < 0.05 || v[3] > 30) goto bad;
        c[b] = eq_coef((int)v[0], v[1], v[2], v[3], RATE);
    }
    pthread_mutex_lock(&eq_lock);
    memcpy(new_coef[which], c, sizeof c);
    eq_changed = 1;
    pthread_mutex_unlock(&eq_lock);
    return;
bad:
    fprintf(stderr, "ungueltiger EQ ignoriert\n");
}

static void *read_commands(void *unused) {
    (void)unused;
    static char line[4096];
    while (fgets(line, sizeof line, stdin)) {
        if (line[0] == 'E') { read_eq(line + 1); continue; }
        if (line[0] == 'R') { atomic_store(&want_rta, atoi(line + 1)); continue; }
        if (line[0] == 'F') {
            int k, a, r;
            if (sscanf(line + 1, "%d %d %d", &k, &a, &r) == 3 && k >= 0 && k < PAIRS) {
                atomic_store(&want_aec[k], a != 0);
                atomic_store(&want_nr[k], r != 0);
            }
            continue;
        }
        if (line[0] != 'G') continue;
        float v[CH * CH];
        char *p = line + 1, *end;
        int n = 0;
        for (; n < CH * CH; n++, p = end) {
            v[n] = strtof(p, &end);
            if (end == p || !isfinite(v[n]) || v[n] < 0 || v[n] > 16) break;
        }
        if (n < CH * CH) { fprintf(stderr, "ungueltige Zeile ignoriert\n"); continue; }
        for (n = 0; n < CH * CH; n++) atomic_store_explicit(&target[n], v[n], memory_order_relaxed);
    }
    _exit(0);
}

static snd_pcm_t *open_pcm(const char *dev, snd_pcm_stream_t dir) {
    snd_pcm_t *pcm;
    snd_pcm_hw_params_t *hw;
    snd_pcm_sw_params_t *sw;
    snd_pcm_uframes_t period = PERIOD, buffer = BUFFER, boundary;
    int e;
    if ((e = snd_pcm_open(&pcm, dev, dir, 0)) < 0) die("oeffnen", e);
    snd_pcm_hw_params_alloca(&hw);
    snd_pcm_hw_params_any(pcm, hw);
    if ((e = snd_pcm_hw_params_set_access(pcm, hw, SND_PCM_ACCESS_RW_INTERLEAVED)) < 0 ||
        (e = snd_pcm_hw_params_set_format(pcm, hw, SND_PCM_FORMAT_S32_LE)) < 0 ||
        (e = snd_pcm_hw_params_set_channels(pcm, hw, CH)) < 0 ||
        (e = snd_pcm_hw_params_set_rate(pcm, hw, RATE, 0)) < 0 ||
        (e = snd_pcm_hw_params_set_period_size_near(pcm, hw, &period, NULL)) < 0 ||
        (e = snd_pcm_hw_params_set_buffer_size_near(pcm, hw, &buffer)) < 0 ||
        (e = snd_pcm_hw_params(pcm, hw)) < 0) die("einstellen (Dante-Uhr vorhanden?)", e);
    /* Beide Richtungen werden von Hand gestartet. */
    snd_pcm_sw_params_alloca(&sw);
    snd_pcm_sw_params_current(pcm, sw);
    snd_pcm_sw_params_get_boundary(sw, &boundary);
    snd_pcm_sw_params_set_start_threshold(pcm, sw, boundary);
    snd_pcm_sw_params_set_avail_min(pcm, sw, PERIOD);
    if ((e = snd_pcm_sw_params(pcm, sw)) < 0) die("sw_params", e);
    return pcm;
}

static int start_streams(snd_pcm_t *in, snd_pcm_t *out) {
    static const int32_t silence[PREFILL * CH];
    int e;
    /* Nach dem Oeffnen sind beide schon bereit; nochmals vorbereiten bringt Inferno durcheinander. */
    if (snd_pcm_state(in) != SND_PCM_STATE_PREPARED || snd_pcm_state(out) != SND_PCM_STATE_PREPARED) {
        snd_pcm_drop(in);
        snd_pcm_drop(out);
        if ((e = snd_pcm_prepare(in)) < 0 || (e = snd_pcm_prepare(out)) < 0) return e;
    }
    snd_pcm_sframes_t w = snd_pcm_writei(out, silence, PREFILL);
    if (w != PREFILL) return w < 0 ? (int)w : -EIO;
    if ((e = snd_pcm_start(in)) < 0) return e;
    return snd_pcm_start(out);
}

static int read_block(snd_pcm_t *in, int32_t *buf) {
    for (int got = 0; got < BLOCK;) {
        snd_pcm_sframes_t r = snd_pcm_readi(in, buf + got * CH, BLOCK - got);
        if (r < 0) return (int)r;
        got += (int)r;
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *dev = argc > 1 ? argv[1] : "inferno";
    static int32_t ib[BLOCK * CH], ob[BLOCK * CH];
    static float x[CH][BLOCK], y[CH][BLOCK], heard[CH][BLOCK], gain[CH * CH];
    static Eq eq[2 * PAIRS];
    static Aec *aec[PAIRS];
    static DenoiseState *nr[CH];
    static Rta rta[2 * PAIRS];
    unsigned rta_turn = 0;
    int aec_on[PAIRS] = {0}, nr_on[PAIRS] = {0};
    float in_peak[CH] = {0}, out_peak[CH] = {0};
    unsigned clipped = 0, restarts = 0, since_report = 0;
    pthread_t thread;

    setvbuf(stdout, NULL, _IOLBF, 0);
    for (int k = 0; k < 2 * PAIRS; k++) {
        eq_init(&eq[k]);
        for (int b = 0; b < BANDS; b++) new_coef[k][b] = FLAT;
    }
    rta_init();
    for (int k = 0; k < PAIRS; k++) aec[k] = aec_neu();
    for (int c = 0; c < CH; c++) nr[c] = rnnoise_create(NULL);
    snd_pcm_t *in = open_pcm(dev, SND_PCM_STREAM_CAPTURE);
    snd_pcm_t *out = open_pcm(dev, SND_PCM_STREAM_PLAYBACK);
    int e = start_streams(in, out);
    if (e < 0) die("starten", e);
    if (pthread_create(&thread, NULL, read_commands, NULL)) return 1;

    for (;;) {
        e = read_block(in, ib);
        if (e == 0) {
            if (pthread_mutex_trylock(&eq_lock) == 0) {
                if (eq_changed) for (int k = 0; k < 2 * PAIRS; k++) memcpy(eq[k].target, new_coef[k], sizeof new_coef[k]);
                eq_changed = 0;
                pthread_mutex_unlock(&eq_lock);
            }
            for (int c = 0; c < CH; c++)
                for (int f = 0; f < BLOCK; f++) {
                    x[c][f] = ib[f * CH + c] / 2147483648.0f;
                    if (fabsf(x[c][f]) > in_peak[c]) in_peak[c] = fabsf(x[c][f]);
                }
            for (int k = 0; k < PAIRS; k++) {
                float *const pair[2] = {x[2 * k], x[2 * k + 1]};
                float *const ref[2] = {heard[2 * k], heard[2 * k + 1]};
                int a = atomic_load(&want_aec[k]), r = atomic_load(&want_nr[k]);
                if (a && !aec_on[k]) aec_reset(aec[k]);
                if (r && !nr_on[k]) for (int s = 0; s < 2; s++) rnnoise_init(nr[2 * k + s], NULL);
                aec_on[k] = a;
                nr_on[k] = r;
                if (a) aec_block(aec[k], pair, ref);
                if (r) for (int s = 0; s < 2; s++) {
                    for (int f = 0; f < BLOCK; f++) pair[s][f] *= 32768; /* RNNoise rechnet in 16-Bit-Werten */
                    rnnoise_process_frame(nr[2 * k + s], pair[s], pair[s]);
                    for (int f = 0; f < BLOCK; f++) pair[s][f] /= 32768;
                }
                eq_block(&eq[k], pair, BLOCK);
            }
            memset(y, 0, sizeof y);
            for (int i = 0; i < CH; i++)
                for (int o = 0; o < CH; o++) {
                    float g = gain[i * CH + o], t = atomic_load_explicit(&target[i * CH + o], memory_order_relaxed);
                    if (g == 0 && t == 0) continue;
                    float step = (t - g) / BLOCK; /* weiche Uebergaenge gegen Knackser */
                    for (int f = 0; f < BLOCK; f++) y[o][f] += x[i][f] * (g += step);
                    gain[i * CH + o] = t;
                }
            for (int k = 0; k < PAIRS; k++) eq_block(&eq[PAIRS + k], (float *const[2]){y[2 * k], y[2 * k + 1]}, BLOCK);
            int mask = atomic_load(&want_rta);
            for (int k = 0; k < 2 * PAIRS; k++) {
                float (*src)[BLOCK] = k < PAIRS ? &x[2 * k] : &y[2 * (k - PAIRS)];
                if (mask >> k & 1) rta_add(&rta[k], (float *const[2]){src[0], src[1]}, BLOCK);
            }
            for (int o = 0; o < CH; o++)
                for (int f = 0; f < BLOCK; f++) {
                    float v = y[o][f], a = fabsf(v);
                    if (a > out_peak[o]) out_peak[o] = a;
                    if (a >= 1) { clipped |= 1u << o; v = v < 0 ? -1 : 1; }
                    heard[o][f] = v;
                    ob[f * CH + o] = (int32_t)(v * 2147483647.0);
                }
            snd_pcm_sframes_t w = snd_pcm_writei(out, ob, BLOCK);
            if (w != BLOCK) e = w < 0 ? (int)w : -EIO;
            /* hoechstens ein Spektrum je Block, damit die Last gleichmaessig bleibt */
            unsigned k = rta_turn++ % (2 * PAIRS);
            if (mask >> k & 1) {
                float db[RTA_BANDS];
                rta_bands(&rta[k], RATE, db);
                printf("R %u", k);
                for (int b = 0; b < RTA_BANDS; b++) printf(" %.1f", db[b]);
                printf("\n");
            }
        }
        if (e < 0) {
            fprintf(stderr, "Aussetzer (%s), starte Ton neu\n", snd_strerror(e));
            restarts++;
            if ((e = start_streams(in, out)) < 0) die("neu starten", e);
            continue;
        }
        since_report += BLOCK;
        if (since_report >= RATE / 15) {
            printf("M");
            for (int i = 0; i < CH; i++) printf(" %.6f", in_peak[i]);
            for (int o = 0; o < CH; o++) printf(" %.6f", out_peak[o]);
            printf(" %u %u\n", clipped, restarts);
            memset(in_peak, 0, sizeof in_peak);
            memset(out_peak, 0, sizeof out_peak);
            clipped = since_report = 0;
        }
    }
}
