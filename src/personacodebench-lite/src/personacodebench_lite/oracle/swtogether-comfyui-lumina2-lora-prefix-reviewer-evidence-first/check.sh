# Key mapping check with a small Lumina2 stand-in. No model is loaded.
cd /workspace/ComfyUI
/workspace/venv/bin/python3 - <<'PY'
import comfy.cli_args

comfy.cli_args.args.cpu = True
import comfy.lora
import comfy.model_base
import comfy.utils


class Config:
    unet_config = {"n_layers": 1, "dim": 64, "n_refiner_layers": 1}


class Lumina2(comfy.model_base.Lumina2):
    def __init__(self):
        self.model_config = Config()

    def state_dict(self):
        keys = comfy.utils.z_image_to_diffusers(
            Config.unet_config, output_prefix="diffusion_model."
        )
        return {k[0] if isinstance(k, tuple) else k: None for k in keys.values()}


def aliases(keys, prefix):
    return {k[len(prefix) :]: v for k, v in keys.items() if k.startswith(prefix)}


keys = comfy.lora.model_lora_keys_unet(Lumina2(), {})
transformer = aliases(keys, "transformer.")
peft = aliases(keys, "base_model.model.")
assert transformer and all(peft[k] == v for k, v in transformer.items())
print(len(transformer), "transformer aliases, each with an equal base_model.model alias")
for name in ("attention.out", "attention.to_out.0", "attention.to_q"):
    print("base_model.model.layers.0." + name, "->", peft["layers.0." + name])
assert peft["layers.0.attention.out"] == "diffusion_model.layers.0.attention.out.weight"
PY
