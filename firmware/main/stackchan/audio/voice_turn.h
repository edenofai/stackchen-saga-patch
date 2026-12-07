#pragma once

#include <array>
#include <cstdint>
#include <optional>

namespace stackchan::audio {

class VoiceTurn {
public:
    // Four physical TDM slots per frame at 24 kHz. Positive yaw turns the head to its right.
    static constexpr int MaxFrames = 240;
    int observe(const int16_t* slots, int frames, uint32_t now_ms, bool speech, bool playing);
    bool turn_requested() const { return turn_requested_; }
    void reset();

private:
    struct Band {
        float right_power, left_power;
        float cross_real, cross_imag;
    };
    std::array<Band, 6> bands_{};
    int quiet_frames_ = 0;
    int speech_frames_ = 0;
    bool turn_requested_ = false;
    bool wait_for_pause_ = false;
    std::optional<uint32_t> last_speech_ms_, playback_ms_;

    void clear_evidence();
    bool add_speech(const int16_t* slots, int frames);
    std::optional<float> direction() const;
};

}  // namespace stackchan::audio
