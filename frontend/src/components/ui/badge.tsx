import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-sm border px-2.5 py-0.5 text-xs font-medium",
  {
    variants: {
      variant: {
        neutral: "border-[#CED6D2] bg-[#EFF2F0] text-[#43504B]",
        satisfied: "border-[#B8DBC7] bg-[#EAF4EE] text-[#1A5E3E]",
        warning: "border-[#EDD09E] bg-[#FDF5E6] text-[#8C4F0E]",
        danger: "border-[#EABABA] bg-[#FCEEEE] text-[#992626]",
        forest: "border-forest bg-forest text-white",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}
