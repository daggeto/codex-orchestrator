# ApprovalPanel

The approval panel is the one place a waiting task asks the user to act.

It sits pinned above the conversation: a `status-waiting` border on `status-waiting-soft`, a header naming who is asking, the question or plan on `surface` in `body` (max 75ch, scrolls past 60vh), and the answers at the trailing end with the approving action as the primary button.

**The consumer provides** the asking role, the prompt Markdown and the answer actions from the pending input. Only one panel shows at a time; additional questions queue behind it with a count. Replaces `.pending-input` and `PlanApproval`.
