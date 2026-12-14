"""Whitelisted, code-owned step definitions used by migrated workflow graphs.

This is deliberately not a Python object loader: clients cannot create or change
these configurations, and reconstruction only uses explicit constructors.
"""
from dataclasses import dataclass
from copy import deepcopy

from orchestrator.workflows.steps import Step, AssignStep, ReviewStep, GateStep, ParallelStep
from orchestrator.workflows.merge_request import (PrepareWorktreeStep, PrepareMergeRequestStep,
    CreateMergeRequestStep, VerifyMergeRequestStep)
from orchestrator.workflows.feature import UXPlanStep, FeatureReviewStep, FeatureSummaryStep
from orchestrator.workflows.ux_evidence import UXCaptureStep, UXReportStep
from orchestrator.workflows.validation import FinalValidationStep
from orchestrator.workflows.small_change import (SmallChangeAssignment, SmallChangeRevisionGate,
    SmallChangeCheckpoint, SmallChangeSummary)
from orchestrator.workflows.ux_contract import UXApplicabilityStep, UXCompatibilityStep, UXMappingRecoveryStep
from orchestrator.workflows.pr_completion import (PrepareCompletionStep, CompletionReviewStep,
    PublishCompletionStep, MonitorCompletionStep, RepairCompletionStep)
from orchestrator.workflows.feedback import FeedbackAnalysisStep
from orchestrator.workflows.scope import SaveScopeOptions


@dataclass(frozen=True)
class StepType:
    cls: type
    args: tuple[str, ...]
    label: str
    description: str


_BASE = ('step_id', 'name')
_ASSIGN = _BASE + ('role', 'message_template', 'cwd', 'model', 'output_key', 'next_step',
    'stable_snapshot', 'thread_key', 'effort', 'fresh_thread')
_REVIEW = _BASE + ('role', 'review_template', 'source_key', 'approve_keyword', 'reject_keyword',
    'on_approve', 'on_reject', 'output_namespace', 'strict_decision', 'advisory', 'thread_key', 'effort', 'fresh_thread')
STEP_TYPES = {
    key: StepType(cls, args, label, cls.__doc__ or label)
    for key, cls, args, label in (
        ('assign', AssignStep, _ASSIGN, 'Assignment'),
        ('review', ReviewStep, _REVIEW, 'Review'),
        ('gate', GateStep, _BASE + ('condition_key', 'expected_value', 'on_true', 'on_false'), 'Gate'),
        ('parallel', ParallelStep, _BASE + ('sub_steps', 'merge_key'), 'Parallel assignments'),
        ('prepare-worktree', PrepareWorktreeStep, _BASE, 'Prepare checkout'),
        ('prepare-merge-request', PrepareMergeRequestStep, _BASE, 'Prepare publication'),
        ('create-merge-request', CreateMergeRequestStep, _BASE + ('require_ux_approval',), 'Create PR/MR'),
        ('verify-merge-request', VerifyMergeRequestStep, _BASE, 'Verify PR/MR'),
        ('ux-plan', UXPlanStep, _ASSIGN, 'UX plan'),
        ('feature-review', FeatureReviewStep, _REVIEW, 'Feature review'),
        ('feature-summary', FeatureSummaryStep, _BASE, 'Feature summary'),
        ('ux-capture', UXCaptureStep, _BASE + ('next_step',), 'Capture UX evidence'),
        ('ux-report', UXReportStep, _REVIEW, 'UX report'),
        ('final-validation', FinalValidationStep, _BASE + ('reviews', 'consultations'), 'Final QA'),
        ('small-change-assignment', SmallChangeAssignment, _ASSIGN, 'Small change assignment'),
        ('small-change-revision-gate', SmallChangeRevisionGate, _BASE, 'Revision limit'),
        ('small-change-checkpoint', SmallChangeCheckpoint, _BASE, 'Developer checkpoint'),
        ('small-change-summary', SmallChangeSummary, _BASE, 'Summary'),
        ('ux-applicability', UXApplicabilityStep, _BASE, 'UX applicability'),
        ('ux-compatibility', UXCompatibilityStep, _BASE + ('first_step',), 'UX compatibility'),
        ('ux-mapping-recovery', UXMappingRecoveryStep, _BASE, 'Recover UX mapping'),
        ('completion-prepare', PrepareCompletionStep, _BASE, 'Prepare completion'),
        ('completion-review', CompletionReviewStep, _BASE, 'Completion review'),
        ('completion-publish', PublishCompletionStep, _BASE + ('require_ux_approval',), 'Publish completion'),
        ('completion-monitor', MonitorCompletionStep, _BASE, 'Monitor completion'),
        ('completion-repair', RepairCompletionStep, _BASE, 'Repair completion'),
        ('feedback-analysis', FeedbackAnalysisStep, _BASE, 'Feedback analysis'),
        ('save-scope-options', SaveScopeOptions, _BASE, 'Save scope options'),
    )
}


def _describe(value):
    if isinstance(value, Step):
        return {'type': type(value).__name__, 'options': _describe(vars(value))}
    if isinstance(value, dict):
        return {k: _describe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_describe(v) for v in value]
    return value


def serialize_step(step, top):
    key = next((key for key, spec in STEP_TYPES.items() if type(step) is spec.cls), None)
    if key is None:
        raise ValueError(f'Unregistered step type: {type(step).__name__}')
    spec = STEP_TYPES[key]
    args = {key: getattr(step, key) for key in spec.args if hasattr(step, key)}
    rebuilt = spec.cls(**args)
    attrs = {key: value for key, value in vars(step).items()
             if not hasattr(rebuilt, key) or _describe(value) != _describe(getattr(rebuilt, key))}
    # Preserve constructor-owned instructions for the read-only inspector too.
    for field in ('message_template', 'review_template'):
        if hasattr(step, field) and field not in args:
            attrs[field] = getattr(step, field)

    def encode(value):
        if isinstance(value, Step):
            if id(value) in top:
                return {'$ref': top[id(value)]}
            return {'$step': serialize_step(value, top)}
        if isinstance(value, dict):
            return {k: encode(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [encode(v) for v in value]
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        raise ValueError(f'Non-JSON step value: {type(value).__name__}')
    return {'step': key, 'args': encode(args), 'attrs': encode(attrs)}


def build_steps(nodes):
    refs, building = {}, set()
    definitions = {node.id: {'step': node.step, **node.config} for node in nodes}

    def resolve(nid):
        if nid in refs:
            return refs[nid]
        if nid not in definitions or nid in building:
            raise ValueError(f'Invalid step reference: {nid}')
        building.add(nid)
        refs[nid] = build(definitions[nid])
        building.remove(nid)
        if refs[nid].step_id != nid:
            raise ValueError(f'Step id does not match node {nid}')
        return refs[nid]

    def decode(value):
        if isinstance(value, dict):
            if '$ref' in value:
                return resolve(value['$ref'])
            if '$step' in value:
                return build(value['$step'])
            return {k: decode(v) for k, v in value.items()}
        if isinstance(value, list):
            return [decode(v) for v in value]
        return value

    def build(data):
        spec = STEP_TYPES.get(data.get('step'))
        if spec is None:
            raise ValueError(f"Unknown step type: {data.get('step')}")
        args, attrs = data.get('args', {}), data.get('attrs', {})
        if not isinstance(args, dict) or not isinstance(attrs, dict) or set(args) - set(spec.args):
            raise ValueError('Invalid constructor configuration')
        step = spec.cls(**decode(args))
        for key, value in attrs.items():
            if not hasattr(step, key):
                raise ValueError(f'Unknown step attribute: {key}')
            setattr(step, key, decode(value))
        return step
    return [resolve(node.id) for node in nodes]


def derive_edges(nodes):
    edges = []
    ids = {n['id'] for n in nodes}
    for index, node in enumerate(nodes):
        options = {**node['config']['args'], **node['config']['attrs']}
        routes = {key: options.get(key) for key in ('next_step', 'on_approve', 'on_reject', 'on_true', 'on_false', 'first_step')}
        routes.update(options.get('consultation_routes', {}))
        if not options.get('next_step') and not (options.get('on_approve') and options.get('on_reject')) and not (options.get('on_true') and options.get('on_false')) and index + 1 < len(nodes):
            routes['*'] = nodes[index + 1]['id']
        for condition, target in routes.items():
            if target in ids:
                edges.append({'id': f'e{len(edges)}', 'from': node['id'], 'to': target,
                              'relation': 'handoff', 'condition': condition, 'note': ''})
    return edges


def serialize_workflow(workflow):
    # Normalize through the graph model so its round trip is lossless.
    from orchestrator.workflows.graph import Node, GraphDef
    top = {id(step): step.step_id for step in workflow.steps}
    nodes = []
    for step in workflow.steps:
        data = serialize_step(step, top)
        nodes.append(Node(id=step.step_id, label=step.name, kind='step',
            profile=getattr(step, 'role', None) or getattr(step, 'author_role', None),
            step=data.pop('step'), config=data))
    settings = {key: deepcopy(getattr(workflow, key)) for key in (
        'publication_policy', 'review_policy', 'ux_policy_version', 'role_overrides',
        'internal', 'group', 'initial_variables')}
    settings.update(format=1, template=workflow.name, feedback_models=False)
    graph = GraphDef(name=workflow.name, description=workflow.description, entry=nodes[0].id,
                     max_iterations=workflow.max_iterations, prepare_worktree=False, nodes=nodes, settings=settings)
    data = graph.to_dict()
    data['edges'] = derive_edges(data['nodes'])
    return data
