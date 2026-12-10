"""The data converter in the loop: history is unreadable, the run still works (LLD WS-12, WS-13)."""

import pytest
from fake_engine import FakeDb, make_input
from harness import stack
from history import family, history_contains
from llm_retrieval_generation_workers.codec.failure import build_data_converter
from llm_retrieval_generation_workers.codec.payload_codec import StaticKeyProvider

pytestmark = pytest.mark.integration


async def test_run_completes_with_encrypting_converter_and_history_is_opaque() -> None:
    keys = StaticKeyProvider({"k1": b"k" * 32}, "k1")
    db = FakeDb()
    async with stack(db, converter=build_data_converter(keys)) as s:
        raw = make_input(outline_gate=False)
        handle = await s.client.start_workflow(
            "GenerationWorkflow", raw, id=raw["artefact_id"], task_queue="llm-generation"
        )
        result = await handle.result()  # decoded by the same converter
        assert result["status"] == "complete"
        histories = await family(s.client, handle, raw["tenant_id"])
        for h in histories:
            # without the key, not even an identifier is readable (the codec encrypts every payload)
            assert not history_contains(h, raw["tenant_id"], decode=True)
            assert not history_contains(h, raw["artefact_id"].replace("-", ""), decode=True)
        text = histories[0].to_json()
        assert "encryption-key-id" in text


async def test_regime_and_structure_are_person_set_text_and_stay_unreadable_in_history() -> None:
    """FC-14: they ride the run input as free text (up to 256 characters), so the payload codec is
    the control (ADR-0006): without the key the words are in no event, in clear or base64."""
    keys = StaticKeyProvider({"k1": b"k" * 32}, "k1")
    words = {"regime": "REGIME-WORDS-7f3a", "structure": "STRUCTURE-WORDS-9c1d"}
    async with stack(FakeDb(), converter=build_data_converter(keys)) as s:
        raw = make_input(outline_gate=False, **words)
        handle = await s.client.start_workflow(
            "GenerationWorkflow", raw, id=raw["artefact_id"], task_queue="llm-generation"
        )
        assert (await handle.result())["status"] == "complete"
        for h in await family(s.client, handle, raw["tenant_id"]):
            for text in words.values():
                assert not history_contains(h, text, decode=True)
