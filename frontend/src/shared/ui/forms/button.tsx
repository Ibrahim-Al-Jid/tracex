import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";
import { cn } from "../../utilities/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap transition-colors " +
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent " +
    // A disabled control fades to a neutral surface with a muted label. Halving the opacity of the enabled
    // colours put a near-black label on a mid-blue fill in dark, and white on a washed blue in light.
    "disabled:pointer-events-none",
  {
    variants: {
      variant: {
        default: "bg-accent-strong text-accent-fg hover:opacity-90 disabled:border disabled:border-border-strong disabled:bg-surface-raised disabled:text-fg-disabled",
        outline: "border border-border bg-surface text-fg hover:bg-surface-hover disabled:bg-surface-raised disabled:text-fg-disabled",
        // The primary action on a screen that has spent its accent on something else: weight comes from the ink, not the
        // hue. A filled control cannot be mistaken for the outline a disabled one draws.
        strong: "bg-fg text-canvas hover:opacity-90 disabled:border disabled:border-border-strong disabled:bg-surface-raised disabled:text-fg-disabled",
        ghost: "text-fg-muted hover:bg-surface-hover hover:text-fg disabled:text-fg-disabled",
        danger: "bg-danger text-canvas hover:opacity-90 disabled:border disabled:border-border-strong disabled:bg-surface-raised disabled:text-fg-disabled",
      },
      size: {
        sm: "h-8 px-2.5 text-xs",
        md: "h-9 px-3.5 text-sm",
        lg: "h-10 px-4 text-sm",
      },
    },
    defaultVariants: { variant: "default", size: "md" },
  },
);

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement>, VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(({ className, variant, size, asChild = false, ...props }, ref) => {
  const Comp = asChild ? Slot : "button";
  return <Comp className={cn(buttonVariants({ variant, size }), className)} ref={ref} {...props} />;
});
Button.displayName = "Button";
