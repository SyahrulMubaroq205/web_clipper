import hashlib
from pathlib import Path


# Pin upstream revisions so the same setup command reproduces the model inputs.
MODELS = {
    "base": ("Systran/faster-whisper-base", "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"),
    "small": ("Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120"),
    "id-en": ("Helsinki-NLP/opus-mt-id-en", "9a7f1b0d0dfe0a92ba691030b01d6f23f966e7ec"),
    "en-id": ("Helsinki-NLP/opus-mt-en-id", "6e4c52d61a6b16fe3509b0267cbfec65011b860b"),
    "laughter": ("mydubber-org/yamnet-onnx", "fc1697c7001385c7aead5a7411cf0474a4812a5d"),
}
WHISPER_FILES = {"config.json", "model.bin", "tokenizer.json", "vocabulary.txt"}
WHISPER_DECODE_VERSION = {"base": 1, "small": 2}
MARIAN_FILES = {"config.json", "source.spm", "target.spm", "vocab.json", "pytorch_model.bin"}
LAUGHTER_FILES = {"yamnet.onnx", "yamnet_class_map.csv", "LICENSE"}
LAUGHTER_MODEL_HASH = "844ee869ca5426d12c6aa1876280c40099487bda74827da1ccbeeaffbe7143dd"


def model_folder(settings, key):
    return settings.models / key


def model_ready(settings, key):
    folder = model_folder(settings, key)
    if key == "laughter":
        expected = LAUGHTER_FILES
    else:
        expected = WHISPER_FILES if key in {"base", "small"} else MARIAN_FILES
    return all((folder / name).is_file() and (folder / name).stat().st_size > 0 for name in expected)


def download(settings, key):
    from huggingface_hub import snapshot_download

    repository, revision = MODELS[key]
    if key == "laughter":
        files = LAUGHTER_FILES
    elif key in {"base", "small"}:
        files = WHISPER_FILES | {"preprocessor_config.json"}
    else:
        files = MARIAN_FILES | {"tokenizer_config.json", "generation_config.json", "special_tokens_map.json"}
    snapshot_download(repo_id=repository, revision=revision, local_dir=model_folder(settings, key),
                      allow_patterns=sorted(files), max_workers=2)
    if not model_ready(settings, key):
        raise RuntimeError(f"Aset model {key} belum lengkap. Coba unduh ulang.")


def require_model(settings, key) -> Path:
    if not model_ready(settings, key):
        raise RuntimeError(f"Model {key} belum terpasang. Jalankan .\\setup.ps1 -ModelsOnly -Models {key} lalu coba lagi.")
    folder = model_folder(settings, key)
    if key == "laughter":
        with (folder / "yamnet.onnx").open("rb") as model:
            if hashlib.file_digest(model, "sha256").hexdigest() != LAUGHTER_MODEL_HASH:
                raise RuntimeError("File model laughter tidak cocok. Jalankan setup untuk mengunduh ulang.")
    return folder

