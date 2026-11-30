// Full-duplex ALSA device (blocking, S32_LE). Hardware path: NOT yet verified on I2S hardware.
#include "anc/hal.h"
#ifdef ANC_WITH_ALSA
#include <alsa/asoundlib.h>
#include <algorithm>
#include <cstring>

namespace anc {
namespace {
class AlsaDevice : public AudioDevice {
public:
    explicit AlsaDevice(const AlsaConfig& c) : c_(c) {}
    ~AlsaDevice() override { if (cap_) snd_pcm_close(cap_); if (pb_) snd_pcm_close(pb_); }

    bool open(std::string* err) {
        if (!setup(&cap_, c_.capture_dev, SND_PCM_STREAM_CAPTURE, c_.cap_channels, err)) return false;
        if (!setup(&pb_, c_.playback_dev, SND_PCM_STREAM_PLAYBACK, c_.play_channels, err)) return false;
        if (c_.capture_dev == c_.playback_dev) snd_pcm_link(cap_, pb_);   // start together when same card
        cbuf_.assign((size_t)c_.block * c_.cap_channels, 0);
        pbuf_.assign((size_t)c_.block * c_.play_channels, 0);
        // prime playback with `periods` of silence so capture/playback stay aligned
        for (int i = 0; i < c_.periods; ++i) if (snd_pcm_writei(pb_, pbuf_.data(), c_.block) < 0) { *err = "prime failed"; return false; }
        if (snd_pcm_state(cap_) != SND_PCM_STATE_RUNNING) snd_pcm_start(cap_);
        return true;
    }
    bool readwrite(const float* play, float* ref, float* err, int frames) override {
        if (frames != c_.block) return false;
        // playback first (keeps the DAC fed), then capture
        std::fill(pbuf_.begin(), pbuf_.end(), 0);
        for (int n = 0; n < frames; ++n) {
            float v = std::max(-1.f, std::min(1.f, play[n]));
            pbuf_[(size_t)n * c_.play_channels + c_.out_ch] = (int32_t)(v * c_.out_scale);
        }
        if (!xfer(true, pbuf_.data())) return false;
        if (!xfer(false, cbuf_.data())) return false;
        for (int n = 0; n < frames; ++n) {
            ref[n] = (float)cbuf_[(size_t)n * c_.cap_channels + c_.ref_ch] * c_.in_scale;
            err[n] = (float)cbuf_[(size_t)n * c_.cap_channels + c_.err_ch] * c_.in_scale;
        }
        ++st_.periods;
        return true;
    }
    const char* source() const override { return "hardware"; }
    int sample_rate() const override { return c_.fs; }
    int block_size() const override { return c_.block; }
    DeviceStats stats() const override { return st_; }
private:
    bool setup(snd_pcm_t** h, const std::string& name, snd_pcm_stream_t dir, int ch, std::string* err) {
        int r = snd_pcm_open(h, name.c_str(), dir, 0);
        if (r < 0) { *err = name + ": " + snd_strerror(r); return false; }
        snd_pcm_hw_params_t* hw; snd_pcm_hw_params_alloca(&hw);
        snd_pcm_hw_params_any(*h, hw);
        unsigned rate = c_.fs; snd_pcm_uframes_t period = c_.block, buf = (snd_pcm_uframes_t)c_.block * c_.periods;
        if ((r = snd_pcm_hw_params_set_access(*h, hw, SND_PCM_ACCESS_RW_INTERLEAVED)) < 0 ||
            (r = snd_pcm_hw_params_set_format(*h, hw, SND_PCM_FORMAT_S32_LE)) < 0 ||
            (r = snd_pcm_hw_params_set_channels(*h, hw, ch)) < 0 ||
            (r = snd_pcm_hw_params_set_rate_near(*h, hw, &rate, nullptr)) < 0 ||
            (r = snd_pcm_hw_params_set_period_size_near(*h, hw, &period, nullptr)) < 0 ||
            (r = snd_pcm_hw_params_set_buffer_size_near(*h, hw, &buf)) < 0 ||
            (r = snd_pcm_hw_params(*h, hw)) < 0) { *err = name + ": hw_params: " + snd_strerror(r); return false; }
        if ((int)rate != c_.fs || (int)period != c_.block) {      // never silently run with different settings
            *err = name + ": device granted rate=" + std::to_string(rate) + " period=" + std::to_string(period) + ", wanted " +
                   std::to_string(c_.fs) + "/" + std::to_string(c_.block); return false; }
        return true;
    }
    bool xfer(bool write, int32_t* data) {
        snd_pcm_t* h = write ? pb_ : cap_;
        int left = c_.block; int32_t* p = data; int chn = write ? c_.play_channels : c_.cap_channels;
        while (left > 0) {
            snd_pcm_sframes_t r = write ? snd_pcm_writei(h, p, left) : snd_pcm_readi(h, p, left);
            if (r == -EPIPE || r == -ESTRPIPE) { ++st_.xruns; snd_pcm_recover(h, (int)r, 1); if (!write) std::fill(cbuf_.begin(), cbuf_.end(), 0); return true; }
            if (r < 0) return false;
            left -= (int)r; p += (size_t)r * chn;
        }
        return true;
    }
    AlsaConfig c_; snd_pcm_t *cap_ = nullptr, *pb_ = nullptr;
    std::vector<int32_t> cbuf_, pbuf_; DeviceStats st_;
};
}  // namespace

std::unique_ptr<AudioDevice> make_alsa_device(const AlsaConfig& c, std::string* error) {
    auto d = std::make_unique<AlsaDevice>(c);
    if (!d->open(error)) return nullptr;
    return d;
}
}  // namespace anc
#else
namespace anc {
std::unique_ptr<AudioDevice> make_alsa_device(const AlsaConfig&, std::string* error) { *error = "built without ALSA"; return nullptr; }
}
#endif
