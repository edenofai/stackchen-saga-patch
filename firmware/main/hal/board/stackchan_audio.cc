#include "stackchan_audio.h"
#include "application.h"
#include <hal/hal.h>
#include <stackchan/stackchan.h>
#include <esp_log.h>
#include <esp_timer.h>
#include <algorithm>
#include <atomic>

namespace {

// The 20 ms servo task takes the angle and its listening interval together.
struct PendingTurn {
    int degrees;
    uint32_t sequence;
};
std::atomic<PendingTurn> pending_turn{};

}  // namespace

int StackChanAudioCodec::Read(int16_t* dest, int samples)
{
    if (samples % 2 != 0) return 0;
    auto& app = Application::GetInstance();
    for (int pos = 0; pos < samples;) {
        const int frames = std::min((samples - pos) / 2, stackchan::audio::VoiceTurn::MaxFrames);
        if (CoreS3AudioCodec::Read(raw_.data(), 4 * frames) != 4 * frames) return 0;
        if (app.GetDeviceState() == kDeviceStateListening) {
            const auto sequence = app.GetListeningSequence();
            if (sequence != listening_sequence_) {
                listening_sequence_ = sequence;
                turn_.reset();
            }
            if (!turn_.turn_requested()) {
                const uint32_t now = esp_timer_get_time() / 1000;
                const bool playback = !app.GetAudioService().IsPlaybackIdle();
                const int turn = turn_.observe(raw_.data(), frames, now, app.IsVoiceDetected(), playback);
                if (turn) pending_turn.store({turn, sequence});
            }
        }

        // Preserve the mic/reference pair consumed by the existing voice front end.
        for (int i = 0; i < frames; ++i) {
            dest[pos++] = raw_[4 * i];
            dest[pos++] = raw_[4 * i + 1];
        }
    }
    return samples;
}

void apply_voice_turn()
{
    const auto turn = pending_turn.exchange({});
    if (turn.degrees == 0) return;
    auto& app = Application::GetInstance();
    LvglLockGuard lock;
    auto& motion = GetStackChan().motion();
    int yaw;
    if (motion.isModifyLocked() || motion.isMoving() || !motion.yawServo().readMeasuredAngle(yaw)) return;
    if (app.GetDeviceState() != kDeviceStateListening ||
        turn.sequence != app.GetListeningSequence() ||
        !app.GetAudioService().IsPlaybackIdle()) return;
    const auto limits = motion.yawServo().getAngleLimit();
    const int target = std::clamp(yaw + turn.degrees * 10, limits.x, limits.y);
    motion.moveYawWithSpeed(target, 150);
    ESP_LOGI("VoiceTurn", "speech onset yaw %.1f -> %.1f", yaw / 10.0, target / 10.0);
}
