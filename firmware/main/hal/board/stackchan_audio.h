#pragma once

#include "cores3_audio_codec.h"
#include <stackchan/audio/voice_turn.h>

class StackChanAudioCodec : public CoreS3AudioCodec {
public:
    using CoreS3AudioCodec::CoreS3AudioCodec;

private:
    uint16_t InputSlotMask() const override { return 0xf; }
    // ADC input numbers and TDM slot numbers have different orders on this board.
    uint16_t MicrophoneGainMask() const override { return ES7210_SEL_MIC1 | ES7210_SEL_MIC2; }
    int Read(int16_t* dest, int samples) override;
    std::array<int16_t, stackchan::audio::VoiceTurn::MaxFrames * 4> raw_{};
    stackchan::audio::VoiceTurn turn_;
    uint32_t listening_sequence_ = 0;
};

// Called on the 20 ms robot task. Servo I/O must stay off the audio input task.
void apply_voice_turn();
