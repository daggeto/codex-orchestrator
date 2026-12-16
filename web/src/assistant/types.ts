import type { ReactNode } from 'react';
import type { BuilderProposal, DevSetupFile, WorkspaceRecord } from '../types';
export interface ContextItem { id: string; label: string; prefix?: string; value?: string; mono?: boolean; title?: string }
export interface ModelChoice { provider: string; model: string; effort: string }
export type ActionKind = 'apply-proposal' | 'start-task' | 'apply-dev-setup';
export type CardStatus = 'waiting' | 'running' | 'finished' | 'failed' | 'skipped' | 'superseded';
export interface ActionCard { id: string; kind: ActionKind; title: string; effect: string; primary: string; afterMessageId: string; status: CardStatus; payload: unknown; idempotencyKey?: string; result?: { text: string; href?: string; linkLabel?: string }; error?: string }
export interface Message { id: string; role: 'user' | 'assistant'; content: string }
export interface AgentTurn { reply: string; cards?: ActionCard[]; findings?: string | null }
/** Agents with `resume` keep turns running on the server, so a reload can reattach by turn id. */
export interface AgentAdapter { send(input: { messages: Message[]; include: string[]; findings: string; choice: ModelChoice; turnId: string }, signal: AbortSignal): Promise<AgentTurn>; resume?(turnId: string, signal: AbortSignal): Promise<AgentTurn> }
export interface AssistantSession { key: string; title: string; origin: { label: string; path: string }; pages?: string[]; context: ContextItem[]; include: string[]; messages: Message[]; cards: ActionCard[]; findings: string; findingsEnabled?: boolean; clearVersion?: number; findingsUpdatedAt?: string; unseen?: boolean; error?: string; pendingTurn?: string; updatedAt: number }
export interface ModeSuggestion { label: string; open: string; prompt?: string; include?: string[]; icon?: 'investigate' | 'docker' | 'fix' }
export interface DevSetupCardPayload { files: DevSetupFile[]; problems: { path: string; message: string }[]; warnings: string[] }
export interface AssistantMode { primary?: boolean; general?: boolean; folder?: WorkspaceRecord | null; folderError?: string; unavailableReason?: string; defaultModel?: boolean; agentLabel?: string; openEditor?: () => void; key: string; title: string; origin: { label: string; path: string }; context: ContextItem[]; agent: AgentAdapter; pageActions?: { 'apply-proposal'?: (proposal: BuilderProposal) => void | Promise<void>; 'apply-dev-setup'?: (payload: DevSetupCardPayload) => Promise<{ text: string } | false> }; renderPreview?: (proposal: BuilderProposal) => ReactNode; suggestions?: (string | ModeSuggestion)[]; placeholder?: string; autoStart?: string; findings?: boolean; final?: { label: string; card(session: AssistantSession): ActionCard }; beforeClear?: () => boolean; onClear?: () => void; footnote?: string }
