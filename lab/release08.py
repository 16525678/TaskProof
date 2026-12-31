"""Offline release pins for the web summary and archive, not a signature."""

from pathlib import Path

from .runtime import ensure, file_digest, read

PINS = {
    6: "406f1e70081f2616edf7ab88f82ad3d5e36572b63abe1acd1bc855bec1bdd3b0",
    7: "c4a83851e0141bd19b7a7941eee5c29a9015c92d3ef2f6a6be793d8a0d1b4ea7",
    8: "5440345ab1f605efb0e0d7e09cf9af172946fa1fab218a93a280fe06777b9dd4",
}


def load_summary(n, folder=None):
    path = (
        folder or Path(__file__).resolve().parents[1] / f"evidence0{n}"
    ) / "summary.json"
    ensure(file_digest(path) == PINS[n], "Published data changed")
    return read(path)
