// Echofilter (WebRTC AEC3) fuer ein Stereopaar, Bloecke zu 480 Werten bei 48 kHz.
#include <modules/audio_processing/include/audio_processing.h>
#include "aec.h"

struct Aec { rtc::scoped_refptr<webrtc::AudioProcessing> apm; };

extern "C" Aec *aec_neu(void) {
    auto *a = new Aec{webrtc::AudioProcessingBuilder().Create()};
    webrtc::AudioProcessing::Config c;
    c.pipeline.maximum_internal_processing_rate = 48000;
    c.pipeline.multi_channel_render = true;
    c.pipeline.multi_channel_capture = true;
    c.echo_canceller.enabled = true;
    c.echo_canceller.mobile_mode = false;
    c.high_pass_filter.enabled = true;
    a->apm->ApplyConfig(c);
    aec_reset(a);
    return a;
}
extern "C" void aec_reset(Aec *a) {
    const webrtc::StreamConfig s(48000, 2);
    a->apm->Initialize({{s, s, s, s}});
}
extern "C" int aec_block(Aec *a, float *const mikro[2], float *const gehoert[2]) {
    const webrtc::StreamConfig s(48000, 2);
    int e = a->apm->ProcessReverseStream(gehoert, s, s, gehoert);
    if (e) return e;
    a->apm->set_stream_delay_ms(80);  // nur ein Startwert, WebRTC misst selbst nach
    return a->apm->ProcessStream(mikro, s, s, mikro);
}
