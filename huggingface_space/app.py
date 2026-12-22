import os

try:
    import spaces
except ImportError:
    spaces = None

import gradio as gr
import torch
from diffusers import AutoPipelineForText2Image

MODEL_ID = os.getenv("HF_SPACE_MODEL_ID", "Tongyi-MAI/Z-Image-Turbo")
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
DTYPE = torch.bfloat16 if DEVICE == "cuda" else torch.float32

pipe = None


def load_pipeline():
    global pipe
    if pipe is not None:
        return pipe

    pipe = AutoPipelineForText2Image.from_pretrained(
        MODEL_ID,
        torch_dtype=DTYPE,
        use_safetensors=True,
        low_cpu_mem_usage=True,
    )
    pipe = pipe.to(DEVICE)
    if hasattr(pipe, "enable_attention_slicing"):
        pipe.enable_attention_slicing()
    return pipe


def generate_image(prompt: str, negative_prompt: str = "", width: int = 1024, height: int = 1024):
    generator = load_pipeline()

    width = max(256, min(int(width), 1536))
    height = max(256, min(int(height), 1536))
    result = generator(
        prompt=prompt,
        negative_prompt=negative_prompt or None,
        width=width,
        height=height,
        num_inference_steps=8,
        guidance_scale=0.0,
    )
    return result.images[0]


generate = (
    spaces.GPU(duration=120)(generate_image)
    if spaces is not None
    else generate_image
)


demo = gr.Interface(
    fn=generate,
    inputs=[
        gr.Textbox(label="Prompt"),
        gr.Textbox(label="Negative prompt"),
        gr.Slider(256, 1536, value=1024, step=64, label="Width"),
        gr.Slider(256, 1536, value=1024, step=64, label="Height"),
    ],
    outputs=gr.Image(type="pil", label="Generated image"),
    api_name="generate",
    title="SMBFlow Open Image Generator",
)

demo.queue(max_size=20).launch()
