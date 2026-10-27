"""Committed fixtures must be reproducible synthetic data, not copies of runtime data."""
import importlib.util
import io
import random
from pathlib import Path

from helpers import SAMPLE

GENERATOR = Path(__file__).resolve().parent.parent / "scripts" / "generate_sample_data.py"


def test_sample_fixture_is_the_seeded_generator_output():
    state = random.getstate()  # the generator seeds the global RNG at import
    try:
        spec = importlib.util.spec_from_file_location("generate_sample_data", GENERATOR)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        buffer = io.StringIO()
        module.generate().to_csv(buffer, index=False, lineterminator="\n")
    finally:
        random.setstate(state)
    assert SAMPLE.read_bytes().replace(b"\r\n", b"\n") == buffer.getvalue().encode("utf-8")
