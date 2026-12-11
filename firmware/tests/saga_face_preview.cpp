/* Render a 320 x 240 resting mouth and an eye-animation frame with the firmware rasterizer.
 * Usage: saga_face_preview neutral|happy|angry|sad|sleepy|thinking elapsed_ms > frame.pgm
 * SPDX-License-Identifier: MIT
 */
#include <stackchan/avatar/skins/saga/eye_art.h>
#include <algorithm>
#include <array>
#include <charconv>
#include <cstdio>
#include <string_view>

using namespace stackchan::avatar;
using namespace stackchan::lipsync;

int main(int argc, char** argv)
{
    constexpr std::array<std::string_view, 6> names{"neutral", "happy", "angry", "sad", "thinking", "sleepy"};
    if (argc != 3) return 1;
    const auto found = std::find(names.begin(), names.end(), argv[1]);
    if (found == names.end()) return 1;
    uint32_t elapsed;
    const std::string_view time = argv[2];
    const auto end              = time.data() + time.size();
    const auto parsed           = std::from_chars(time.data(), end, elapsed);
    if (parsed.ec != std::errc{} || parsed.ptr != end) return 1;
    const auto mood = static_cast<Emotion>(found - names.begin());
    std::array<uint8_t, 320 * 240> screen{};
    for (bool left : {true, false}) {
        const auto frame  = eye::Sample(mood, left, elapsed);
        const auto center = eye::Center(frame);
        std::array<uint8_t, eye::kTile * eye::kTile> tile{};
        eye::Draw(frame, tile.data(), eye::kTile);
        const int x = static_cast<int>(center.x) - eye::kTile / 2;
        const int y = static_cast<int>(center.y) - eye::kTile / 2;
        for (int row = 0; row < eye::kTile; ++row)
            std::copy_n(tile.data() + row * eye::kTile, eye::kTile, screen.data() + (y + row) * 320 + x);
    }
    Point points[kMouthPoints];
    MouthOutline(MouthGoal(Viseme::Rest, static_cast<Mood>(mood)), {160, 146}, points);
    Fill(points, kMouthPoints, screen.data(), 320, 240);
    std::printf("P5\n320 240\n255\n");
    return std::fwrite(screen.data(), 1, screen.size(), stdout) == screen.size() ? 0 : 1;
}
