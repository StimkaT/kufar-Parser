"""Weight-only CPU inference for the tested Qwen3 1.7B adapter."""
import json
import os
from pathlib import Path

ADAPTER = "run-ac2af1480cd3"


def enabled(name):
    return (name == ADAPTER and os.environ.get("KUFAR_LORA_FP32") != "1"
            and not Path(__file__).with_name("lora.fp32").exists())


def load(base, adapter):
    import torch
    from accelerate import init_empty_weights
    from accelerate.utils import set_module_tensor_to_device
    from safetensors.torch import load_file, safe_open
    from transformers import AutoConfig, AutoModelForCausalLM, GenerationConfig

    class Packed(torch.nn.Module):
        def __init__(self, weight):
            super().__init__()
            scale = weight.abs().amax(dim=1).clamp_min(1e-8) / 127
            self.register_buffer("weight", (weight / scale[:, None]).round().clamp(-127, 127).to(torch.int8))
            self.register_buffer("scale", scale)

        def forward(self, x):
            flat = x.reshape(-1, x.shape[-1]).contiguous()
            # Prompt prefill reuses each row of weights across many tokens.
            # Expand only this projection, once. Keep decoding on packed INT8.
            if flat.shape[0] >= 32:
                y = torch.nn.functional.linear(flat, self.weight.float())
                y.mul_(self.scale)
            else:
                y = torch._weight_int8pack_mm(flat, self.weight, self.scale)
            return y.view(*x.shape[:-1], -1)

    adapter = Path(adapter)
    config = AutoConfig.from_pretrained(base, local_files_only=True)
    spec = json.loads((adapter / "adapter_config.json").read_text(encoding="utf8"))
    if (adapter.name != ADAPTER or not config.tie_word_embeddings or
            spec["r"] != 8 or spec["lora_alpha"] != 16 or spec.get("use_rslora")
            or spec.get("use_dora") or spec.get("rank_pattern") or spec.get("alpha_pattern")
            or spec.get("fan_in_fan_out") or spec["bias"] != "none"):
        raise ValueError("unsupported LoRA configuration")
    delta = load_file(str(adapter / "adapter_model.safetensors"), device="cpu")
    if len(delta) != 16:
        raise ValueError("incomplete adapter")
    with init_empty_weights():
        model = AutoModelForCausalLM.from_config(config, dtype=torch.float32)
    model.generation_config = GenerationConfig.from_pretrained(base, local_files_only=True)
    shapes = {k: v.shape for k, v in model.state_dict().items()}
    count = 0
    with torch.no_grad():
        for path in sorted(base.glob("model*.safetensors")):
            with safe_open(str(path), framework="pt") as src:
                names = src.keys()
            for key in names:
                if key not in shapes:
                    raise ValueError("unexpected or repeated tensor")
                shape = shapes.pop(key)
                if key == "lm_head.weight":
                    continue  # tied to embed_tokens below
                with safe_open(str(path), framework="pt") as src:
                    w = src.get_tensor(key).to(dtype=torch.float32, copy=True)
                if w.shape != shape:
                    raise ValueError("invalid tensor shape")
                mod = key.removesuffix(".weight")
                if isinstance(model.get_submodule(mod), torch.nn.Linear):
                    prefix = "base_model.model." + mod + ".lora_"
                    if prefix + "A.weight" in delta:
                        w.addmm_(delta.pop(prefix + "B.weight").float(),
                                 delta.pop(prefix + "A.weight").float(),
                                 alpha=spec["lora_alpha"] / spec["r"])
                    model.set_submodule(mod, Packed(w))
                    count += 1
                else:
                    set_module_tensor_to_device(model, key, "cpu", value=w)
                del w
    if shapes or delta or count != 196:
        raise ValueError("incomplete model")
    model.lm_head.weight = model.model.embed_tokens.weight
    model.kufar_precision = "int8"
    return model.eval()
