from application.usecases.share_resolver.observability import DecisionTrace


def test_decision_trace_to_dict_does_not_expose_mutable_internal_lists():
    trace = DecisionTrace()
    trace.append("start")
    trace.add_gate_blocked("collision_risky")

    snapshot = trace.to_dict()
    snapshot["stages"].append("mutated")
    snapshot["gates_blocked"].append("mutated")

    assert trace.stages == ["start", "gate:collision_risky"]
    assert trace.gates_blocked == ["collision_risky"]
