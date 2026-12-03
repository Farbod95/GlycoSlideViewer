def test_builtin_self_test_passes(qapp, tmp_path):
    from glycoslide.core.selftest import run_self_test
    code, text = run_self_test(str(tmp_path / "r.txt"))
    assert code == 0, text
    assert "ALL CHECKS PASSED" in (tmp_path / "r.txt").read_text(encoding="utf-8")
