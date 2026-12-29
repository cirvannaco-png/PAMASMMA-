"""Contract tests for governed Prime workflow planning."""
import pytest

from app.routers.jobs import WorkflowStep, validate_workflow


def test_workflow_is_topologically_ordered() -> None:
    steps = [
        WorkflowStep(key="publish", agent="publisher", description="Publish", depends_on=["draft"], action_class="external_write", connector_id="c1", tool_name="publish"),
        WorkflowStep(key="draft", agent="writer", description="Draft", connector_id="c1", tool_name="draft"),
        WorkflowStep(key="review", agent="reviewer", description="Review", depends_on=["draft"], connector_id="c1", tool_name="review"),
    ]
    ordered, elevated = validate_workflow(steps)
    keys = [step["key"] for step in ordered]
    assert keys.index("draft") < keys.index("publish")
    assert keys.index("draft") < keys.index("review")
    assert elevated is True


def test_workflow_rejects_dependency_cycle() -> None:
    steps = [
        WorkflowStep(key="a", agent="planner", description="A", depends_on=["b"], connector_id="c1", tool_name="read_a"),
        WorkflowStep(key="b", agent="planner", description="B", depends_on=["a"], connector_id="c1", tool_name="read_b"),
    ]
    with pytest.raises(ValueError, match="cycle"):
        validate_workflow(steps)


def test_workflow_rejects_duplicate_dependencies() -> None:
    steps = [
        WorkflowStep(key="a", agent="planner", description="A", connector_id="c1", tool_name="read_a"),
        WorkflowStep(key="b", agent="planner", description="B", depends_on=["a", "a"], connector_id="c1", tool_name="read_b"),
    ]
    with pytest.raises(ValueError, match="duplicates"):
        validate_workflow(steps)


def test_internal_only_workflow_does_not_require_external_approval() -> None:
    steps = [
        WorkflowStep(key="read", agent="researcher", description="Read", connector_id="c1", tool_name="read"),
        WorkflowStep(key="write", agent="analyst", description="Save", depends_on=["read"], action_class="internal_write", connector_id="c1", tool_name="save"),
    ]
    _, elevated = validate_workflow(steps)
    assert elevated is False
