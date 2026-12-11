/* SPDX-License-Identifier: MIT */
#include <stackchan/avatar/skins/saga/eye_art.h>
#include <algorithm>
#include <array>
#include <cstdlib>
#include <iostream>
#include <set>

using namespace stackchan::avatar;
using namespace stackchan::avatar::eye;

namespace {

void Check(bool ok, const char* label)
{
    if (!ok) {
        std::cerr << label << '\n';
        std::exit(1);
    }
}

using Image = std::array<uint8_t, kTile * kTile>;

Image Render(const Frame& frame)
{
    Image image{};
    const auto box = Draw(frame, image.data(), kTile);
    Check(box.left > 0 && box.top > 0 && box.right < kTile && box.bottom < kTile, "eye clipped by its tile");
    Check(std::count_if(image.begin(), image.end(), [](int a) { return a > 100; }) > 30, "empty eye");
    return image;
}

}  // namespace

int main()
{
    std::set<Image> resting;
    for (auto mood :
         {Emotion::Neutral, Emotion::Happy, Emotion::Angry, Emotion::Sad, Emotion::Doubt, Emotion::Sleepy}) {
        const auto rest = Sample(mood, true, 0);
        resting.insert(Render(rest));
        Check(Sample(mood, true, 1800) == rest, "entry gesture must settle");
        for (uint32_t ms = 0; ms <= 6800; ms += 40) {
            Render(Sample(mood, false, ms));
            Render(Sample(mood, true, ms));
        }
    }
    Check(resting.size() == 6, "all six poses must be distinct without the mouth");
    const auto happy = Sample(Emotion::Happy, true, 200);
    Check(happy.gesture == 255 && Render(happy) != Render(Sample(Emotion::Happy, true, 0)), "smiling squint");
    const auto left = Sample(Emotion::Sleepy, true, 320), right = Sample(Emotion::Sleepy, false, 320);
    Check(left.gesture > right.gesture && right.gesture > 0, "sleepy eyelids stagger");
    const auto sad = Sample(Emotion::Sad, true, 120);
    Check(
        sad.gesture > Sample(Emotion::Sad, true, 360).gesture && sad.gesture > Sample(Emotion::Sad, false, 120).gesture,
        "quiver decays and the far lid trails");
    const auto still = Render(Sample(Emotion::Sad, true, 0)), quiver = Render(sad);
    Check(still != quiver && std::equal(still.begin(), still.begin() + kTile * 15, quiver.begin(),
                                         [](int a, int b) { return std::abs(a-b) <= 20; }),
          "sad lower lid quivers, top of eye stays still");
    for (bool leftEye : {false, true}) {
        const auto open = Sample(Emotion::Neutral, leftEye, 0);
        for (uint32_t onset : {5200u, 10800u}) {
            Check(Sample(Emotion::Neutral, leftEye, onset) == open, "neutral starts each blink open");
            Check(Sample(Emotion::Neutral, leftEye, onset + 40).blink > 0 &&
                      Sample(Emotion::Neutral, leftEye, onset + 80).blink == 255, "neutral blink eases shut");
            Check(Sample(Emotion::Neutral, leftEye, onset + 280) == open, "neutral blink reopens");
        }
        for (auto mood : {Emotion::Happy, Emotion::Angry, Emotion::Sad, Emotion::Doubt, Emotion::Sleepy}) {
            const auto rest = Sample(mood, leftEye, 0);
            for (uint32_t ms = 1520; ms <= 20000; ms += 40)
                Check(Sample(mood, leftEye, ms) == rest, "non-neutral eyes hold after entry");
        }
        const auto thinking = Sample(Emotion::Doubt, leftEye, 0);
        Check(Sample(Emotion::Doubt, leftEye, 5280, 0, 4, 4) == thinking, "thinking ignores blink and idle gaze");
        const auto im = Render(thinking);
        // Both dark pupils are in the upper-left quadrant, including the mirrored right eye.
        Check(im[(kTile / 2 - 4) * kTile + kTile / 2 - 6] < 10 && im[(kTile / 2 + 3) * kTile + kTile / 2 + 6] > 230,
              "thinking pupil direction");
    }
    Check(Render(Sample(Emotion::Neutral, true, 0, 100, 3, -2)) != Render(Sample(Emotion::Neutral, true, 0)),
          "ordinary gaze moves the pupil");
}
