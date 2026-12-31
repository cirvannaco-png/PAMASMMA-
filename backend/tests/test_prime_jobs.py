"""Contract tests for the Prime workflow planner."""
import pytest

from app.routers.jobs import WorkflowStep, validate_workflow


def test_workflow_orders_dependencies_and_flags_external_writes() -> None:
    steps = [
        WorkflowStep(key="publish", agent="communications", description="Publish approved update",
                     depends_on=["draft"], action_class="external_write",
                     connector_id="conn-1", tool_name="publish"),
        WorkflowStep(key="draft", agent="writer", description="Prepare draft",
                     connector_id="conn-1", tool_name="draft"),
    ]
    ordered, elevated = validate_workflow(steps)
    assert [step["key"] for step in ordered] == ["draft", "publish"]
    assert elevated is True


def test_workflow_rejects_duplicate_step_keys() -> None:
    steps = [
        WorkflowStep(key="same", agent="research", description="First"),
        WorkflowStep(key="same", agent="research", description="Second"),
    ]
    with pytest.raises(ValueError, match="unique"):
        validate_workflow(steps)


def test_workflow_rejects_dependency_cycles() -> None:
    steps = [
        WorkflowStep(key="a", agent="research", description="A", depends_on=["b"],
                     connector_id="conn-1", tool_name="read_a"),
        WorkflowStep(key="b", agent="research", description="B", depends_on=["a"],
                     connector_id="conn-1", tool_name="read_b"),
    ]
    with pytest.raises(ValueError, match="cycle"):
        validate_workflow(steps)


def test_workflow_marks_destructive_and_financial_steps_as_elevated() -> None:
    for action_class in ("destructive", "financial"):
        steps = [WorkflowStep(key="step", agent="operator", description="Sensitive operation",
                              action_class=action_class, connector_id="conn-1", tool_name="sensitive")]
        _, elevated = validate_workflow(steps)
        assert elevated is True
