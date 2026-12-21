import { AssistantProvider } from './assistant/AssistantProvider';
import { HashRouter, Link, Navigate, Route, Routes } from 'react-router';
import { FeedbackListPage, FeedbackPage } from './pages/FeedbackPage';
import { Monitor } from './Monitor';
import { NavigationProvider } from './navigation';
import { AppShell } from './components/AppShell';
import { TerminalProvider } from './terminal/terminalTabs';
import { RepositoriesPage } from './pages/RepositoriesPage';
import { OverviewPage } from './pages/OverviewPage';
import { RepositoryPage } from './pages/RepositoryPage';
import { WorkspacePage } from './pages/WorkspacePage';
import { TasksPage } from './pages/TasksPage';
import { TaskPage } from './pages/TaskPage';
import { AgentPage } from './pages/AgentPage';
import { AgentProfilesPage } from './pages/AgentProfilesPage';
import { WorkflowsPage } from './pages/WorkflowsPage';
import { DesignBriefPage } from './pages/DesignBriefPage';
import { MissionReplanPage, TaskInterviewPage } from './pages/TaskInterviewPage';
import { MissionPage } from './pages/MissionPage';
import { DesignSystemPage } from './pages/DesignSystemPage';
import { InterviewWorkflowsPage } from './pages/InterviewWorkflowsPage';

export function App() {
  return <HashRouter><NavigationProvider><TerminalProvider><AssistantProvider><AppShell><Routes>
    <Route path="/" element={<OverviewPage />} /><Route path="/repositories" element={<RepositoriesPage />} /><Route path="/home" element={<Navigate to="/" replace />} />
    <Route path="/repositories/:repositoryId" element={<RepositoryPage />} />
    <Route path="/repositories/:repositoryId/design-system" element={<DesignSystemPage />} />
    <Route path="/workspaces/:workspaceId" element={<WorkspacePage />} />
    <Route path="/workspaces/:workspaceId/design" element={<DesignBriefPage />} />
    <Route path="/workspaces/:workspaceId/interview" element={<TaskInterviewPage />} />
    <Route path="/missions/:missionId" element={<MissionPage />} />
    <Route path="/missions/:missionId/replan" element={<MissionReplanPage />} />
    <Route path="/tasks" element={<TasksPage />} />
    <Route path="/tasks/:taskId" element={<TaskPage />} />
    <Route path="/agents/:agentId" element={<AgentPage />} />
    <Route path="/profiles" element={<AgentProfilesPage />} />
    <Route path="/profiles/:name" element={<AgentProfilesPage />} />
    <Route path="/workflows" element={<WorkflowsPage />} />
    <Route path="/workflows/:name" element={<WorkflowsPage />} />
    <Route path="/rated-workflows" element={<InterviewWorkflowsPage />} />
    <Route path="/feedback" element={<FeedbackListPage />} />
    <Route path="/feedback/:feedbackId" element={<FeedbackPage />} />
    <Route path="/monitor" element={<Monitor />} />
    <Route path="*" element={<p>Page not found. <Link to="/">Overview</Link></p>} />
  </Routes></AppShell></AssistantProvider></TerminalProvider></NavigationProvider></HashRouter>;
}
