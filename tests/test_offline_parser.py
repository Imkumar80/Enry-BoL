"""Offline regex NLU parser tests.

Uses a fixed catalogue, no database and no network.
"""

import pytest

from nlu_parser import _build_system_prompt, _parse_with_regex

PRODUCTS = ["Maggi Noodles", "Britannia Biscuit", "Surf Excel", "Amul Milk", "Chini"]
CUSTOMERS = ["Ramesh", "Suresh", "Pinky"]


def parse(text: str):
    return _parse_with_regex(text, _build_system_prompt(PRODUCTS, CUSTOMERS))


# (sentence, expected intent, expected entity values)
CASES = [
    # --- Cases that were wrong before ---
    ("checkout karo", "checkout_bill", {"product": ""}),
    ("bill complete karo", "checkout_bill", {}),
    (
        "chini ka stock 50 kg kar do",
        "update_quantity",
        {"product": "Chini", "quantity": 50.0, "unit": "kg", "customer": ""},
    ),
    ("stock mein Maggi add karo", "add_inventory", {"product": "Maggi Noodles"}),

    # --- Cases that must keep working ---
    (
        "50 kg chini aaya",
        "add_inventory",
        {"quantity": 50.0, "product": "Chini", "unit": "kg"},
    ),
    ("Kitna Surf Excel bacha hai?", "check_stock", {"product": "Surf Excel"}),
    (
        "surf excel ka stock check karo",
        "check_stock",
        {"product": "Surf Excel", "customer": ""},
    ),
    ("Ramesh ka kitna udhaar hai?", "check_credit", {"customer": "Ramesh"}),
    (
        "Suresh ne 200 diye",
        "record_payment",
        {"amount": 200.0, "customer": "Suresh"},
    ),
    (
        "Do litre doodh bill mein daal do",
        "add_to_bill",
        {"product": "Amul Milk", "quantity": 2.0, "unit": "litre", "customer": ""},
    ),
    (
        "Ek packet biscuit add karo",
        "add_to_bill",
        {"product": "Britannia Biscuit", "quantity": 1.0, "unit": "packet"},
    ),
    ("Aaj ka total kya hua?", "daily_summary", {}),
    (
        "Ramesh ko panch sau rupaye udhaar likh do",
        "record_credit",
        {"amount": 500.0, "customer": "Ramesh"},
    ),
]


@pytest.mark.parametrize("text, intent, expected", CASES, ids=[c[0] for c in CASES])
def test_offline_parser_intent_and_entities(text, intent, expected):
    result = parse(text)

    assert result.engine == "regex"
    assert result.original_text == text
    assert result.intent == intent
    for field, value in expected.items():
        assert getattr(result.entities, field) == value, (
            f"{field} for {text!r}: got {getattr(result.entities, field)!r}, want {value!r}"
        )


def test_checkout_does_not_become_product_or_stock_check():
    result = parse("checkout karo")
    assert result.intent == "checkout_bill"
    assert result.entities.product == ""
    assert result.entities.quantity == 0.0


def test_unknown_sentence_falls_back_to_unknown():
    result = parse("xyzzy blorp flibble")
    assert result.intent == "unknown"
    assert result.engine == "regex"
