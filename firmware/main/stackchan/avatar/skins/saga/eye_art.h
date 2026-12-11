/* SPDX-License-Identifier: MIT */
#pragma once

#include "../../avatar/elements/emotion.h"
#include <stackchan/lipsync/face.h>

namespace stackchan::avatar::eye {

constexpr int kTile = 48;

struct Frame {
    Emotion emotion;
    bool left;
    int gesture, blink;  // 0..255
    int gazeX, gazeY;    // pupil offset in screen pixels

    bool operator==(const Frame& other) const
    {
        return emotion == other.emotion && left == other.left && gesture == other.gesture && blink == other.blink &&
               gazeX == other.gazeX && gazeY == other.gazeY;
    }
};

// Elapsed time drives Neutral's idle blink or the selected expression's one-time gesture.
Frame Sample(Emotion emotion, bool left, uint32_t elapsedMs, int weight = 100, int gazeX = 0, int gazeY = 0);
lipsync::Point Center(const Frame& frame);
// Clear the previous footprint before drawing into the tile.
lipsync::Box Draw(const Frame& frame, uint8_t* pixels, int stride);

}  // namespace stackchan::avatar::eye
