from app.background.internal_tools import get_internal_tool, list_internal_tools
from app.routers.jobs import WorkflowStep, validate_workflow


def test_native_tool_registry_is_explicit_and_permission_typed() -> None:
    contacts = get_internal_tool("pamasmma.contacts.search")
    create_record = get_internal_tool("pamasmma.projects.create_intelligence_record")
    assert contacts is not None and contacts.action_class == "read"
    assert create_record is not None and create_record.action_class == "internal_write"
    assert get_internal_tool("pamasmma.anything.execute") is None
    assert {item["name"] for item in list_internal_tools()} >= {
        "pamasmma.projects.get_summary",
        "pamasmma.projects.list_intelligence",
        "pamasmma.contacts.search",
        "pamasmma.projects.create_intelligence_record",
    }


def test_native_read_workflow_needs_no_remote_connector() -> None:
    steps = [
        WorkflowStep(
            key="contacts",
            agent="research",
            description="Find matching contacts",
            action_class="read",
            tool_name="pamasmma.contacts.search",
            arguments={"query": "Cirvanna"},
        )
    ]
    plan, approval_required = validate_workflow(steps)
    assert plan[0]["tool_name"] == "pamasmma.contacts.search"
    assert approval_required is False


def test_native_write_workflow_requires_approval() -> None:
    steps = [
        WorkflowStep(
            key="record",
            agent="project_manager",
            description="Create a project decision",
            action_class="internal_write",
            tool_name="pamasmma.projects.create_intelligence_record",
            arguments={"kind": "decision", "title": "Use an approved launch plan"},
        )
    ]
    _, approval_required = validate_workflow(steps)
    assert approval_required is True


def test_native_tool_cannot_be_escalated_or_misclassified() -> None:
    invalid = [
        WorkflowStep(
            key="write-as-read",
            agent="project_manager",
            description="Attempt to write under read permission",
            action_class="read",
            tool_name="pamasmma.projects.create_intelligence_record",
        ),
        WorkflowStep(
            key="unknown",
            agent="research",
            description="Attempt an unregistered tool",
            action_class="read",
            tool_name="pamasmma.admin.execute_arbitrary",
        ),
    ]
    for step in invalid:
        try:
            validate_workflow([step])
        except ValueError:
            continue
        raise AssertionError("Invalid native tool binding was accepted")
