/* SPDX-License-Identifier: MIT */
#include "eye_art.h"
#include <algorithm>
#include <cmath>

namespace stackchan::avatar::eye {
using lipsync::Point;
namespace {

// Each contour begins at the outer corner, with positive x toward the nose.
// The start point is followed by three control points per cubic segment.
struct Contour {
    int segments;
    Point points[16];
};

// clang-format off
constexpr Contour kNeutral = {4, {
    {-16, 1},
    {-16, -9}, {-11, -17}, {-1, -17},
    {9, -18}, {16, -11}, {16, 0},
    {17, 10}, {10, 17}, {1, 17},
    {-10, 18}, {-16, 11}, {-16, 1},
}};
constexpr Contour kHappy = {5, {
    {-22, 4},
    {-22, -2}, {-15, -14}, {-5, -16},
    {6, -18}, {16, -9}, {19, 1},
    {20, 6}, {17, 8}, {14, 4},
    {7, -4}, {0, -10}, {-8, -6},
    {-15, -4}, {-20, 9}, {-22, 4},
}};
constexpr Contour kAngry = {4, {
    {-19, -12},
    {-19, -15}, {-12, -13}, {-3, -9},
    {5, -5}, {12, -1}, {18, 0},
    {18, 8}, {10, 13}, {1, 13},
    {-11, 13}, {-19, 4}, {-19, -12},
}};
constexpr Contour kSad = {4, {
    {-17, 3},
    {-16, -1}, {-7, 0}, {0, -6},
    {6, -11}, {9, -15}, {13, -14},
    {18, -11}, {18, 8}, {7, 15},
    {-5, 22}, {-20, 14}, {-17, 3},
}};
constexpr Contour kSleepy = {4, {
    {-15.5, 8},
    {-15.5, 5.8}, {-11, 5.7}, {-6, 5.6},
    {2, 5.4}, {14.5, 2.5}, {15.5, 5.7},
    {17, 10}, {9, 16}, {2, 16},
    {-6, 16.5}, {-15.5, 13}, {-15.5, 8},
}};
constexpr Contour kCurious = {4, {
    {-16, 0},
    {-16, -11}, {-10, -18}, {0, -18},
    {10, -18}, {16, -10}, {16, 0},
    {16, 11}, {9, 17}, {0, 17},
    {-10, 17}, {-16, 11}, {-16, 0},
}};
constexpr Contour kSquint = {4, {
    {-18, -1},
    {-16, -8}, {-9, -9}, {-1, -9},
    {8, -9}, {13, -8}, {17, -6},
    {18, 3}, {12, 12}, {2, 13},
    {-9, 14}, {-18, 8}, {-18, -1},
}};
constexpr Contour kHappyGesture = {5, {
    {-21, 3},
    {-20, -3}, {-14, -13}, {-5, -15},
    {5, -17}, {14, -9}, {17, -1},
    {19, 4}, {16, 6}, {13, 3},
    {6, -4}, {0, -11}, {-8, -9},
    {-15, -7}, {-19, 6}, {-21, 3},
}};
constexpr Contour kSadGesture = {4, {
    {-17, 3},
    {-16, -1}, {-7, 0}, {0, -6},
    {6, -11}, {9, -15}, {13, -14},
    {18, -11}, {18, 6}, {7, 11.5},
    {-5, 18}, {-20, 12}, {-17, 3},
}};
constexpr Contour kSleepyGesture = {4, {
    {-17, 1},
    {-17, -1}, {-11, 6}, {-4, 8},
    {4, 11}, {12, 7}, {16, 3},
    {17, 7}, {10, 13}, {2, 14},
    {-7, 15}, {-15, 8}, {-17, 1},
}};

// clang-format on

struct Look {
    const Contour& rest;
    const Contour& gesture;
    float spacing, level;
    float pupilX, pupilY, rx, ry;
};

const Look& LookFor(Emotion mood, bool left)
{
    static constexpr Look looks[] = {
        {kNeutral, kNeutral, 60, 99, 1.2f, 0, 8.7f, 10}, {kHappy, kHappyGesture, 55, 98, 1, -5, 7.2f, 5.8f},
        {kAngry, kAngry, 52, 102, 4.5f, 1, 6.1f, 7.6f},  {kSad, kSadGesture, 59, 101, 2.8f, 6.4f, 9.3f, 10.2f},
        {kSquint, kSquint, 60, 99, 0, 0, 6.8f, 6.9f},    {kSleepy, kSleepyGesture, 59, 101, 0, 9.2f, 7.4f, 5.4f},
    };
    static constexpr Look curious = {kCurious, kCurious, 59, 94, 0, 0, 8.3f, 9.1f};
    if (mood == Emotion::Doubt && !left) return curious;
    return looks[static_cast<int>(mood)];
}

float Ease(float t)
{
    t = std::clamp(t, 0.f, 1.f);
    return t * t * (3 - 2 * t);
}

float Pulse(float t, int close, int reopen, int release)
{
    return Ease(t / close) * (1 - Ease((t - reopen) / release));
}

// One pixel of antialiasing at the ellipse edge. Clip the pupil and catchlight together to the lid.
float Ellipse(float dx, float dy, float rx, float ry)
{
    const float x = dx / rx, y = dy / ry;
    return std::clamp(.5f + (1 - x * x - y * y) * std::min(rx, ry) * .5f, 0.f, 1.f);
}

}  // namespace

Frame Sample(Emotion mood, bool left, uint32_t elapsedMs, int weight, int gazeX, int gazeY)
{
    if (mood == Emotion::Doubt) return {mood, left, 0, 0, 0, 0};
    const uint32_t t = elapsedMs / 40 * 40;
    float gesture    = 0;
    float blink      = 1.f - std::clamp(weight, 0, 100) / 100.f;
    if (mood == Emotion::Sleepy && t < 1520) {
        gesture = Pulse(static_cast<float>(t) - (left ? 0 : 115), 620, 850, 530);
    } else if (mood == Emotion::Happy && t < 600) {
        gesture = Pulse(t, 180, 255, 340);
    } else if (mood == Emotion::Sad && t < 720) {
        const float dt   = std::max(0.f, static_cast<float>(t) - (left ? 0 : 35));
        const float wave = std::sin(3.14159265f * dt / 245);
        gesture          = wave * wave * (1 - Ease((dt - 110) / 570));
    } else if (mood == Emotion::Neutral && t >= 5200) {
        const uint32_t phase = (t - 5200) % 5600;
        if (phase < 280) blink = std::max(blink, Pulse(phase, 80, 120, 160));
    }
    return {mood, left, static_cast<int>(gesture * 255 + .5f), static_cast<int>(blink * 255 + .5f), gazeX, gazeY};
}

Point Center(const Frame& frame)
{
    const Look& look = LookFor(frame.emotion, frame.left);
    return {160 + (frame.left ? -look.spacing : look.spacing),
            look.level + (frame.emotion == Emotion::Sleepy && frame.left ? 1 : 0)};
}

lipsync::Box Draw(const Frame& frame, uint8_t* pixels, int stride)
{
    const Look& look    = LookFor(frame.emotion, frame.left);
    const float gesture = frame.gesture / 255.f, blink = frame.blink / 255.f;
    const float scale  = frame.emotion == Emotion::Sad ? .90f : 1.f;
    const float sx     = frame.left ? scale : -scale;
    const float sy     = frame.emotion == Emotion::Sleepy && frame.left ? .90f : scale;
    const float lift   = frame.emotion == Emotion::Happy ? -2.5f * gesture : 0;
    const float origin = kTile / 2;

    Point knots[16];
    for (int i = 0; i <= 3 * look.rest.segments; ++i) {
        const Point& a = look.rest.points[i];
        const Point& b = look.gesture.points[i];
        knots[i]       = {a.x + gesture * (b.x - a.x), a.y + gesture * (b.y - a.y)};
    }
    constexpr int steps = 7;
    Point outline[5 * steps];
    int count = 0;
    for (int seg = 0; seg < look.rest.segments; ++seg) {
        const Point* p = &knots[seg * 3];
        for (int i = 0; i < steps; ++i) {
            const float t = static_cast<float>(i) / steps, s = 1 - t;
            const float a = s * s * s, b = 3 * s * s * t, c = 3 * s * t * t, d = t * t * t;
            const float x = a * p[0].x + b * p[1].x + c * p[2].x + d * p[3].x;
            float y       = a * p[0].y + b * p[1].y + c * p[2].y + d * p[3].y;
            // A normal blink finishes as a slim curved lid and reopens to this emotion's contour.
            y += blink * (6.f - .008f * x * x - .91f * y);
            outline[count++] = {origin + sx * x, origin + sy * y + lift};
        }
    }
    const auto box      = lipsync::Fill(outline, count, pixels, stride, kTile);
    const bool thinking = frame.emotion == Emotion::Doubt;
    const float travel  = frame.emotion == Emotion::Happy ? 4 : frame.emotion == Emotion::Sleepy ? -4 : 0;
    const float px      = origin + sx * look.pupilX + (thinking ? -6.7f : frame.gazeX);
    const float py      = origin + sy * (look.pupilY + travel * gesture) + lift + (thinking ? -4.8f : frame.gazeY);
    const float rx = scale * look.rx, ry = sy * look.ry;
    const float glint      = scale * (frame.emotion == Emotion::Sleepy ? 1.35f : 1.9f);
    const float visibility = 1 - Ease((blink - .7f) / .3f);
    if (visibility > 0) {
        for (int y = box.top; y < box.bottom; ++y) {
            for (int x = box.left; x < box.right; ++x) {
                auto& alpha    = pixels[y * stride + x];
                const float dx = x + .5f - px, dy = y + .5f - py;
                if (!alpha || std::abs(dx) > rx + 1 || std::abs(dy) > ry + 1) continue;
                const float pupil = Ellipse(dx, dy, rx, ry);
                const float light = Ellipse(dx + .34f * rx, dy + .35f * ry, glint, glint);
                alpha             = static_cast<uint8_t>(alpha * (1 - visibility * pupil * (1 - light)) + .5f);
            }
        }
    }
    return box;
}

}  // namespace stackchan::avatar::eye
