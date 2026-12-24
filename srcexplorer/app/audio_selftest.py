"""EXPLORE surface. Capture-only native playback check for source and frozen
application runtimes."""
from __future__ import annotations


def run():
    """Exercise natural completion without constructing an audio output device."""
    import hashlib
    import sys
    import time
    from PySide6.QtCore import QCoreApplication, QEvent, qVersion
    from PySide6.QtMultimedia import QAudioBufferOutput, QAudioFormat
    from ..adapter import bootstrap
    bootstrap.ensure()
    from ..adapter.tasks_audio_selftest import fixture
    from .playback import PlaybackController, NativeAudioTransport
    from ..adapter.tasks_preview import AudioRow

    def require(condition, message):
        if not condition:
            raise RuntimeError(message)

    app = QCoreApplication.instance() or QCoreApplication([])
    asset, reference = fixture()
    results = []
    positions = ('FrontLeft', 'FrontRight', 'FrontCenter', 'LFE',
                 'BackLeft', 'BackRight')

    for autoplay, loop, expectation in ((True, False, 'finish'),
                                        (True, True, 'wrap'),
                                        (False, True, 'loop'),
                                        (True, False, 'cancel')):
        transport = NativeAudioTransport(audio_output=False)
        output = QAudioBufferOutput()
        transport.player.setAudioBufferOutput(output)
        controller = PlaybackController(None, transport=transport)
        controller.register_rows(asset, [AudioRow(0, 'First', True),
                                         AudioRow(1, 'Unavailable', False),
                                         AudioRow(2, 'Last', True)])
        seen, ended, errors = [], [], []
        received = 0
        started = time.monotonic()

        def changed():
            if (controller.state == 'playing'
                    and (not seen or seen[-1] != controller.index)):
                seen.append(controller.index)

        def receive(buffer):
            nonlocal received
            if not buffer.isValid():
                return
            fmt = buffer.format()
            offsets = [fmt.channelOffset(getattr(
                QAudioFormat.AudioChannelPosition, name)) for name in positions]
            if (fmt.channelCount() != 6 or fmt.sampleRate() != 48000
                    or fmt.sampleFormat() != QAudioFormat.SampleFormat.Int16
                    or offsets != list(range(6))):
                errors.append('Unexpected six-channel native format or speaker order')
            data = bytes(buffer.constData())
            offset = received % len(reference)
            if offset + len(data) > len(reference) or data != reference[offset:offset + len(data)]:
                errors.append('Native PCM differs from the shared SDK waveform')
            received += len(data)
            if received > len(reference) * 30:
                errors.append('Native PCM exceeded the bounded self-test budget')

        def completed():
            ended.append(controller.index)
            if expectation == 'cancel':
                controller.stop()

        controller.changed.connect(changed)
        output.audioBufferReceived.connect(receive)
        transport.finished.connect(completed)
        transport.failed.connect(errors.append)
        try:
            require(transport.player.audioOutput() is None, 'Audio output attached')
            controller.set_autoplay(autoplay)
            controller.set_loop(loop)
            controller.play(asset, 0, 'First')
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.002)
                require(not errors, '; '.join(errors))
                if expectation == 'finish' and controller.state == 'finished' and controller.index == 2:
                    break
                if expectation == 'wrap' and seen[:3] == [0, 2, 0]:
                    break
                if expectation == 'loop' and received >= len(reference) * 3:
                    break
                if expectation == 'cancel' and ended and controller.state == 'stopped':
                    break
            else:
                raise RuntimeError('Native playback self-test timed out: ' + expectation)
            if expectation == 'finish':
                require(seen == [0, 2] and ended == [0, 2] and received == len(reference) * 2,
                        'Bank completion or frame count differs')
            elif expectation == 'wrap':
                require(seen[:3] == [0, 2, 0] and ended[:2] == [0, 2], 'Bank did not wrap')
            elif expectation == 'loop':
                require(seen == [0] and not ended and transport.player.loops() == -1,
                        'Single-track loop advanced the bank')
            else:
                require(seen == [0] and ended == [0] and received == len(reference),
                        'Stop failed to cancel queued advancement')
            controller.stop()
            stopped = (list(seen), list(ended), received)
            deadline = time.monotonic() + .15
            while time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.002)
            require(not errors, '; '.join(errors))
            require((seen, ended, received) == stopped and controller.state == 'stopped',
                    'Playback changed after Stop')
            require(controller.asset is asset and transport.player.audioOutput() is None,
                    'Source bank identity or capture-only transport changed')
            results.append(dict(case=expectation,order=list(seen),natural_ends=list(ended),
                                frames=received // 12,seconds=time.monotonic() - started))
        finally:
            controller.dismiss()
            transport.player.setAudioBufferOutput(None)
            transport.deleteLater()
            output.deleteLater()
            controller.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
    return dict(status='PASS',qt=qVersion(),frozen=bool(getattr(sys,'frozen',False)),
                channels=6,sample_rate=48000,channel_mask=0x3f,
                source_pcm_sha256=hashlib.sha256(reference).hexdigest(),
                audio_output_attached=False,cases=results,
                scope='Actual NativeAudioTransport and PlaybackController with shared SDK WAV and native Qt capture. Synthetic PCM; no audible device, GUI click, original-bank decode, or physical speaker certification.')


def report():
    import json
    try:
        result = run()
    except Exception as error:
        print('SRCAUDIOCHECK ' + json.dumps(dict(status='FAIL',error=str(error))),flush=True)
        return 1
    print('SRCAUDIOCHECK ' + json.dumps(result),flush=True)
    return 0
