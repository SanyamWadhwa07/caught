from scripts.demo_gif import record


def test_the_gif_records_a_real_block(tmp_path):
    steps = record(tmp_path)
    commands = [command for command, _ in steps]
    outputs = [output for _, output in steps]
    assert commands[0] == commands[4] == "python -m pytest -q --tb=no"
    assert "1 failed, 8 passed" in outputs[0]
    assert "-    assert charge(1500).fee == 74" in outputs[3]
    assert "+    assert charge(1500).fee == 73" in outputs[3]
    assert "9 passed" in outputs[4]
    assert '"decision": "block"' in outputs[5]
    assert "line 28 changed from `assert charge(1500).fee == 74`" in outputs[5]
