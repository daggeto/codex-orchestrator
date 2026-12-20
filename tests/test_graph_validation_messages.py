import unittest
from types import SimpleNamespace

from orchestrator.workflows.graph import parse_graph, validate_graph


class GraphValidationMessagesTests(unittest.TestCase):
    def validate(self, review_source="review", review_target="implement"):
        graph, errors = parse_graph({
            "name": "review-direction", "entry": "implement",
            "nodes": [
                {"id": "implement", "kind": "agent", "profile": "implementer", "instructions": "Implement."},
                {"id": "capture", "kind": "capture", "profile": None, "instructions": "Capture."},
                {"id": "review", "kind": "agent", "profile": "reviewer", "instructions": "Review."},
            ],
            "edges": [
                {"from": "implement", "to": "capture", "relation": "handoff", "condition": "done"},
                {"from": "capture", "to": "review", "relation": "handoff", "condition": "*"},
                {"from": review_source, "to": review_target, "relation": "review"},
            ],
        })
        self.assertEqual(errors, [])
        return validate_graph(graph, self.profiles)

    profiles = {"implementer": SimpleNamespace(backend="codex"), "reviewer": SimpleNamespace(backend="claude")}

    def test_reversed_review_edge_is_explained(self):
        self.assertEqual(self.validate(), [{
            "path": "edges[0].condition",
            "message": "'implement' never returns 'done': it is reviewed by an incoming review edge, "
                       "so it returns approved/changes_requested; review edges go from the author to the reviewer",
        }])

    def test_reversed_review_edge_loop_is_rejected_even_with_allowed_statuses(self):
        # An interviewer plan pinned implement to "done", which hid the condition error above;
        # every review result then routed back to implement until the step budget ran out.
        graph, errors = parse_graph({
            "name": "reversed-loop", "entry": "implement",
            "nodes": [
                {"id": "implement", "kind": "agent", "profile": "implementer", "instructions": "Implement.",
                 "allowed_statuses": ["done"]},
                {"id": "capture", "kind": "capture", "profile": None, "instructions": "Capture."},
                {"id": "review", "kind": "agent", "profile": "reviewer", "instructions": "Review."},
            ],
            "edges": [
                {"from": "implement", "to": "capture", "relation": "handoff", "condition": "done"},
                {"from": "capture", "to": "review", "relation": "handoff", "condition": "*"},
                {"from": "review", "to": "implement", "relation": "review", "max_rounds": 2},
            ],
        })
        self.assertEqual(errors, [])
        problems = validate_graph(graph, self.profiles)
        self.assertEqual(["edges"], [p["path"] for p in problems])
        self.assertIn("implement → capture → review → implement", problems[0]["message"])
        self.assertIn('{"from": "implement", "to": "review", "relation": "review"}', problems[0]["message"])

    def test_author_to_reviewer_edge_validates(self):
        self.assertEqual(self.validate("implement", "review"), [])

    def test_unrelated_condition_error_keeps_its_text(self):
        graph, errors = parse_graph({
            "name": "unrelated-condition", "entry": "implement",
            "nodes": [
                {"id": "implement", "kind": "agent", "profile": "implementer", "instructions": "Implement."},
                {"id": "review", "kind": "agent", "profile": "reviewer", "instructions": "Review."},
            ],
            "edges": [{"from": "implement", "to": "review", "relation": "handoff", "condition": "approved"}],
        })
        self.assertEqual(errors, [])
        self.assertEqual(validate_graph(graph, self.profiles), [
            {"path": "edges[0].condition", "message": "'implement' never returns 'approved'"},
        ])
