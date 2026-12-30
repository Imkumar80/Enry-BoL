import pytest

from agent import tools as voice_tools


def test_cart_tool_registration_and_mutating_status():
    names = {tool.name for tool in voice_tools.TOOLS_LIST}
    assert {"remove_from_bill", "show_bill", "check_low_stock"} <= names
    assert "remove_from_bill" in voice_tools.MUTATING_TOOLS
    assert "show_bill" not in voice_tools.MUTATING_TOOLS


@pytest.mark.parametrize("name,args", [
    ("create_bill", {}),
    ("add_to_bill", {"product_name": "Tea"}),
    ("remove_from_bill", {"product_name": "Tea"}),
    ("show_bill", {}),
    ("checkout_bill", {}),
])
def test_cart_tools_require_session(monkeypatch, name, args):
    monkeypatch.setattr(voice_tools, "get_session_id", lambda: None)
    tool = next(tool for tool in voice_tools.TOOLS_LIST if tool.name == name)
    with pytest.raises(RuntimeError, match="No voice session context"):
        tool.invoke(args)


def test_cart_tools_delegate_and_return_results(monkeypatch):
    monkeypatch.setattr(voice_tools, "get_session_id", lambda: "session-1")
    calls = []
    cart = {"items": [{"product_name": "Tea", "quantity": 2.0, "unit": "kg", "price": 5.0, "total": 10.0}], "total": 10.0}
    monkeypatch.setattr(voice_tools.db, "create_or_reset_cart", lambda *args: calls.append(("reset", args)))
    monkeypatch.setattr(voice_tools.db, "add_cart_item", lambda *args: calls.append(("add", args)) or cart)
    monkeypatch.setattr(voice_tools.db, "remove_cart_item", lambda *args: calls.append(("remove", args)) or {"items": [], "total": 0})
    monkeypatch.setattr(voice_tools.db, "get_cart", lambda *args: cart)
    monkeypatch.setattr(voice_tools.db, "checkout_cart", lambda *args: calls.append(("checkout", args)) or {"invoice_id": 42, "total": 10.0})

    assert "Started new bill" in voice_tools.create_bill.invoke({"customer_name": "Asha"})
    assert "Current total" in voice_tools.add_to_bill.invoke({"product_name": "Tea", "quantity": 2})
    assert "Tea: 2 kg" in voice_tools.show_bill.invoke({})
    assert "Removed Tea" in voice_tools.remove_from_bill.invoke({"product_name": "Tea"})
    assert "Invoice #42" in voice_tools.checkout_bill.invoke({})
    assert calls == [
        ("reset", ("session-1", "Asha")),
        ("add", ("session-1", "Tea", 2)),
        ("remove", ("session-1", "Tea")),
        ("checkout", ("session-1",)),
    ]


@pytest.mark.parametrize("name,args,db_name,db_args,message", [
    ("create_bill", {}, "create_or_reset_cart", ("session-1", "Walk-in Customer"), "cart reset refused"),
    ("add_to_bill", {"product_name": "Unknown", "quantity": 1}, "add_cart_item", ("session-1", "Unknown", 1), "unknown product"),
    ("remove_from_bill", {"product_name": "Tea"}, "remove_cart_item", ("session-1", "Tea"), "not in bill"),
    ("checkout_bill", {}, "checkout_cart", ("session-1",), "cart empty"),
])
def test_cart_value_errors_are_returned_as_text(monkeypatch, name, args, db_name, db_args, message):
    monkeypatch.setattr(voice_tools, "get_session_id", lambda: "session-1")

    def refuse(*args):
        assert args == db_args
        raise ValueError(message)

    monkeypatch.setattr(voice_tools.db, db_name, refuse)
    tool = next(tool for tool in voice_tools.TOOLS_LIST if tool.name == name)
    assert tool.invoke(args) == message


def test_inventory_summary_tools_delegate(monkeypatch):
    monkeypatch.setattr(voice_tools.db, "get_low_stock", lambda threshold: [{"name": "Tea", "stock": 3, "unit": "kg"}])
    monkeypatch.setattr(voice_tools.db, "get_daily_summary", lambda: {"date": "2026-01-02", "sales": 20, "credits": 4, "payments": 6, "invoice_count": 1})
    assert "Tea: 3 kg" in voice_tools.check_low_stock.invoke({"threshold": 3})
    assert "sales: ₹20.00" in voice_tools.get_daily_summary.invoke({})


def test_graph_prompt_mentions_new_capabilities(monkeypatch):
    class FakeConnection:
        def close(self):
            pass

    monkeypatch.setattr(voice_tools.db, "get_db_connection", lambda: FakeConnection())
    monkeypatch.setattr(voice_tools.db, "get_all_inventory", lambda conn: [])
    monkeypatch.setattr(voice_tools.db, "get_all_customers", lambda conn: [])
    from agent.graph import _build_system_prompt

    prompt = _build_system_prompt()
    assert "remove_from_bill" in prompt
    assert "show_bill" in prompt
    assert "check_low_stock" in prompt
