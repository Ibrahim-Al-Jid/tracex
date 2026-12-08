import { Input as HeroInput } from "@heroui/react";
import * as React from "react";
import { cn } from "../../utilities/utils";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(({ className, disabled, ...props }, ref) => (
  <HeroInput
    ref={ref}
    disabled={disabled}
    className={cn(
      "block h-9 w-full rounded-md border border-border-control bg-surface px-3 text-sm text-fg placeholder:text-fg-subtle",
      "focus-visible:border-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent",
      "aria-invalid:border-danger",
      className,
    )}
    {...props}
  />
));
Input.displayName = "Input";
