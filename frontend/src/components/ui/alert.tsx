import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const alertVariants = cva("rounded-lg border px-4 py-3 text-sm", {
  variants: {
    variant: {
      neutral: "border-hairline bg-sage text-ink",
      warning: "border-[#EDD09E] bg-[#FDF5E6] text-[#6B3B08]",
      danger: "border-[#EABABA] bg-[#FCEEEE] text-[#7D1D1D]",
      satisfied: "border-[#B8DBC7] bg-[#EAF4EE] text-[#144B31]",
    },
  },
  defaultVariants: {
    variant: "neutral",
  },
});

export interface AlertProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof alertVariants> {}

export function Alert({ className, variant, ...props }: AlertProps) {
  return <div role="status" className={cn(alertVariants({ variant }), className)} {...props} />;
}
