# Third-party notices

## YAMNet (TFLite, float32)

`/opt/models/yamnet.tflite` in the app image is downloaded at build time
from
`https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite`
and checked against SHA-256
`4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf`.
It is not stored in this repository.

YAMNet © Google LLC, licensed under the Apache License, Version 2.0
(https://www.apache.org/licenses/LICENSE-2.0). It is trained on AudioSet;
the app uses output class 42 ("Cough").

## LiteRT (ai-edge-litert)

Installed from PyPI at build time. © Google LLC, Apache License 2.0.
