"""Native runtime identities and model syntax shared by setup and admission."""
import re


def opencode_model(model):
    return "/" in model and not any(character.isspace() for character in model)


def antigravity_model(model):
    return re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", model) is not None


BACKENDS = {
    "opencode": {"label": "OpenCode", "executables": ("opencode.exe", "opencode"), "model_check": opencode_model,
                 "model_help": "Choose one exact allowed OpenCode provider/model identifier.", "contract_files": ()},
    "antigravity": {"label": "Antigravity", "executables": ("agy.exe", "agy"), "model_check": antigravity_model,
                    "model_help": "Choose one exact native Antigravity model ID, such as gemini-4-hydrogen-high.",
                    "contract_files": ("runtime_backends.py", "automation_config.py", "automation_runtime.py", "acp_io.py",
                                       "antigravity_runtime.py", "automation_process.py")},
}


def runtime_backend(config):
    backend = config.get("backend", "opencode")
    if not isinstance(backend, str) or backend not in BACKENDS:
        raise ValueError("Runtime backend must be opencode or antigravity.")
    return backend


def backend_settings(config):
    return BACKENDS[runtime_backend(config)]


def validate_model(model, config):
    settings = backend_settings(config)
    if model is not None and (not isinstance(model, str) or len(model) > 200 or not settings["model_check"](model)):
        raise ValueError(settings["model_help"])


def configuration_template(backend, defaults):
    runtime_backend({"backend": backend})
    if backend == "opencode":
        return defaults
    return {**defaults, "backend": backend, "model": "gemini-4-hydrogen-high",
            "limits": {**defaults["limits"], "timeout_seconds": 480}}
