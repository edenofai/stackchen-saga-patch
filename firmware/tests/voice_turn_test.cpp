#include <stackchan/audio/voice_turn.h>
#include <array>
#include <cstdint>
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <random>

using stackchan::audio::VoiceTurn;
using Block = std::array<int16_t, 4 * VoiceTurn::MaxFrames>;

static Block sound(int delay, bool unrelated = false)
{
    std::minstd_rand rng(71);
    std::array<int16_t, VoiceTurn::MaxFrames + 8> source;
    for (auto& value : source) value = static_cast<int>(rng() % 6000) - 3000;
    Block data{};
    for (int i = 0; i < VoiceTurn::MaxFrames; ++i) {
        data[4 * i] = source[i + 4];
        data[4 * i + 2] = unrelated ? static_cast<int>(rng() % 6000) - 3000 : source[i + 4 - delay] / 2;
    }
    return data;
}

// A reflected 4 kHz component can have the opposite lag from the speech harmonics.
static Block reflected_speech(int delay)
{
    Block block{};
    constexpr double cycle = 6.283185307179586 / 24000;
    for (int i = 0; i < VoiceTurn::MaxFrames; ++i) {
        for (int c : {0, 2}) {
            const int lag = c == 2 ? delay : 0;
            double value = 4000 * std::sin(4000 * cycle * (i + lag));
            for (int hz = 400; hz <= 1400; hz += 200)
                value += 350 * std::cos(hz * cycle * (i - lag));
            block[4 * i + c] = static_cast<int16_t>(value);
        }
    }
    return block;
}

int main()
{
    VoiceTurn turn;
    uint32_t now = 0;
    auto run = [&](const Block& block, int ticks, bool vad, int expected_sign, bool playing = false,
                   int frames = VoiceTurn::MaxFrames) {
        int moves = 0;
        for (int i = 0; i < ticks; ++i, now += frames / 24) {
            int yaw = turn.observe(block.data(), frames, now, vad, playing);
            if (yaw) {
                if (yaw * expected_sign <= 0 || std::abs(yaw) > 55) {
                    std::cerr << "At " << now << " ms expected sign " << expected_sign << ", got " << yaw << " degrees\n";
                    std::exit(1);
                }
                ++moves;
            }
        }
        if (moves != (expected_sign != 0)) {
            std::cerr << "At " << now << " ms expected " << (expected_sign != 0) << " turns, got " << moves << '\n';
            std::exit(1);
        }
    };
    const auto right = sound(1), left = sound(-1), center = sound(0), noise = sound(0, true);
    const Block silence{};
    auto arm = [&] { run(silence, 5, false, 0); };
    arm();
    run(right, 30, false, 0);
    run(right, 85, true, 1);
    run(silence, 20, false, 0);
    run(left, 40, true, 0);
    turn.reset();  // Next listening interval.
    arm();
    run(left, 80, true, -1);
    turn.reset();
    arm();
    run(center, 30, true, 0);
    run(left, 30, true, 0);
    run(silence, 20, true, 0);  // VAD stays high during a real acoustic pause.
    run(right, 40, true, 1);
    run(silence, 20, true, 0);
    run(left, 40, true, 0);  // An actual turn stays latched.
    turn.reset();
    arm();
    run(noise, 40, true, 0);
    run(right, 30, true, 1);
    turn.reset();
    auto quiet = right;
    for (auto& sample : quiet) sample /= 128;
    run(quiet, 120, true, 0);
    run(right, 30, true, 1);
    for (int frames : {120, 240}) {
        turn.reset();
        arm();
        auto centered = reflected_speech(0);
        run(centered, 60, true, 0, false, frames);
        run(silence, 20, true, 0);
        for (int i = 0; i < VoiceTurn::MaxFrames; ++i) centered[4 * i + 2] *= 0.997f;
        run(centered, 60, true, 0, false, frames);
    }
    turn.reset();
    arm();
    run(reflected_speech(1), 35, true, 1);
    turn.reset();
    arm();
    run(reflected_speech(-1), 35, true, -1);
    turn.reset();
    auto playback = left;
    for (int i = 0; i < VoiceTurn::MaxFrames; ++i) playback[4 * i + 1] = 1200;
    run(playback, 40, true, 0);
    run(left, 10, true, 0);
    run(right, 30, true, 0);  // Loud residual audio cannot arm a turn.
    arm();
    run(right, 30, true, 1);
    turn.reset();
    arm();
    run(left, 40, true, 0, true);  // Queued playback with a quiet reference.
    run(silence, 30, true, 0);
    run(left, 30, true, -1);
}
