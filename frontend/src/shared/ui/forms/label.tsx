import { Label as HeroLabel } from "@heroui/react";
import * as React from "react";
import { cn } from "../../utilities/utils";

export const Label = React.forwardRef<HTMLLabelElement, React.LabelHTMLAttributes<HTMLLabelElement>>(({ className, ...props }, ref) => (
  <HeroLabel ref={ref} className={cn("mb-1.5 block text-xs font-medium tracking-wide text-fg-muted", className)} {...props} />
));
Label.displayName = "Label";
