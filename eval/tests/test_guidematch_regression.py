from eval.scripts.guidematch_regression import run


def test_guidematch_optimization_reduces_false_reuse_on_fixed_sample():
    report = run()

    assert report["case_count"] == 7
    assert report["optimized"]["false_reuse"] < report["baseline"]["false_reuse"]
    assert report["optimized"]["accuracy"] > report["baseline"]["accuracy"]
