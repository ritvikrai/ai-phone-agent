"""
Audio utility functions for format conversion between Twilio and OpenAI.
"""
import struct
import array


def mulaw_to_pcm16(mulaw_data: bytes) -> bytes:
    """
    Convert mu-law encoded audio to PCM16 format.
    
    Twilio sends audio in mu-law format, but OpenAI expects PCM16.
    """
    MULAW_DECODE_TABLE = [
        -32124, -31100, -30076, -29052, -28028, -27004, -25980, -24956,
        -23932, -22908, -21884, -20860, -19836, -18812, -17788, -16764,
        -15996, -15484, -14972, -14460, -13948, -13436, -12924, -12412,
        -11900, -11388, -10876, -10364, -9852, -9340, -8828, -8316,
        -7932, -7676, -7420, -7164, -6908, -6652, -6396, -6140,
        -5884, -5628, -5372, -5116, -4860, -4604, -4348, -4092,
        -3900, -3772, -3644, -3516, -3388, -3260, -3132, -3004,
        -2876, -2748, -2620, -2492, -2364, -2236, -2108, -1980,
        -1884, -1820, -1756, -1692, -1628, -1564, -1500, -1436,
        -1372, -1308, -1244, -1180, -1116, -1052, -988, -924,
        -876, -844, -812, -780, -748, -716, -684, -652,
        -620, -588, -556, -524, -492, -460, -428, -396,
        -372, -356, -340, -324, -308, -292, -276, -260,
        -244, -228, -212, -196, -180, -164, -148, -132,
        -120, -112, -104, -96, -88, -80, -72, -64,
        -56, -48, -40, -32, -24, -16, -8, 0,
        32124, 31100, 30076, 29052, 28028, 27004, 25980, 24956,
        23932, 22908, 21884, 20860, 19836, 18812, 17788, 16764,
        15996, 15484, 14972, 14460, 13948, 13436, 12924, 12412,
        11900, 11388, 10876, 10364, 9852, 9340, 8828, 8316,
        7932, 7676, 7420, 7164, 6908, 6652, 6396, 6140,
        5884, 5628, 5372, 5116, 4860, 4604, 4348, 4092,
        3900, 3772, 3644, 3516, 3388, 3260, 3132, 3004,
        2876, 2748, 2620, 2492, 2364, 2236, 2108, 1980,
        1884, 1820, 1756, 1692, 1628, 1564, 1500, 1436,
        1372, 1308, 1244, 1180, 1116, 1052, 988, 924,
        876, 844, 812, 780, 748, 716, 684, 652,
        620, 588, 556, 524, 492, 460, 428, 396,
        372, 356, 340, 324, 308, 292, 276, 260,
        244, 228, 212, 196, 180, 164, 148, 132,
        120, 112, 104, 96, 88, 80, 72, 64,
        56, 48, 40, 32, 24, 16, 8, 0
    ]
    
    pcm_samples = array.array('h')
    for byte in mulaw_data:
        pcm_samples.append(MULAW_DECODE_TABLE[byte])
    
    return pcm_samples.tobytes()


def pcm16_to_mulaw(pcm_data: bytes) -> bytes:
    """
    Convert PCM16 audio to mu-law format.
    
    OpenAI returns PCM16, but Twilio expects mu-law.
    """
    MULAW_MAX = 0x1FFF
    MULAW_BIAS = 33
    
    def encode_sample(sample: int) -> int:
        sign = 0
        if sample < 0:
            sign = 0x80
            sample = -sample
        
        sample = min(sample + MULAW_BIAS, MULAW_MAX)
        
        exponent = 7
        for exp in range(8):
            if sample < (1 << (exp + 8)):
                exponent = exp
                break
        
        mantissa = (sample >> (exponent + 3)) & 0x0F
        
        return ~(sign | (exponent << 4) | mantissa) & 0xFF
    
    mulaw_data = bytearray()
    for i in range(0, len(pcm_data), 2):
        if i + 1 < len(pcm_data):
            sample = struct.unpack('<h', pcm_data[i:i+2])[0]
            mulaw_data.append(encode_sample(sample))
    
    return bytes(mulaw_data)


def resample_audio(audio_data: bytes, from_rate: int, to_rate: int) -> bytes:
    """Simple resampling of PCM16 audio."""
    if from_rate == to_rate:
        return audio_data
    
    samples = []
    for i in range(0, len(audio_data), 2):
        if i + 1 < len(audio_data):
            samples.append(struct.unpack('<h', audio_data[i:i+2])[0])
    
    ratio = from_rate / to_rate
    new_length = int(len(samples) / ratio)
    
    resampled = []
    for i in range(new_length):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        
        if idx + 1 < len(samples):
            sample = int(samples[idx] * (1 - frac) + samples[idx + 1] * frac)
        else:
            sample = samples[idx] if idx < len(samples) else 0
        
        resampled.append(sample)
    
    output = bytearray()
    for sample in resampled:
        output.extend(struct.pack('<h', max(-32768, min(32767, sample))))
    
    return bytes(output)
