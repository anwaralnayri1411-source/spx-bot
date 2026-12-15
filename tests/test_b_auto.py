import b_tools as bt


def test_auto_text_runs_each_tool_and_survives_failures(monkeypatch):
    seen = []

    def fake(name, args, ctx):
        seen.append(name)
        if name == "orderflow":
            raise RuntimeError("x")
        return "Z" * 5000 if name == "levels" else f"ok {name}"
    monkeypatch.setattr(bt, "run", fake)
    t = bt.auto_text({})
    assert seen == [n for n, _ in bt.AUTO_TOOLS]
    assert "ok daytype" in t and "تعذرت (RuntimeError)" in t and "مقتطع" in t
    assert t.count("Z") == bt.AUTO_MAX
