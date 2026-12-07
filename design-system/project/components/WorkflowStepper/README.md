# WorkflowStepper

The workflow stepper shows every step of a run, who owns it, and where the run is now.

Each step is a bordered `radius-lg` cell with a numbered disc, the step label and the role. States: done (`status-done` number), current (`interactive` border on `interactive-soft`), waiting on the user (`status-waiting` border on `status-waiting-soft`), problem (`status-danger` border), upcoming (`fg-muted`). A 4px `interactive` progress bar below shows completed steps.

**The consumer provides** the steps from the workflow view (`step_id`, `label`, `role`, `status`, `current`). With more than five steps, fold completed steps into a "3 done" summary, as `WorkflowProgress.tsx` does. Steps are buttons that filter the conversation to that step.
