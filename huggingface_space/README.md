---
title: SMBFlow Image Generator
emoji: "\U0001F680"
colorFrom: green
colorTo: blue
sdk: gradio
sdk_version: "5.49.1"
app_file: app.py
pinned: false
---

# SMBFlow Hugging Face Image Space

Deploy this folder as a Hugging Face Docker or Gradio Space.

1. Create a Hugging Face Space.
2. Select ZeroGPU or GPU hardware.
3. Upload `app.py` and `requirements.txt`.
4. Set `HF_SPACE_MODEL_ID=Tongyi-MAI/Z-Image-Turbo`.
5. Add the public Space URL to your SMBFlow environment:

```text
IMAGE_SPACE_URL=https://your-username-your-space.hf.space
```

The primary app calls the `/generate` Gradio API. Hugging Face provider credits are not required for your own Space GPU, but Hugging Face may limit free ZeroGPU usage and queue time.
