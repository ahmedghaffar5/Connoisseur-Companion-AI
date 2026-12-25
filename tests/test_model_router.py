import pytest

from core.model_router import ModelSelectionError, select_model


@pytest.mark.parametrize(
    ("model", "capability"),
    [
        ("gemini-3.1-flash-lite", "general"),
        ("gemini-3.1-flash-lite", "function_calling"),
        ("gemini-3.5-flash-lite", "general"),
        ("gemini-3.5-flash-lite", "function_calling"),
    ],
)
def test_owner_verified_gemini_models_support_live_verified_capabilities(model, capability):
    assert capability in select_model(
        "general" if capability == "general" else "dining",
        model,
    ).capabilities


@pytest.mark.parametrize("model", ["gemma-4-26b-a4b-it", "gemma-4-31b-it"])
def test_gemma_models_remain_disabled_after_reported_live_failures(model):
    with pytest.raises(ModelSelectionError):
        select_model("general", model)
