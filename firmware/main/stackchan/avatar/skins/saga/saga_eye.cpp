/* SPDX-License-Identifier: MIT */
#include "saga.h"
#include <esp_timer.h>

namespace stackchan::avatar {

namespace {

uint32_t Millis()
{
    return static_cast<uint32_t>(esp_timer_get_time() / 1000);
}

}  // namespace

SagaEye::SagaEye(lv_obj_t* parent, bool left, uint32_t now)
    : _layer(parent, 160 - eye::kTile / 2, 120 - eye::kTile / 2, eye::kTile, eye::kTile),
      _left(left),
      _line(eye::Settled(Emotion::Neutral, left, now))
{
    _weight = 100;
    _update();
}

void SagaEye::setEmotion(const Emotion& emotion)
{
    if (getIgnoreEmotion() || emotion == _line.to) return;
    _line = eye::Change(_line, emotion, _left, Millis());
    _update();
}

void SagaEye::setVisible(bool visible)
{
    Element::setVisible(visible);
    if (visible) _update();
    _layer.setHidden(!visible);
}

void SagaEye::_update()
{
    if (!_visible) return;
    const uint32_t now = Millis();
    const auto frame   = eye::Sample(_line, _left, now, _weight, _position.x / 25, _position.y / 25);
    const bool held    = frame.emotion == Emotion::Doubt;  // thinking keeps its own gaze and size
    const auto center  = eye::Center(_line, _left, now);
    const int x        = static_cast<int>(center.x) - 160 + (held ? 0 : _position.x * 16 / 100);
    const int y        = static_cast<int>(center.y) - 120 + (held ? 0 : _position.y * 16 / 100);
    if (x != _x || y != _y) {
        _layer.move(x, y);
        _x = x;
        _y = y;
    }
    const int scale = held ? 256 : 256 + _size * 154 / 100;
    const int turn  = held ? 0 : _rotation;
    if (scale != _scale || turn != _turn) {
        _layer.setTransform(scale, turn);
        _scale = scale;
        _turn  = turn;
    }
    if (!_dirty && frame == _drawn) return;
    const auto before = _box;
    _layer.clear(before);
    _box = eye::Draw(frame, _layer.pixels(), _layer.stride());
    _layer.redraw(before);
    _layer.redraw(_box);
    _drawn = frame;
    _dirty = false;
}

}  // namespace stackchan::avatar
