import * as React from "react";
import { cn } from "../../lib/utils";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(({ className, ...props }, ref) => (
  <input
    ref={ref}
    className={cn("block w-full rounded-md border border-border px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-brand", className)}
    {...props}
  />
));
Input.displayName = "Input";
