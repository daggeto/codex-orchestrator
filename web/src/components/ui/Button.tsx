import type { ComponentProps } from 'react';
import { Button as Primitive } from './primitives/button';

const variants = { primary: 'default', secondary: 'outline', ghost: 'ghost', danger: 'destructive' } as const;

/** One primary button per view; secondary for the rest; ghost in toolbars and rows; danger behind a confirmation. */
export function Button({ variant = 'secondary', className = '', type = 'button', ...props }: Omit<ComponentProps<typeof Primitive>, 'variant'> & { variant?: keyof typeof variants }) {
  return <Primitive type={type} variant={variants[variant]} className={`button ${variant} ${className}`} {...props} />;
}
