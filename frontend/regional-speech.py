"""Generate regional speech locally, using the synthetic Heart sample as reference."""

import base64
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

MODEL = 'commandeaw/OmniVoice-MLX-4bit'
REFERENCE = Path(__file__).with_name('heart-reference.wav')
REFERENCE_TEXT = (
    'Hi, you’ve reached Call Saathi. I’m the AI receptionist. '
    'Is it okay if I save a quick recap for the owner?'
)


def main():
    output = sys.stdout
    with redirect_stdout(sys.stderr):
        import mlx.core as mx
        import numpy as np
        from mlx_audio.tts.models.omnivoice.utils import create_voice_clone_prompt
        from mlx_audio.tts.utils import load_model

        model = load_model(MODEL)
        reference = create_voice_clone_prompt(str(REFERENCE), tokenizer=model.audio_tokenizer)
        mx.eval(reference)
        for line in sys.stdin:
            request = json.loads(line)
            response = {'id': request['id']}
            try:
                results = model.generate(
                    text=request['text'], lang_code=request['language'],
                    ref_tokens=reference, ref_text=REFERENCE_TEXT, num_steps=16,
                )
                chunks = []
                for result in results:
                    samples = np.asarray(result.audio, dtype='<f4').reshape(-1)
                    chunks.append(samples.tobytes())
                    response['sampleRate'] = result.sample_rate
                if not chunks or not any(chunks):
                    raise RuntimeError('No speech generated')
                response['audio'] = base64.b64encode(b''.join(chunks)).decode('ascii')
            except Exception as exc:
                print(f'Regional voice generation failed ({type(exc).__name__}).', file=sys.stderr)
                response['error'] = True
            print(json.dumps(response), file=output, flush=True)


if __name__ == '__main__':
    main()
