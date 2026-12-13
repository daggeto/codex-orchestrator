import { Link } from 'react-router';
import { designSystemPath, showsDesignSystemAction } from '../designSystem';
import type { DesignSystemResponse } from '../types';
import { buttonVariants } from './ui/primitives/button';
import { Separator } from './ui/primitives/separator';

export function WorkspaceDesignSystem({ repositoryId, workspaceId, response, kind }: {
  repositoryId: string; workspaceId: string; response?: DesignSystemResponse; kind?: string;
}) {
  if (!showsDesignSystemAction(kind, response)) return null;
  return <><Separator /><section><h2>Design system</h2>
    <Link className={buttonVariants()} to={designSystemPath(repositoryId, kind === 'main' ? undefined : workspaceId)}>Preview design system</Link>
  </section></>;
}
