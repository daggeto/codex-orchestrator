# Design brief: Assistant panel

| | |
|---|---|
| Project | codex-orchestrator |
| Checkout | `/Users/arturingelevic/Projects/codex-orchestrator` |
| Branch | main |
| Design | Assistant panel (`assistant-panel`) |
| Design system | `/Users/arturingelevic/Projects/codex-orchestrator/design-system/` |
| Date | 2026-12-13 |
| Save to | `/Users/arturingelevic/Projects/codex-orchestrator/design/assistant-panel/` |

## How to work

1. Read the whole brief. Ask me about anything that blocks a good design before you start.
2. Read and follow the project's design system in `/Users/arturingelevic/Projects/codex-orchestrator/design-system/` (its README, tokens.json and component guidelines) before you design. Where this brief and the design system disagree, ask me.
3. Design every screen and state listed below on a Design canvas. Follow the visual direction and the existing design system named in the brief, and avoid everything in the Avoid section.
4. When I approve the canvas, export it to the folder above exactly as described in "Deliverable". Coding agents read that folder as direction and rebuild it with the project's own components, so clarity of hierarchy, content, copy and states matters more than pixel polish.

## Deliverable

Write this folder structure:

```text
/Users/arturingelevic/Projects/codex-orchestrator/design/assistant-panel/
  design.json       manifest (required)
  BRIEF.md          this brief, verbatim
  tokens.json       design intent: color, type, spacing and radius roles with values
  screens/          one .html file per screen and state
  assets/           images and icons the screens use (optional)
```

Rules:
- One self-contained static HTML file per screen and state, named `<screen-id>-<state>.html` (for example `assistant-panel-empty.html`). Inline the CSS. No JavaScript frameworks, no CDN links, no remote fonts or images: put any asset in `assets/` and link it relatively.
- Use real content and copy from the brief, never lorem ipsum. Use semantic HTML: real buttons, links, labels and headings.
- Each screen file shows exactly one state at its intended viewport width.
- `tokens.json` names roles, not just values, for example `{"color": {"surface": "#…", "text": "#…", "accent": "#…"}, "type": {"body": "…", "heading": "…"}, "space": [4, 8, 12, 16, 24, 32], "radius": {"control": 6}}`. Reuse the project's existing token names where the brief names them.
- `design.json` lists every screen file:

```json
{
  "version": 1,
  "name": "Assistant panel",
  "slug": "assistant-panel",
  "created": "<ISO 8601 timestamp>",
  "brief": "BRIEF.md",
  "tokens": "tokens.json",
  "screens": [
    {
      "id": "<screen-id>-<state>",
      "title": "<Screen>, <state>",
      "file": "screens/<screen-id>-<state>.html",
      "route": "<app route or null>",
      "state": "default | empty | loading | sparse | dense | error | success | permission",
      "viewport": 1440
    }
  ]
}
```

## Problem
The app has three separate chats today: the workflow builder assistant (`web/src/components/BuilderAssistant.tsx`), workspace setup (`web/src/components/DevSetupChat.tsx`) and the design interview (`web/src/pages/DesignBriefPage.tsx`). Each has its own composer, its own model picker and its own way of proposing changes. There is also nowhere to ask "why did this task fail?" next to the task itself. We need one assistant panel that can be opened from anywhere. It should open with the right agent and context for where it was opened, investigate with the user, build up a notes document when the feature needs one, and then carry out the agreed work through actions the user approves.

## Users and job
- **Who:** the single developer running Codex Orchestrator on a desktop, usually a wide monitor, often several times an hour. They are expert, and when something has failed they are mildly stressed. They want the cause fast, not a conversation.
- **Job:** understand the current situation with an agent that already knows the context, agree on what to do, and have the agent do it without losing sight of the page behind.
- **Success:** the user never retypes context the app already has, always knows which agent they're talking to and what it can see, and approves every change knowingly in one click.

## Flow (numbered steps, including the failure path)
1. The user opens the panel from a contextual entry point. Examples: "Investigate" on a failed task, "Answer in chat" on a task waiting for input, the assistant button in the workflow builder, workspace setup, New design brief, or the toolbar button / ⌘J anywhere else.
2. The entry point sets a **mode**. The mode decides the agent (profile, provider, model, effort), the context attached automatically, whether there is a notes document and what it's called, and which actions the agent can propose.
3. The panel opens docked on the right. The header shows the mode, the agent and a context line listing what is attached. If a chat from the same origin exists, it resumes.
4. The agent reads freely: task events, logs, diff, worktree files, git status, the page screenshot. Each batch of reads appears as one quiet collapsible line ("Read 3 files, 2 log excerpts").
5. The user replies, pastes or drops images, or asks for "Attach this page", which uses the existing page capture.
6. In modes that have notes, the agent writes confirmed facts into the notes document. The user can edit it.
7. When the agent wants to change something, it posts an **action card** with the exact effect. Examples: answer the workflow question, continue from a step, apply an edit to a workflow step, change files, run a command. The card has one primary button and a "Skip" button.
8. The user approves. The card shows running, then done with a link to the result (the task, the step or the diff).
9. When the notes are ready, the mode's final action becomes the panel's primary button: "Fix from findings", "Run setup plan" or "Copy brief".
10. **Failure path:** an action fails. The card turns to Failed with one sentence saying what broke and what to do next, raw output in a code block below it, and "Retry" plus "Ask agent to adjust". If the agent itself errors (provider unavailable, timeout), an inline notice in the conversation says so and offers "Resend" or "Change model". The draft and attachments are kept.
11. **Branch:** the user navigates elsewhere while the panel is open. The chat stays on its origin, and the context line says "From Task #142" with a link back. Starting a chat for the new page is an explicit "New chat here" action.

## Screens (for each screen: id in kebab-case, purpose, primary action, content inventory with real field names and lengths, and an ASCII wireframe in a fenced text block)

### assistant-panel-general
- **Purpose:** the panel anatomy, shown in General mode (toolbar or ⌘J) on the overview page. Chat only, no notes.
- **Primary action:** Send (the composer submit).
- **Content:**
  - Header: mode name ("Assistant"), an agent chip ("Claude · claude-opus-4 · high", up to about 40 characters, truncated with a tooltip), and icon buttons for History, Settings, Expand and Close.
  - Context line: chips for each attached item, each removable. Examples: "Overview page", "Page screenshot · 1440×900 · dark", "Image · error.png". Up to about 5 chips, then "+2".
  - Messages: user and agent turns. Agent replies run from 1 line to about 60 lines with code blocks, lists and inline `mono` for IDs, branches and step names.
  - Composer: textarea ("Ask about this page or describe a problem"), attach image, "Attach this page", Send. Below it, a hint "⌘J to close" in `Kbd` style.
- **Width:** about 420px docked, resizable between 360 and 640px.

```text
┌ main column (narrows) ───────────────────────┐┌ Assistant ─────────────── ⟲ ⚙ ⤢ ✕ ┐
│ Overview                                     ││ Claude · claude-opus-4 · high       │
│ [Needs you 2] [Running 3] [Failed 1] [Done 8]││ Context: [Overview page ×] [+ page] │
│ ─────────────────────────────────────────────││─────────────────────────────────────│
│ ? Add retry to webhook sender   acme  Waiting ││ You                                 │
│ ! Migrate auth to sessions      acme  Failed  ││ Why are two tasks stuck on review?  │
│ ◌ Fix flaky e2e login           web   Working ││                                     │
│ ...                                          ││ ▸ Read 2 tasks, 4 log excerpts      │
│                                              ││                                     │
│                                              ││ Both are waiting on you. #142 asks  │
│                                              ││ which retry limit to use...         │
│                                              ││─────────────────────────────────────│
│                                              ││ ┌─────────────────────────────────┐ │
│                                              ││ │ Ask about this page...          │ │
│                                              ││ │ [📎] [Attach this page]    [Send]│ │
│                                              ││ └─────────────────────────────────┘ │
└──────────────────────────────────────────────┘└─────────────────────────────────────┘
```
(📎 stands for the Lucide `Paperclip` icon. No emoji in the design.)

### assistant-panel-investigate
- **Purpose:** Task mode for a failed or needs-attention task. Find the cause and fix it. Has a notes document called "Findings" that is saved onto the task.
- **Primary action:** "Fix from findings" once the findings have content. Before that, Send is primary.
- **Content:**
  - Header: tabs "Chat" and "Findings". The Findings tab shows an unread dot plus a word when the agent updates it.
  - Context line: "Task #142 · Migrate auth to sessions" (title up to about 80 characters, truncated), "Failed at `validate`", "3 failed checks", "Branch `codex/auth-sessions`".
  - Action card (proposed): title "Continue from saved step `validate`", one-sentence effect, an optional diff preview in `CodeBlock` (max about 12 lines, then "Show all 48 lines"), a `Waiting for your approval` badge, the primary button "Continue from `validate`" and a ghost button "Skip".
  - Findings tab: Markdown with headings (Symptom, Cause, Evidence, Fix), 5 to 200 lines, editable inline, with "Updated 2 min ago" in `fg-subtle`.

```text
┌ Investigate · Task #142 ──────────── ⟲ ⚙ ⤢ ✕ ┐
│ Claude · claude-opus-4 · high               │
│ [Task #142 Migrate auth…] [Failed at validate]│
│ [3 failed checks] [codex/auth-sessions]      │
│ [ Chat ]  Findings •                        │
│─────────────────────────────────────────────│
│ ▸ Read events, 3 check logs, git diff       │
│ The `typecheck` check fails because         │
│ `SessionStore` lost its `ttl` field in…     │
│                                             │
│ ┌ Apply edit to src/auth/store.ts ────────┐ │
│ │ (?) Waiting for your approval           │ │
│ │ Restores the `ttl` field and updates 2  │ │
│ │ callers.                                │ │
│ │ ┌ diff ───────────────────────────────┐ │ │
│ │ │ - export interface SessionStore {   │ │ │
│ │ │ + export interface SessionStore {…  │ │ │
│ │ └─────────────────────────────────────┘ │ │
│ │ [Apply edit]  Skip                      │ │
│ └─────────────────────────────────────────┘ │
│─────────────────────────────────────────────│
│ [ composer ...                     ] [Send] │
│                         [Fix from findings] │
└─────────────────────────────────────────────┘
```

### assistant-panel-answer
- **Purpose:** Task mode for a task waiting for the user. Answer the workflow's question with help from the agent. No notes.
- **Primary action:** the existing answer action from `PendingInput`, for example "Approve revision 2" or "Send answer".
- **Content:** the existing `PendingInput` / `ApprovalPanel` content (question, options with descriptions, plain-language summary), pinned above the composer and collapsible to one line. The chat above it lets the user ask "what does option B mean for the migration?" before answering. The agent can propose a prefilled answer as an action card. The user can still edit it before it's sent.

```text
┌ Answer · Task #142 ───────────────── ⟲ ⚙ ⤢ ✕ ┐
│ Codex · gpt-5 · medium                      │
│ [Task #142 Add retry…] [Waiting at plan]    │
│─────────────────────────────────────────────│
│ You: what does option B risk?               │
│ Agent: Option B retries non-idempotent...   │
│─────────────────────────────────────────────│
│ ┌ (?) Waiting for your approval ───────── ˄ ┐│
│ │ Which retry limit should we use?          ││
│ │ ( ) 3 attempts  Safe default              ││
│ │ (•) 5 attempts  Matches the queue config  ││
│ │ [Send answer]  Request changes            ││
│ └───────────────────────────────────────────┘│
│ [ composer ...                     ] [Send] │
└─────────────────────────────────────────────┘
```

### assistant-panel-expanded
- **Purpose:** a wide layout for modes where the notes document is the product: the design brief interview, the setup plan, long findings. Chat and notes sit side by side.
- **Primary action:** the mode's final action ("Copy brief", "Run setup plan", "Fix from findings").
- **Content:** the chat column (about 480px) and the notes column (up to `reading-max`). The notes column header shows the notes name ("Brief", "Setup plan", "Findings"), "Updated 2 min ago", the final action, and secondary actions from the mode (for example "Copy folder path"). The main column is hidden while the panel is expanded. A collapse button returns to the docked panel.

```text
┌ Design brief · Assistant panel ────────────────────────────────────── ⟲ ⚙ ⤡ ✕ ┐
│ Claude · claude-opus-4 · high     Context: [Repository] [Design system]          │
│──────────────────────────────┬────────────────────────────────────────────────────│
│ Chat                         │ Brief                 Updated 2 min ago          │
│                              │                  [Copy brief] [Copy folder path] │
│ Agent: Where does it live?   │ ## Problem                                         │
│ You: right-docked panel      │ The app has three separate chats...                │
│ ...                          │ ## Users and job                                   │
│                              │ ...                                                │
│ [ composer ...      ] [Send] │                                                    │
└──────────────────────────────┴────────────────────────────────────────────────────┘
```

### assistant-settings
- **Purpose:** change who the agent is for this chat. Opens as a popover from the gear button.
- **Primary action:** none. Changes apply immediately and are shown in the header chip.
- **Content:**
  - Field "Agent" (profile name, for example `investigator`).
  - Fields "Provider" (Claude, Codex; unavailable ones disabled with "(not installed)"), "Model" ("Default model" plus the provider's models) and "Effort" ("Default effort" plus the provider's levels). These are the same choices as `BuilderAssistant`.
  - Switch "Allow changes without asking for this chat", off by default, with the helper text "Actions still appear in the chat. Merge, push, archive and deleting a worktree always need you."
  - Read-only "Mode: Investigate task" with a link "Start a new chat here".

```text
┌ Chat settings ───────────────────────┐
│ Agent      [investigator        ▾]   │
│ Provider   [Claude              ▾]   │
│ Model      [claude-opus-4       ▾]   │
│ Effort     [high                ▾]   │
│──────────────────────────────────────│
│ [ ○] Allow changes without asking    │
│      for this chat                   │
│      Merge, push, archive and…       │
│──────────────────────────────────────│
│ Mode: Investigate task               │
│ Start a new chat here                │
└──────────────────────────────────────┘
```
When the switch is on, the header shows a persistent `status-waiting` badge "Auto-approve on" that turns it off when clicked.

### assistant-history
- **Purpose:** resume past chats. Opens as a menu from the History button.
- **Primary action:** select a chat.
- **Content:** a "New chat" row at the top, then chats newest first. Each row has a mode icon, origin ("Task #142 · Migrate auth to sessions", truncated), mode ("Investigate"), relative time ("2 h ago", tabular) and a notes indicator ("Findings"). It holds up to 20 rows with a search field when there are more than 8.

### assistant-sheet-mobile
- **Purpose:** the same panel under 1000px, as a full-height sheet.
- **Primary action:** same as the mode.
- **Content:** the same header, condensed. Tabs for Chat and notes. The context line collapses to "4 items attached ▾". The composer is pinned to the bottom with a 16px input, and touch targets are 44px.

## States (a table: screen id × empty, loading, sparse, dense, error, success, permission; write what each shows or "n/a")

| Screen | Empty | Loading | Sparse | Dense | Error | Success | Permission |
| --- | --- | --- | --- | --- | --- | --- | --- |
| assistant-panel-general | One sentence ("Ask about this page. I can read tasks, logs and the screenshot.") plus 3 suggestion chips from the page ("Why did #142 fail?") | "Thinking with Claude · claude-opus-4…" with a static icon under reduced motion; skeleton lines only for resumed history after 300ms | One exchange, composer focused | Long thread: auto-scroll only when already at the bottom, otherwise a "New reply" pill | Inline `Notice` "The assistant stopped: Claude isn't installed. Change model or Resend." The draft is kept | n/a | Provider unavailable: settings opens with the provider field showing an error |
| assistant-panel-investigate | Opens with context attached and the agent's first read already running, never blank. The Findings tab shows "Findings appear here as we confirm them." | Read lines show "Reading 3 check logs…" | One finding, no actions | Many reads collapsed into grouped lines; action cards stacked, only the newest expanded | Action card Failed: sentence, raw output, "Retry" and "Ask agent to adjust" | Card Finished with a link "View step `validate`"; a `Notice` "Continued from `validate`" with a link to the task | Never-list action requested: card shows "This needs you" plus a button that jumps to the task page's own control |
| assistant-panel-answer | n/a (always has a question) | Question skeleton shaped like the options | Question with 2 options | Up to 6 options plus a long summary, summary collapsed | "Your answer wasn't sent: the task moved on. Reload the question." | "Answer sent. The workflow continues at `implement`." The panel stays open in Chat | n/a |
| assistant-panel-expanded | Notes column: "The brief fills in as we talk." | Notes skeleton of headings | A few sections filled | 400-line notes scroll independently of the chat | Save failed: "Your edits weren't saved. Retry." Edits stay in the editor | "Copied" on the button for 2 seconds, or the final action card shows Finished | n/a |
| assistant-settings | n/a | Model list skeleton | One provider | Many models: native select scrolls | "Couldn't load models. Retry." | Header chip updates | Auto-approve on: amber badge in the header |
| assistant-history | "No earlier chats. Start one from any page." | 3 skeleton rows | 1 to 3 rows | 20+ rows with search | "Couldn't load history. Retry." | n/a | n/a |
| assistant-sheet-mobile | Same as general | Same | Same | Same | Same | Same | Offline: "You're offline. Your message will send when you reconnect." Send is queued, not disabled |

## Visual direction (the existing design system and components to follow with their paths, token intent as 4-6 color roles and the type roles, the one memorable element, two or three reference products and what to take from each, the look to avoid)

- **Follow:** `design-system/project/README.md` and `patterns.md`. Reuse `Card`, `Badge`, `Button`, `CodeBlock`, `Field`, `Menu`, `Notice`, `EmptyState` and `ApprovalPanel` from `design-system/components/`. Inside the app, reuse `PendingInput.tsx`, `AttachmentPicker.tsx` / `useAttachments.ts` and the page capture in `web/src/feedbackCapture.ts`; the panel carries `[data-feedback-widget]` so it's left out of its own screenshot.
- **New patterns the system lacks (design them as system components):**
  - **AssistantPanel:** the docked region and the sheet.
  - **ActionCard:** a `Card` with a status `Badge`, an effect sentence, an optional `CodeBlock` preview, and a primary plus a ghost button. No colored left border.
  - **ContextChip:** a removable chip on `surface-raised`, `radius-full`, with `mono-sm` for IDs.
  - **ReadLine:** a collapsible tool-activity line in `fg-muted` `body-sm`.
  - **Composer:** `radius-xl`, which is already reserved for it.
- **Color roles:**
  - Panel on `surface`, separated from the main column by a `border` hairline, with no shadow when docked. Overlay mode uses `shadow-overlay`.
  - Messages: user turns on `surface-raised`; agent turns have no fill, just text on `surface`.
  - `status-waiting` is used only on action cards waiting for approval, the pinned question and the auto-approve badge.
  - `status-running` is for the thinking indicator and running cards. `status-done` and `status-danger` are for card outcomes.
  - `interactive` is for focus, the active tab underline and the resize handle.
  - Keep the panel's own chrome neutral. Don't brand it with `flow-human`, which stays inside the workflow builder canvas.
- **Type:** header mode name `heading`; messages `body` (this is a reading view); read lines, chips and settings `body-sm`; timestamps `caption` `fg-subtle` tabular; all IDs, step names, branches and paths `mono`.
- **Memorable element:** the header and context line. Before typing, the user always sees who the agent is and exactly what it knows, and can remove any item with one click. Everything else stays quiet until an action card needs approval. Then that card is the one loud thing.
- **References:**
  - Claude Desktop: the composer, attachment chips and the calm message rhythm.
  - Linear's side panel: docks without covering the list, resizable, with keyboard open and close.
  - GitHub Copilot Chat in VS Code: collapsible tool-call lines, and edits shown as diffs you accept or reject.
- **Avoid this look:** a floating chat bubble with a mascot or a gradient "AI" header.

## Accessibility
- The docked panel is a non-modal `complementary` landmark labelled "Assistant". Focus is not trapped. ⌘J moves focus between the panel and the page. The overlay and sheet modes are modal: they trap focus, close with Esc, and return focus to the button that opened them.
- On open, focus goes to the composer. When a new action card arrives it is announced through a polite live region ("Action waiting for your approval: Apply edit to src/auth/store.ts"). Focus never moves to it on its own.
- The streaming reply is announced once when it finishes, not token by token.
- Status is always icon plus word plus color, using the fixed status icon set.
- Focus ring is 2px `interactive` with a 2px offset. Hit targets are at least 24px on desktop and 44px on touch.
- The composer has a visible label (it can be visually condensed but must be programmatically present). Send is never pre-disabled: an empty send shows the inline error "Type a message or attach an image." Paste of text and images always works.
- Every icon-only header button has a tooltip and an `aria-label`. The resize handle works with the arrow keys.
- Motion: the panel slides in 180ms on transform only. With reduced motion it appears instantly and spinners become static icons.

## Avoid (the generic-styling list above, trimmed to what is tempting for this feature, plus anything the developer named)
- Gradient or purple "AI" headers, sparkle icons, glow and glassmorphism on the panel.
- Emoji as icons. Use Lucide only.
- Chat bubbles with tails, or avatars for every message.
- Cards inside cards: an action card inside a message bubble is not allowed. Action cards sit directly in the thread.
- Colored left-border accent cards for action cards or findings.
- "→" on buttons, "Submit" or "OK" labels, exclamation marks.
- Fade-up on every message. New messages simply appear. Only the panel itself slides.
- Hero-metric tiles in the empty state.
- Placeholder copy. Use real task titles, step names and branches.

## Success criteria (observable)
- Opening from a failed task shows the task, failed step and branch in the context line with no typing. The agent's first message cites the failing check.
- Every change the agent makes was preceded by an approved action card, or the auto-approve badge was visible in the header.
- Merge, push, archive and deleting a worktree can't be triggered from the panel.
- The builder assistant, setup chat and design interview all render in this panel, and their pages no longer contain their own chat.
- At 1440px wide, the page behind stays fully visible and usable while the panel is open.
- Reopening from the same task resumes the same chat and findings.
- Keyboard only: open, type, attach the page, approve a card and close without a mouse.

## Out of scope
- Starting workflows or creating tasks from the panel.
- Multi-user sharing or comments on notes.
- Voice input.
- How the panel and pages exchange context technically (the developer will solve it).
- Changes to the task page's own merge, archive and push controls.
- A floating bubble form.

## Assumptions (what you decided without an answer)
- **Permission tiers:** reads run freely, every change is an action card, and an "Allow changes without asking for this chat" switch is off by default and visible in the header when on.
- **Never list, even with approval:** merge, push, archive, delete a worktree and start a workflow. The card points to the existing control instead.
- **The Feedback button** moves out of the floating corner and into the panel's composer menu ("Send feedback") or the shell menu. `UsageWidget` stays where it is.
- **Terminal:** the bottom `TerminalPanel` spans only the main column when the assistant is docked.
- **Breakpoints:** docked at 1280px and up, overlay sheet from 1000 to 1279px, full-height sheet below 1000px.
- **Final action labels per mode:** "Fix from findings" (investigate), "Run setup plan" (setup), "Copy brief" (interview). Workflow builder edits use "Apply to form" cards.
- **Notes saving:** findings are saved onto the task. Setup plan and brief notes save where those features save them today.
- **Origin binding:** chats are tied to their origin. Navigating away keeps the chat, and starting a chat for the new page is explicit.

## Before you export

- [ ] Every screen and state in the States table has a file and a manifest entry.
- [ ] Copy is final and real; errors say what happened and how to recover.
- [ ] Contrast is at least 4.5:1, focus is visible, targets are at least 24px (44px on touch).
- [ ] Nothing from the Avoid list slipped in.
- [ ] `design.json` is valid JSON and every `file` path exists.
