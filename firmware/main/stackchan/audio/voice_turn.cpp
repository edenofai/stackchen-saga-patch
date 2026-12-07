#include "voice_turn.h"

#include <algorithm>
#include <cmath>
#include <limits>

namespace stackchan::audio {
namespace {

constexpr int sample_rate = 24000;
constexpr float pi = 3.14159265f;
constexpr float quiet_power = 400.0f * 400.0f;
constexpr float level_weight = 0.38f;
constexpr float min_direction_score = 0.15f;

// TDM order on this board is right mic, speaker reference, left mic, unused.
bool has_speaker_reference(const int16_t* slots, int frames)
{
    float energy = 0;
    for (int i = 0; i < frames; ++i) {
        const float ref = slots[4 * i + 1];
        energy += ref * ref;
    }
    return energy > frames * 16.0f * 16.0f;
}

float filtered(const int16_t* p)
{
    return (p[0] - p[20]) + 3 * (p[4] - p[16]) + 2 * (p[8] - p[12]);
}

bool is_quiet(const int16_t* slots, int frames)
{
    float energy = 0;
    for (int i = 0; i < frames - 5; ++i) {
        const float r = filtered(slots + 4 * i), l = filtered(slots + 4 * i + 2);
        energy += r * r + l * l;
    }
    return energy < (frames - 5) * 2 * quiet_power;
}

struct AnalysisBand {
    float omega, cosine, sine, coefficient;
    float center_delay, center_db;
};

// Center offsets in samples and dB from repeated straight-ahead speech captures.
// Higher frequencies produced opposite lag peaks between syllables in both side sweeps.
const auto analysis_bands = [] {
    constexpr std::array<float, 6> center_delay{0.30f, 0.12f, 0.05f, 0.45f, 0.58f, 0.52f};
    constexpr std::array<float, 6> center_db{-0.20f, -0.25f, -0.55f, -0.85f, -0.45f, -0.25f};
    std::array<AnalysisBand, 6> bands{};
    for (size_t b = 0; b < bands.size(); ++b) {
        const float omega = (400 + 200 * b) * (2 * pi / sample_rate);
        const float cosine = std::cos(omega);
        bands[b] = {omega, cosine, std::sin(omega), 2 * cosine, center_delay[b], center_db[b]};
    }
    return bands;
}();

const auto hann = [] {
    std::array<float, VoiceTurn::MaxFrames> weights{};
    for (size_t i = 0; i < weights.size(); ++i)
        weights[i] = 0.5f - 0.5f * std::cos(2 * pi * i / (weights.size() - 1));
    return weights;
}();

}  // namespace

void VoiceTurn::clear_evidence()
{
    bands_ = {};
    speech_frames_ = 0;
    last_speech_ms_.reset();
    wait_for_pause_ = false;
}

void VoiceTurn::reset()
{
    clear_evidence();
    turn_requested_ = false;
    quiet_frames_ = 0;
    playback_ms_.reset();
}

bool VoiceTurn::add_speech(const int16_t* slots, int frames)
{
    struct FilterState {
        float r1, r2, l1, l2;
    };
    std::array<FilterState, analysis_bands.size()> state{};
    const float scale = 4.0f / frames;
    for (int i = 0; i < frames; ++i) {
        const int index = frames == MaxFrames ? i : i * MaxFrames / frames;
        const float w = hann[index] * scale;
        const float right = w * slots[4 * i], left = w * slots[4 * i + 2];
        for (size_t b = 0; b < state.size(); ++b) {
            auto& s = state[b];
            const float coefficient = analysis_bands[b].coefficient;
            const float r = right + coefficient * s.r1 - s.r2;
            const float l = left + coefficient * s.l1 - s.l2;
            s.r2 = s.r1;
            s.r1 = r;
            s.l2 = s.l1;
            s.l1 = l;
        }
    }
    std::array<Band, analysis_bands.size()> block;
    float total_right = 0, total_left = 0, total_cross = 0;
    for (size_t b = 0; b < bands_.size(); ++b) {
        const auto& filter = analysis_bands[b];
        const auto& [r1, r2, l1, l2] = state[b];
        // Both Goertzel outputs have the same phase convention, so it cancels in R * conj(L).
        const float rr = r1 - filter.cosine * r2, ri = filter.sine * r2;
        const float lr = l1 - filter.cosine * l2, li = filter.sine * l2;
        block[b] = {rr * rr + ri * ri, lr * lr + li * li, rr * lr + ri * li, ri * lr - rr * li};
        total_right += block[b].right_power;
        total_left += block[b].left_power;
        total_cross += block[b].cross_real;
    }
    // A shared sound has similar low-frequency waveforms. Exclude quiet gaps and unrelated noise.
    if (std::min(total_right, total_left) < 300 || total_cross < 0.75f * std::sqrt(total_right * total_left)) return false;
    for (size_t b = 0; b < bands_.size(); ++b) {
        bands_[b].right_power += frames * block[b].right_power;
        bands_[b].left_power += frames * block[b].left_power;
        bands_[b].cross_real += frames * block[b].cross_real;
        bands_[b].cross_imag += frames * block[b].cross_imag;
    }
    speech_frames_ += frames;
    return true;
}

std::optional<float> VoiceTurn::direction() const
{
    std::array<float, analysis_bands.size()> votes;
    votes.fill(std::numeric_limits<float>::infinity());
    size_t count = 0;
    for (size_t b = 0; b < bands_.size(); ++b) {
        const auto& band = bands_[b];
        if (std::min(band.right_power, band.left_power) < speech_frames_ * 49.0f) continue;
        const float cross_power = band.cross_real * band.cross_real + band.cross_imag * band.cross_imag;
        if (cross_power < 0.64f * band.left_power * band.right_power || band.cross_real <= 0) continue;
        const auto& cal = analysis_bands[b];
        const float raw_delay = std::atan2(band.cross_imag, band.cross_real) / cal.omega;
        const float delay = raw_delay - cal.center_delay;
        if (std::abs(delay) > 4.0f) continue;  // Reject phase peaks beyond the physical lag search range.
        const float raw_db = 10 * std::log10(band.right_power / band.left_power);
        // Center calibration alone must never create a turn when the microphones agree.
        const float contrast = std::abs(raw_delay) + level_weight * std::abs(raw_db);
        const float db = std::clamp(raw_db - cal.center_db, -1.0f, 1.0f);
        votes[count++] = contrast < min_direction_score ? 0.0f : delay + level_weight * db;
    }
    if (count < 3) return {};
    std::sort(votes.begin(), votes.end());
    const float median = 0.5f * (votes[(count - 1) / 2] + votes[count / 2]);
    const size_t outliers = (count - 1) / 4;
    if ((median > 0 && votes[outliers] < 0) || (median < 0 && votes[count - 1 - outliers] > 0)) return {};
    return median;
}

int VoiceTurn::observe(const int16_t* slots, int frames, uint32_t now_ms, bool speech, bool playing)
{
    if (turn_requested_ || frames <= 0 || frames > MaxFrames) return 0;
    if (playing || has_speaker_reference(slots, frames)) {
        playback_ms_ = now_ms;
        return 0;
    }
    if (playback_ms_) {
        if (now_ms - *playback_ms_ < 160) return 0;
        reset();
    }
    if (frames < 96) return 0;
    if (quiet_frames_ < sample_rate / 20) {
        if (is_quiet(slots, frames)) quiet_frames_ += frames;
        else quiet_frames_ = 0;
        return 0;
    }
    // VAD can remain asserted after playback. Use the microphones to detect the gap
    // between an inconclusive sound and a fresh utterance in the same listening interval.
    if (last_speech_ms_ && now_ms - *last_speech_ms_ >= 160) clear_evidence();
    if (!speech || is_quiet(slots, frames)) return 0;
    last_speech_ms_ = now_ms;
    if (wait_for_pause_ || !add_speech(slots, frames)) return 0;
    if (speech_frames_ < sample_rate / 5) return 0;
    const auto score = direction();
    if (!score || std::abs(*score) < min_direction_score) {
        if (speech_frames_ >= sample_rate / 4) wait_for_pause_ = true;
        return 0;
    }
    turn_requested_ = true;
    return std::lround(std::clamp(*score * 95.0f, -55.0f, 55.0f));
}

}  // namespace stackchan::audio
